"""SQLAlchemy models. They match the Alembic migrations exactly."""

import uuid
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    Sequence,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import (
    ARRAY,
    BYTEA,
    DOUBLE_PRECISION,
    INTERVAL,
    JSONB,
    TIMESTAMP,
    UUID,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

DEFAULT_COMPANY_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")


class Base(DeclarativeBase):
    # The names PostgreSQL gives by itself, for tables whose migration is plain SQL.
    metadata = MetaData(
        naming_convention={
            "pk": "%(table_name)s_pkey",
            "fk": "%(table_name)s_%(column_0_name)s_fkey",
            "uq": "%(table_name)s_%(column_0_N_name)s_key",
        }
    )


def _id() -> Any:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


def _number() -> Any:
    """A number the database counts up by itself."""
    return mapped_column(BigInteger, Identity(always=True), primary_key=True)


def _ref(target: str, ondelete: str | None = "CASCADE", **more: Any) -> Any:
    return mapped_column(UUID(as_uuid=True), ForeignKey(target, ondelete=ondelete), **more)


def _time(**more: Any) -> Any:
    return mapped_column(TIMESTAMP(timezone=True), **more)


def _now() -> Any:
    return _time(nullable=False, server_default=text("now()"))


def _words(default: str = "") -> Any:
    return mapped_column(Text, nullable=False, server_default=text(f"'{default}'"))


def _count(default: int = 0) -> Any:
    return mapped_column(Integer, nullable=False, server_default=text(str(default)))


def _flag() -> Any:
    return mapped_column(Boolean, nullable=False, server_default=text("false"))


class Company(Base):
    __tablename__ = "companies"
    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 1 AND 120", name="companies_name_check"),
        CheckConstraint("brand_colour ~ '^#[0-9a-fA-F]{6}$'", name="companies_brand_colour_check"),
        CheckConstraint("length(contact) <= 200", name="companies_contact_check"),
        CheckConstraint("commission_bp BETWEEN 0 AND 10000", name="companies_commission_bp_check"),
        CheckConstraint(
            "retention_days BETWEEN 30 AND 3650", name="companies_retention_days_check"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )
    # What the customers of this company see (DB-8).
    brand_colour: Mapped[str] = _words("#1b1d1a")
    contact: Mapped[str] = _words()
    logo_key: Mapped[str | None] = mapped_column(Text)
    # Its own material settings (API-17); see app/materials.py for the usual ones.
    materials: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'")
    )
    # Requests from customers (DB-10): who is told, and what happens by itself.
    notify_email: Mapped[str] = _words()
    customer_reports: Mapped[bool] = _flag()
    customer_payment: Mapped[bool] = _flag()
    auto_confirm: Mapped[bool] = _flag()
    # Partners bring companies and get a share, in hundredths of a percent (DB-12).
    is_partner: Mapped[bool] = _flag()
    partner_id: Mapped[uuid.UUID | None] = _ref("companies.id", "SET NULL")
    commission_bp: Mapped[int] = _count()
    # How long projects are kept; empty keeps them. And closing the company (DB-13).
    retention_days: Mapped[int | None] = mapped_column(Integer)
    closing_at: Mapped[datetime | None] = _time()  # the day on which everything is erased
    closed_at: Mapped[datetime | None] = _time()


class Project(Base):
    """One project is one roof."""

    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 1 AND 200", name="projects_name_check"),
        CheckConstraint("display_units IN ('ft', 'm')", name="projects_display_units_check"),
        CheckConstraint("status IN ('draft', 'confirmed')", name="projects_status_check"),
        CheckConstraint("length(customer_name) <= 200", name="projects_customer_name_check"),
        CheckConstraint("length(group_label) <= 80", name="projects_group_label_check"),
        Index(
            "projects_group_label",
            "group_id",
            "group_label",
            unique=True,
            postgresql_where=text("group_id IS NOT NULL"),
        ),
        Index(
            "projects_customer",
            "customer_user_id",
            postgresql_where=text("customer_user_id IS NOT NULL"),
        ),
        Index("projects_company", "company_id", text("updated_at DESC")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE", name="projects_company_id_fkey"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    address: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    display_units: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'ft'"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'draft'"))
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=text("now()"),
        onupdate=func.now(),
    )
    customer_name: Mapped[str] = _words()
    # One building of a group (DB-9), with its label there, such as "Building B".
    group_id: Mapped[uuid.UUID | None] = _ref("building_groups.id")
    group_label: Mapped[str] = _words()
    # The customer who asked for it and may see it (DB-10).
    customer_user_id: Mapped[uuid.UUID | None] = _ref("users.id", "SET NULL")


