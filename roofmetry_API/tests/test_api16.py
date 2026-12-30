"""API-16: email, password reset and two-step sign-in."""

import re
import socketserver
import threading
import time
from datetime import timedelta
from email import message_from_bytes, policy

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app import two_step
from app.accounts import COOKIE
from app.mail import LEASE, PAUSES, Mailer, Refused, send_email, sender_from, smtp_sender
from app.main import create_app
from app.models import DEFAULT_COMPANY_ID, User
from app.settings import Settings, get_settings
from app.storage import LocalStorage
from app.worker import side_jobs

PASSWORD = "correct horse battery"
NEW = "a completely new one"
EMAIL = "ann@example.com"


@pytest.fixture
def app(engine, tmp_path):
    yield create_app(engine, LocalStorage(tmp_path / "data"))
    with engine.begin() as conn:
        for table in ("projects", "audit_log", "invites", "emails", "users"):
            conn.execute(text(f"DELETE FROM {table}"))
        conn.execute(text("DELETE FROM companies WHERE id <> :id"), {"id": DEFAULT_COMPANY_ID})
        conn.execute(text("UPDATE companies SET name = 'My company'"))


@pytest.fixture
def browser(app):
    return lambda: TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def ann(browser):
    client = browser()
    body = {"company_name": "Alder", "email": EMAIL, "password": PASSWORD}
    assert client.post("/api/auth/signup", json=body).status_code == 201
    return client


@pytest.fixture
def run(engine):
    def do(sql, **values):
        with engine.begin() as conn:
            result = conn.execute(text(sql), values)
            return result.all() if result.returns_rows else None

    return do


def code(answer):
    return answer.status_code, answer.json()["code"]


def login(client, password=PASSWORD, **more):
    return client.post("/api/auth/login", json={"email": EMAIL, "password": password, **more})


def signed_in(client) -> bool:
    return client.get("/api/auth/me").status_code == 200


# --- the queue of emails ----------------------------------------------------------------------


@pytest.fixture
def queue(engine, run):
    """`queue(send)` gives a mailer; `queue.add()` puts an email in."""
    sessions = sessionmaker(engine, expire_on_commit=False)

    class Queue:
        def __call__(self, send=None):
            return Mailer(sessions, send or self.sent.append, get_settings())

        def add(self, subject="Hello", to="dana@example.com"):
            with sessions() as db:
                send_email(db, to, subject, "the private body\n")
                db.commit()

        def due(self):
            run("UPDATE emails SET run_after = now()")

        def row(self):
            [row] = run(
                "SELECT status, attempts, body, last_error,"
                " extract(epoch FROM run_after - now()) AS wait FROM emails"
            )
            return row

    queue = Queue()
    queue.sent = []
    yield queue
    run("DELETE FROM emails")


def test_an_email_goes_with_its_change_or_not_at_all(engine, queue):
    with Session(engine) as db:
        send_email(db, "dana@example.com", "Hello", "x")
        db.rollback()
    assert queue().work_one() is False


def test_a_sent_email_forgets_its_words(queue):
    queue.add("Many\r\nBcc: other@example.com  lines")
    mailer = queue()
    assert mailer.work_one() is True
    assert mailer.work_one() is False
    [message] = queue.sent
    assert message["To"] == "dana@example.com"
    assert message["Subject"] == "Many Bcc: other@example.com lines"  # no second header
    assert message["Bcc"] is None
    assert message["From"].startswith(get_settings().PRODUCT_NAME)
    assert message.get_content() == "the private body\n"
    row = queue.row()
    assert (row.status, row.body, row.last_error) == ("sent", "", None)


def test_failed_attempts_wait_longer_and_longer(queue):
    def broken(_):
        raise ConnectionRefusedError("dana@example.com was not reached")

    queue.add()
    mailer = queue(broken)
    for attempt, pause in enumerate(PAUSES, 1):
        assert mailer.work_one() is True
        row = queue.row()
        assert (row.status, row.attempts) == ("queued", attempt)
        assert row.last_error == "ConnectionRefusedError"  # no name of the person
        assert float(row.wait) == pytest.approx(pause.total_seconds(), abs=20)
        assert mailer.work_one() is False
        queue.due()
    assert mailer.work_one() is True
    row = queue.row()
    assert (row.status, row.body) == ("failed", "")
    queue.due()
    assert mailer.work_one() is False


