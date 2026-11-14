"""Answering a question about Zoho: plan facts by code, explanation only from cited extracts.

Invented test data, never real Zoho facts.
"""

from datetime import date, datetime, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.agent import answer, pipeline, serialize
from app.agent.answer import Sentence, check_sentences, claims_absence, mentions_feature, names_a_plan, pick_features
from app.agent.llm import LLMError
from app.db.models import EMBEDDING_DIMENSION, Base, Feature, Plan, PlanFeature, Product, Source
from app.retrieval.search import MIN_SIMILARITY, SearchResult

PLANS = {"Free", "Standard", "Professional", "Premium", "Elite", "Enterprise Edition"}


class FakeLLM:
    model = "fake-llm"

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def complete_json(self, system, user, schema):
        self.calls.append((system, user))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class FlatEmbedder:
    model = "fake-model"

    def embed(self, texts):
        return [[1.0] + [0.0] * (EMBEDDING_DIMENSION - 1) for _ in texts]


# ---- sentences the model writes ----

@pytest.mark.parametrize("sentence", [
    "Coupons are available in the Premium plan.",
    "Only higher plans offer coupons.",
    "The Standard plan includes coupons.",
    "Enterprise Edition supports prepaid billing.",
    "It costs ₹1,499 per month.",
])
def test_plan_and_price_claims_are_removed(sentence):
    kept, notices = check_sentences([Sentence(sentence, [1])], 2, PLANS)
    assert kept == [] and [n.code for n in notices] == ["answer_plan_or_price_removed"]


@pytest.mark.parametrize("sentence", [
    "GST is charged at the standard rate on the invoice.",
    "The customer portal is free of charge for your customers.",
    "Large enterprise customers can be grouped in price lists.",
    "You can create coupons with a fixed amount or a percentage discount.",
])
def test_ordinary_sentences_are_kept(sentence):
    kept, notices = check_sentences([Sentence(sentence, [1])], 2, PLANS)
    assert [s.text for s in kept] == [sentence] and notices == []


def test_distinctive_plan_names_count_only_when_capitalised():
    assert names_a_plan("Zoho Books Premium has budgets.", PLANS)
    assert not names_a_plan("Track premium paid on insurance policies.", PLANS)


@pytest.mark.parametrize("sentence, cites", [("Coupons give discounts.", []), ("Coupons give discounts.", [3]),
                                             ("  ", [1])])
def test_sentences_without_a_real_citation_are_removed(sentence, cites):
    kept, notices = check_sentences([Sentence(sentence, cites)], 2, PLANS)
    assert kept == [] and [n.code for n in notices] == ["answer_uncited_removed"]


def test_citations_outside_the_extracts_are_dropped_but_the_sentence_kept():
    kept, _ = check_sentences([Sentence("Coupons give discounts.", [2, 9, 2])], 2, PLANS)
    assert kept[0].sources == [2]


@pytest.mark.parametrize("sentence", [
    "Zoho Books does not have a feature to book hotel rooms.",
    "There is no such feature in Zoho Billing.",
    "The difference is not explained in the provided extracts.",
    "Prepaid billing is not supported.",
])
def test_claims_that_zoho_lacks_something_are_removed(sentence):
    assert claims_absence(sentence)
    kept, notices = check_sentences([Sentence(sentence, [1])], 2, PLANS)
    assert kept == [] and [n.code for n in notices] == ["answer_absence_removed"]


def test_ordinary_sentences_are_not_absence_claims():
    assert not claims_absence("Vendors can upload their own bills through the vendor portal.")
    assert not claims_absence("A coupon can be applied to plans and addons.")


# ---- which catalogue features the question is about ----

CATALOGUE = [("Zoho Billing", "Coupon management"), ("Zoho Billing", "Metered billing"),
             ("Zoho Books", "Timesheet and billing"), ("Zoho Books", "Budgeting")]


def test_a_feature_must_be_named_in_the_question():
    assert mentions_feature("Does Zoho Billing support coupons?", "Coupon management")
    assert mentions_feature("Can I set budgets?", "Budgeting")
    assert not mentions_feature("How do I book a hotel room in Zoho Books?", "Timesheet and billing")
    # "Billing" as a product name does not match every feature with billing in its name.
    assert not mentions_feature("Does Zoho Billing support coupons?", "Metered billing")


def test_picked_features_are_checked_by_code():
    llm = FakeLLM({"features": [
        {"product": "Zoho Billing", "feature": "Coupon management"},
        {"product": "Zoho Billing", "feature": "Coupon management"},  # duplicate
        {"product": "Zoho Books", "feature": "Budgeting"},  # another product than the one named
        {"product": "Zoho Billing", "feature": "Made up"},  # not in the catalogue
        {"product": "Zoho Billing", "feature": "Metered billing"},  # not asked about
    ]})
    assert pick_features(llm, "Does Zoho Billing support coupons and budgets?", CATALOGUE) == [
        ("Zoho Billing", "Coupon management")]


