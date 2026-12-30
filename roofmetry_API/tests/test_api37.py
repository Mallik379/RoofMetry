"""API-37: a second look at the borders by an AI service."""

import base64
import json
import threading
from datetime import UTC, datetime, timedelta

import cv2
import httpx2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.main import create_app
from app.models import AiCheck, AuditEntry, Outline
from app.payments.base import ProviderDown
from app.second_look import Reply, ServiceDown, service_from
from app.second_look.base import SCHEMA, Border, Question
from app.second_look.looking import WrongShape, cost_micro_usd, prepare, read_answer
from app.second_look.services import Claude, Gemini, OpenAi
from app.settings import Settings, get_settings
from app.storage import LocalStorage
from tests import files
from tests.test_api2 import upload
from tests.test_api18 import seen

GOOD = {
    "borders": [
        {"number": 1, "reason": "The eave is further out.", "line": None},
        {"number": 2, "reason": "It follows a shadow.", "line": {"ax": 50, "ay": 60, "bx": 90, "by": 60}},
    ]
}  # fmt: skip


class StandIn:
    """An AI service that says what the test wants."""

    name, title, model, grid = "claude", "Claude", "claude-opus-5-6", None

    def __init__(self, says=GOOD):
        self.says, self.asked, self.meanwhile = says, [], None

    def look(self, question):
        self.asked.append(question)
        if self.meanwhile:
            self.meanwhile()
        if isinstance(self.says, Exception):
            raise self.says
        words = self.says if self.says is None or isinstance(self.says, str) else None
        return Reply(words if words is not None or self.says is None else json.dumps(self.says),
                     3000, 1000)  # fmt: skip


@pytest.fixture
def ai():
    return StandIn()


@pytest.fixture
def client(engine, tmp_path, sign_in, ai):
    app = create_app(engine, LocalStorage(tmp_path / "data"))
    assert app.state.ai_service is None  # off without a key
    app.state.ai_service = ai
    yield sign_in(TestClient(app, raise_server_exceptions=False))
    with engine.begin() as conn:
        for table in ("projects", "audit_log"):
            conn.execute(text(f"DELETE FROM {table}"))


@pytest.fixture
def db(engine):
    with Session(engine, expire_on_commit=False) as s:
        yield s


def drawing(client, kind="photo", drawn=None, name="12 Private Road") -> str:
    made = upload(client, files.picture("PNG", (1600, 1400)), name=name, source_kind=kind)
    assert made.status_code == 201, made.text
    project = made.json()["id"]
    body = {"revision": 0, "outline": drawn or seen()}
    assert client.put(f"/api/projects/{project}/outline", json=body).status_code == 200
    return f"/api/projects/{project}"


def ask(client, root, revision=1):
    return client.post(f"{root}/second-looks", json={"revision": revision})


def code(answer):
    return answer.status_code, answer.json()["code"]


def everything(client, db, root):
    """The drawing as the API shows it, and as it is stored."""
    db.expire_all()
    row = db.get(Outline, root.rsplit("/", 1)[1])
    shown = client.get(root).json()
    return shown, row.revision, row.data, row.result, row.updated_at


# --- done when --------------------------------------------------------------------------------


def changed(**more):
    return {"borders": [GOOD["borders"][0] | more]}


OUTSIDE_THE_SHAPE = {
    "no JSON": "The borders look fine to me!",
    "JSON in a code block": f"```json\n{json.dumps(GOOD)}\n```",
    "cut off": json.dumps(GOOD)[:-9],
    "no answer at all": None,
    "a list": [GOOD],
    "nothing inside": {},
    "something more": GOOD | {"confirmed": True},
    "something more in a border": changed(type="ridge"),
    "a border that does not exist": changed(number=99),
    "number zero": changed(number=0),
    "a number as text": changed(number="1"),
    "the same border twice": {"borders": [GOOD["borders"][0]] * 2},
    "no reason": changed(reason=" \n "),
    "a very long reason": changed(reason="x" * 501),
    "a line outside the picture": changed(line={"ax": -5, "ay": 1, "bx": 50, "by": 50}),
    "a line far outside": changed(line={"ax": 1, "ay": 1, "bx": 50, "by": 1e9}),
    "a line without an end": changed(line={"ax": 1, "ay": 1, "bx": 50}),
    "a line without a length": changed(line={"ax": 9, "ay": 9, "bx": 9, "by": 9}),
    "not a number": '{"borders": [{"number": 1, "reason": "x",'
    ' "line": {"ax": NaN, "ay": 1, "bx": 2, "by": 9}}]}',
    "one good and one bad": {"borders": [GOOD["borders"][1], changed(number=99)["borders"][0]]},
}