class Image(Base):
    """An image of a project. Exactly one per project is selected and measured.

    An upload project has its one image. An address project collects several free
    photos and selects the clearest (DB-6).
    """

    __tablename__ = "images"
    __table_args__ = (
        UniqueConstraint("storage_key", name="images_storage_key_key"),
        CheckConstraint("source_kind IN ('drawing', 'photo')", name="images_source_kind_check"),
        CheckConstraint("page >= 1", name="images_page_check"),
        CheckConstraint("page_count >= page", name="images_page_count_check"),
        CheckConstraint("width_px > 0", name="images_width_px_check"),
        CheckConstraint("height_px > 0", name="images_height_px_check"),
        CheckConstraint("origin IN ('upload', 'address')", name="images_origin_check"),
        CheckConstraint("m_per_px > 0", name="images_m_per_px_check"),
        CheckConstraint("source_m_per_px > 0", name="images_source_m_per_px_check"),
        CheckConstraint("captured_to >= captured_from", name="images_dates"),
        CheckConstraint(
            "origin = 'upload' OR (source_kind = 'photo' AND m_per_px IS NOT NULL"
            " AND source_m_per_px IS NOT NULL AND provider IS NOT NULL"
            " AND attribution IS NOT NULL)",
            name="images_address_facts",
        ),
        Index("images_one_selected", "project_id", unique=True, postgresql_where=text("selected")),
        Index("images_project", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE", name="images_project_id_fkey"),
        nullable=False,
    )
    source_kind: Mapped[str] = mapped_column(Text, nullable=False)
    file_name: Mapped[str] = mapped_column(Text, nullable=False)
    # The folder for this image's files, such as "<project_id>/<image_id>".
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    page: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    page_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    # Size of the working image the person draws on, not of the original upload.
    width_px: Mapped[int] = mapped_column(Integer, nullable=False)
    height_px: Mapped[int] = mapped_column(Integer, nullable=False)
    quality: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'")
    )
    origin: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'upload'"))
    selected: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    # Size of one pixel of the working image, in metres.
    m_per_px: Mapped[float | None] = mapped_column(DOUBLE_PRECISION)
    # Size of one pixel of the original photo. This is what limits the detail.
    source_m_per_px: Mapped[float | None] = mapped_column(DOUBLE_PRECISION)
    provider: Mapped[str | None] = mapped_column(Text)
    attribution: Mapped[str | None] = mapped_column(Text)
    captured_from: Mapped[date | None] = mapped_column(Date)
    captured_to: Mapped[date | None] = mapped_column(Date)
    rating: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'")
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )


class Outline(Base):
    """The one working outline of a project: what the person drew, and its result.

    `data` is the Outline and `result` the Result from the shared contract. Both are
    saved together as a whole, so a half-saved roof is impossible.
    """

    __tablename__ = "outlines"
    __table_args__ = (CheckConstraint("revision >= 0", name="outlines_revision_check"),)

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE", name="outlines_project_id_fkey"),
        primary_key=True,
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )


class Measurement(Base):
    """A confirmed measurement: a full copy of the outline and result.

    Rows are added, never changed. A database trigger refuses every UPDATE.
    These rows are also future training data, because each is an outline a
    person checked.
    """

    __tablename__ = "measurements"
    __table_args__ = (
        UniqueConstraint("project_id", "version", name="measurements_project_id_version_key"),
        UniqueConstraint(
            "project_id",
            "outline_revision",
            name="measurements_project_id_outline_revision_key",
        ),
        CheckConstraint("version >= 1", name="measurements_version_check"),
        CheckConstraint("outline_revision >= 0", name="measurements_outline_revision_check"),
        CheckConstraint("plan_area_m2 > 0", name="measurements_plan_area_m2_check"),
        CheckConstraint(
            "estimated_share BETWEEN 0 AND 1", name="measurements_estimated_share_check"
        ),
        CheckConstraint("area_m2 >= plan_area_m2 - 0.000001", name="measurements_check"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE", name="measurements_project_id_fkey"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    # The outline revision that was confirmed (API-8). Empty for rows from before.
    outline_revision: Mapped[int | None] = mapped_column(Integer)
    engine_version: Mapped[str] = mapped_column(Text, nullable=False)
    outline: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    plan_area_m2: Mapped[float] = mapped_column(DOUBLE_PRECISION, nullable=False)
    area_m2: Mapped[float] = mapped_column(DOUBLE_PRECISION, nullable=False)
    # The part of all edge length that was marked as estimated, from 0 to 1.
    estimated_share: Mapped[float] = mapped_column(DOUBLE_PRECISION, nullable=False)
    # What the result was based on: photo provider, flight dates, pixel size, heights.
    source: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'")
    )
    # The user who confirmed. Becomes null when that user is deleted; the trigger
    # allows exactly this one change.
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL", name="measurements_confirmed_by_fkey"),
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )
    # True when no person confirmed it (API-27).
    automatic: Mapped[bool] = _flag()