def test_a_failed_feature_call_means_no_features():
    assert pick_features(FakeLLM(LLMError("down")), "Coupons?", CATALOGUE) == []
    assert pick_features(FakeLLM(), "Coupons?", []) == []  # no catalogue: no call


def test_the_answer_prompt_carries_numbered_extracts():
    hit = SearchResult("Zoho Billing", "https://www.zoho.com/in/billing/help/coupons/", "Coupons", None,
                       "Create coupons for discounts.", 0.1, 1, 1, 0.8)
    llm = FakeLLM({"sentences": [{"text": "Coupons give discounts.", "sources": [1]}, {"bad": 1}]})
    assert answer.explain(llm, "Coupons?", [hit]) == [Sentence("Coupons give discounts.", [1])]
    assert "[1] Zoho Billing: Coupons" in llm.calls[0][1]


# ---- the whole question, against the database ----

@pytest.fixture(autouse=True)
def clean_tables(engine):
    def truncate():
        names = ", ".join(table.name for table in Base.metadata.sorted_tables)
        with engine.begin() as connection:
            connection.execute(text(f"TRUNCATE {names} CASCADE"))

    truncate()
    yield
    truncate()


@pytest.fixture(autouse=True)
def calibrated(monkeypatch):
    monkeypatch.setitem(MIN_SIMILARITY, FlatEmbedder.model, 0.65)


def add_coupon_facts(engine, verified=date(2026, 11, 1)):
    with Session(engine) as session, session.begin():
        product = Product(name="Zoho Billing")
        session.add(product)
        session.flush()
        source = Source(url="https://www.zoho.com/in/billing/test-plans", source_type="plan_comparison",
                        product_id=product.id, approved=True)
        feature = Feature(product_id=product.id, name="Coupon management")
        session.add_all([source, feature])
        session.flush()
        for order, (name, availability) in enumerate([("Test Plan 1", "not_included"), ("Test Plan 2", "included")], 1):
            plan = Plan(product_id=product.id, name=name, plan_order=order)
            session.add(plan)
            session.flush()
            session.add(PlanFeature(plan_id=plan.id, feature_id=feature.id, availability=availability,
                                    source_id=source.id, verified_at=verified))


def ask(engine, llm, question="Does Zoho Billing support coupons?", today=datetime(2026, 11, 14, tzinfo=timezone.utc)):
    with Session(engine) as session:
        return pipeline.run(session, llm, FlatEmbedder(), question, as_question=True, clock=lambda tz=None: today)


def test_plan_rows_come_from_verified_facts_lowest_plan_first(engine):
    add_coupon_facts(engine)
    llm = FakeLLM({"features": [{"product": "Zoho Billing", "feature": "Coupon management"}]})
    result = ask(engine, llm)
    [facts] = result.facts
    assert [(p.plan, p.availability) for p in facts.plans] == [("Test Plan 1", "not_included"),
                                                               ("Test Plan 2", "included")]
    assert facts.plans[1].source_url == "https://www.zoho.com/in/billing/test-plans"


def test_without_good_evidence_the_model_is_not_asked_to_answer(engine):
    add_coupon_facts(engine)
    llm = FakeLLM({"features": []})
    result = ask(engine, llm)
    assert len(llm.calls) == 1  # only the feature call; no help pages, so no answer call
    assert result.sentences == [] and result.sources == [] and not result.good_evidence


def test_old_plan_facts_are_flagged(engine):
    add_coupon_facts(engine, verified=date(2026, 1, 1))
    result = ask(engine, FakeLLM({"features": [{"product": "Zoho Billing", "feature": "Coupon management"}]}))
    assert "stale_plan_facts" in {n.code for n in result.warnings}


def test_a_failed_step_is_named(engine):
    add_coupon_facts(engine)

    class BrokenEmbedder(FlatEmbedder):
        def embed(self, texts):
            raise RuntimeError("down")

    with Session(engine) as session, pytest.raises(RuntimeError) as failure:
        pipeline.run(session, FakeLLM({"features": []}), BrokenEmbedder(), "Coupons?", as_question=True)
    assert failure.value.zora_step == "search"