def test_an_address_that_does_not_exist_is_not_tried_again(queue):
    def refuse(_):
        raise Refused("the mail server does not accept this address")

    queue.add()
    queue(refuse).work_one()
    assert (queue.row().status, queue.row().body) == ("failed", "")


def test_an_email_is_sent_by_one_worker_only(queue):
    inside, go_on = threading.Event(), threading.Event()

    def slow(_):
        inside.set()
        go_on.wait(10)

    queue.add()
    first = threading.Thread(target=queue(slow).work_one)
    first.start()
    assert inside.wait(10)
    assert queue().work_one() is False  # leased, and no lock is held while sending
    assert 0 < float(queue.row().wait) <= LEASE.total_seconds()
    go_on.set()
    first.join()
    assert queue.row().status == "sent"


def test_a_worker_that_died_loses_its_email(queue, run):
    def dies(_):
        queue.due()  # its time has run out
        assert queue().work_one() is True

    queue.add()
    queue(dies).work_one()
    row = queue.row()
    assert (row.status, row.attempts, len(queue.sent)) == ("sent", 2, 1)


def test_without_smtp_emails_become_files_but_only_in_development(queue, tmp_path):
    settings = get_settings().model_copy(update={"STORAGE_DIR": tmp_path})
    queue.add("Grüße")
    queue(sender_from(settings)).work_one()
    [file] = (tmp_path / "mail").glob("*.eml")
    message = message_from_bytes(file.read_bytes(), policy=policy.default)
    assert (message["Subject"], message.get_content().strip()) == ("Grüße", "the private body")
    assert sender_from(settings.model_copy(update={"ENVIRONMENT": "production"})) is None


class Post(socketserver.StreamRequestHandler):
    """A very small mail server."""

    def handle(self):
        say = lambda line: self.wfile.write(line.encode() + b"\r\n")
        say("220 hello")
        while line := self.rfile.readline().decode().strip():
            word = line.upper()
            if word.startswith("RCPT") and "NOBODY" in word:
                say("550 no such person")
            elif word.startswith("RCPT") and "LATER" in word:
                say("451 try later")
            elif word == "DATA":
                say("354 go")
                lines = []
                while (part := self.rfile.readline()) not in (b".\r\n", b""):
                    lines.append(part)
                self.server.got.append(b"".join(lines))
                say("250 ok")
            elif word == "QUIT":
                say("221 bye")
                return
            else:
                say("250 ok")


@pytest.fixture
def post_office():
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Post) as server:
        server.daemon_threads = True
        server.got = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()


def test_sending_by_smtp(queue, post_office):
    settings = get_settings().model_copy(
        update={
            "SMTP_HOST": "127.0.0.1",
            "SMTP_PORT": post_office.server_address[1],
            "SMTP_SECURITY": "none",
            "SMTP_FROM": "hello@example.com",
        }
    )
    queue.add()
    queue(sender_from(settings)).work_one()
    assert queue.row().status == "sent"
    message = message_from_bytes(post_office.got[0], policy=policy.default)
    assert message.get_content().strip() == "the private body"

    for to, status in (("nobody@example.com", "failed"), ("later@example.com", "queued")):
        queue_run = queue
        queue_run.add(to=to)
        queue(smtp_sender(settings)).work_one()
        with queue(None).sessions() as db:
            found = db.execute(
                text("SELECT status FROM emails WHERE to_email = :to"), {"to": to}
            ).scalar_one()
        assert found == status

    # A server without encryption is refused as long as the setting asks for it.
    strict = settings.model_copy(update={"SMTP_SECURITY": "starttls"})
    queue.add(to="strict@example.com")
    queue(sender_from(strict)).work_one()
    assert len(post_office.got) == 1


def test_a_missing_sender_is_told_at_the_start():
    with pytest.raises(RuntimeError, match="SMTP_FROM"):
        sender_from(get_settings().model_copy(update={"SMTP_HOST": "mail.example.com"}))


