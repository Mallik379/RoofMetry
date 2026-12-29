"""The FastAPI app. Start it with: uv run uvicorn app.main:app --reload"""

from fastapi import FastAPI
from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker

from app.db import make_engine
from app.errors import install_error_handlers
from app.routes import health, projects
from app.settings import get_settings
from app.storage import LocalStorage


def create_app(engine: Engine | None = None, storage: LocalStorage | None = None) -> FastAPI:
    """Build the app. Tests pass their own engine and storage; otherwise the settings
    DATABASE_URL and STORAGE_DIR are used."""
    settings = get_settings()
    app = FastAPI(title=f"{settings.PRODUCT_NAME} API", version="0.1.0")
    app.state.engine = engine or make_engine()
    app.state.session_factory = sessionmaker(bind=app.state.engine, expire_on_commit=False)
    app.state.storage = storage or LocalStorage(settings.STORAGE_DIR)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(projects.router)
    return app


app = create_app()