@pytest.mark.parametrize("says", OUTSIDE_THE_SHAPE.values(), ids=OUTSIDE_THE_SHAPE)
def test_an_answer_outside_the_shape_is_thrown_away(client, db, ai, says):
    root = drawing(client)
    before = everything(client, db, root)
    ai.says = says
    assert code(ask(client, root)) == (502, "no_usable_answer")
    assert len(ai.asked) == 1
    row = db.execute(select(AiCheck)).scalar_one()
    # Nothing of it is kept or shown, but it was paid.
    assert (row.status, row.answer) == ("thrown_away", None)
    assert (row.input_tokens, row.output_tokens, row.cost_micro_usd) == (3000, 1000, 32_000)
    assert client.get(f"{root}/second-looks").json()["looks"] == []
    assert everything(client, db, root) == before


def test_the_outline_is_the_same_before_and_after(client, db):
    root = drawing(client)
    before = everything(client, db, root)
    look = ask(client, root)
    assert look.status_code == 201, look.text
    borders = look.json()["borders"]
    assert len(borders) == 2 and borders[1]["line"]
    assert everything(client, db, root) == before

    # Not even "used" moves a corner: the person's own save does that.
    url = f"{root}/second-looks/{look.json()['id']}/decision"
    for border, decision in zip(borders, ("kept", "used"), strict=True):
        noted = client.put(url, json={"edge_key": border["edge_key"], "decision": decision})
        assert noted.status_code == 200, noted.text
    assert everything(client, db, root) == before
    assert before[0]["status"] == "draft"  # and nothing is confirmed
    assert db.execute(text("SELECT count(*) FROM measurements")).scalar_one() == 0


# --- what is sent -----------------------------------------------------------------------------


def test_no_name_and_no_address_is_sent(client, db, ai):
    drawn = seen()
    drawn["sections"][0]["label"] = "Garage of Kim Private"
    # Even an id of a corner can hold words, when another program made the drawing.
    drawn = json.loads(
        json.dumps(drawn).replace('"c1"', '"Kim Private"').replace("c1|", "Kim Private|")
    )
    drawn["edge_notes"] = {}
    root = drawing(client, drawn=drawn)
    client.app.state.ai_service = Claude("key", "claude-opus-5-6", web := Web(claude_says(GOOD)))
    assert ask(client, root).status_code == 201
    [sent] = web.bodies
    picture = base64.b64decode(sent["messages"][0]["content"][0]["source"].pop("data"))
    for private in (b"Kim", b"Private", b"Garage", b"test@", b"My company", root[-36:].encode()):
        assert private not in json.dumps(sent).encode() and private not in picture
    # A bare JPEG: no block for facts about the photo.
    assert picture.startswith(b"\xff\xd8") and b"Exif" not in picture and b"http:" not in picture


def test_only_the_roof_is_cut_out_and_places_lead_back():
    noise = np.random.default_rng(1).integers(0, 255, (4000, 5000, 3), dtype=np.uint8)
    png = cv2.imencode(".png", noise)[1].tobytes()
    edges = [
        {"key": "a|b", "type": "eave", "a": {"x": 1000, "y": 1000}, "b": {"x": 4000, "y": 1000}},
        {"key": "b|c", "type": None, "a": {"x": 4000, "y": 1000}, "b": {"x": 4000, "y": 3000}},
    ]
    sent = prepare(png, edges)
    q = sent.question
    assert (sent.left, sent.top) == (550, 550)  # 15 % of 3,000 px around it
    assert (q.width, q.height) == (1568, round(2900 * 1568 / 3900))
    assert cv2.imdecode(np.frombuffer(q.jpeg, np.uint8), 1).shape[:2] == (q.height, q.width)
    own = q.borders[0]
    exact = {"ax": own.ax, "ay": own.ay, "bx": own.bx, "by": own.by}
    [doubt] = read_answer(
        json.dumps({"borders": [{"number": 1, "reason": "x", "line": exact}]}), sent
    )
    assert doubt["edge_key"] == "a|b"
    assert doubt["line"] == {"a": {"x": 1000, "y": 1000}, "b": {"x": 4000, "y": 1000}}
    # The ends in the other order come back in the order of the edge.
    turned = {"ax": own.bx, "ay": own.by, "bx": own.ax, "by": own.ay}
    [same] = read_answer(
        json.dumps({"borders": [{"number": 1, "reason": "x", "line": turned}]}), sent
    )
    assert same == doubt
    # A service that speaks from 0 to 1000.
    of_1000 = {
        "ax": own.ax / q.width * 1000, "ay": own.ay / q.height * 1000,
        "bx": own.bx / q.width * 1000, "by": own.by / q.height * 1000,
    }  # fmt: skip
    said = json.dumps({"borders": [{"number": 1, "reason": "x", "line": of_1000}]})
    assert read_answer(said, sent, 1000) == [doubt]
    with pytest.raises(WrongShape):
        read_answer(
            json.dumps({"borders": [{"number": 1, "reason": "x", "line": exact}]}), sent, 1000
        )