def test_side_jobs_go_on_after_a_mistake():
    stop, seen = threading.Event(), []

    def broken():
        raise RuntimeError("no database")

    def good():
        seen.append(1)
        if len(seen) == 3:
            stop.set()
        return True

    side_jobs([broken, good], stop)
    assert len(seen) == 3


# --- a forgotten password --------------------------------------------------------------------------


def forgot(client, email=EMAIL):
    return client.post("/api/auth/forgot", json={"email": email})


@pytest.fixture
def link(run):
    def newest() -> str:
        rows = run("SELECT body FROM emails WHERE body LIKE '%/new-password#%' ORDER BY created_at")
        return re.search(r"http://localhost:5173/new-password#(\S+)", rows[-1].body).group(1)

    return newest


def reset(client, token, password=NEW):
    return client.post("/api/auth/reset", json={"token": token, "password": password})


def test_a_new_password_with_the_link(ann, browser, link, run):
    other, visitor = browser(), browser()
    login(other)
    assert forgot(visitor, "ANN@example.com").status_code == 202
    token = link()
    assert len(token) >= 43
    assert token not in str(run("SELECT p::text FROM password_resets p"))
    assert reset(visitor, token, "short").status_code == 422
    assert reset(visitor, token).status_code == 204
    # Every session ends, and nobody is signed in by it.
    assert [signed_in(c) for c in (ann, other, visitor)] == [False] * 3
    assert code(login(visitor)) == (401, "wrong_sign_in")
    assert login(visitor, NEW).status_code == 200
    assert code(reset(visitor, token, PASSWORD)) == (404, "reset_not_valid")
    subjects = [r.subject for r in run("SELECT subject FROM emails ORDER BY created_at")]
    assert subjects == ["Choose a new password", "Your password was changed"]


def test_the_answer_does_not_tell_who_has_an_account(ann, browser, run):
    known, unknown = forgot(browser()), forgot(browser(), "nobody@example.com")
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    assert forgot(browser(), "no email").json() == known.json()
    run("UPDATE users SET disabled = true")
    assert forgot(browser()).json() == known.json()
    assert len(run("SELECT 1 FROM emails")) == 1


def test_the_link_ends_after_30_minutes(ann, link, run):
    forgot(ann)
    token = link()
    [row] = run("SELECT expires_at - now() AS left FROM password_resets")
    assert timedelta(minutes=29) < row.left <= timedelta(minutes=30)
    run("UPDATE password_resets SET expires_at = now()")
    assert code(reset(ann, token)) == (404, "reset_not_valid")


def test_using_one_link_ends_the_others(ann, link):
    forgot(ann)
    first = link()
    forgot(ann)
    assert reset(ann, link()).status_code == 204
    assert code(reset(ann, first)) == (404, "reset_not_valid")


