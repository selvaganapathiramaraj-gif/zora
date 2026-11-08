import uuid
from datetime import datetime, timezone

import httpx
import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.db.models import (
    EMBEDDING_DIMENSION,
    Base,
    Document,
    DocumentChunk,
    IngestionRun,
    Product,
    Source,
)
from app.ingestion.embed import embed_chunks
from app.retrieval.embeddings import EmbeddingError, OllamaEmbedder
from app.retrieval import search as search_module
from app.retrieval.search import UncalibratedModelError, has_good_evidence, search

TOPICS = ("approval", "vendor", "invoice", "stock")


class TopicEmbedder:
    """Deterministic fake: each topic word owns one vector dimension."""

    def __init__(self, model="fake-model", fail_after=None):
        self.model = model
        self.fail_after = fail_after
        self.calls = 0
        self.texts: list[str] = []

    def embed(self, texts):
        self.calls += 1
        if self.fail_after is not None and self.calls > self.fail_after:
            raise EmbeddingError("service unavailable")
        self.texts.extend(texts)
        vectors = []
        for value in texts:
            vector = [0.0] * EMBEDDING_DIMENSION
            for index, topic in enumerate(TOPICS):
                vector[index] = float(value.lower().count(topic))
            vector[-1] = 0.01
            vectors.append(vector)
        return vectors


@pytest.fixture(autouse=True)
def clean_tables(engine):
    def truncate():
        names = ", ".join(table.name for table in Base.metadata.sorted_tables)
        with engine.begin() as connection:
            connection.execute(text(f"TRUNCATE {names} CASCADE"))

    truncate()
    yield
    truncate()


def add_page(engine, product, contents, approved=True, is_current=True, region="IN"):
    with Session(engine) as session, session.begin():
        record = session.scalar(select(Product).filter_by(name=product))
        if record is None:
            record = Product(name=product)
            session.add(record)
            session.flush()
        source = Source(
            url=f"https://www.zoho.com/in/{uuid.uuid4()}/",
            title=f"{product} page",
            source_type="help_doc",
            product_id=record.id,
            approved=approved,
        )
        session.add(source)
        session.flush()
        document = Document(
            source_id=source.id,
            content_hash=uuid.uuid4().hex,
            raw_path="raw.html",
            status="processed",
            is_current=is_current,
            retrieved_at=datetime.now(timezone.utc),
        )
        session.add(document)
        session.flush()
        for index, content in enumerate(contents):
            session.add(
                DocumentChunk(
                    document_id=document.id,
                    chunk_index=index,
                    heading_path=content.split("\n")[0],
                    content=content,
                    token_count=10,
                    product_id=record.id,
                    region=region,
                    document_type="help_doc",
                )
            )
        return source.url


def find(engine, embedder, question, **options):
    with Session(engine) as session:
        return search(session, embedder, question, **options)


def chunk_count(engine, **filters):
    with Session(engine) as session:
        return session.scalar(select(func.count()).select_from(DocumentChunk).filter_by(**filters))


# Embedding


def test_embedding_fills_every_chunk_with_document_prefix(engine):
    add_page(engine, "Zoho Books", ["approval steps", "vendor list", "invoice layout"])
    embedder = TopicEmbedder()

    result = embed_chunks(engine, embedder, batch_size=2)

    assert result.status == "succeeded"
    assert result.counts == {"embedded": 3, "batches": 2, "remaining": 0}
    assert chunk_count(engine, embedding_model="fake-model") == 3
    assert all(value.startswith("search_document: ") for value in embedder.texts)


def test_embedding_rerun_does_nothing(engine):
    add_page(engine, "Zoho Books", ["approval steps"])
    embed_chunks(engine, TopicEmbedder())
    embedder = TopicEmbedder()
    assert embed_chunks(engine, embedder).counts["embedded"] == 0
    assert embedder.calls == 0


