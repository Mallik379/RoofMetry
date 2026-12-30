"""API-26: request page and website form."""

import io
import json
import re
import socket
import subprocess
import threading
import time
import zipfile
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app.models import (
    DEFAULT_COMPANY_ID,
    Company,
    CustomerRequest,
    Email,
    Location,
    PaymentAccount,
    Website,
)
from app.outside import NoAnswer, NotAllowed, Outside, is_public
from app.settings import API_DIR, get_settings
from app.websites import WebsiteChecks, domain_from, slug_from
from tests import files
from tests.test_api10 import (  # noqa: F401
    LAT,
    LON,
    client_for,
    no_internet,
    overture,
    release_root,
)
from tests.test_api25 import (  # noqa: F401
    KEY,
    PLACE,
    code,
    company,
    db,
    only,
    picture,
    price,
    send,
    team,
    visitor,
)

PUBLIC = "93.184.215.14"


# --- a website of somebody else -------------------------------------------------------------


class Site:
    """Stands in for the internet: names, and one web server on this computer."""

    def __init__(self):
        self.names, self.pages, self.asked = {}, {}, []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                url = self.headers["Host"] + self.path
                site.asked.append(url)
                status, body, *more = site.pages.get(url, (404, b""))
                self.send_response(status)
                for line in more:
                    self.send_header(*line)
                self.end_headers()
                if callable(body):
                    body(self.wfile)
                else:
                    self.wfile.write(body)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.dialled = []

    def outside(self) -> Outside:
        def resolve(host):
            if host not in self.names:
                raise socket.gaierror
            found = self.names[host]
            return found() if callable(found) else found

        def dial(address, host, timeout):
            self.dialled.append(address)
            return socket.create_connection(self.server.server_address, timeout=timeout)

        return Outside(resolve, dial)

    def proves(self, domain, token, host=None):
        self.names[domain] = [PUBLIC]
        self.pages[f"{host or domain}/.well-known/roof-verify.txt"] = (200, token.encode())


@pytest.fixture
def web(team):  # noqa: F811
    site = Site()
    team.app.state.outside = site.outside()
    yield site
    site.server.shutdown()


def add(client, domain="alder.example"):
    return client.post("/api/websites", json={"domain": domain})


def check(client, site):
    return client.post(f"/api/websites/{site['id']}/check")


# --- only public addresses ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "10.0.0.1", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1",
        "0.0.0.0", "255.255.255.255", "224.0.0.1", "192.0.2.1", "198.18.0.1", "::1", "::",
        "fd00::1", "fe80::1", "fe80::1%eth0", "fec0::1", "ff02::1", "::ffff:127.0.0.1",
        "::127.0.0.1", "64:ff9b::7f00:1", "2002:7f00:1::1", "2001::1", "fd00:ec2::254", "x",
    ],
)  # fmt: skip
def test_private_addresses_are_never_asked(address):
    assert not is_public(address)
    asked = []
    outside = Outside(lambda _: [PUBLIC, address], lambda *a: asked.append(a))
    with pytest.raises(NotAllowed):
        outside.ask("https://alder.example/")
    assert asked == []


def test_public_addresses():
    for address in (PUBLIC, "8.8.8.8", "2001:4860:4860::8888", "2606:4700::1111"):
        assert is_public(address)


@pytest.mark.parametrize(
    "url",
    [
        "http://alder.example/", "ftp://alder.example/", "https://alder.example:8443/",
        "https://a:b@alder.example/", "https:///x", "file:///etc/passwd", "https://[::1", "",
    ],
)  # fmt: skip
def test_only_plain_https_addresses(url):
    with pytest.raises(NotAllowed):
        Outside(lambda _: [PUBLIC], lambda *_: None).ask(url)


def test_the_checked_address_is_the_one_that_is_asked(web):
    """A name that points somewhere else a moment later changes nothing."""
    answers = iter([[PUBLIC], ["127.0.0.1"]])
    web.names["alder.example"] = lambda: next(answers)
    web.pages["alder.example/"] = (200, b"hello")
    assert web.outside().ask("https://alder.example/").body == b"hello"
    assert web.dialled == [PUBLIC]
    with pytest.raises(NotAllowed):
        web.outside().ask("https://alder.example/")


