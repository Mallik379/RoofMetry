"""API-30: webhooks."""

import hashlib
import hmac
import html
import json
import socket
import threading
import uuid
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app import accounts, webhooks
from app.models import (
    DEFAULT_COMPANY_ID,
    BuildingGroup,
    Company,
    Project,
    WebhookDelivery,
    WebhookEndpoint,
)
from app.outside import Outside
from app.webhooks import WebhookSender, tell
from tests.test_api14 import confirm, new_project, prepare, storage  # noqa: F401
from tests.test_api25 import (  # noqa: F401
    client_for,
    code,
    db,
    draw,
    no_internet,
    overture,
    picture,
    release_root,
    send,
    team,
    token_of,
    visitor,
)

LOOKUP = socket.getaddrinfo
PUBLIC = "93.184.216.34"
URL = "https://shop.example/hook?token=private-part"


class Receiver:
    """Software of a company, on this computer. The names lead to it through `outside`."""

    def __init__(self) -> None:
        self.got, self.dialled, self.names = [], [], {"shop.example": [PUBLIC]}
        self.answer, self.headers = 200, {}
        me = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                me.got.append((self.path, dict(self.headers), body))
                self.send_response(me.answer)
                for name, value in me.headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def outside(self) -> Outside:
        def resolve(host):
            if host not in self.names:
                raise socket.gaierror
            return self.names[host]

        def dial(address, host, timeout):
            self.dialled.append(address)
            return socket.create_connection(self.server.server_address, timeout=timeout)

        return Outside(resolve, dial)


@pytest.fixture
def shop(team, db):  # noqa: F811
    receiver = Receiver()
    team.app.state.outside = receiver.outside()
    team.app.state.guard = accounts.Guard()
    yield receiver
    receiver.server.shutdown()
    receiver.server.server_close()
    db.rollback()
    for table in ("webhook_endpoints", "building_groups"):
        db.execute(text(f"DELETE FROM {table}"))
    db.commit()


@pytest.fixture
def sender(engine, shop):
    return WebhookSender(sessionmaker(engine, expire_on_commit=False), shop.outside())


def add(team, url=URL) -> dict:  # noqa: F811
    made = team.post("/api/webhooks", json={"url": url})
    assert made.status_code == 201, made.text
    return made.json()


def events(db) -> list[tuple]:  # noqa: F811
    db.expire_all()
    rows = db.execute(select(WebhookDelivery).order_by(WebhookDelivery.created_at)).scalars()
    return [(r.event, r.payload) for r in rows]


def now_due(db):  # noqa: F811
    db.execute(text("UPDATE webhook_deliveries SET run_after = now() WHERE status = 'queued'"))
    db.commit()


# --- Done when: addresses that lead inside -------------------------------------------------------

INSIDE = [
    "127.0.0.1", "127.9.9.9", "0.0.0.0", "10.1.2.3", "172.16.0.9", "192.168.1.1", "100.64.0.1",
    "169.254.169.254", "169.254.170.2", "::1", "::", "fe80::1",
    "fd00:ec2::254", "::ffff:127.0.0.1", "::ffff:169.254.169.254", "64:ff9b::a9fe:a9fe",
    "2002:7f00:1::",
]  # fmt: skip


@pytest.mark.parametrize("address", INSIDE)
def test_an_address_that_leads_inside_is_refused(team, shop, sender, db, address):  # noqa: F811
    shop.names["bad.example"] = [address]
    shop.names["half.example"] = [PUBLIC, address]
    for host in ("bad.example", "half.example"):
        refused = team.post("/api/webhooks", json={"url": f"https://{host}/hook"})
        assert code(refused) == (422, "address_not_allowed"), host
        assert address not in refused.text
    assert team.get("/api/webhooks").json() == []

    # Its DNS changes after it was added.
    made = add(team)
    team.post(f"/api/webhooks/{made['id']}/test")
    shop.names["shop.example"] = [address]
    assert sender.work_one() is True
    assert shop.dialled == [] and shop.got == []
    [row] = team.get(f"/api/webhooks/{made['id']}/deliveries").json()
    assert (row["status"], row["attempts"]) == ("queued", 1)
    assert row["last_error"] == "This address does not lead to the public internet."