class Location(Base):
    """The place of an address project, its building, and its preparation job.

    The preparation work is this row, not a separate queue: a worker claims it with
    FOR UPDATE SKIP LOCKED (see app/preparation.py).
    """

    __tablename__ = "locations"
    __table_args__ = (
        CheckConstraint("lon BETWEEN -180 AND 180", name="locations_lon_check"),
        CheckConstraint("lat BETWEEN -85 AND 85", name="locations_lat_check"),
        CheckConstraint("match IN ('exact', 'approximate')", name="locations_match_check"),
        CheckConstraint(
            "prep_status IN ('queued', 'running', 'ready', 'failed')",
            name="locations_prep_status_check",
        ),
        Index(
            "locations_waiting",
            "prep_changed_at",
            postgresql_where=text("prep_status IN ('queued', 'running')"),
        ),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE", name="locations_project_id_fkey"),
        primary_key=True,
    )
    label: Mapped[str] = mapped_column(Text, nullable=False)
    lon: Mapped[float] = mapped_column(DOUBLE_PRECISION, nullable=False)
    lat: Mapped[float] = mapped_column(DOUBLE_PRECISION, nullable=False)
    match: Mapped[str] = mapped_column(Text, nullable=False)
    geocoder: Mapped[str] = mapped_column(Text, nullable=False)
    building_id: Mapped[str | None] = mapped_column(Text)
    # The map outline the person clicked: a GeoJSON polygon in lon/lat, or null.
    building: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    building_source: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    # Where the laser heights came from and when they were flown; {} when none.
    heights: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'")
    )
    # The automatic drawing before anybody changed it.
    draft: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    prep_status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'queued'"))
    prep_step: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    prep_error: Mapped[str | None] = mapped_column(Text)
    prep_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    prep_changed_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )


class User(Base):
    """A person who signs in. Their companies are in `memberships` (DB-7)."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "platform_role IN ('admin', 'super_admin')", name="users_platform_role_check"
        ),
        # One account per email, whatever the capital letters.
        Index("users_email", func.lower(text("email")), unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    email: Mapped[str] = mapped_column(Text, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )
    disabled: Mapped[bool] = _flag()
    # For the people who run the platform. It opens no company's projects.
    platform_role: Mapped[str | None] = mapped_column(Text)
    # Two-step sign-in (API-16). The secret is stored encrypted, never as it is.
    totp_secret: Mapped[bytes | None] = mapped_column(BYTEA)
    totp_on: Mapped[bool] = _flag()
    totp_last_step: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    recovery_hashes: Mapped[list[bytes]] = mapped_column(
        ARRAY(BYTEA), nullable=False, server_default=text("'{}'")
    )


class LoginSession(Base):
    """A signed-in browser, for one company. Only a hash of the login token is stored, never
    the token."""

    __tablename__ = "login_sessions"
    __table_args__ = (Index("login_sessions_user", "user_id"),)

    token_hash: Mapped[bytes] = mapped_column(BYTEA, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE", name="login_sessions_user_id_fkey"),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False)
    company_id: Mapped[uuid.UUID] = _ref("companies.id", nullable=False)
    second_factor: Mapped[bool] = _flag()


# --- DB-8: reports, side photos and values checked on site --------------------------------


class Report(Base):
    """A finished PDF: of one confirmed measurement, or of a whole group of buildings."""

    __tablename__ = "reports"
    __table_args__ = (
        UniqueConstraint("project_id", "product", "version"),
        UniqueConstraint("group_id", "product", "version", name="reports_group_version"),
        CheckConstraint(
            "(project_id IS NOT NULL AND measurement_id IS NOT NULL AND group_id IS NULL)"
            " OR (project_id IS NULL AND measurement_id IS NULL AND group_id IS NOT NULL)",
            name="reports_one_owner",
        ),
        CheckConstraint(
            "product IN ('roof', 'gutter', 'fascia', 'siding', 'commercial')",
            name="reports_product_check",
        ),
        CheckConstraint("version >= 1", name="reports_version_check"),
        CheckConstraint("size_bytes > 0", name="reports_size_bytes_check"),
    )

    id: Mapped[uuid.UUID] = _id()
    project_id: Mapped[uuid.UUID | None] = _ref("projects.id")
    measurement_id: Mapped[uuid.UUID | None] = _ref("measurements.id")
    group_id: Mapped[uuid.UUID | None] = _ref("building_groups.id")
    product: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = _now()


class SidePhoto(Base):
    """A photo of one side of the building, at most one per side."""

    __tablename__ = "side_photos"
    __table_args__ = (
        CheckConstraint(
            "side IN ('north', 'east', 'south', 'west')", name="side_photos_side_check"
        ),
    )

    project_id: Mapped[uuid.UUID] = _ref("projects.id", primary_key=True)
    side: Mapped[str] = mapped_column(Text, primary_key=True)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    taken_on: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = _now()


class AiCheck(Base):
    """A second look at the borders by an AI service: what it said, what it cost, and what
    the person did with it. It never changes the drawing."""

    __tablename__ = "ai_checks"
    __table_args__ = (
        CheckConstraint(
            "service IN ('claude', 'openai', 'gemini')", name="ai_checks_service_check"
        ),
        CheckConstraint(
            "status IN ('asking', 'answered', 'thrown_away', 'failed')",
            name="ai_checks_status_check",
        ),
        CheckConstraint(
            "(status = 'answered') = (answer IS NOT NULL)", name="ai_checks_answer_check"
        ),
        CheckConstraint("input_tokens >= 0", name="ai_checks_input_tokens_check"),
        CheckConstraint("output_tokens >= 0", name="ai_checks_output_tokens_check"),
        CheckConstraint("cost_micro_usd >= 0", name="ai_checks_cost_micro_usd_check"),
        Index("ai_checks_project", "project_id", text("created_at DESC")),
    )

    id: Mapped[uuid.UUID] = _id()
    project_id: Mapped[uuid.UUID] = _ref("projects.id", nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    service: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = _words("asking")
    # [{edge_key, reason, line: {a, b} or null}], places in the working image.
    answer: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True))
    # {edge_key: {decision, by, at}}
    decisions: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'")
    )
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    # Millionths of a US dollar.
    cost_micro_usd: Mapped[int | None] = mapped_column(
        BigInteger, comment="Millionths of a US dollar"
    )
    asked_by: Mapped[uuid.UUID | None] = _ref("users.id", "SET NULL")
    created_at: Mapped[datetime] = _now()


class CheckedValue(Base):
    """A number somebody measured on site. Rows are only added: the newest one for a key
    counts, and `measured` keeps what the app had calculated."""

    __tablename__ = "checked_values"
    __table_args__ = (
        CheckConstraint("value >= 0", name="checked_values_value_check"),
        CheckConstraint(
            "unit IN ('m', 'm2', 'pitch12', 'count')", name="checked_values_unit_check"
        ),
        CheckConstraint("length(note) BETWEEN 5 AND 500", name="checked_values_note_check"),
        Index("checked_values_measurement", "measurement_id", "key", text("id DESC")),
    )

    id: Mapped[int] = _number()
    measurement_id: Mapped[uuid.UUID] = _ref("measurements.id", nullable=False)
    key: Mapped[str] = mapped_column(Text, nullable=False)
    measured: Mapped[float | None] = mapped_column(DOUBLE_PRECISION)
    value: Mapped[float] = mapped_column(DOUBLE_PRECISION, nullable=False)
    unit: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)
    checked_by: Mapped[uuid.UUID | None] = _ref("users.id", "SET NULL")
    created_at: Mapped[datetime] = _now()


# --- DB-9: other products, and groups of buildings ----------------------------------------


class Takeoff(Base):
    """Gutters, fascia, siding or a commercial roof, worked out from one confirmed roof. So
    all products of a building use the same borders."""

    __tablename__ = "takeoffs"
    __table_args__ = (
        UniqueConstraint("measurement_id", "product"),
        CheckConstraint(
            "product IN ('gutter', 'fascia', 'siding', 'commercial')",
            name="takeoffs_product_check",
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    measurement_id: Mapped[uuid.UUID] = _ref("measurements.id", nullable=False)
    product: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'")
    )
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = _now()


class BuildingGroup(Base):
    """Several buildings of one customer. Each building is an ordinary project."""

    __tablename__ = "building_groups"
    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 1 AND 200", name="building_groups_name_check"),
        Index("building_groups_company", "company_id", text("created_at DESC")),
    )

    id: Mapped[uuid.UUID] = _id()
    company_id: Mapped[uuid.UUID] = _ref("companies.id", nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    address: Mapped[str] = _words()
    customer_name: Mapped[str] = _words()
    created_at: Mapped[datetime] = _now()


# --- DB-10: customer requests, websites and prices ----------------------------------------


class CustomerPrice(Base):
    """What a company asks its own customers for a product, in the smallest unit of money."""

    __tablename__ = "customer_prices"
    __table_args__ = (
        CheckConstraint(
            "product IN ('roof', 'commercial', 'gutter', 'fascia', 'siding', 'drawing')",
            name="customer_prices_product_check",
        ),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="customer_prices_currency_check"),
        CheckConstraint("amount_minor > 0", name="customer_prices_amount_minor_check"),
    )

    company_id: Mapped[uuid.UUID] = _ref("companies.id", primary_key=True)
    product: Mapped[str] = mapped_column(Text, primary_key=True)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)


class Website(Base):
    """Where customers send requests: a form on the company's own site, or a page here."""

    __tablename__ = "websites"
    __table_args__ = (
        UniqueConstraint("company_id", "domain"),
        CheckConstraint("kind IN ('site', 'page')", name="websites_kind_check"),
        CheckConstraint("domain = lower(domain)", name="websites_domain_check"),
        CheckConstraint("slug ~ '^[a-z0-9][a-z0-9-]{2,59}$'", name="websites_slug_check"),
        CheckConstraint(
            "(kind = 'site') = (domain IS NOT NULL) AND (kind = 'page') = (slug IS NOT NULL)",
            name="websites_check",
        ),
        # A domain is verified for one company at a time.
        Index(
            "websites_one_owner",
            "domain",
            unique=True,
            postgresql_where=text("verified_at IS NOT NULL AND NOT disabled"),
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    company_id: Mapped[uuid.UUID] = _ref("companies.id", nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    domain: Mapped[str | None] = mapped_column(Text)
    slug: Mapped[str | None] = mapped_column(Text, unique=True)
    # Stands openly in the page of the website, so it is not a secret.
    public_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    verify_token: Mapped[str] = mapped_column(Text, nullable=False)
    verified_at: Mapped[datetime | None] = _time()
    checked_at: Mapped[datetime | None] = _time()
    failed_checks: Mapped[int] = _count()
    # What was wrong at the last check, as a sentence; empty when nothing was.
    problem: Mapped[str] = _words()
    products: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{roof}'")
    )
    auto_prepare: Mapped[bool] = _flag()
    disabled: Mapped[bool] = _flag()
    created_at: Mapped[datetime] = _now()


class CustomerRequest(Base):
    """A customer asks for a measurement. The price is fixed when it is sent."""

    __tablename__ = "requests"
    __table_args__ = (
        CheckConstraint("cardinality(products) >= 1", name="requests_products_check"),
        CheckConstraint("lon BETWEEN -180 AND 180", name="requests_lon_check"),
        CheckConstraint("lat BETWEEN -85 AND 85", name="requests_lat_check"),
        CheckConstraint("length(note) <= 1000", name="requests_note_check"),
        CheckConstraint("amount_minor > 0", name="requests_amount_minor_check"),
        CheckConstraint("(currency IS NULL) = (amount_minor IS NULL)", name="requests_check"),
        Index("requests_company", "company_id", text("created_at DESC")),
        Index("requests_project", "project_id", postgresql_where=text("project_id IS NOT NULL")),
    )

    id: Mapped[uuid.UUID] = _id()
    company_id: Mapped[uuid.UUID] = _ref("companies.id", nullable=False)
    website_id: Mapped[uuid.UUID | None] = _ref("websites.id", "SET NULL")
    customer_user_id: Mapped[uuid.UUID | None] = _ref("users.id", "SET NULL")
    products: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    address: Mapped[str] = mapped_column(Text, nullable=False)
    lon: Mapped[float | None] = mapped_column(DOUBLE_PRECISION)
    lat: Mapped[float | None] = mapped_column(DOUBLE_PRECISION)
    building: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    building_id: Mapped[str | None] = mapped_column(Text)
    upload_key: Mapped[str | None] = mapped_column(Text)
    upload_name: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str] = _words()
    contact_name: Mapped[str] = mapped_column(Text, nullable=False)
    contact_email: Mapped[str] = mapped_column(Text, nullable=False)
    contact_phone: Mapped[str] = _words()
    consent_at: Mapped[datetime] = _time(nullable=False)
    currency: Mapped[str | None] = mapped_column(Text)
    amount_minor: Mapped[int | None] = mapped_column(Integer)
    paid_at: Mapped[datetime | None] = _time()
    project_id: Mapped[uuid.UUID | None] = _ref("projects.id", "SET NULL")
    # When the customer was told that it is ready: once.
    done_told_at: Mapped[datetime | None] = _time()
    erased_at: Mapped[datetime | None] = _time()
    created_at: Mapped[datetime] = _now()


# --- DB-11: API keys, webhooks and usage --------------------------------------------------


class ApiKey(Base):
    """A key for other software. Only its hash and its first letters are stored."""

    __tablename__ = "api_keys"
    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 1 AND 80", name="api_keys_name_check"),
        CheckConstraint(
            "scopes <@ '{projects:read,projects:write,address:read}'::text[]",
            name="api_keys_scopes_check",
        ),
        Index("api_keys_company", "company_id"),
    )

    id: Mapped[uuid.UUID] = _id()
    company_id: Mapped[uuid.UUID] = _ref("companies.id", nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    prefix: Mapped[str] = mapped_column(Text, nullable=False)
    secret_hash: Mapped[bytes] = mapped_column(BYTEA, nullable=False, unique=True)
    scopes: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    created_by: Mapped[uuid.UUID | None] = _ref("users.id", "SET NULL")
    created_at: Mapped[datetime] = _now()
    last_used_at: Mapped[datetime | None] = _time()
    revoked_at: Mapped[datetime | None] = _time()


class ApiUsage(Base):
    """How many calls a company made on one day."""

    __tablename__ = "api_usage"

    company_id: Mapped[uuid.UUID] = _ref("companies.id", primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    calls: Mapped[int] = mapped_column(BigInteger, nullable=False)


class IdempotencyKey(Base):
    """A request that other software may send twice, with the answer it got the first time."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (
        CheckConstraint("length(key) BETWEEN 1 AND 200", name="idempotency_keys_key_check"),
    )

    company_id: Mapped[uuid.UUID] = _ref("companies.id", primary_key=True)
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    request_hash: Mapped[str] = mapped_column(Text, nullable=False)
    # Empty while the first request is still being worked on.
    status_code: Mapped[int | None] = mapped_column(Integer)
    response: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = _now()


class WebhookEndpoint(Base):
    """An address of a company's own software that is told about events."""

    __tablename__ = "webhook_endpoints"
    __table_args__ = (CheckConstraint("url LIKE 'https://%'", name="webhook_endpoints_url_check"),)

    id: Mapped[uuid.UUID] = _id()
    company_id: Mapped[uuid.UUID] = _ref("companies.id", nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    disabled: Mapped[bool] = _flag()
    created_at: Mapped[datetime] = _now()


class WebhookDelivery(Base):
    """One message to an endpoint. The row is the job: a worker sends it."""

    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'sent', 'failed')", name="webhook_deliveries_status_check"
        ),
        Index("webhook_deliveries_queue", "run_after", postgresql_where=text("status = 'queued'")),
    )

    id: Mapped[uuid.UUID] = _id()
    endpoint_id: Mapped[uuid.UUID] = _ref("webhook_endpoints.id", nullable=False)
    event: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = _words("queued")
    attempts: Mapped[int] = _count()
    run_after: Mapped[datetime] = _now()
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()


