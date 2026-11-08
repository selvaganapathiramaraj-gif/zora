import json
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.agent import observe
from app.agent.extract import ExtractionError
from app.db.models import EMBEDDING_DIMENSION, AgentRun, Base, Feature, Plan, PlanFeature, Product, Source
from app.retrieval import search as search_module
from app.web import stats
from app.web.main import create_app

SECRET = "Kalyani Fabrics"
NOTES = f"{SECRET}: managers must approve every sales order. We have 12 users."


class FakeLLM:
    model = "fake-llm"

    def __init__(self, response):
        self.response = response

    def complete_json(self, system, user, schema):
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class FlatEmbedder:
    model = "fake-model"

    def embed(self, texts):
        return [[1.0] + [0.0] * (EMBEDDING_DIMENSION - 1) for _ in texts]


RESPONSE = {
    "requirements": [
        {"text": "Managers approve sales orders", "quote": "managers must approve every sales order",
         "kind": "explicit", "mandatory": True, "quantity": None, "quantity_unit": None,
         "features": [{"product": "Zoho Books", "feature": "Approvals"}]},
        {"text": "Twelve users", "quote": "We have 12 users", "kind": "explicit", "mandatory": False,
         "quantity": 12, "quantity_unit": "users", "features": [{"product": "Zoho Books", "feature": "Users"}]},
        {"text": "A dashboard", "quote": "invented quote", "kind": "explicit", "mandatory": False,
         "quantity": None, "quantity_unit": None, "features": []},
    ],
    "unknowns": [f"Does {SECRET} export?"],
    "questions": [{"question": f"How many branches does {SECRET} have?", "why": "Plan limits."}],
}


@pytest.fixture(autouse=True)
def clean_tables(engine, monkeypatch):
    monkeypatch.setitem(search_module.MIN_SIMILARITY, "fake-model", 0.5)

    def truncate():
        names = ", ".join(table.name for table in Base.metadata.sorted_tables)
        with engine.begin() as connection:
            connection.execute(text(f"TRUNCATE {names} CASCADE"))

    truncate()
    yield
    truncate()


@pytest.fixture
def facts(engine):
    """Invented test plans, never real Zoho facts."""
    with Session(engine) as session, session.begin():
        product = Product(name="Zoho Books")
        session.add(product)
        session.flush()
        source = Source(url="https://www.zoho.com/in/test-plans", source_type="plan_comparison",
                        product_id=product.id, approved=True)
        plan = Plan(product_id=product.id, name="Test Plan 1", plan_order=1)
        session.add_all([source, plan])
        session.flush()
        for name, availability, limit in (("Approvals", "included", None), ("Users", "limited", 20)):
            feature = Feature(product_id=product.id, name=name)
            session.add(feature)
            session.flush()
            session.add(PlanFeature(plan_id=plan.id, feature_id=feature.id, availability=availability,
                                    limit_value=limit, limit_unit="users" if limit else None,
                                    source_id=source.id, verified_at=date(2026, 11, 1)))


def runs(engine):
    with Session(engine) as session:
        return session.scalars(select(AgentRun).order_by(AgentRun.created_at)).all()


def stored_text(record) -> str:
    return json.dumps({c.name: getattr(record, c.name) for c in AgentRun.__table__.columns}, default=str)


def test_successful_draft_is_recorded_with_counts_and_codes(engine, facts):
    assessment = observe.run_and_record(engine, FakeLLM(RESPONSE), FlatEmbedder(), NOTES)
    [record] = runs(engine)

    assert assessment.extraction.requirements[0].text == "Managers approve sales orders"
    assert record.status == "succeeded" and record.failed_step is None
    assert record.counts["requirements"] == 3 and record.counts["mapped"] == 2 and record.counts["unmapped"] == 1
    assert record.counts["mandatory"] == 2  # the stated 12 users became a hard limit
    # stale_help_pages: the test database has never fetched help pages.
    assert record.notices == {"quote_not_found": 1, "quantity_made_mandatory": 1, "stale_help_pages": 1}
    assert record.results == [{"product": "Zoho Books", "recommended": "Test Plan 1", "outcome": "pass",
                               "plans_checked": 1, "unverified_checks": 0}]
    assert record.plan_facts == 2 and record.llm_model == "fake-llm" and record.notes_chars == len(NOTES)
    assert set(record.timings) == {"extract", "eligibility", "evidence"}


def test_a_dropped_count_puts_a_caution_under_the_recommendation(engine, facts):
    from app.agent import report

    response = dict(RESPONSE, requirements=RESPONSE["requirements"][:1])  # the model drops "12 users"
    assessment = observe.run_and_record(engine, FakeLLM(response), FlatEmbedder(), NOTES)
    text = report.render(assessment)
    assert "The notes mention 12 users" in text
    assert text.index("**Caution:**") < text.index("## Requirements")


def test_the_record_holds_no_client_text(engine, facts):
    observe.run_and_record(engine, FakeLLM(RESPONSE), FlatEmbedder(), NOTES)
    stored = stored_text(runs(engine)[0])
    for client_text in (SECRET, "managers must approve", "Managers approve sales orders", "Twelve users",
                        "branches", "export"):
        assert client_text not in stored


def test_failed_draft_is_recorded_with_its_step_and_still_raises(engine, facts):
    with pytest.raises(ExtractionError):
        observe.run_and_record(engine, FakeLLM({"requirements": "bad"}), FlatEmbedder(), NOTES)
    [record] = runs(engine)
    assert record.status == "failed" and record.failed_step == "extract" and record.error_kind == "ExtractionError"
    assert SECRET not in stored_text(record)


def test_a_recording_failure_never_breaks_the_draft(caplog):
    broken = create_engine("postgresql+psycopg://nobody@127.0.0.1:1/none", connect_args={"connect_timeout": 1})
    record = AgentRun(status="succeeded", notes_fingerprint="x", notes_chars=1, duration_seconds=1,
                      llm_model="m", embedding_model="e")
    observe._save(broken, record)  # must not raise
    assert "could not record agent run" in caplog.text


def test_stats_summarise_runs_without_client_text(engine, facts):
    observe.run_and_record(engine, FakeLLM(RESPONSE), FlatEmbedder(), NOTES)
    with pytest.raises(ExtractionError):
        observe.run_and_record(engine, FakeLLM(ExtractionError("down")), FlatEmbedder(), NOTES)

    data = stats.collect(engine)
    page = stats.render(data)

    assert data["count"] == 2 and data["failed"] == 1 and data["failed_steps"] == {"extract": 1}
    assert data["unmapped_share"] == pytest.approx(1 / 3)
    assert data["recommendations"] == {"Zoho Books: Test Plan 1": 1}
    assert "Quote not found in notes" in page and "Failed at extract" in page
    assert SECRET not in page


def test_stats_page_with_no_runs(engine):
    page = stats.render(stats.collect(engine))
    assert "No drafts yet." in page and "None yet." in page


def test_stats_and_health_routes(engine):
    healthy = TestClient(create_app(lambda notes: "", checks=lambda: {"database": True, "ollama": True}, engine=engine))
    assert healthy.get("/stats").status_code == 200 and "How the agent is doing" in healthy.get("/stats").text
    assert healthy.get("/health").json() == {"status": "ok", "database": True, "ollama": True}

    broken = TestClient(create_app(lambda notes: "", checks=lambda: {"database": True, "ollama": False}, engine=engine))
    response = broken.get("/health")
    assert response.status_code == 503 and response.json()["status"] == "degraded"