@pytest.mark.parametrize(
    "url",
    [
        "http://shop.example/", "ftp://shop.example/", "shop.example/hook", "", "https://",
        "https://shop.example:8443/", "https://a:b@shop.example/", "https://nobody.example/",
        "https://shop.example/a b", "https://shop.example/\r\nX: 1", "https://[::1", "https:/x",
    ],
)  # fmt: skip
def test_other_addresses_that_are_refused(team, shop, url):  # noqa: F811
    assert code(team.post("/api/webhooks", json={"url": url})) == (422, "address_not_allowed")


@pytest.mark.parametrize("host", ["127.0.0.1", "169.254.169.254", "[::1]", "2130706433", "0x7f.1"])
def test_numbers_as_a_host_with_the_real_lookup(team, shop, host):  # noqa: F811
    # The lookup of the system, for numbers only: it understands more ways to write them.
    def resolve(name):
        rows = LOOKUP(name, 443, type=socket.SOCK_STREAM, flags=socket.AI_NUMERICHOST)
        return [row[4][0] for row in rows]

    team.app.state.outside = Outside(resolve)
    refused = team.post("/api/webhooks", json={"url": f"https://{host}/"})
    assert code(refused) == (422, "address_not_allowed")


def test_the_connection_goes_to_the_address_that_was_checked(team, shop, sender):  # noqa: F811
    team.post(f"/api/webhooks/{add(team)['id']}/test")
    sender.work_one()
    assert shop.dialled == [PUBLIC]


def test_a_redirect_is_not_followed(team, shop, sender):  # noqa: F811
    made = add(team)
    team.post(f"/api/webhooks/{made['id']}/test")
    shop.answer, shop.headers = 302, {"Location": "https://169.254.169.254/latest/meta-data"}
    sender.work_one()
    assert len(shop.got) == 1 and shop.dialled == [PUBLIC]
    [row] = team.get(f"/api/webhooks/{made['id']}/deliveries").json()
    assert row["status"] == "queued" and "redirect" in row["last_error"]


# --- the message -------------------------------------------------------------------------------------


def test_the_message_is_signed(team, shop, sender, db):  # noqa: F811
    made = add(team)
    assert made["secret"].startswith("whsec_") and len(made["secret"]) > 40
    assert made["secret"] not in team.get("/api/webhooks").text
    team.post(f"/api/webhooks/{made['id']}/test")
    sender.work_one()
    [(path, headers, body)] = shop.got
    assert path == "/hook?token=private-part"
    # As the receiver checks it.
    stamp, seal = (part.split("=")[1] for part in headers["Webhook-Signature"].split(","))
    wanted = hmac.new(made["secret"].encode(), f"{stamp}.".encode() + body, hashlib.sha256)
    assert hmac.compare_digest(seal, wanted.hexdigest())
    # And with the example on the documentation page.
    page = html.unescape(team.get("/api/v1/docs").text)
    names = {}
    exec("import hashlib, hmac" + page.split("import hashlib, hmac")[1].split("</pre>")[0], names)  # noqa: S102
    check = names["is_from_us"]
    assert check(made["secret"], headers["Webhook-Signature"], body) is True
    assert check(made["secret"], headers["Webhook-Signature"], body + b" ") is False
    message = json.loads(body)
    assert set(message) == {"id", "event", "created_at", "data"} and message["event"] == "test"
    [row] = team.get(f"/api/webhooks/{made['id']}/deliveries").json()
    assert (row["id"], row["status"], row["attempts"]) == (message["id"], "sent", 1)
    # The secret and the private part of the address are in no table and in no log.
    for table in ("webhook_endpoints", "webhook_deliveries", "audit_log"):
        rows = str(db.execute(text(f"SELECT t::text FROM {table} t")).all())
        assert made["secret"] not in rows
        assert table == "webhook_endpoints" or "private-part" not in rows
    assert add(team)["secret"] != made["secret"]