# --- DB-12: credits, payments and partners ------------------------------------------------
# Money is a whole number in the smallest unit, such as cents, with its currency.

receipt_numbers = Sequence("receipt_numbers", start=1001, metadata=Base.metadata)


class CreditPrice(Base):
    """What a product costs in credits. Without a company it is the list price, with one an
    agreed price for that company."""

    __tablename__ = "credit_prices"
    __table_args__ = (
        UniqueConstraint("company_id", "product", postgresql_nulls_not_distinct=True),
        CheckConstraint(
            "product IN ('roof', 'commercial', 'gutter', 'fascia', 'siding', 'drawing')",
            name="credit_prices_product_check",
        ),
        CheckConstraint("credits >= 0", name="credit_prices_credits_check"),
    )

    id: Mapped[int] = _number()
    company_id: Mapped[uuid.UUID | None] = _ref("companies.id")
    product: Mapped[str] = mapped_column(Text, nullable=False)
    credits: Mapped[int] = mapped_column(Integer, nullable=False)


class CreditPack(Base):
    """Credits to buy once."""

    __tablename__ = "credit_packs"
    __table_args__ = (
        CheckConstraint("credits > 0", name="credit_packs_credits_check"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="credit_packs_currency_check"),
        CheckConstraint("amount_minor > 0", name="credit_packs_amount_minor_check"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    credits: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    active: Mapped[bool] = _flag()


class Plan(Base):
    """Credits every month or year."""

    __tablename__ = "plans"
    __table_args__ = (
        CheckConstraint("period IN ('month', 'year')", name="plans_period_check"),
        CheckConstraint("credits > 0", name="plans_credits_check"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="plans_currency_check"),
        CheckConstraint("amount_minor > 0", name="plans_amount_minor_check"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    period: Mapped[str] = mapped_column(Text, nullable=False)
    credits: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    stripe_price: Mapped[str | None] = mapped_column(Text)
    razorpay_plan: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = _flag()


class CreditEntry(Base):
    """One change of a company's credits. Rows are only added. The balance is their sum and
    is stored nowhere else. The same reason and reference counts once."""

    __tablename__ = "credit_ledger"
    __table_args__ = (
        UniqueConstraint("company_id", "reason", "ref"),
        CheckConstraint("delta <> 0", name="credit_ledger_delta_check"),
        CheckConstraint(
            "reason IN ('purchase', 'measurement', 'returned', 'refund', 'grant')",
            name="credit_ledger_reason_check",
        ),
    )

    id: Mapped[int] = _number()
    company_id: Mapped[uuid.UUID] = _ref("companies.id", nullable=False)
    delta: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    ref: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _now()


class Subscription(Base):
    """A company's plan. At most one is running."""

    __tablename__ = "subscriptions"
    __table_args__ = (
        UniqueConstraint("provider", "provider_ref"),
        CheckConstraint("provider IN ('stripe', 'razorpay')", name="subscriptions_provider_check"),
        CheckConstraint(
            "status IN ('pending', 'active', 'past_due', 'ended')",
            name="subscriptions_status_check",
        ),
        Index(
            "subscriptions_one_live",
            "company_id",
            unique=True,
            postgresql_where=text("status IN ('active', 'past_due')"),
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    company_id: Mapped[uuid.UUID] = _ref("companies.id", nullable=False)
    plan_id: Mapped[str] = mapped_column(Text, ForeignKey("plans.id"), nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    provider_ref: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = _words("pending")
    ends_at_period_end: Mapped[bool] = _flag()
    period_end: Mapped[datetime | None] = _time()
    created_at: Mapped[datetime] = _now()


class Payment(Base):
    """Money received. `platform` is what companies pay us; `customer` goes straight to the
    company's own account. A payment stays when its company is closed: the books need it."""

    __tablename__ = "payments"
    __table_args__ = (
        UniqueConstraint("provider", "provider_ref"),
        CheckConstraint("kind IN ('platform', 'customer')", name="payments_kind_check"),
        CheckConstraint("provider IN ('stripe', 'razorpay')", name="payments_provider_check"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="payments_currency_check"),
        CheckConstraint("amount_minor > 0", name="payments_amount_minor_check"),
        CheckConstraint("credits >= 0", name="payments_credits_check"),
        CheckConstraint(
            "status IN ('pending', 'paid', 'failed', 'refunded')", name="payments_status_check"
        ),
        Index("payments_company", "company_id", text("created_at DESC")),
    )

    id: Mapped[uuid.UUID] = _id()
    company_id: Mapped[uuid.UUID | None] = _ref("companies.id", "SET NULL")
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    provider_ref: Mapped[str | None] = mapped_column(Text)
    subscription_id: Mapped[uuid.UUID | None] = _ref("subscriptions.id", "SET NULL")
    request_id: Mapped[uuid.UUID | None] = _ref("requests.id", "SET NULL")
    project_id: Mapped[uuid.UUID | None] = _ref("projects.id", "SET NULL")
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    credits: Mapped[int] = _count()
    status: Mapped[str] = _words("pending")
    # Taken from `receipt_numbers` when the money has arrived.
    receipt_no: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    created_at: Mapped[datetime] = _now()
    paid_at: Mapped[datetime | None] = _time()


class PaymentAccount(Base):
    """A company's own account, where its customers' payments go."""

    __tablename__ = "payment_accounts"
    __table_args__ = (
        UniqueConstraint("provider", "account_ref"),
        CheckConstraint(
            "provider IN ('stripe', 'razorpay')", name="payment_accounts_provider_check"
        ),
    )

    company_id: Mapped[uuid.UUID] = _ref("companies.id", primary_key=True)
    provider: Mapped[str] = mapped_column(Text, primary_key=True)
    account_ref: Mapped[str] = mapped_column(Text, nullable=False)


class PaymentEvent(Base):
    """A message from a payment provider. They send some twice; each is stored once."""

    __tablename__ = "payment_events"

    provider: Mapped[str] = mapped_column(Text, primary_key=True)
    event_id: Mapped[str] = mapped_column(Text, primary_key=True)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    outcome: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime] = _now()


class Commission(Base):
    """A partner's share of one payment."""

    __tablename__ = "commissions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('due', 'settled', 'reversed', 'owed_back')",
            name="commissions_status_check",
        ),
    )

    payment_id: Mapped[uuid.UUID] = _ref("payments.id", None, primary_key=True)
    partner_id: Mapped[uuid.UUID] = _ref("companies.id", None, nullable=False)
    company_id: Mapped[uuid.UUID | None] = _ref("companies.id", "SET NULL")
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    basis_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    rate_bp: Mapped[int] = mapped_column(Integer, nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = _words("due")
    created_at: Mapped[datetime] = _now()


# --- DB-13: health checks and alerts ------------------------------------------------------


class Schedule(Base):
    """Something the worker does again and again."""

    __tablename__ = "schedules"

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    every: Mapped[timedelta] = mapped_column(INTERVAL, nullable=False)
    next_run: Mapped[datetime] = _now()
    failures: Mapped[int] = _count()
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))


class CheckRun(Base):
    """The outcome of one health check."""

    __tablename__ = "check_runs"
    __table_args__ = (
        CheckConstraint("status IN ('ok', 'problem', 'failed')", name="check_runs_status_check"),
        Index("check_runs_name", "name", text("created_at DESC")),
    )

    id: Mapped[uuid.UUID] = _id()
    name: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    output: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    ms: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = _now()


class Alert(Base):
    """A problem somebody has to look at. Each source has at most one open alert."""

    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('noted', 'approved', 'rejected')", name="alerts_decision_check"
        ),
        Index("alerts_one_open", "source", unique=True, postgresql_where=text("closed_at IS NULL")),
    )

    id: Mapped[uuid.UUID] = _id()
    source: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    opened_at: Mapped[datetime] = _now()
    last_seen: Mapped[datetime] = _now()
    closed_at: Mapped[datetime | None] = _time()
    decision: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[uuid.UUID | None] = _ref("users.id", "SET NULL")
    note: Mapped[str | None] = mapped_column(Text)


# --- DB-7: people, roles and email --------------------------------------------------------


class Membership(Base):
    """A person in a company, with their role there."""

    __tablename__ = "memberships"
    __table_args__ = (
        CheckConstraint(
            "role IN ('owner', 'manager', 'staff', 'customer', 'partner')",
            name="memberships_role_check",
        ),
        Index("memberships_user", "user_id"),
    )

    company_id: Mapped[uuid.UUID] = _ref("companies.id", primary_key=True)
    user_id: Mapped[uuid.UUID] = _ref("users.id", primary_key=True)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _now()


class Invite(Base):
    """An invitation to a company. Only a hash of its link is stored."""

    __tablename__ = "invites"
    __table_args__ = (
        CheckConstraint(
            "role IN ('owner', 'manager', 'staff', 'customer')", name="invites_role_check"
        ),
        Index("invites_company", "company_id", text("created_at DESC")),
    )

    id: Mapped[uuid.UUID] = _id()
    company_id: Mapped[uuid.UUID] = _ref("companies.id", nullable=False)
    email: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    token_hash: Mapped[bytes] = mapped_column(BYTEA, nullable=False, unique=True)
    expires_at: Mapped[datetime] = _time(nullable=False)
    accepted_at: Mapped[datetime | None] = _time()
    created_by: Mapped[uuid.UUID | None] = _ref("users.id", "SET NULL")
    created_at: Mapped[datetime] = _now()


class PasswordReset(Base):
    """A link to set a new password. Only its hash is stored."""

    __tablename__ = "password_resets"

    token_hash: Mapped[bytes] = mapped_column(BYTEA, primary_key=True)
    user_id: Mapped[uuid.UUID] = _ref("users.id", nullable=False)
    expires_at: Mapped[datetime] = _time(nullable=False)
    used_at: Mapped[datetime | None] = _time()


class Email(Base):
    """An email to send. The body can hold a private link: clear it once it is sent."""

    __tablename__ = "emails"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'sent', 'failed')", name="emails_status_check"),
        Index("emails_queue", "run_after", postgresql_where=text("status = 'queued'")),
    )

    id: Mapped[uuid.UUID] = _id()
    to_email: Mapped[str] = mapped_column(Text, nullable=False)
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = _words("queued")
    attempts: Mapped[int] = _count()
    run_after: Mapped[datetime] = _now()
    # Emails to customers carry the name of the company (API-25).
    # Whose customer it goes to, if it does. Erasing needs it (API-36).
    company_id: Mapped[uuid.UUID | None] = _ref("companies.id")
    from_name: Mapped[str] = _words()
    reply_to: Mapped[str] = _words()
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()


