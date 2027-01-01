"""The FastAPI app. Start it with: uv run uvicorn app.main:app --reload"""

from fastapi import Depends, FastAPI
from sqlalchemy import Engine
from sqlalchemy.orm import sessionmaker

from app.accounts import TEAM, Guard
from app.address import AddressFinder
from app.db import make_engine
from app.deps import require
from app.errors import install_error_handlers
from app.logs import set_up_logs
from app.other_sites import RefuseOtherSites
from app.outside import Outside
from app.overture_index import index_path
from app.payments import providers_from
from app.privacy import hide_addresses_in_access_log
from app.routes import (
    account,
    address,
    auth,
    billing,
    checked_values,
    company,
    customer_payments,
    customers,
    groups,
    health,
    keys,
    partner,
    payments,
    platform,
    projects,
    proposals,
    reports,
    request_form,
    requests,
    second_looks,
    side_photos,
    takeoffs,
    team,
    visitors,
    webhooks,
    websites,
    your_data,
)
from app.routes.v1 import make_v1
from app.scanner import Scan, scanner_from
from app.second_look import service_from
from app.settings import get_settings
from app.sources import ROUGH_PHOTOS, photo_sources
from app.sources.census import CensusGeocoder
from app.sources.overture import Overture
from app.storage import LocalStorage


def create_app(
    engine: Engine | None = None,
    storage: LocalStorage | None = None,
    address_finder: AddressFinder | None = None,
    scan: Scan | None = None,
    outside: Outside | None = None,
) -> FastAPI:
    """Build the app. Tests pass their own engine, storage and address finder; otherwise
    the settings DATABASE_URL and STORAGE_DIR and the live map services are used."""
    settings = get_settings()
    app = FastAPI(title=f"{settings.PRODUCT_NAME} API", version="0.1.0")
    app.state.engine = engine or make_engine()
    app.state.session_factory = sessionmaker(bind=app.state.engine, expire_on_commit=False)
    app.state.storage = storage or LocalStorage(settings.STORAGE_DIR)
    app.state.address_finder = address_finder or AddressFinder(
        CensusGeocoder(),
        Overture(index_path(settings.STORAGE_DIR)),
        photo_sources(),
        rough=ROUGH_PHOTOS,
    )
    app.state.payment_providers = providers_from(settings)
    app.state.ai_service = service_from(settings)
    app.state.guard = Guard()
    app.state.scan = scan or scanner_from(settings)
    app.state.outside = outside or Outside()
    app.state.secure_cookies = settings.ENVIRONMENT != "development"
    app.add_middleware(RefuseOtherSites)
    install_error_handlers(app)
    hide_addresses_in_access_log()
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(account.router)
    app.include_router(team.router)
    app.include_router(company.router)
    team_only = [Depends(require(*TEAM))]
    app.include_router(address.router, dependencies=team_only)
    app.include_router(projects.router, dependencies=team_only)
    app.include_router(reports.router, dependencies=team_only)
    app.include_router(side_photos.router, dependencies=team_only)
    app.include_router(second_looks.router, dependencies=team_only)
    app.include_router(checked_values.router, dependencies=team_only)
    app.include_router(takeoffs.router, dependencies=team_only)
    app.include_router(groups.router, dependencies=team_only)
    app.include_router(proposals.router, dependencies=team_only)
    app.include_router(requests.router, dependencies=team_only)
    app.include_router(customers.router, dependencies=team_only)
    app.include_router(customers.own)
    app.include_router(websites.router)
    app.include_router(keys.router)
    app.include_router(webhooks.router)
    app.include_router(billing.router)
    app.include_router(your_data.router)
    app.include_router(partner.router)
    app.include_router(platform.router)
    app.include_router(payments.router)
    app.include_router(payments.messages)
    app.include_router(customer_payments.router)
    app.include_router(customer_payments.visitors)
    app.include_router(request_form.router)
    app.include_router(visitors.router)
    app.mount("/api/v1", make_v1(app.state, settings.PRODUCT_NAME))
    return app


set_up_logs(get_settings().ENVIRONMENT == "production")
app = create_app()