def test_a_redirect_to_a_private_address(web):
    web.names |= {"alder.example": [PUBLIC], "inside.example": ["10.0.0.5"]}
    for target in ("https://inside.example/", "http://alder.example/x", "https://127.0.0.1/"):
        web.names.setdefault("127.0.0.1", ["127.0.0.1"])
        web.pages["alder.example/"] = (302, b"", ("Location", target))
        with pytest.raises(NotAllowed):
            web.outside().ask("https://alder.example/", redirects=3)
    web.pages["alder.example/"] = (302, b"", ("Location", "/"))
    assert web.outside().ask("https://alder.example/", redirects=3).status == 302  # no endless loop


def test_huge_and_slow_answers(web):
    web.names["alder.example"] = [PUBLIC]
    web.pages["alder.example/"] = (200, b"x" * 100_000)
    with pytest.raises(NoAnswer, match="too large"):
        web.outside().ask("https://alder.example/")

    def drip(out):
        for _ in range(100):
            out.write(b"x")
            out.flush()
            time.sleep(0.1)

    web.pages["alder.example/"] = (200, drip, ("Content-Length", "100"))
    start = time.monotonic()
    with pytest.raises(NoAnswer):
        web.outside().ask("https://alder.example/", seconds=1)
    assert time.monotonic() - start < 4


# --- domains -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "domain"),
    [
        ("alder.example", "alder.example"), (" https://www.Alder.example/contact?x=1 ", "alder.example"),
        ("shop.alder.example.", "shop.alder.example"), ("müller.example", "xn--mller-kva.example"),
        ("localhost", None), ("127.0.0.1", None), ("alder.example:8080", None), ("a b.example", None),
        ("-x.example", None), ("alder.example; script-src *", None), ("", None), ("[::1]", None),
    ],
)  # fmt: skip
def test_domains(typed, domain):
    assert domain_from(typed) == domain


def test_a_website_is_proved_step_by_step(team, web):  # noqa: F811
    site = add(team, "https://www.alder.example/").json()
    assert (site["domain"], site["state"], site["checked_at"]) == (
        "alder.example",
        "not_proved",
        None,
    )
    assert (
        "Put the file roof-verify.txt into the folder .well-known on alder.example"
        in site["problem"]
    )
    key = re.search(r'data-key="(pk_\w+)"', site["script"])[1]
    page = TestClient(team.app)
    assert page.get(f"/api/public/{key}/form").status_code == 404

    def problem() -> str:
        got = check(team, site).json()
        assert got["state"] == "not_proved" and got["checked_at"]
        assert team.get("/api/websites").json()["sites"][0]["problem"] == got["problem"]
        return got["problem"]

    assert "no website at this address" in problem()
    web.names["alder.example"] = ["192.168.1.1"]
    assert "public internet" in problem()
    web.names["alder.example"] = [PUBLIC]
    assert "was not found" in problem()
    web.proves("alder.example", "something else")
    assert "right line" in problem()
    web.pages["alder.example/.well-known/roof-verify.txt"] = (500, b"")
    assert "500" in problem()
    # Many websites send everybody on to www.
    web.proves("www.alder.example", f"\r\n{site['proof']['content']}\r\n")
    target = ("Location", "https://www.alder.example/.well-known/roof-verify.txt")
    web.pages["alder.example/.well-known/roof-verify.txt"] = (301, b"", target)
    done = check(team, site).json()
    assert (done["state"], done["problem"]) == ("working", "")
    assert page.get(f"/api/public/{key}/form").status_code == 200


def test_a_domain_belongs_to_one_company(team, web, sign_in, db):  # noqa: F811
    other = Company(name="Birch")
    db.add(other)
    db.commit()
    birch = sign_in(TestClient(team.app, raise_server_exceptions=False), other.id)
    mine, theirs = add(team).json(), add(birch).json()
    assert code(add(team, "www.alder.example")) == (409, "domain_exists")
    both = f"{mine['proof']['content']}\n{theirs['proof']['content']}"
    web.proves("alder.example", both)
    assert check(team, mine).json()["state"] == "working"
    assert code(check(birch, theirs)) == (409, "domain_taken")
    assert team.delete(f"/api/websites/{theirs['id']}").status_code == 404
    assert team.delete(f"/api/websites/{mine['id']}").status_code == 204
    assert check(birch, theirs).json()["state"] == "working"


