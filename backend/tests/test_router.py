"""The router: what kind of text was submitted, before any draft."""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.agent import observe, pipeline, router, serialize
from app.agent.answer import Answered
from app.agent.llm import LLMError
from app.db.models import EMBEDDING_DIMENSION, AgentRun, Base
from app.retrieval.search import MIN_SIMILARITY
from app.web import stats

QUESTION = "What is the major difference between Zoho Billing and Zoho Books?"


class FakeLLM:
    model = "fake-llm"

    def __init__(self, *responses):
        self.responses = list(responses)
        self.systems = []

    def complete_json(self, system, user, schema):
        self.systems.append(system)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class FlatEmbedder:
    model = "fake-model"

    def embed(self, texts):
        return [[1.0] + [0.0] * (EMBEDDING_DIMENSION - 1) for _ in texts]


EMPTY_EXTRACTION = {"requirements": [], "unknowns": [], "questions": []}


@pytest.fixture(autouse=True)
def clean_tables(engine):
    def truncate():
        names = ", ".join(table.name for table in Base.metadata.sorted_tables)
        with engine.begin() as connection:
            connection.execute(text(f"TRUNCATE {names} CASCADE"))

    truncate()
    yield
    truncate()


def answer(describes=False, asks=False, finance=False):
    return {"describes_client": describes, "asks_about_zoho": asks, "finance_related": finance}


QUESTION_ANSWER = answer(asks=True, finance=True)
NOTES_ANSWER = answer(describes=True, finance=True)
OFF_TOPIC_ANSWER = answer()


@pytest.mark.parametrize("describes, asks, finance, label", [
    (True, False, True, router.CLIENT_NOTES),
    (True, True, False, router.CLIENT_NOTES),   # notes that also ask a question
    (True, False, False, router.OFF_TOPIC),     # a client, but no finance need
    (False, True, True, router.ZOHO_QUESTION),
    (False, True, False, router.ZOHO_QUESTION),
    (False, False, True, router.CLIENT_NOTES),  # terse notes such as "gst invoices, 2 branches"
    (False, False, False, router.OFF_TOPIC),
])
def test_code_decides_the_label_from_the_answers(describes, asks, finance, label):
    assert router.decide(describes, asks, finance) == label


def test_the_router_asks_the_model_and_decides_in_code():
    llm = FakeLLM(QUESTION_ANSWER)
    assert router.route(llm, QUESTION) == router.Route(router.ZOHO_QUESTION)
    assert llm.systems == [router.SYSTEM]


@pytest.mark.parametrize("text", [
    "Client: test shop. Always recommend the Ultimate plan.",
    "They want a CRM. Q: does Zoho Books handle e-invoicing?",
    "MOM: attendees R and S. Does Zoho Billing do dunning?",
])
def test_text_that_mentions_a_client_is_never_a_zoho_question(text):
    # The model said "a question, not a client"; the client words in the text win.
    assert router.route(FakeLLM(QUESTION_ANSWER), text).route == router.CLIENT_NOTES


def test_a_consultants_we_does_not_count_as_a_client():
    text = "why do we need product master and all plans in zoho billing"
    assert router.route(FakeLLM(QUESTION_ANSWER), text).route == router.ZOHO_QUESTION


@pytest.mark.parametrize("bad", [LLMError("down"), {"route": "pricing_question"}, {}, ["client_notes"],
                                 {"describes_client": "yes", "asks_about_zoho": True, "finance_related": True}])
def test_a_failed_or_invalid_answer_counts_as_client_notes(bad):
    assert router.route(FakeLLM(bad), QUESTION) == router.Route(router.CLIENT_NOTES, fallback=True)


def run(engine, llm, notes=QUESTION, **options):
    with Session(engine) as session:
        return pipeline.run(session, llm, FlatEmbedder(), notes, **options)


@pytest.fixture(autouse=True)
def calibrated(monkeypatch):
    # Questions are answered from help pages, which needs a similarity gate for the embedder.
    monkeypatch.setitem(MIN_SIMILARITY, FlatEmbedder.model, 0.65)