def test_a_roof_at_the_edge_of_the_photo():
    png = cv2.imencode(".png", np.zeros((100, 120, 3), np.uint8))[1].tobytes()
    edges = [{"key": "a|b", "type": None, "a": {"x": 0, "y": 0}, "b": {"x": 120, "y": 100}}]
    sent = prepare(png, edges)
    assert (sent.question.width, sent.question.height, sent.scale) == (120, 100, 1)


def test_a_plan_is_not_sent(client, ai):
    """An address is often printed on it."""
    root = drawing(client, kind="drawing")
    assert code(ask(client, root)) == (409, "not_a_photo")
    assert not ai.asked


# --- asking -----------------------------------------------------------------------------------


def test_the_answer_is_stored_with_its_cost(client, db):
    root = drawing(client)
    look = ask(client, root).json()
    shown = client.get(f"{root}/second-looks").json()
    assert (shown["service"], shown["left_today"], shown["looks"]) == ("Claude", 19, [look])
    assert look["revision"] == 1 and [b["decision"] for b in look["borders"]] == [None, None]
    assert look["borders"][0]["line"] is None and "eave" in look["borders"][0]["reason"]
    row = db.execute(select(AiCheck)).scalar_one()
    assert (row.status, row.service, row.model) == ("answered", "claude", "claude-opus-5-6")
    assert row.cost_micro_usd == 3000 * 4 + 1000 * 20 and row.asked_by
    logged = db.execute(select(AuditEntry).where(AuditEntry.action == "second_look_asked"))
    assert logged.scalar_one().detail["service"] == "Claude"


def test_nothing_looks_wrong(client, ai):
    ai.says = {"borders": []}
    root = drawing(client)
    assert ask(client, root).json()["borders"] == []
    assert len(client.get(f"{root}/second-looks").json()["looks"]) == 1


def test_what_the_person_did(client, db):
    root = drawing(client)
    look = ask(client, root).json()
    url = f"{root}/second-looks/{look['id']}/decision"
    no_line, with_line = (b["edge_key"] for b in look["borders"])
    put = lambda key, what: client.put(url, json={"edge_key": key, "decision": what})
    assert code(put(no_line, "used")) == (409, "no_suggestion")
    assert code(put("x|y", "kept")) == (404, "border_not_found")
    assert put(no_line, "moved").status_code == 422
    put(with_line, "kept")
    assert put(with_line, "used").json()["borders"][1]["decision"] == "used"
    db.expire_all()
    stored = db.execute(select(AiCheck)).scalar_one().decisions
    assert set(stored) == {with_line} and set(stored[with_line]) == {"decision", "by", "at"}
    other = drawing(client)
    elsewhere = f"{other}/second-looks/{look['id']}/decision"
    refused = client.put(elsewhere, json={"edge_key": with_line, "decision": "kept"})
    assert code(refused) == (404, "second_look_not_found")


def test_when_it_cannot_be_asked(client, ai):
    empty = upload(client, files.picture("PNG", (1600, 1400))).json()["id"]
    assert code(ask(client, f"/api/projects/{empty}", 0)) == (409, "nothing_drawn")
    root = drawing(client)
    assert code(ask(client, root, 7)) == (409, "revision_conflict")
    client.app.state.ai_service = None
    assert code(ask(client, root)) == (409, "not_set_up")
    assert client.get(f"{root}/second-looks").json() == {
        "service": None, "left_today": 0, "looks": [],
    }  # fmt: skip
    assert not ai.asked


def test_the_service_does_not_answer(client, db, ai):
    root = drawing(client)
    ai.says = ServiceDown("status 529")
    assert code(ask(client, root)) == (503, "second_look_down")
    assert db.execute(select(AiCheck)).scalar_one().status == "failed"
    ai.says = GOOD
    assert ask(client, root).status_code == 201


