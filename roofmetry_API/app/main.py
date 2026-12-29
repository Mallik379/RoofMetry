"""The FastAPI app. Start it with: uv run uvicorn app.main:app --reload"""

from fastapi import FastAPI
from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker

from app.db import make_engine
from app.errors import install_error_handlers
from app.routes import health
from app.settings import get_settings


def create_app(engine: Engine | None = None) -> FastAPI:
    """Build the app. Tests pass their own engine; otherwise DATABASE_URL is used."""
    settings = get_settings()
    app = FastAPI(title=f"{settings.PRODUCT_NAME} API", version="0.1.0")
    app.state.engine = engine or make_engine()
    app.state.session_factory = sessionmaker(bind=app.state.engine, expire_on_commit=False)
    install_error_handlers(app)
    app.include_router(health.router)
    return app


app = create_app()