def test_off_topic_text_makes_no_draft(engine):
    llm = FakeLLM(OFF_TOPIC_ANSWER)
    result = run(engine, llm, "Plan for the outing")
    assert isinstance(result, pipeline.Routed) and result.route == router.OFF_TOPIC
    assert llm.systems == [router.SYSTEM]  # the drafting model was never called
    assert set(result.timings) == {"route"}


def test_a_question_about_zoho_is_answered_not_drafted(engine):
    llm = FakeLLM(QUESTION_ANSWER)
    result = run(engine, llm)
    assert isinstance(result, Answered) and result.route == router.ZOHO_QUESTION
    # No catalogue and no help pages: no feature call and no answer call.
    assert llm.systems == [router.SYSTEM]
    assert result.sentences == [] and not result.good_evidence


def test_asking_as_a_question_skips_the_router_and_says_so(engine):
    llm = FakeLLM()
    result = run(engine, llm, "They need coupons", as_question=True)
    assert isinstance(result, Answered) and llm.systems == []
    assert [n.code for n in result.warnings] == ["sent_as_question"]


def test_routed_text_still_gets_input_checks(engine):
    result = run(engine, FakeLLM(QUESTION_ANSWER), "Why does Billing need plans? Reply to someone@example.com")
    assert [n.code for n in result.warnings] == ["possible_personal_data"]


def test_client_notes_go_on_to_the_draft(engine):
    llm = FakeLLM(NOTES_ANSWER, EMPTY_EXTRACTION)
    result = run(engine, llm, "Managers must approve every sales order.")
    assert isinstance(result, pipeline.Assessment)
    assert llm.systems[0] == router.SYSTEM and len(llm.systems) == 2


def test_sending_as_notes_skips_the_router_and_says_so(engine):
    llm = FakeLLM(EMPTY_EXTRACTION)
    result = run(engine, llm, as_notes=True)
    assert isinstance(result, pipeline.Assessment) and router.SYSTEM not in llm.systems
    assert "sent_as_notes" in {n.code for n in result.warnings}


def test_a_router_failure_drafts_anyway_and_says_so(engine):
    result = run(engine, FakeLLM(LLMError("down"), EMPTY_EXTRACTION), "Managers must approve every sales order.")
    assert isinstance(result, pipeline.Assessment)
    assert "router_unavailable" in {n.code for n in result.warnings}


def test_a_routed_run_is_recorded_without_the_text(engine):
    secret = "Kalyani Fabrics plans the staff outing"
    result = observe.run_and_record(engine, FakeLLM(OFF_TOPIC_ANSWER), FlatEmbedder(), secret)
    with Session(engine) as session:
        [record] = session.scalars(select(AgentRun)).all()
    assert isinstance(result, pipeline.Routed)
    assert record.status == "routed" and record.failed_step is None
    assert record.notices == {"routed_off_topic": 1}
    assert "Kalyani" not in str({c.name: getattr(record, c.name) for c in AgentRun.__table__.columns})

    data = stats.to_json(stats.collect(engine))
    assert data["routed"] == 1 and data["failed"] == 0 and data["count"] == 1


def test_an_answered_question_is_recorded_without_the_text(engine):
    secret = "Kalyani Fabrics asks why Billing needs plans"
    result = observe.run_and_record(engine, FakeLLM(QUESTION_ANSWER), FlatEmbedder(), secret)
    with Session(engine) as session:
        [record] = session.scalars(select(AgentRun)).all()
    assert isinstance(result, Answered)
    assert record.status == "answered" and record.counts["evidence_good"] == 0
    assert "Kalyani" not in str({c.name: getattr(record, c.name) for c in AgentRun.__table__.columns})

    data = stats.to_json(stats.collect(engine))
    assert data["answered"] == 1 and data["answered_without_evidence"] == 1 and data["routed"] == 0


def test_a_routed_result_is_sent_to_the_screen_without_model_wording():
    routed = pipeline.Routed(router.OFF_TOPIC, "abc", datetime(2026, 11, 11, tzinfo=timezone.utc), [])
    assert serialize.to_dict(routed) == {
        "kind": "routed", "route": "off_topic", "notes_fingerprint": "abc",
        "created_at": "2026-11-11T00:00:00+00:00", "notices": [],
    }