def test_a_limit_for_the_day(client, db, ai, monkeypatch):
    monkeypatch.setattr(get_settings(), "AI_LOOKS_PER_DAY", 2)
    first, root = drawing(client), drawing(client)
    assert ask(client, first).status_code == 201
    ai.says = "nonsense"  # counts too: it was paid
    assert ask(client, root).status_code == 502
    ai.says = GOOD
    client.delete(first)  # and deleting the project does not give it back
    refused = ask(client, root)
    assert code(refused) == (429, "daily_limit") and len(ai.asked) == 2
    assert 86_000 < int(refused.headers["retry-after"]) <= 86_401
    assert client.get(f"{root}/second-looks").json()["left_today"] == 0
    db.execute(
        text("UPDATE audit_log SET created_at = :t WHERE action = 'second_look_asked'"),
        {"t": datetime.now(UTC) - timedelta(hours=25)},
    )
    db.commit()
    assert ask(client, root).status_code == 201


def test_many_at_once_do_not_pass_the_limit(client, ai, monkeypatch):
    monkeypatch.setattr(get_settings(), "AI_LOOKS_PER_DAY", 2)
    roots = [drawing(client) for _ in range(5)]
    answers = []
    threads = [
        threading.Thread(target=lambda r=r: answers.append(ask(client, r).status_code))
        for r in roots
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(answers) == [201, 201, 429, 429, 429] and len(ai.asked) == 2


def test_while_it_thinks(client, db, ai):
    """No second one for the same roof, no lock, and a deleted project ends well."""
    root = drawing(client)
    during = []

    def meanwhile():
        ai.meanwhile = None
        during.append(code(ask(client, root)))
        saved = client.put(f"{root}/outline", json={"revision": 1, "outline": seen()})
        during.append(saved.json()["revision"])

    ai.meanwhile = meanwhile
    assert ask(client, root).json()["revision"] == 1  # about the drawing it was asked for
    assert during == [(409, "still_looking"), 2]
    ai.meanwhile = lambda: client.delete(root)
    assert code(ask(client, root, 2)) == (404, "project_not_found")
    assert db.execute(select(AiCheck)).first() is None

    # A server that was stopped in between does not block the roof for ever.
    root = drawing(client)
    db.add(
        AiCheck(
            project_id=root.rsplit("/", 1)[1], revision=1, service="claude", model="x",
            created_at=datetime.now(UTC) - timedelta(minutes=6),
        )
    )  # fmt: skip
    db.commit()
    ai.meanwhile = None
    assert ask(client, root).status_code == 201


# --- the three services -----------------------------------------------------------------------

QUESTION = Question(b"\xff\xd8photo", 200, 100, [Border(1, "eave", 10, 20, 110, 20)])


def Web(*answers):
    """Stands in for the internet of Claude's own library."""
    left = list(answers)

    def reply(request):
        client.requests.append(request)
        client.bodies.append(json.loads(request.content))
        status, body = left.pop(0) if len(left) > 1 else left[0]
        return httpx2.Response(status, json=body)

    client = httpx2.Client(transport=httpx2.MockTransport(reply))
    client.requests, client.bodies = [], []
    return client


def claude_says(says, stop="end_turn"):
    content = [{"type": "thinking", "thinking": "", "signature": "x"}]
    if says is not None:
        content.append({"type": "text", "text": json.dumps(says)})
    return 200, {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6",
        "content": content, "stop_reason": stop, "stop_sequence": None,
        "usage": {"input_tokens": 2500, "output_tokens": 700},
    }  # fmt: skip


def test_claude():
    web = Web(claude_says(GOOD))
    reply = Claude("secret-key", "claude-opus-5-6", web).look(QUESTION)
    assert reply == Reply(json.dumps(GOOD), 2500, 700)
    [request], [body] = web.requests, web.bodies
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert request.headers["authorization"] == "Bearer secret-key"
    assert body["output_config"]["format"] == {"type": "json_schema", "schema": SCHEMA}
    picture, words = body["messages"][0]["content"]
    assert base64.b64decode(picture["source"]["data"]) == QUESTION.jpeg
    assert "200 x 100 pixels" in words["text"] and '"ax": 10' in words["text"]


@pytest.mark.parametrize("stop", ["refusal", "max_tokens", "schema_enforcement_failed"])
def test_claude_did_not_finish(stop):
    reply = Claude("k", "claude-opus-5-6", Web(claude_says(GOOD, stop))).look(QUESTION)
    assert reply == Reply(None, 2500, 700)


def test_claude_refuses_the_key_or_is_away():
    wrong = 401, {"type": "error", "error": {"type": "authentication_error", "message": "secret"}}
    with pytest.raises(ServiceDown, match="^status 401$"):
        Claude("secret-key", "m", Web(wrong)).look(QUESTION)

    def away(_request):
        raise httpx2.ConnectError("no way to secret-key")

    with pytest.raises(ServiceDown, match="^APIConnectionError$"):
        Claude("secret-key", "m", httpx2.Client(transport=httpx2.MockTransport(away))).look(
            QUESTION
        )


class Post:
    def __init__(self, answer, status=200):
        self.answer, self.status, self.calls = answer, status, []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, json.loads(body)))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.status, self.answer