def test_three_failed_days_switch_the_form_off(team, web, engine, db):  # noqa: F811
    site = add(team).json()
    web.proves("alder.example", site["proof"]["content"])
    check(team, site)
    daily = WebsiteChecks(sessionmaker(engine, expire_on_commit=False), web.outside())
    assert daily.work_one() is False  # looked at today already

    def next_day():
        db.execute(text("UPDATE websites SET checked_at = checked_at - interval '25 hours'"))
        db.commit()
        assert daily.work_one() is True and daily.work_one() is False
        return team.get("/api/websites").json()["sites"][0]["state"]

    assert next_day() == "working"
    good = web.pages.pop("alder.example/.well-known/roof-verify.txt")
    assert [next_day(), next_day()] == ["working", "working"]
    web.pages["alder.example/.well-known/roof-verify.txt"] = good
    assert next_day() == "working"  # and the count starts again
    web.pages.clear()
    assert [next_day() for _ in range(3)] == ["working", "working", "switched_off"]
    [mail] = db.execute(select(Email).where(Email.subject.contains("switched off"))).scalars()
    assert mail.to_email == "office@alder.example" and "was not found" in mail.body
    db.execute(text("UPDATE websites SET checked_at = checked_at - interval '25 hours'"))
    db.commit()
    assert daily.work_one() is False
    # Repaired: one check by hand switches it on again.
    web.pages["alder.example/.well-known/roof-verify.txt"] = good
    assert check(team, site).json()["state"] == "working"


# --- the page of a company -----------------------------------------------------------------------


def test_the_page_gets_a_name_from_the_company(team, db):  # noqa: F811
    db.query(Website).delete()
    db.commit()
    page = team.get("/api/websites").json()["page"]
    assert page == {
        "slug": "alder-roofing", "url": "http://localhost:5173/r/alder-roofing", "open": True,
    }  # fmt: skip
    assert team.get("/api/websites").json()["page"] == page
    assert [slug_from(n) for n in ("Müller & Söhne", "A", "屋根")] == [
        "muller-sohne",
        "page-a",
        "page",
    ]


def test_two_companies_with_the_same_name(team, sign_in, db):  # noqa: F811
    other = Company(name="Alder")  # the page of the first company is `alder` already
    db.add(other)
    db.commit()
    birch = sign_in(TestClient(team.app, raise_server_exceptions=False), other.id)
    slug = birch.get("/api/websites").json()["page"]["slug"]
    assert re.fullmatch(r"alder-[0-9a-f]{4}", slug)
    taken = birch.put("/api/websites/page", json={"slug": "alder"})
    assert code(taken) == (409, "slug_taken")
    for wrong in ("a", "a b", "-ab", "ä-b-c", "x" * 61):
        assert birch.put("/api/websites/page", json={"slug": wrong}).status_code == 422
    assert (
        birch.put("/api/websites/page", json={"slug": "Birch-Roofs"}).json()["slug"]
        == "birch-roofs"
    )


def test_a_closed_page(team, visitor):  # noqa: F811
    assert visitor.get("/r/alder").status_code == 200
    team.put("/api/websites/page", json={"slug": "alder", "open": False})
    answer = visitor.get("/r/alder")
    assert answer.status_code == 404 and "not open" in answer.text
    assert code(visitor.get(f"/api/public/{KEY}/info")) == (404, "form_closed")


def test_who_may_show_the_form(team, web, visitor):  # noqa: F811
    def around(path) -> str:
        return visitor.get(path).headers["content-security-policy"].split("frame-ancestors ")[1]

    assert around("/r/alder") == "'none'"
    site = add(team).json()
    web.proves("alder.example", site["proof"]["content"])
    check(team, site)
    key = re.search(r"pk_\w+", site["script"])[0]
    assert around(f"/api/public/{key}/form") == "alder.example *.alder.example"
    assert around("/api/public/nobody/form") == "'none'"


# --- what can be ordered --------------------------------------------------------------------------


def test_offers_and_prices_reach_the_form(team, visitor, db):  # noqa: F811
    body = {
        "products": ["roof", "gutter", "drawing"],
        "currency": "EUR",
        "prices": {"roof": 3000, "drawing": 2500},
        "customer_reports": True,
        "notify_email": "new@alder.example",
    }
    saved = team.put("/api/ordering", json=body)
    assert saved.status_code == 200, saved.text
    assert (
        saved.json()
        == team.get("/api/ordering").json()
        == body
        | {
            "customer_payment": False,
            "auto_prepare": False,
            "auto_confirm": False,
            "auto_confirm_allowed": False,
        }
    )
    info = visitor.get(f"/api/public/{KEY}/info").json()
    assert info == {
        "company": "Alder Roofing", "contact": "555 0199", "colour": "#1b1d1a", "logo": False,
        "offers": [
            {"product": "roof", "words": "Roof", "amount_minor": 3000},
            {"product": "gutter", "words": "Gutters", "amount_minor": None},
        ],
        "drawing": True, "drawing_price": 2500, "currency": "EUR", "pay_first": False,
    }  # fmt: skip
    # A website added later offers the same.
    add(team)
    assert {tuple(p) for p in db.execute(select(Website.products)).scalars()} == {
        ("roof", "gutter", "drawing")
    }
    team.put("/api/ordering", json={"products": ["roof"]})
    assert team.get("/api/ordering").json()["prices"] == {}
    assert code(send(visitor, picture())) == (422, "product_not_offered")