def test_the_answer_json_keeps_model_sentences_and_code_facts_apart():
    hit = SearchResult("Zoho Billing", "https://www.zoho.com/in/billing/help/coupons/", "Coupons", "Coupons > New",
                       "Zylker pays $98", 0.1, 1, 1, 0.8)
    fact = answer.PlanFact("Test Plan 2", "limited", None, None, False, "https://www.zoho.com/in/x", date(2026, 11, 1))
    result = answer.Answered("abc", datetime(2026, 11, 14, tzinfo=timezone.utc), [Sentence("Coupons give discounts.", [1])],
                             [hit], True, [answer.FeatureFacts("Zoho Billing", "Coupon management", [fact])], [])
    data = serialize.to_dict(result)
    assert data["kind"] == "answer" and data["sentences"] == [{"text": "Coupons give discounts.", "sources": [1]}]
    assert data["sources"][0]["number"] == 1 and data["sources"][0]["example_amounts"]
    assert "content" not in data["sources"][0]
    assert data["facts"][0]["plans"][0] == {"plan": "Test Plan 2", "availability": "limited", "limit_value": None,
                                            "limit_unit": None, "needs_review": False,
                                            "source_url": "https://www.zoho.com/in/x", "verified_at": "2026-11-01"}


# ---- grounding: the cited extract must support the sentence ----

COUPON_EXTRACT = ("Coupons let you offer discounts on plans and addons. You can set redemption limits, "
                  "expiry dates and which plans a coupon applies to.")
ACCESS_EXTRACT = "You can sign up for Zoho Books and access it from the web, mobile apps and desktop."


def test_a_sentence_the_extract_supports_is_kept():
    kept, notices = check_sentences([Sentence("Coupons can have redemption limits and expiry dates.", [1])], 1, PLANS,
                                    extracts=[COUPON_EXTRACT], question="Does Billing support coupons?")
    assert len(kept) == 1 and notices == []


def test_a_topic_word_missing_from_the_extract_is_removed():
    # The model cited a page about accessing Books for a hotel booking answer.
    sentence = Sentence("To book a hotel room, create an expense with the hotel room as the category.", [1])
    kept, notices = check_sentences([sentence], 1, PLANS, extracts=[ACCESS_EXTRACT],
                                    question="How do I book a hotel room in Zoho Books?")
    assert kept == [] and [n.code for n in notices] == ["answer_ungrounded_removed"]


def test_a_sentence_mostly_not_in_the_extract_is_removed():
    sentence = Sentence("Bank feeds reconcile statements automatically every night.", [1])
    assert not answer.grounding(sentence.text, "Can I import data?", [ACCESS_EXTRACT])[0]


def test_grounding_uses_only_the_extracts_cited():
    sentence = Sentence("Coupons can have redemption limits.", [2])
    kept, _ = check_sentences([sentence], 2, PLANS, extracts=[COUPON_EXTRACT, ACCESS_EXTRACT], question="Coupons?")
    assert kept == []


def test_word_forms_still_match():
    assert answer.grounding("Vendors upload their own bills.", "Can vendors upload their own bills?",
                            ["A vendor can upload bill documents in the portal."])[0]


def test_trial_offers_are_removed_like_prices():
    kept, notices = check_sentences([Sentence("Sign up for the free 14-day trial.", [1])], 1, PLANS)
    assert kept == [] and [n.code for n in notices] == ["answer_plan_or_price_removed"]


# ---- which extracts the model sees ----

def hit(url, similarity=None, keyword_rank=None, content="text"):
    return SearchResult("Zoho Books", url, None, None, content, 0.0, None, keyword_rank, similarity)


def test_a_top_keyword_match_takes_the_last_extract_slot(monkeypatch):
    meaning = [hit(f"https://www.zoho.com/in/books/help/m{n}/", similarity=0.8 - n / 100) for n in range(5)]
    words = [hit("https://www.zoho.com/in/books/help/m0/", keyword_rank=1),  # already chosen
             hit("https://www.zoho.com/in/books/help/payments-received/", keyword_rank=2)]

    def fake_search(session, embedder, question, product=None, k=5, mode="hybrid", **_):
        assert k == (answer.KEYWORD_SLOT_RANK if mode == "keyword" else answer.MAX_SOURCES)
        return words if mode == "keyword" else meaning

    monkeypatch.setattr(answer, "search", fake_search)
    chosen = answer.find_sources(None, FlatEmbedder(), "How do I record a payment?", ["Zoho Books"])
    assert len(chosen) == answer.MAX_SOURCES
    assert [h.url.split("/help/")[1] for h in chosen] == ["m0/", "m1/", "m2/", "m3/", "payments-received/"]


def test_no_keyword_slot_when_the_keyword_matches_are_already_chosen(monkeypatch):
    meaning = [hit(f"https://www.zoho.com/in/books/help/m{n}/", similarity=0.8 - n / 100) for n in range(3)]
    monkeypatch.setattr(answer, "search", lambda *a, mode="hybrid", **k: meaning[:1] if mode == "keyword" else meaning)
    chosen = answer.find_sources(None, FlatEmbedder(), "Coupons?", ["Zoho Books"])
    assert [h.url for h in chosen] == [h.url for h in meaning]
