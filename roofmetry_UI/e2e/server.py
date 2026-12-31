"""The real backend for the browser tests, on its own temporary database and folder.

    python server.py <port>

It never touches the database in .env: it only uses that address to create a second,
empty database beside it. It prints READY, and ends (removing both) when its input
closes, which also happens when the test program is stopped.
"""

import os
import shutil
import sys
import tempfile
import threading
import uuid
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[2] / "roofmetry_API"
sys.path.insert(0, str(API_DIR))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from app.db import make_engine  # noqa: E402
from app.settings import get_settings  # noqa: E402


def main() -> None:
    port = int(sys.argv[1])
    address = make_url(get_settings().DATABASE_URL)
    name = f"{address.database}_e2e_{uuid.uuid4().hex[:8]}"
    url = address.set(database=name).render_as_string(hide_password=False)
    admin = make_engine(address.set(database="postgres").render_as_string(hide_password=False))
    admin = admin.execution_options(isolation_level="AUTOCOMMIT")
    folder = tempfile.mkdtemp(prefix="roof-e2e-")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        os.environ |= {"DATABASE_URL": url, "STORAGE_DIR": folder, "ENVIRONMENT": "development"}
        # Never the real key: it is only for the secrets in this temporary database.
        os.environ["SECRET_KEY"] = "browser-tests-only-browser-tests-only"
        get_settings.cache_clear()
        config = Config(str(API_DIR / "alembic.ini"))
        config.attributes["database_url"] = url
        command.upgrade(config, "head")
        serve(port, Path(folder))
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        shutil.rmtree(folder, ignore_errors=True)


def serve(port: int, folder: Path) -> None:
    import uvicorn

    import saved_maps
    from app.main import create_app

    web = Web()
    app = create_app(address_finder=saved_maps.finder(folder), outside=web.outside())

    @app.post("/test/prepare/{project_id}")
    def prepare(project_id: uuid.UUID, plan: dict) -> None:
        saved_maps.prepare(app, project_id, plan)

    people(app)
    # Every test makes its own company, all from one address.
    for limit in ("sign_ups", "place", "resets_here", "requests_here", "looks", "photos"):
        getattr(app.state.guard, limit).limit = 100_000
    second_servers(app)
    web.routes(app)
    paying(app)
    checking(app, folder)
    second_looks(app)
    # With a limit, because on Windows the end of a browser connection is sometimes not
    # noticed, and the server would wait for it for ever.
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning", timeout_graceful_shutdown=5
    )
    server = uvicorn.Server(config)

    def until_input_closes() -> None:
        sys.stdin.read()
        server.should_exit = True

    def say_ready() -> None:
        while not server.started:
            threading.Event().wait(0.05)
        print("READY", flush=True)

    threading.Thread(target=until_input_closes, daemon=True).start()
    threading.Thread(target=say_ready, daemon=True).start()
    server.run()
    app.state.engine.dispose()


class Web:
    """Only for tests: websites of customers, all on this computer."""

    def __init__(self) -> None:
        from tests.test_api26 import Site

        self.site = Site()

    def outside(self):
        return self.site.outside()

    def routes(self, app) -> None:
        @app.put("/test/website/{domain}")
        def website(domain: str, proof: dict) -> None:
            """The website answers; with a line it also shows the proof file."""
            self.site.names[domain] = ["93.184.215.14"]
            if proof.get("line"):
                self.site.proves(domain, proof["line"])

        self.takes = {}  # what the software of a customer answers, by its host

        def do_post(handler) -> None:
            handler.rfile.read(int(handler.headers["Content-Length"]))
            handler.send_response(self.takes.get(handler.headers["Host"], 200))
            handler.send_header("Content-Length", "0")
            handler.end_headers()

        self.site.server.RequestHandlerClass.do_POST = do_post

        @app.post("/test/webhooks/{host}/{status}")
        def deliver(host: str, status: int) -> int:
            """The worker sends what is waiting; this software answers with `status`."""
            from app.webhooks import WebhookSender

            self.takes[host] = status
            sender = WebhookSender(app.state.session_factory, self.site.outside())
            return sum(iter(sender.work_one, False))


def people(app) -> None:
    """Only for tests: what a person would read in their mailbox, and roles that no page
    gives yet."""
    from fastapi import HTTPException
    from sqlalchemy import func, select

    from app.models import Email, Membership, User

    @app.get("/test/mail/{address}")
    def newest_mail(address: str) -> dict[str, str]:
        with app.state.session_factory() as db:
            row = db.execute(
                select(Email)
                .where(func.lower(Email.to_email) == address.lower())
                .order_by(Email.created_at.desc())
                .limit(1)
            ).scalar_one_or_none()
            if row is None:
                raise HTTPException(404)
            return {"subject": row.subject, "body": row.body}

    @app.put("/test/role/{address}/{role}")
    def set_role(address: str, role: str) -> None:
        with app.state.session_factory() as db:
            member = db.execute(
                select(Membership)
                .join(User, User.id == Membership.user_id)
                .where(func.lower(User.email) == address.lower())
            ).scalar_one()
            member.role = role
            db.commit()