@pytest.mark.parametrize(
    "change",
    [
        {"products": []}, {"products": ["drawing"]}, {"products": ["tiles"]}, {"currency": "XXX"},
        {"prices": {"roof": 0}}, {"prices": {"roof": 10.5}}, {"prices": {"tiles": 5}},
        {"notify_email": "office"},
    ],
)  # fmt: skip
def test_ordering_refuses(team, change):  # noqa: F811
    assert team.put("/api/ordering", json={"products": ["roof"]} | change).status_code == 422


def test_paying_first_needs_an_account_for_payments(team, db):  # noqa: F811
    body = {"products": ["roof"], "prices": {"roof": 3000}, "customer_payment": True}
    assert code(team.put("/api/ordering", json=body)) == (409, "no_payment_account")
    db.add(PaymentAccount(company_id=DEFAULT_COMPANY_ID, provider="stripe", account_ref="acct_1"))
    db.commit()
    assert team.put("/api/ordering", json=body).status_code == 200
    db.query(PaymentAccount).delete()
    db.commit()


# --- the address search and the outline ------------------------------------------------------------


def test_visitors_search_without_signing_in(team, visitor):  # noqa: F811
    root = f"/api/public/{KEY}/address"
    [match] = visitor.get(f"{root}/search", params={"q": "12 E Sample St"}).json()["matches"]
    near = visitor.get(
        f"{root}/buildings", params={"lon": match["lon"], "lat": match["lat"]}
    ).json()
    assert near["photo"]["url"].startswith(f"{root}/photo?")
    assert visitor.get(near["photo"]["url"]).headers["content-type"] == "image/jpeg"
    assert code(visitor.get("/api/public/x/address/search?q=12 A St")) == (404, "form_closed")


def test_a_corrected_outline_reaches_the_project(team, visitor, db):  # noqa: F811
    corners = [
        {"x": 500, "y": 500},
        {"x": 700, "y": 500},
        {"x": 700, "y": 650},
        {"x": 500, "y": 650},
    ]
    answer = send(visitor, building={"building_id": None, "corners": corners})
    assert answer.status_code == 201, answer.text
    team.post(f"/api/requests/{only(team)['id']}/start", json={})
    place = db.execute(select(Location)).scalar_one()
    assert place.building_source == "customer" and place.building_id is None
    ring = place.building["coordinates"][0]
    assert ring[0] == ring[-1] and len(ring) == 5
    # 200 by 150 pixels of 0.1333 m.
    from app.address import quick_grid

    xs, ys = quick_grid(LON, LAT).to_pixel(*zip(*ring, strict=True))
    assert list(xs[:3]) == pytest.approx([500, 700, 700], abs=0.01)
    assert list(ys[:3]) == pytest.approx([500, 500, 650], abs=0.01)


@pytest.mark.parametrize(
    "corners",
    [
        [(0, 0), (100, 100)],
        [(0, 0), (100, 100), (100, 0), (0, 100)],  # crosses itself
        [(0, 0), (1, 0), (1, 1)],  # tiny
        [(0, 0), (1200, 0), (1200, 1200), (0, 1200)],  # the whole photo
        [(0, 0), (5000, 0), (0, 100)],
        [(i, i * i / 70) for i in range(61)],
    ],
)
def test_outlines_that_are_no_building(team, visitor, corners):  # noqa: F811
    building = {"building_id": None, "corners": [{"x": x, "y": y} for x, y in corners]}
    assert send(visitor, building=building).status_code == 422


# --- Done when: a robot is slowed down ---------------------------------------------------------------


def test_a_robot_is_slowed_down_and_the_next_visitor_is_not(team, visitor, db):  # noqa: F811
    answers = [send(visitor).status_code for _ in range(100)]
    assert answers == [201] * 10 + [429] * 90
    assert send(TestClient(team.app, client=("203.0.113.9", 1))).status_code == 201
    assert len(db.execute(select(CustomerRequest.id)).all()) == 11
    looks = [
        visitor.get(f"/api/public/{KEY}/address/search?q=12 A St").status_code for _ in range(70)
    ]
    assert looks.count(429) == 10
    other = TestClient(team.app, client=("203.0.113.9", 1))
    assert other.get(f"/api/public/{KEY}/address/search?q=12 A St").status_code == 200


