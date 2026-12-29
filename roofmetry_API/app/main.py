"""The FastAPI app. Start it with: uv run uvicorn app.main:app --reload"""

from fastapi import FastAPI
from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker

from app.address import AddressFinder
from app.db import make_engine
from app.errors import install_error_handlers
from app.overture_index import index_path
from app.privacy import hide_addresses_in_access_log
from app.routes import address, health, projects
from app.settings import get_settings
from app.sources.census import CensusGeocoder
from app.sources.overture import Overture
from app.sources.quick import QUICK_PHOTO_SOURCES
from app.storage import LocalStorage


def create_app(
    engine: Engine | None = None,
    storage: LocalStorage | None = None,
    address_finder: AddressFinder | None = None,
) -> FastAPI:
    """Build the app. Tests pass their own engine, storage and address finder; otherwise
    the settings DATABASE_URL and STORAGE_DIR and the live map services are used."""
    settings = get_settings()
    app = FastAPI(title=f"{settings.PRODUCT_NAME} API", version="0.1.0")
    app.state.engine = engine or make_engine()
    app.state.session_factory = sessionmaker(bind=app.state.engine, expire_on_commit=False)
    app.state.storage = storage or LocalStorage(settings.STORAGE_DIR)
    app.state.address_finder = address_finder or AddressFinder(
        CensusGeocoder(), Overture(index_path(settings.STORAGE_DIR)), QUICK_PHOTO_SOURCES
    )
    install_error_handlers(app)
    hide_addresses_in_access_log()
    app.include_router(health.router)
    app.include_router(address.router)
    app.include_router(projects.router)
    return app


app = create_app()