def test_six_attempts_with_longer_and_longer_pauses(team, shop, sender, db):  # noqa: F811
    made = add(team)
    team.post(f"/api/webhooks/{made['id']}/test")
    shop.answer = 500
    pauses = []
    for _ in range(6):
        assert sender.work_one() is True
        assert sender.work_one() is False  # not before its time
        pauses.append(
            db.execute(text("SELECT run_after - now() FROM webhook_deliveries")).scalar_one()
        )
        now_due(db)
    assert sender.work_one() is False and len(shop.got) == 6
    assert len({body for _, _, body in shop.got}) == 1  # the same id every time
    planned = [1, 5, 30, 120, 720]
    for real, minutes in zip(pauses[:5], planned, strict=True):
        assert abs(real - timedelta(minutes=minutes)) < timedelta(seconds=20)
    [row] = team.get(f"/api/webhooks/{made['id']}/deliveries").json()
    assert (row["status"], row["attempts"], row["next_try"]) == ("failed", 6, None)
    assert row["last_error"] == "It answered 500."
    # Sent again by a person.
    shop.answer = 204
    again = team.post(f"/api/webhooks/{made['id']}/deliveries/{row['id']}/again")
    assert (again.status_code, again.json()["status"]) == (202, "queued")
    assert sender.work_one() is True
    [row] = team.get(f"/api/webhooks/{made['id']}/deliveries").json()
    assert (row["status"], row["attempts"], row["last_error"]) == ("sent", 1, None)