# --- WordPress ---------------------------------------------------------------------------------------


def test_the_plugin_is_ready_for_its_website(team):  # noqa: F811
    site = add(team).json()
    pack = zipfile.ZipFile(io.BytesIO(team.get(f"/api/websites/{site['id']}/plugin").content))
    assert pack.namelist() == ["roof-measurement/roof-measurement.php"]
    php = pack.read(pack.namelist()[0]).decode()
    assert php.startswith("<?php") and "%" not in re.sub(r"%s", "", php)
    assert site["proof"]["content"] in php and site["proof"]["path"] in php
    assert re.search(r"pk_\w+", site["script"])[0] in php and "'http://localhost:5173'" in php
    assert "add_shortcode('roof_measurement'" in php
    assert get_settings().PRODUCT_NAME not in php


# --- Done when: a test page on another domain, in a real browser -------------------------------------


def playwright_folder():
    for folder in API_DIR.parents:
        found = folder / "roofmetry_UI" / "node_modules" / "playwright-core"
        if found.is_dir():
            return found
    raise AssertionError("run `npm install` in roofmetry_UI: this test needs its browser tool")


class WebsiteOfSomebody(BaseHTTPRequestHandler):
    """The same page on every name: a heading and the script tag."""

    def __init__(self, key, *args):
        self.key = key
        super().__init__(*args)

    def do_GET(self):
        page = f"""<!doctype html><meta name="viewport" content="width=device-width">
          <body style="margin:0"><h1>My roofs</h1>
          <script src="http://forms.example/api/public/embed.js" data-key="{self.key}"></script>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(page.encode())

    def log_message(self, *_):
        pass


def test_the_form_works_on_the_companys_website_and_nowhere_else(
    team,  # noqa: F811
    web,
    db,  # noqa: F811
    tmp_path,
):
    team.put("/api/websites/page", json={"slug": "alder-roofing"})
    prices = {"roof": 3000, "gutter": 1500, "drawing": 2500}
    offers = ["roof", "gutter", "fascia", "drawing"]
    team.put("/api/ordering", json={"products": offers, "prices": prices})
    site = add(team).json()
    web.proves("alder.example", site["proof"]["content"])
    check(team, site)
    key = re.search(r"pk_\w+", site["script"])[0]
    (tmp_path / "plan.pdf").write_bytes(files.pdf())

    server = uvicorn.Server(uvicorn.Config(team.app, port=0, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    pages = ThreadingHTTPServer(("127.0.0.1", 0), partial(WebsiteOfSomebody, key))
    threading.Thread(target=pages.serve_forever, daemon=True).start()
    try:
        while not server.started:
            time.sleep(0.05)
        port = server.servers[0].sockets[0].getsockname()[1]
        script = [
            "node", str(API_DIR / "tests" / "visit_form.cjs"), str(playwright_folder()),
            str(port), str(pages.server_address[1]), str(tmp_path),
        ]  # fmt: skip
        done = subprocess.run(script, capture_output=True, text=True, timeout=120, check=False)
    finally:
        server.should_exit = True
        pages.shutdown()
    assert done.returncode == 0, done.stderr[-2000:]
    seen = json.loads(done.stdout)
    # A domain nobody proved: the browser shows no form there.
    assert seen["evil"] == 0 and "forms.example" not in seen["evilAddress"]
    assert seen["errors"] == [] and seen["wide"] <= 0  # also 320 px wide
    assert "$45.00" in seen["total"] and "$25.00" in seen["drawingTotal"]
    assert seen["handle"] >= 16 and seen["dragged"] > 5  # corners can be hit and moved
    assert "/o/" in seen["link"] and seen["height"] != 640  # it grows with the form

    rows = {r["contact_name"]: r for r in team.get("/api/requests").json()["requests"]}
    kim, lee = rows["Kim Private"], rows["Lee"]
    assert (kim["products"], kim["amount_minor"]) == (["roof", "gutter"], 4500)
    assert kim["came_from"] == "alder.example" and kim["address"].startswith("12 E Sample St")
    assert (lee["file_name"], lee["came_from"]) == ("plan.pdf", "alder-roofing")
    stored = db.execute(
        select(CustomerRequest).where(CustomerRequest.contact_name == "Kim Private")
    ).scalar_one()
    assert stored.building_id is None and stored.building["type"] == "Polygon"  # corrected