class Export(Base):
    """Everything of a company as a ZIP. The row is the job: a worker makes it."""

    __tablename__ = "exports"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'ready', 'failed')", name="exports_status_check"
        ),
        CheckConstraint("size_bytes > 0", name="exports_size_bytes_check"),
        Index(
            "exports_one_running",
            "company_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    company_id: Mapped[uuid.UUID] = _ref("companies.id", nullable=False)
    requested_by: Mapped[uuid.UUID | None] = _ref("users.id", "SET NULL")
    status: Mapped[str] = _words("queued")
    attempts: Mapped[int] = _count()
    run_after: Mapped[datetime] = _now()
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    expires_at: Mapped[datetime | None] = _time()
    created_at: Mapped[datetime] = _now()


class FileDeletion(Base):
    """Files, or a folder, of something that was erased. Gone when the files are."""

    __tablename__ = "file_deletions"

    storage_key: Mapped[str] = mapped_column(Text, primary_key=True)
    run_after: Mapped[datetime] = _now()
    created_at: Mapped[datetime] = _now()


class AuditEntry(Base):
    """Something important that somebody did. Rows are only added. Never put a password, a
    key or a private link in here."""

    __tablename__ = "audit_log"
    __table_args__ = (Index("audit_log_company", "company_id", text("created_at DESC")),)

    id: Mapped[int] = _number()
    company_id: Mapped[uuid.UUID | None] = _ref("companies.id", "SET NULL")
    actor: Mapped[str] = mapped_column(Text, nullable=False)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    target: Mapped[str] = _words()
    detail: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'")
    )
    created_at: Mapped[datetime] = _now()