def test_a_link_clicked_twice_at_once(app, ann, link):
    forgot(ann)
    token, start, answers = link(), threading.Barrier(2), []

    def click(password):
        client = TestClient(app, raise_server_exceptions=False)
        start.wait()
        answers.append(reset(client, token, password).status_code)

    threads = [threading.Thread(target=click, args=(p,)) for p in (NEW, NEW + "2")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(answers) == [204, 404]


def test_asking_again_and_again_is_limited(browser):
    answers = [forgot(browser()).status_code for _ in range(7)]
    assert answers == [202] * 5 + [429] * 2


# --- changing the password, signing out everywhere ----------------------------------------------------


def test_changing_the_password(ann, browser, link):
    other = browser()
    login(other)
    forgot(ann)
    body = {"old_password": "wrong", "new_password": NEW}
    assert code(ann.post("/api/auth/password", json=body)) == (403, "wrong_password")
    body["old_password"] = PASSWORD
    short = body | {"new_password": "x" * 11}
    assert ann.post("/api/auth/password", json=short).status_code == 422
    assert ann.post("/api/auth/password", json=body).status_code == 204
    assert (signed_in(ann), signed_in(other)) == (True, False)
    assert login(other, NEW).status_code == 200
    assert code(reset(other, link())) == (404, "reset_not_valid")


def test_the_old_password_cannot_be_guessed_without_end(ann):
    body = {"old_password": "wrong", "new_password": NEW}
    answers = [ann.post("/api/auth/password", json=body).status_code for _ in range(12)]
    assert answers == [403] * 10 + [429] * 2


def test_signing_out_everywhere(ann, browser):
    other = browser()
    login(other)
    assert ann.post("/api/auth/logout-everywhere").status_code == 204
    assert (signed_in(ann), signed_in(other)) == (False, False)
    assert COOKIE not in ann.cookies


# --- two-step sign-in -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (20000000000, "353130")],
)
def test_codes_are_the_ones_of_the_standard(seconds, expected):
    """The examples of RFC 6238, their last six digits."""
    assert two_step.code_at(b"12345678901234567890", seconds // 30) == expected


class App:
    """An authenticator app. Every code it gives is a new one."""

    def __init__(self, secret: str) -> None:
        import base64

        self.secret = base64.b32decode(secret)

    def code(self, shift=0) -> str:
        return two_step.code_at(self.secret, int(time.time() // 30) + shift)


@pytest.fixture
def two(ann, run):
    """Ann with two-step sign-in on: (app, recovery codes)."""
    started = ann.post("/api/auth/two-step/start", json={"password": PASSWORD}).json()
    app = App(started["secret"])
    answer = ann.post("/api/auth/two-step/on", json={"code": app.code()})
    assert answer.status_code == 200, answer.text
    # Time goes on: the app's present code can be used again in the test.
    run("UPDATE users SET totp_last_step = 0")
    return app, answer.json()["recovery_codes"]


def test_switching_it_on(ann, browser, run):
    other = browser()
    login(other)
    assert code(ann.post("/api/auth/two-step/on", json={"code": "123456"})) == (409, "not_started")
    wrong = ann.post("/api/auth/two-step/start", json={"password": "wrong"})
    assert code(wrong) == (403, "wrong_password")
    started = ann.post("/api/auth/two-step/start", json={"password": PASSWORD}).json()
    name = get_settings().PRODUCT_NAME
    assert started["link"].startswith(f"otpauth://totp/{name}:ann%40example.com?secret=")
    assert f"issuer={name}" in started["link"]
    # Not on before a first code proves that the app works.
    assert login(browser()).status_code == 200
    assert code(ann.post("/api/auth/two-step/on", json={"code": "000000"})) == (403, "wrong_code")
    app = App(started["secret"])
    answer = ann.post("/api/auth/two-step/on", json={"code": app.code()}).json()
    codes = answer["recovery_codes"]
    assert len(set(codes)) == 10
    assert (signed_in(ann), signed_in(other)) == (True, False)
    account = ann.get("/api/auth/account").json()
    assert account == {"email": EMAIL, "two_step": True, "recovery_codes_left": 10}
    again = ann.post("/api/auth/two-step/start", json={"password": PASSWORD})
    assert code(again) == (409, "already_on")
    # Nothing readable is stored.
    [row] = run("SELECT totp_secret, recovery_hashes, u::text AS all FROM users u")
    assert app.secret not in bytes(row.totp_secret)
    assert started["secret"].encode() not in bytes(row.totp_secret)
    assert not any(c in row.all or c.replace("-", "") in row.all for c in codes)


def test_signing_in_needs_the_code(two, browser, run):
    app, _ = two
    client = browser()
    assert code(login(client)) == (401, "code_needed")
    assert code(login(client, "wrong password", code=app.code())) == (401, "wrong_sign_in")
    assert code(login(client, code="000000")) == (401, "wrong_code")
    assert not signed_in(client)
    assert login(client, code=app.code()).status_code == 200
    assert run("SELECT DISTINCT second_factor FROM login_sessions")[0][0] is True


def test_the_same_code_twice_is_refused(two, browser):
    """Done when, first half."""
    app, _ = two
    used = app.code()
    assert login(browser(), code=used).status_code == 200
    assert code(login(browser(), code=used)) == (401, "wrong_code")
    assert code(login(browser(), code=app.code(-1))) == (401, "wrong_code")  # nor an older one


def test_the_same_recovery_code_twice_is_refused(two, browser, ann):
    """Done when, second half."""
    _, codes = two
    typed = codes[0].upper().replace("-", " ")
    assert login(browser(), code=typed).status_code == 200
    assert code(login(browser(), code=codes[0])) == (401, "wrong_code")
    assert ann.get("/api/auth/account").json()["recovery_codes_left"] == 9
    assert login(browser(), code=codes[1]).status_code == 200


@pytest.mark.parametrize("kind", ["app", "recovery"])
def test_the_same_code_at_the_same_moment(app, two, kind):
    phone, codes = two
    used = phone.code() if kind == "app" else codes[0]
    start, answers = threading.Barrier(4), []

    def enter():
        client = TestClient(app, raise_server_exceptions=False)
        start.wait()
        answers.append(login(client, code=used).status_code)

    threads = [threading.Thread(target=enter) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(answers) == [200, 401, 401, 401]


def test_a_reset_does_not_switch_it_off(two, browser, link):
    """Done when, second point."""
    app, _ = two
    client = browser()
    forgot(client)
    assert reset(client, link()).status_code == 204
    assert code(login(client, NEW)) == (401, "code_needed")
    assert login(client, NEW, code=app.code()).status_code == 200


def test_codes_cannot_be_guessed(two, browser):
    app, _ = two
    answers = [login(browser(), code="000000").status_code for _ in range(12)]
    assert answers == [401] * 10 + [429] * 2
    assert login(browser(), code=app.code()).status_code == 429
    # Asking for the code is no attempt.
    assert code(login(browser())) == (401, "code_needed")


def test_switching_it_off_and_new_recovery_codes(two, ann, browser, run):
    app, codes = two
    url = "/api/auth/two-step/recovery-codes"
    assert code(ann.post(url, json={"password": PASSWORD, "code": "1"})) == (403, "wrong_code")
    fresh = ann.post(url, json={"password": PASSWORD, "code": codes[0]}).json()["recovery_codes"]
    assert code(login(browser(), code=codes[1])) == (401, "wrong_code")
    assert login(browser(), code=fresh[0]).status_code == 200
    off = "/api/auth/two-step/off"
    wrong = ann.post(off, json={"password": "no", "code": app.code()})
    assert code(wrong) == (403, "wrong_password")
    done = ann.post(off, json={"password": PASSWORD, "code": app.code()})
    assert done.status_code == 204
    assert login(browser()).status_code == 200
    [row] = run("SELECT totp_secret, recovery_hashes FROM users")
    assert tuple(row) == (None, [])
    entries = [e["action"] for e in ann.get("/api/audit").json()["entries"]]
    for action in ("two_step_on", "recovery_codes_made", "two_step_off"):
        assert action in entries


def test_an_invite_does_not_go_around_it(two, browser, run, engine):
    app, _ = two
    boss = browser()
    body = {"company_name": "Birch", "email": "bob@example.com", "password": PASSWORD}
    boss.post("/api/auth/signup", json=body)
    boss.post("/api/team/invites", json={"email": EMAIL, "role": "staff"})
    [row] = run("SELECT body FROM emails WHERE body LIKE '%/invite#%'")
    token = re.search(r"/invite#(\S+)", row.body).group(1)
    client = browser()
    answer = client.post("/api/invites/accept", json={"token": token, "password": PASSWORD})
    assert code(answer) == (401, "code_needed")
    body = {"token": token, "password": PASSWORD, "code": app.code()}
    assert client.post("/api/invites/accept", json=body).status_code == 200


def test_without_a_key_it_cannot_be_switched_on(ann, monkeypatch):
    settings = get_settings().model_copy(update={"SECRET_KEY": None})
    monkeypatch.setattr(two_step, "get_settings", lambda: settings)
    answer = ann.post("/api/auth/two-step/start", json={"password": PASSWORD})
    assert code(answer) == (503, "not_set_up")


def test_a_short_key_is_refused(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "too short")
    with pytest.raises(ValueError, match="32 random characters"):
        Settings()


def test_nothing_secret_is_logged(two, ann, browser, link, caplog):
    app, codes = two
    caplog.set_level("DEBUG")
    forgot(browser())
    token = link()
    login(browser(), code=app.code())
    login(browser(), code=codes[3])
    reset(browser(), token)
    for secret in (PASSWORD, NEW, token, codes[3]):
        assert secret not in caplog.text
    assert "hash" not in repr(User(email="x"))
