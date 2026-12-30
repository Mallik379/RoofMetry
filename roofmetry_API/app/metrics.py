"""Numbers for Prometheus, in its text format. The worker serves them at METRICS_ADDRESS,
which has to be an address of this computer or of the own network. Only counts: no names, no
ids."""

import ipaddress
import logging
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session, sessionmaker

from app.health_checks import count_companies, free_space
from app.models import Alert, CheckRun, Email, Location, Measurement, WebhookDelivery
from app.storage import LocalStorage

log = logging.getLogger(__name__)


def _lines(name: str, words: str, values: dict[str, float], label: str = "") -> list[str]:
    lines = [f"# HELP {name} {words}", f"# TYPE {name} gauge"]
    for key, value in values.items():
        named = f'{{{label}="{key}"}}' if label else ""
        lines.append(f"{name}{named} {value}")
    return lines


def numbers(db: Session, storage: LocalStorage) -> str:
    def by_status(column) -> dict[str, float]:
        return dict(
            db.execute(select(column, func.count()).group_by(column).order_by(column)).all()
        )

    waits = db.execute(
        select(
            func.coalesce(func.extract("epoch", func.now() - func.min(Location.prep_changed_at)), 0)
        ).where(Location.prep_status == "queued")
    ).scalar_one()
    newest = (
        select(CheckRun.name, CheckRun.status, func.extract("epoch", CheckRun.created_at))
        .ext(distinct_on(CheckRun.name))
        .order_by(CheckRun.name, CheckRun.created_at.desc())
    )
    checks = db.execute(newest).all()
    count = select(func.count())
    lines = [
        *_lines("app_companies", "Open companies.", {"": count_companies(db)}),
        *_lines(
            "app_measurements",
            "Confirmed measurements.",
            {"": db.execute(count.select_from(Measurement)).scalar_one()},
        ),
        *_lines("app_preparations", "Address projects.", by_status(Location.prep_status), "status"),
        *_lines("app_preparation_wait_seconds", "Longest wait.", {"": round(float(waits), 1)}),
        *_lines("app_emails", "Emails.", by_status(Email.status), "status"),
        *_lines("app_webhook_messages", "Messages.", by_status(WebhookDelivery.status), "status"),
        *_lines(
            "app_open_alerts",
            "Alerts that wait for a person.",
            {
                "": db.execute(
                    count.select_from(Alert).where(Alert.closed_at.is_(None))
                ).scalar_one()
            },
        ),
        *_lines("app_check_ok", "1 if fine.", {n: int(s == "ok") for n, s, _ in checks}, "check"),
        *_lines(
            "app_check_time_seconds",
            "When it last ran.",
            {n: round(float(at)) for n, _, at in checks},
            "check",
        ),
        *_lines(
            "app_database_bytes",
            "Size of the database.",
            {"": db.execute(text("SELECT pg_database_size(current_database())")).scalar_one()},
        ),
        *_lines("app_storage_free_bytes", "Free for files.", {"": free_space(storage)[0]}),
    ]
    return "\n".join(lines) + "\n"


def internal(address: str) -> tuple[str, int]:
    """Refuses an address that the internet could reach."""
    host, _, port = address.rpartition(":")
    try:
        place = ipaddress.ip_address(host.strip("[]"))
        number = int(port)
    except ValueError:
        raise ValueError("METRICS_ADDRESS looks like 127.0.0.1:9100.") from None
    if not (place.is_loopback or place.is_private) or place.is_unspecified:
        raise ValueError("METRICS_ADDRESS has to be an address of the own network.")
    return str(place), number


def serve(address: str, sessions: sessionmaker, storage: LocalStorage) -> ThreadingHTTPServer:
    def read() -> str:
        with sessions() as db:
            return numbers(db, storage)

    server = ThreadingHTTPServer(internal(address), _handler(read))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _handler(read: Callable[[], str]) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            status, body = 404, "Nothing here.\n"
            if self.path == "/metrics":
                try:
                    status, body = 200, read()
                except Exception:
                    log.exception("the numbers could not be read")
                    status, body = 503, "Not now.\n"
            data = body.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_) -> None:
            pass

    return Handler
