"""SQLAlchemy models. They match the Alembic migrations exactly."""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import BYTEA, DOUBLE_PRECISION, JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

DEFAULT_COMPANY_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")


class Base(DeclarativeBase):
    metadata = MetaData()


class Company(Base):
    __tablename__ = "companies"
    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 1 AND 120", name="companies_name_check"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )


class Project(Base):
    """One project is one roof."""

    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 1 AND 200", name="projects_name_check"),
        CheckConstraint("display_units IN ('ft', 'm')", name="projects_display_units_check"),
        CheckConstraint("status IN ('draft', 'confirmed')", name="projects_status_check"),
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
    """A person who signs in. Belongs to one company."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('owner', 'staff')", name="users_role_check"),
        # One account per email, whatever the capital letters.
        Index("users_email", func.lower(text("email")), unique=True),
        Index("users_company", "company_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE", name="users_company_id_fkey"),
        nullable=False,
    )
    email: Mapped[str] = mapped_column(Text, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )


class LoginSession(Base):
    """A signed-in browser. Only a hash of the login token is stored, never the token."""

    __tablename__ = "login_sessions"
    __table_args__ = (Index("login_sessions_user", "user_id"),)

    token_hash: Mapped[bytes] = mapped_column(BYTEA, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE", name="login_sessions_user_id_fkey"),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False)
