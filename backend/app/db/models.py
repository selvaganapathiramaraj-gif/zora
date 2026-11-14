"""Catalogue and ingestion schema.

`plan_features` is the authority for eligibility. `document_chunks` only
supplies evidence and must never decide whether a plan supports a feature.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Set by the embedding model; changing it requires re-embedding every chunk.
EMBEDDING_DIMENSION = 768

AVAILABILITY_VALUES = (
    "included",
    "limited",
    "available_as_addon",
    "not_included",
    "requires_integration",
    "requires_custom_development",
    "unknown",
    "not_applicable",
)
SOURCE_TYPES = ("plan_comparison", "pricing", "help_doc", "feature_page", "api_doc")
DOCUMENT_STATUSES = ("pending", "processed", "failed")
RUN_TYPES = ("plan_facts", "documents", "embeddings")
RUN_STATUSES = ("running", "succeeded", "failed")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({quoted})"


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


def _region() -> Mapped[str]:
    return mapped_column(Text, nullable=False, server_default="IN")


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class Product(Base):
    __tablename__ = "products"

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    category: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    official_url: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class Plan(Base):
    __tablename__ = "plans"
    __table_args__ = (
        UniqueConstraint("product_id", "name", "region", name="uq_plans_product_name_region"),
        UniqueConstraint(
            "product_id", "plan_order", "region", name="uq_plans_product_order_region"
        ),
        CheckConstraint("plan_order > 0", name="plan_order_positive"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    # Lower is a lower tier; used to suggest the lowest suitable plan.
    plan_order: Mapped[int] = mapped_column(Integer, nullable=False)
    region: Mapped[str] = _region()
    created_at: Mapped[datetime] = _created_at()


class Feature(Base):
    __tablename__ = "features"
    __table_args__ = (
        UniqueConstraint("product_id", "name", name="uq_features_product_name"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class Source(Base):
    __tablename__ = "sources"
    __table_args__ = (
        CheckConstraint(_in_list("source_type", SOURCE_TYPES), name="source_type_valid"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    url: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    title: Mapped[str | None] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    product_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("products.id"))
    region: Mapped[str] = _region()
    approved: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = _created_at()


class PlanFeature(Base):
    __tablename__ = "plan_features"
    __table_args__ = (
        UniqueConstraint(
            "plan_id", "feature_id", "region", name="uq_plan_features_plan_feature_region"
        ),
        CheckConstraint(_in_list("availability", AVAILABILITY_VALUES), name="availability_valid"),
        CheckConstraint(
            "(limit_value IS NULL) = (limit_unit IS NULL)", name="limit_value_has_unit"
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plans.id"), nullable=False)
    feature_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("features.id"), nullable=False)
    availability: Mapped[str] = mapped_column(Text, nullable=False)
    limit_value: Mapped[Decimal | None] = mapped_column(Numeric)
    limit_unit: Mapped[str | None] = mapped_column(Text)
    region: Mapped[str] = _region()
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"), nullable=False)
    verified_at: Mapped[date] = mapped_column(Date, nullable=False)
    # Set when a source changes; the fact stays but must be re-verified.
    needs_review: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()


class IngestionRun(Base):
    __tablename__ = "ingestion_runs"
    __table_args__ = (
        CheckConstraint(_in_list("run_type", RUN_TYPES), name="run_type_valid"),
        CheckConstraint(_in_list("status", RUN_STATUSES), name="status_valid"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_type: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="running")
    counts: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = _created_at()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("source_id", "content_hash", name="uq_documents_source_hash"),
        CheckConstraint(_in_list("status", DOCUMENT_STATUSES), name="status_valid"),
        CheckConstraint("status <> 'failed' OR error IS NOT NULL", name="failed_has_error"),
        Index(
            "uq_documents_one_current_per_source",
            "source_id",
            unique=True,
            postgresql_where=text("is_current"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"), nullable=False)
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ingestion_runs.id"))
    content_hash: Mapped[str] = mapped_column(Text, nullable=False)
    raw_path: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    is_current: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    error: Mapped[str | None] = mapped_column(Text)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = _created_at()


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_document_chunks_document_index"),
        CheckConstraint(
            "embedding IS NULL OR embedding_model IS NOT NULL",
            name="embedding_has_model",
        ),
        Index(
            "ix_document_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_document_chunks_search_vector", "search_vector", postgresql_using="gin"),
        Index("ix_document_chunks_filters", "product_id", "region", "document_type"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    heading_path: Mapped[str | None] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"), nullable=False)
    plan_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("plans.id"))
    region: Mapped[str] = _region()
    document_type: Mapped[str] = mapped_column(Text, nullable=False)
    embedding = mapped_column(Vector(EMBEDDING_DIMENSION))
    embedding_model: Mapped[str | None] = mapped_column(Text)
    search_vector = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', content)", persisted=True)
    )
    created_at: Mapped[datetime] = _created_at()


AGENT_RUN_STATUSES = ("succeeded", "routed", "answered", "failed")


class AgentRun(Base):
    """One draft recommendation, for observability.

    Holds counts, timings, versions and outcomes only. Never the client notes
    or the requirement wording, which are commercially sensitive.
    """

    __tablename__ = "agent_runs"
    __table_args__ = (
        CheckConstraint(_in_list("status", AGENT_RUN_STATUSES), name="status_valid"),
        CheckConstraint("status <> 'failed' OR failed_step IS NOT NULL", name="failed_has_step"),
        Index("ix_agent_runs_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    created_at: Mapped[datetime] = _created_at()
    status: Mapped[str] = mapped_column(Text, nullable=False)
    failed_step: Mapped[str | None] = mapped_column(Text)
    # Exception class name only; messages can quote model output.
    error_kind: Mapped[str | None] = mapped_column(Text)
    # Who ran it. Kept when the user is later removed, so history stays complete.
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    notes_fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    notes_chars: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_seconds: Mapped[Decimal] = mapped_column(Numeric, nullable=False)
    timings: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    llm_model: Mapped[str] = mapped_column(Text, nullable=False)
    embedding_model: Mapped[str] = mapped_column(Text, nullable=False)
    plan_facts: Mapped[int | None] = mapped_column(Integer)
    plan_facts_needing_review: Mapped[int | None] = mapped_column(Integer)
    latest_verified_at: Mapped[date | None] = mapped_column(Date)
    counts: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    # Guardrail and warning codes that fired, with how often: {"quote_not_found": 2}.
    notices: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    # Per product: recommended plan and outcome. Plan names are catalogue data, not client data.
    results: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))


class User(Base):
    """A consultant who can sign in. Accounts are created from the command line only."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = _uuid_pk()
    username: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    # argon2 hash; the password itself is never stored.
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = _created_at()
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserSession(Base):
    """A signed-in browser. Only a hash of the cookie token is stored."""

    __tablename__ = "user_sessions"
    __table_args__ = (Index("ix_user_sessions_expires_at", "expires_at"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    created_at: Mapped[datetime] = _created_at()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
