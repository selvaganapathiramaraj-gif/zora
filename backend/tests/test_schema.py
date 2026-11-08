import uuid
from datetime import date

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    AVAILABILITY_VALUES,
    EMBEDDING_DIMENSION,
    Base,
    Document,
    DocumentChunk,
    Feature,
    Plan,
    PlanFeature,
    Product,
    Source,
)
from tests.conftest import alembic_config

@pytest.fixture
def session(engine):
    with engine.connect() as connection:
        transaction = connection.begin()
        with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
            yield session
        transaction.rollback()


@pytest.fixture
def catalogue(session):
    product = Product(name="Example Product")
    session.add(product)
    session.flush()
    plan = Plan(product_id=product.id, name="Example Plan", plan_order=1)
    feature = Feature(product_id=product.id, name="Example Feature")
    source = Source(
        url=f"https://example.test/{uuid.uuid4()}", source_type="plan_comparison", approved=True
    )
    session.add_all([plan, feature, source])
    session.flush()
    return product, plan, feature, source


def plan_feature(catalogue, **overrides) -> PlanFeature:
    _, plan, feature, source = catalogue
    values = {
        "plan_id": plan.id,
        "feature_id": feature.id,
        "availability": "included",
        "source_id": source.id,
        "verified_at": date(2026, 11, 2),
    }
    return PlanFeature(**(values | overrides))


def make_document(session, catalogue, **overrides) -> Document:
    _, _, _, source = catalogue
    values = {
        "source_id": source.id,
        "content_hash": uuid.uuid4().hex,
        "raw_path": "raw/example.html",
        "retrieved_at": date(2026, 11, 2),
    }
    document = Document(**(values | overrides))
    session.add(document)
    session.flush()
    return document


def make_chunk(document, catalogue, **overrides) -> DocumentChunk:
    product, _, _, _ = catalogue
    values = {
        "document_id": document.id,
        "chunk_index": 0,
        "content": "Example chunk",
        "token_count": 2,
        "product_id": product.id,
        "document_type": "help_doc",
    }
    return DocumentChunk(**(values | overrides))


def assert_rejected(session, record) -> None:
    with pytest.raises(IntegrityError):
        with session.begin_nested():
            session.add(record)
            session.flush()


def test_all_tables_and_vector_extension_exist(engine):
    assert set(Base.metadata.tables) <= set(inspect(engine).get_table_names())
    with engine.connect() as connection:
        version = connection.scalar(text("select extversion from pg_extension where extname='vector'"))
    assert version is not None


def test_migration_matches_models(engine):
    command.check(alembic_config())


@pytest.mark.parametrize("availability", AVAILABILITY_VALUES)
def test_every_availability_state_is_accepted(session, catalogue, availability):
    session.add(plan_feature(catalogue, availability=availability))
    session.flush()


def test_invalid_availability_is_rejected(session, catalogue):
    assert_rejected(session, plan_feature(catalogue, availability="yes"))


def test_plan_fact_requires_source_and_verification_date(session, catalogue):
    assert_rejected(session, plan_feature(catalogue, source_id=None))
    assert_rejected(session, plan_feature(catalogue, verified_at=None))


def test_duplicate_plan_fact_is_rejected(session, catalogue):
    session.add(plan_feature(catalogue))
    session.flush()
    assert_rejected(session, plan_feature(catalogue))


def test_limit_requires_unit(session, catalogue):
    assert_rejected(session, plan_feature(catalogue, availability="limited", limit_value=5))


def test_region_defaults_to_india(session, catalogue):
    record = plan_feature(catalogue)
    session.add(record)
    session.flush()
    session.refresh(record)
    assert record.region == "IN"


def test_plan_order_is_unique_within_a_product(session, catalogue):
    product, _, _, _ = catalogue
    assert_rejected(session, Plan(product_id=product.id, name="Other", plan_order=1))


def test_only_one_current_document_per_source(session, catalogue):
    make_document(session, catalogue, is_current=True)
    with pytest.raises(IntegrityError):
        with session.begin_nested():
            make_document(session, catalogue, is_current=True)


def test_failed_document_requires_error(session, catalogue):
    with pytest.raises(IntegrityError):
        with session.begin_nested():
            make_document(session, catalogue, status="failed")


def test_embedding_requires_model_name(session, catalogue):
    document = make_document(session, catalogue)
    chunk = make_chunk(document, catalogue, embedding=[0.1] * EMBEDDING_DIMENSION)
    assert_rejected(session, chunk)


def test_embedding_of_wrong_size_is_rejected(session, catalogue):
    document = make_document(session, catalogue)
    chunk = make_chunk(document, catalogue, embedding=[0.1] * 3, embedding_model="test")
    with pytest.raises(Exception, match="expected 768 dimensions"):
        with session.begin_nested():
            session.add(chunk)
            session.flush()


def test_vector_and_keyword_search_find_a_chunk(session, catalogue):
    document = make_document(session, catalogue)
    session.add(
        make_chunk(
            document,
            catalogue,
            content="Supports three way matching of invoices",
            embedding=[0.1] * EMBEDDING_DIMENSION,
            embedding_model="test",
        )
    )
    session.flush()
    keyword = session.scalar(
        text("select count(*) from document_chunks where search_vector @@ to_tsquery('english', 'invoice')")
    )
    nearest = session.scalar(
        text("select content from document_chunks order by embedding <=> cast(:v as vector) limit 1"),
        {"v": str([0.1] * EMBEDDING_DIMENSION)},
    )
    assert keyword == 1
    assert "matching" in nearest


def test_deleting_a_document_removes_its_chunks(session, catalogue):
    document = make_document(session, catalogue)
    session.add(make_chunk(document, catalogue))
    session.flush()
    session.execute(text("delete from documents where id = :id"), {"id": document.id})
    assert session.scalar(text("select count(*) from document_chunks")) == 0


def test_single_migration_head():
    assert len(ScriptDirectory.from_config(alembic_config()).get_heads()) == 1
