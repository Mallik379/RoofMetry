"""SQLAlchemy models. They match the Alembic migrations exactly."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import DOUBLE_PRECISION, JSONB, TIMESTAMP, UUID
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
    """The one image of a project that is measured (the working image)."""

    __tablename__ = "images"
    __table_args__ = (
        UniqueConstraint("project_id", name="images_project_id_key"),
        UniqueConstraint("storage_key", name="images_storage_key_key"),
        CheckConstraint("source_kind IN ('drawing', 'photo')", name="images_source_kind_check"),
        CheckConstraint("page >= 1", name="images_page_check"),
        CheckConstraint("page_count >= page", name="images_page_count_check"),
        CheckConstraint("width_px > 0", name="images_width_px_check"),
        CheckConstraint("height_px > 0", name="images_height_px_check"),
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
        CheckConstraint("version >= 1", name="measurements_version_check"),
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
    engine_version: Mapped[str] = mapped_column(Text, nullable=False)
    outline: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    plan_area_m2: Mapped[float] = mapped_column(DOUBLE_PRECISION, nullable=False)
    area_m2: Mapped[float] = mapped_column(DOUBLE_PRECISION, nullable=False)
    # The part of all edge length that was marked as estimated, from 0 to 1.
    estimated_share: Mapped[float] = mapped_column(DOUBLE_PRECISION, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )
