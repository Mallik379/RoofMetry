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

    app = create_app(address_finder=saved_maps.finder(folder))

    @app.post("/test/prepare/{project_id}")
    def prepare(project_id: uuid.UUID, plan: dict) -> None:
        saved_maps.prepare(app, project_id, plan)

    # Every test makes its own company, all from one address.
    app.state.guard.sign_ups.limit = 100_000
    second_servers(app)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))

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