def test_openai():
    said = {
        "status": "completed",
        "output": [
            {"type": "reasoning", "summary": []},
            {"type": "message", "content": [{"type": "output_text", "text": "{}"}]},
        ],
        "usage": {"input_tokens": 75, "output_tokens": 1186},
    }
    post = Post(said)
    assert OpenAi("secret-key", "gpt-6.2-sol", post).look(QUESTION) == Reply("{}", 75, 1186)
    [(method, url, headers, body)] = post.calls
    assert (method, url) == ("POST", "https://api.openai.com/v1/responses")
    assert headers["Authorization"] == "Bearer secret-key"
    assert body["store"] is False and body["text"]["format"]["strict"] is True
    picture = body["input"][0]["content"][0]["image_url"].removeprefix("data:image/jpeg;base64,")
    assert base64.b64decode(picture) == QUESTION.jpeg

    refused = said | {
        "output": [{"type": "message", "content": [{"type": "refusal", "refusal": "No"}]}]
    }
    assert OpenAi("k", "m", Post(refused)).look(QUESTION).text is None
    cut = said | {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}}
    assert OpenAi("k", "m", Post(cut)).look(QUESTION) == Reply(None, 75, 1186)


def test_gemini():
    said = {
        "status": "completed",
        "steps": [
            {"type": "thought"},
            {"type": "model_output", "content": [{"type": "text", "text": "{}"}]},
        ],
        "usage": {"total_input_tokens": 20, "total_output_tokens": 10,
                  "total_thought_tokens": 49, "total_tokens": 79},
    }  # fmt: skip
    post = Post(said)
    assert Gemini("secret-key", "gemini-helium", post).look(QUESTION) == Reply("{}", 20, 59)
    [(_, url, headers, body)] = post.calls
    assert url.endswith("/v1beta/interactions") and "secret-key" not in url
    assert headers["x-goog-api-key"] == "secret-key" and body["store"] is False
    words = body["input"][1]["text"]
    assert "from 0 to 1000" in words and '"ax": 50.0, "ay": 200.0, "bx": 550.0' in words
    assert Gemini("k", "m", Post(said | {"status": "incomplete"})).look(QUESTION).text is None


@pytest.mark.parametrize("service", [OpenAi, Gemini])
def test_the_others_are_away_or_say_something_odd(service):
    for post in (Post({"error": "secret"}, 429), Post(ProviderDown("TimeoutError"))):
        with pytest.raises(ServiceDown, match="^(status 429|TimeoutError)$"):
            service("secret-key", "m", post).look(QUESTION)
    for odd in (
        [],
        {},
        {"status": "completed"},
        {"status": "completed", "steps": 1, "output": [1]},
    ):
        assert service("k", "m", Post(odd)).look(QUESTION) == Reply(None, 0, 0)


def test_settings():
    def service(**more):
        return service_from(Settings(_env_file=None, DATABASE_URL="postgresql://x", **more))

    assert service() is None
    assert service(AI_SERVICE="claude", AI_API_KEY="") is None
    assert service(AI_API_KEY="k") is None
    for name, model in (
        ("claude", "claude-opus-5-6"), ("openai", "gpt-6.2-sol"), ("gemini", "gemini-helium"),
    ):  # fmt: skip
        found = service(AI_SERVICE=name, AI_API_KEY="k")
        assert (found.name, found.model) == (name, model)
        assert cost_micro_usd(model, 1_000_000, 0) > 0  # its price is known
    assert service(AI_SERVICE="openai", AI_API_KEY="k", AI_MODEL="other").model == "other"
    assert cost_micro_usd("other", 1000, 1000) is None
    assert cost_micro_usd("other", 1000, 1000, (0.5, 3)) == 3500
    with pytest.raises(ValueError, match="4/20"):
        service(AI_PRICE="4 dollars")