def paying(app) -> None:
    """Only for tests: a payment provider that answers like the real one. Nobody is asked
    on the internet, and no money moves."""
    from fastapi import HTTPException
    from fastapi.testclient import TestClient
    from sqlalchemy import func, select

    from app.models import Membership, PaymentAccount, User
    from tests.test_api33 import ConnectStripe

    stripe = ConnectStripe()
    app.state.payment_providers = {"stripe": stripe.provider}
    client = TestClient(app)

    @app.put("/test/payment-account/{owner}")
    def connected(owner: str) -> None:
        """The company of this owner takes payments."""
        with app.state.session_factory() as db:
            company_id = db.execute(
                select(Membership.company_id)
                .join(User, User.id == Membership.user_id)
                .where(func.lower(User.email) == owner.lower())
            ).scalar_one()
            ref = f"acct_{company_id.hex}"
            db.add(PaymentAccount(company_id=company_id, provider="stripe", account_ref=ref))
            db.commit()

    @app.post("/test/operator")
    def operator(words: list[str]) -> str:
        """What the platform does on its command line, such as packs, plans and partners."""
        from app.operator import run

        with app.state.session_factory() as db:
            return run(db, words, app.state.payment_providers)

    @app.post("/test/pay/{ref}")
    def pay(ref: str) -> None:
        """The person has paid on the page of the provider, which now tells us."""
        account = stripe.sessions[ref]["account"]
        if stripe.sessions[ref]["mode"] == "subscription":
            plan = stripe.subscribe(ref)
            stripe.plan_event(client, plan)
            stripe.charged(client, plan)
            return
        answer = stripe.arrives(client, ref, account) if account else stripe.paid(client, ref)
        if answer.status_code != 200:
            raise HTTPException(500, answer.text)


def checking(app, folder: Path) -> None:
    """Only for tests: the side jobs of the worker, when a test wants them. The checks ask
    one photo source, which is made up."""
    from app.alerts import raise_alert
    from app.health_checks import HealthChecks, all_checks
    from app.keeping import DataKeeper
    from app.storage import LocalStorage
    from tests.test_api35 import Photos

    source = Photos()
    storage = LocalStorage(folder)
    sessions = app.state.session_factory
    checks = HealthChecks(sessions, all_checks(get_settings(), storage, [source], [], pause_s=0))

    @app.post("/test/checks")
    def run_checks(photos_down: bool = False) -> int:
        """Runs every check whose time has come."""
        source.down = photos_down
        return sum(iter(checks.work_one, False))

    @app.post("/test/payment-alert/{payment_id}")
    def payment_alert(payment_id: uuid.UUID) -> None:
        with sessions() as db:
            words = "The amount that was paid differs from the order. No credits were added."
            facts = {"problem": words, "currency": "USD", "amount_minor": 2000}
            raise_alert(db, f"payment:{payment_id}", facts)
            db.commit()

    @app.post("/test/data")
    def keep_data() -> int:
        """Makes exports and erases what has to go."""
        return sum(iter(DataKeeper(sessions, storage).work_one, False))


def second_looks(app) -> None:
    """Only for tests: an AI service that says what the test wants. No photo leaves this
    computer. Without a call it stays switched off."""
    from tests.test_api37 import StandIn

    class Doubting(StandIn):
        def look(self, question):
            if self.doubts == "nonsense":
                self.says = "The borders look fine to me!"
                return super().look(question)
            own = {b.number: b for b in question.borders}
            self.says = {
                "borders": [
                    {
                        "number": d["number"],
                        "reason": d["reason"],
                        "line": d["up"] and self.higher(own[d["number"]], d["up"]),
                    }
                    for d in self.doubts
                ]
            }
            return super().look(question)

        @staticmethod
        def higher(b, up: float) -> dict[str, float]:
            return {"ax": b.ax, "ay": b.ay - up, "bx": b.bx, "by": b.by - up}

    service = Doubting()

    @app.put("/test/ai")
    def says(body: dict) -> None:
        service.doubts = body["doubts"]
        app.state.ai_service = service

    @app.get("/test/ai")
    def asked() -> int:
        return len(service.asked)


def second_servers(app) -> None:
    """Only for tests: the same app on a second port, which a test can really stop."""
    import uvicorn

    running = {}

    @app.post("/test/servers/{port}")
    def start(port: int) -> None:
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while not server.started:
            threading.Event().wait(0.02)
        running[port] = server, thread

    @app.delete("/test/servers/{port}")
    def stop(port: int) -> None:
        server, thread = running.pop(port)
        server.should_exit = True
        thread.join(3)
        server.force_exit = True  # do not wait for browsers that keep a connection open
        thread.join()


if __name__ == "__main__":
    main()