def test_a_worker_that_died_while_sending(team, shop, sender, db, monkeypatch):  # noqa: F811
    team.post(f"/api/webhooks/{add(team)['id']}/test")
    monkeypatch.setattr(sender, "_send", lambda *_: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        sender.work_one()
    monkeypatch.undo()
    assert sender.work_one() is False  # the other one could still be at it
    now_due(db)
    assert sender.work_one() is True and len(shop.got) == 1


def test_two_workers_send_a_message_once(team, shop, engine):  # noqa: F811
    made = add(team)
    for _ in range(4):
        team.post(f"/api/webhooks/{made['id']}/test")
    make = sessionmaker(engine, expire_on_commit=False)
    workers = [
        threading.Thread(
            target=lambda: [WebhookSender(make, shop.outside()).work_one() for _ in range(6)]
        )
        for _ in range(3)
    ]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    ids = [json.loads(body)["id"] for _, _, body in shop.got]
    assert len(ids) == len(set(ids)) == 4


def test_an_address_that_is_down_does_not_hold_up_others(team, shop, sender, db):  # noqa: F811
    shop.names["down.example"] = ["10.0.0.1"]
    down = WebhookEndpoint(company_id=DEFAULT_COMPANY_ID, url="https://down.example/")
    db.add(down)
    db.flush()
    db.add_all(WebhookDelivery(endpoint_id=down.id, event="test", payload={}) for _ in range(20))
    db.commit()
    team.post(f"/api/webhooks/{add(team)['id']}/test")
    assert sender.work_one() is True and shop.got == []
    assert sender.work_one() is True and len(shop.got) == 1


# --- events ----------------------------------------------------------------------------------------------


def test_events_of_an_upload_and_a_confirmed_roof(team, shop, db):  # noqa: F811
    add(team)
    made = team.post(
        "/api/projects",
        data={"name": "Kim Private", "source_kind": "photo"},
        files={"file": ("kim.png", picture())},
    ).json()["id"]
    assert events(db) == [("project.needs_review", {"project_id": made})]
    confirm(team, made, draw(team, made))
    [_, (event, data)] = events(db)
    area = team.get(f"/api/projects/{made}").json()["result"]["totals"]["area_m2"]
    assert event == "measurement.confirmed" and data["area_m2"] == area
    assert (data["project_id"], data["version"], data["automatic"]) == (made, 1, False)
    assert "Kim" not in str(events(db))


def test_events_of_the_worker(team, shop, engine, storage, db):  # noqa: F811
    add(team)
    project = new_project(engine)
    prepare(engine, storage)
    assert events(db) == [("project.needs_review", {"project_id": str(project)})]
    failing = new_project(engine)
    db.execute(text("DELETE FROM webhook_deliveries"))
    db.commit()
    from tests.test_api14 import Worker

    class Broken(Worker):
        def _photos(self, *_a, **_k):
            raise RuntimeError

    Broken(sessionmaker(engine, expire_on_commit=False), storage, []).work_one()
    [(event, data)] = events(db)
    assert event == "project.failed" and data["project_id"] == str(failing) and data["reason"]


def test_a_new_request(team, visitor, shop, db):  # noqa: F811
    add(team)
    token_of(send(visitor))
    [(event, data)] = events(db)
    request = team.get("/api/requests").json()["requests"][0]["id"]
    assert (event, data) == ("request.created", {"request_id": request, "products": ["roof"]})


def in_a_group(db, *projects) -> uuid.UUID:  # noqa: F811
    group = BuildingGroup(company_id=DEFAULT_COMPANY_ID, name="School")
    db.add(group)
    db.flush()
    for number, project in enumerate(projects, 1):
        values = {"group_id": group.id, "group_label": f"Building {number}"}
        db.query(Project).filter(Project.id == project).update(values)
    db.commit()
    return group.id


def upload(team) -> str:  # noqa: F811
    return team.post(
        "/api/projects",
        data={"name": "A", "source_kind": "photo"},
        files={"file": ("a.png", picture())},
    ).json()["id"]


def test_a_job_is_finished_with_its_last_building(team, shop, db):  # noqa: F811
    a, b, c = (upload(team) for _ in range(3))
    group = in_a_group(db, a, b, c)
    add(team)
    ready = {p: draw(team, p) for p in (a, b)}
    confirm(team, a, ready[a])
    assert "group.finished" not in [e for e, _ in events(db)]
    confirm(team, b, ready[b])
    assert "group.finished" not in [e for e, _ in events(db)]
    # Building c is taken out: nothing is open any more.
    assert team.delete(f"/api/groups/{group}/buildings/{c}").status_code == 200
    assert events(db)[-1] == ("group.finished", {"group_id": str(group), "buildings": 2})


def test_the_last_two_buildings_at_the_same_moment(team, shop, db):  # noqa: F811
    a, b = upload(team), upload(team)
    in_a_group(db, a, b)
    add(team)
    ready = {p: draw(team, p) for p in (a, b)}
    start = threading.Barrier(2)

    def go(project):
        start.wait()
        confirm(team, project, ready[project])

    threads = [threading.Thread(target=go, args=(p,)) for p in (a, b)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert [e for e, _ in events(db)].count("group.finished") == 1


def test_only_the_company_itself_and_only_what_is_on(team, shop, db):  # noqa: F811
    birch = Company(name="Birch")
    db.add(birch)
    db.flush()
    theirs = WebhookEndpoint(company_id=birch.id, url="https://birch.example/")
    db.add(theirs)
    db.commit()
    mine, off = add(team), add(team, "https://shop.example/off")
    team.put(f"/api/webhooks/{off['id']}", json={"disabled": True})
    tell(db, DEFAULT_COMPANY_ID, "project.failed", project_id="x")
    db.commit()
    rows = db.execute(select(WebhookDelivery.endpoint_id)).scalars().all()
    assert [str(i) for i in rows] == [mine["id"]]
    for verb, path in (("GET", "/deliveries"), ("POST", "/test"), ("DELETE", "")):
        answer = team.request(verb, f"/api/webhooks/{theirs.id}{path}")
        assert code(answer) == (404, "webhook_not_found")
    assert code(team.post(f"/api/webhooks/{off['id']}/test")) == (409, "webhook_off")
    [sent] = team.get(f"/api/webhooks/{mine['id']}/deliveries").json()
    stolen = f"/api/webhooks/{theirs.id}/deliveries/{sent['id']}/again"
    assert code(team.post(stolen)) == (404, "webhook_not_found")


def test_nothing_is_told_when_it_did_not_happen(team, shop, db):  # noqa: F811
    add(team)
    tell(db, DEFAULT_COMPANY_ID, "project.failed", project_id="x")
    db.rollback()
    assert events(db) == []


def test_ten_addresses_at_most(team, shop, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.routes.webhooks.MAX_ENDPOINTS", 2)
    first = add(team)
    add(team)
    assert code(team.post("/api/webhooks", json={"url": URL})) == (409, "too_many_webhooks")
    assert team.delete(f"/api/webhooks/{first['id']}").status_code == 204
    add(team)
    done = [e["action"] for e in team.get("/api/audit").json()["entries"]]
    assert done.count("webhook_added") == 3 and "webhook_removed" in done


def test_the_pauses_are_six_attempts():
    assert len(webhooks.PAUSES) + 1 == 6 and sorted(webhooks.PAUSES) == webhooks.PAUSES
    assert webhooks.LEASE > timedelta(seconds=webhooks.SECONDS * 2)