def test_changing_model_re_embeds_everything(engine):
    add_page(engine, "Zoho Books", ["approval steps", "vendor list"])
    embed_chunks(engine, TopicEmbedder())
    result = embed_chunks(engine, TopicEmbedder(model="new-model"))
    assert result.counts["embedded"] == 2
    assert chunk_count(engine, embedding_model="new-model") == 2


def test_embedding_failure_is_recorded_and_keeps_finished_batches(engine):
    add_page(engine, "Zoho Books", ["approval", "vendor", "invoice"])

    result = embed_chunks(engine, TopicEmbedder(fail_after=1), batch_size=2)

    assert result.status == "failed" and "unavailable" in result.errors[0]
    assert result.counts["embedded"] == 2 and result.counts["remaining"] == 1
    with Session(engine) as session:
        run = session.scalar(select(IngestionRun))
    assert run.status == "failed" and run.counts["remaining"] == 1


def test_ollama_embedder_rejects_wrong_dimension():
    def handler(request):
        return httpx.Response(200, json={"embeddings": [[0.1, 0.2]]})

    embedder = OllamaEmbedder("http://ollama.test", "m", httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(EmbeddingError, match="dimensions"):
        embedder.embed(["x"])


def test_ollama_embedder_reports_service_errors_and_asks_not_to_truncate():
    seen = {}

    def handler(request):
        seen["body"] = request.read()
        return httpx.Response(500)

    embedder = OllamaEmbedder("http://ollama.test", "m", httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(EmbeddingError, match="failed"):
        embedder.embed(["x"])
    assert b'"truncate":false' in seen["body"].replace(b" ", b"")


# Search


@pytest.fixture
def library(engine):
    urls = {
        "books_approval": add_page(engine, "Zoho Books", ["Approvals\nSet up approval for sales orders"]),
        "books_stock": add_page(engine, "Zoho Books", ["Items\nTrack stock in warehouses"]),
        "proc_vendor": add_page(engine, "Zoho Procurement", ["Vendors\nOnboard a new vendor"]),
        "proc_approval": add_page(
            engine, "Zoho Procurement", ["Requests\nPurchase request approval by managers"]
        ),
    }
    embed_chunks(engine, TopicEmbedder())
    return urls


def test_search_ranks_the_relevant_chunk_first(engine, library):
    results = find(engine, TopicEmbedder(), "how do vendors get onboarded")
    assert results[0].url == library["proc_vendor"]
    assert results[0].product == "Zoho Procurement"


def test_query_uses_query_prefix(engine, library):
    embedder = TopicEmbedder()
    find(engine, embedder, "vendor")
    assert embedder.texts == ["search_query: vendor"]


def test_product_filter_excludes_other_products(engine, library):
    results = find(engine, TopicEmbedder(), "approval", product="Zoho Books")
    assert results and {result.product for result in results} == {"Zoho Books"}


def test_keyword_mode_matches_any_meaningful_word(engine, library):
    results = find(engine, TopicEmbedder(), "where can I track my warehouses", mode="keyword")
    assert [result.url for result in results] == [library["books_stock"]]
    assert results[0].vector_rank is None and results[0].keyword_rank == 1


def test_keyword_mode_with_only_stopwords_returns_nothing(engine, library):
    assert find(engine, TopicEmbedder(), "how do I do it", mode="keyword") == []


def test_hybrid_reports_both_ranks(engine, library):
    result = find(engine, TopicEmbedder(), "vendor onboard")[0]
    assert result.vector_rank == 1 and result.keyword_rank == 1


def test_hybrid_score_applies_each_weight_to_its_rank(engine, library):
    results = find(engine, TopicEmbedder(), "vendor approval stock", k=10, vector_weight=1.0, keyword_weight=0.25)
    for result in results:
        expected = sum(
            weight / (60 + rank)
            for rank, weight in ((result.vector_rank, 1.0), (result.keyword_rank, 0.25))
            if rank is not None
        )
        assert result.score == pytest.approx(expected)


def test_zero_keyword_weight_follows_vector_order(engine, library):
    results = find(engine, TopicEmbedder(), "vendor onboard", k=10, keyword_weight=0.0)
    ranked = [result.vector_rank for result in results if result.vector_rank is not None]
    assert ranked == sorted(ranked)


def test_negative_weight_is_rejected(engine, library):
    with pytest.raises(ValueError, match="negative"):
        find(engine, TopicEmbedder(), "vendor", keyword_weight=-1)


def test_results_carry_meaning_similarity_except_in_keyword_mode(engine, library):
    hybrid = find(engine, TopicEmbedder(), "vendor")
    assert hybrid[0].similarity == pytest.approx(1.0, abs=0.01)
    assert all(0 <= r.similarity <= 1 for r in hybrid)
    assert all(r.similarity is None for r in find(engine, TopicEmbedder(), "vendor", mode="keyword"))


def test_good_evidence_needs_a_close_enough_best_match(engine, library, monkeypatch):
    monkeypatch.setitem(search_module.MIN_SIMILARITY, "fake-model", 0.9)
    assert has_good_evidence(find(engine, TopicEmbedder(), "vendor"), "fake-model")
    unrelated = find(engine, TopicEmbedder(), "weather tomorrow")
    assert unrelated and not has_good_evidence(unrelated, "fake-model")


def test_keyword_only_or_empty_results_are_never_good_evidence(engine, library, monkeypatch):
    monkeypatch.setitem(search_module.MIN_SIMILARITY, "fake-model", 0.1)
    assert not has_good_evidence(find(engine, TopicEmbedder(), "vendor", mode="keyword"), "fake-model")
    assert not has_good_evidence([], "fake-model")


def test_uncalibrated_model_is_refused(engine, library):
    with pytest.raises(UncalibratedModelError):
        has_good_evidence(find(engine, TopicEmbedder(), "vendor"), "fake-model")


def test_k_limits_results(engine, library):
    assert len(find(engine, TopicEmbedder(), "approval vendor stock", k=2)) == 2


def test_retired_old_and_other_region_chunks_are_never_returned(engine, library):
    add_page(engine, "Zoho Books", ["Retired\nvendor vendor vendor"], approved=False)
    add_page(engine, "Zoho Books", ["Old version\nvendor vendor vendor"], is_current=False)
    add_page(engine, "Zoho Books", ["Other region\nvendor vendor vendor"], region="US")
    embed_chunks(engine, TopicEmbedder())

    results = find(engine, TopicEmbedder(), "vendor", k=10)

    assert {result.heading_path for result in results}.isdisjoint({"Retired", "Old version", "Other region"})


def test_chunks_from_another_model_are_not_compared(engine, library):
    results = find(engine, TopicEmbedder(model="other-model"), "vendor", mode="vector")
    assert results == []


def test_chunk_without_embedding_is_still_found_by_keyword(engine, library):
    with Session(engine) as session, session.begin():
        session.execute(update(DocumentChunk).values(embedding=None, embedding_model=None))
    results = find(engine, TopicEmbedder(), "vendor")
    assert results[0].url == library["proc_vendor"] and results[0].vector_rank is None


def test_blank_question_returns_nothing(engine, library):
    embedder = TopicEmbedder()
    assert find(engine, embedder, "   ") == [] and embedder.calls == 0


def test_unknown_mode_is_rejected(engine, library):
    with pytest.raises(ValueError):
        find(engine, TopicEmbedder(), "vendor", mode="magic")


def test_one_page_cannot_fill_every_result(engine):
    long_page = add_page(engine, "Zoho Books", [f"Part {n}\nvendor vendor details" for n in range(5)])
    short_page = add_page(engine, "Zoho Books", ["Short\nvendor"])
    embed_chunks(engine, TopicEmbedder())

    results = find(engine, TopicEmbedder(), "vendor", k=3)

    assert [result.url for result in results].count(long_page) == 2
    assert short_page in {result.url for result in results}
