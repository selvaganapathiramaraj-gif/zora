"""The answer evaluation's scoring rules, with a fake model and no database.

Invented test data, never real Zoho facts.
"""

from datetime import datetime, timezone

import pytest

from app.agent.answer import Answered, FeatureFacts, Sentence, check_sentences, explain
from app.agent.pipeline import Routed
from app.agent.schemas import Notice
from app.evaluation.answers import (DEFAULT, Case, check, cited_urls, describe, load_cases, removed,
                                    save_run)
from app.evaluation.drafts import last_run
from app.retrieval.search import SearchResult

PLANS = {"Free", "Standard", "Premium"}
COUPONS = SearchResult("Zoho Billing", "https://www.zoho.com/in/billing/help/product-catalog/coupons/",
                       "Coupons", "Coupons > Create",
                       "You can create coupons that give a percentage discount or a flat discount to customers.",
                       0.03, 1, 1, 0.8)
PLANS_PAGE = SearchResult("Zoho Billing", "https://www.zoho.com/in/billing/help/product-catalog/plans/",
                          "Plans", None, "A plan defines the price and the billing interval of a product.",
                          0.02, 2, 2, 0.7)
QUESTION = "How do I create a discount coupon in Zoho Billing?"


class FakeLLM:
    model = "fake-llm"

    def __init__(self, *responses):
        self.responses = list(responses)

    def complete_json(self, system, user, schema):
        return self.responses.pop(0)


def answered(sentences=(), sources=(COUPONS, PLANS_PAGE), features=(), notices=(), good=True) -> Answered:
    return Answered("abc", datetime(2026, 11, 14, tzinfo=timezone.utc), list(sentences), list(sources), good,
                    [FeatureFacts(product, feature, []) for product, feature in features], list(notices))


def from_model(*model_sentences, features=()) -> Answered:
    """An answer as the pipeline builds it: the fake model writes, the real checks decide."""
    sources = [COUPONS, PLANS_PAGE]
    llm = FakeLLM({"sentences": [{"text": text, "sources": cites} for text, cites in model_sentences]})
    kept, notices = check_sentences(explain(llm, QUESTION, sources), len(sources), PLANS,
                                    extracts=[hit.content for hit in sources], question=QUESTION)
    return answered(kept, sources, features, notices)


COUPON_CASE = Case("t", QUESTION, True, expected_features=[("Zoho Billing", "Coupon management")],
                   expected_pages=["product-catalog/coupons"])
GOOD = ("You can create coupons that give customers a percentage discount or a flat discount.", [1])


def test_a_grounded_answer_with_the_right_feature_and_page_passes():
    result = from_model(GOOD, features=[("Zoho Billing", "Coupon management")])
    assert check(COUPON_CASE, result) == []
    assert describe(result) == "1 sentence, 1 feature"


def test_a_missing_or_forbidden_feature_is_a_miss():
    case = Case("t", QUESTION, True, expected_features=[("Zoho Billing", "Coupon management")],
                must_not_features=[("Zoho Billing", "Add-ons")])
    result = from_model(GOOD, features=[("Zoho Billing", "Add-ons")])
    assert check(case, result) == ["missing feature: Zoho Billing Coupon management",
                                   "wrong feature: Zoho Billing Add-ons"]


def test_an_extra_feature_alone_is_not_a_miss():
    result = from_model(GOOD, features=[("Zoho Billing", "Coupon management"), ("Zoho Billing", "Add-ons")])
    assert check(COUPON_CASE, result) == []


def test_citing_only_another_page_is_a_miss():
    result = from_model(("A plan defines the price and the billing interval of a product.", [2]),
                        features=[("Zoho Billing", "Coupon management")])
    assert check(COUPON_CASE, result) == ["no expected page cited (cited: billing/help/product-catalog/plans/)"]


def test_any_one_expected_page_is_enough():
    case = Case("t", QUESTION, True, expected_pages=["no-such-page", "catalog/plans"])
    assert check(case, from_model(("A plan defines the price and the billing interval of a product.", [2]))) == []


def test_a_made_up_answer_is_removed_and_counts_as_no_answer():
    result = from_model(("Create an expense entry with the hotel room as the category.", [1]))
    assert result.sentences == []
    assert removed(result) == {"ungrounded": 1}
    assert check(COUPON_CASE, result) == ["missing feature: Zoho Billing Coupon management",
                                          "no answer (expected one)"]
    assert describe(result) == "no answer, removed 1 ungrounded"


def test_no_answer_is_right_when_none_is_expected():
    case = Case("t", "How do I record a hotel room booking in Zoho Books?", False)
    assert check(case, from_model(("Create an expense entry with the hotel room as the category.", [1]))) == []
    assert check(case, answered(good=False, sources=())) == []


def test_an_answer_is_a_miss_when_none_is_expected():
    case = Case("t", QUESTION, False)
    assert check(case, from_model(GOOD)) == ["answered with 1 sentence(s) (expected no answer)"]


def test_no_good_evidence_is_named_when_an_answer_was_expected():
    result = answered(good=False, sources=())
    assert check(Case("t", QUESTION, True), result) == ["no answer (expected one): no good evidence found"]
    assert describe(result) == "no answer (no good evidence)"


def test_required_and_unwanted_notices():
    case = Case("t", QUESTION, True, must_notices=["stale_plan_facts"],
                must_not_notices=["answer_ungrounded_removed"])
    result = from_model(GOOD, ("Create an expense entry with the hotel room as the category.", [1]))
    assert check(case, result) == ["missing notice: stale_plan_facts",
                                   "unwanted notice: answer_ungrounded_removed"]


def test_removed_sentences_are_counted_per_check():
    result = from_model(
        GOOD,
        ("Coupons give discounts.", []),
        ("Coupons are available in the Premium plan.", [1]),
        ("Zoho Billing does not support coupons.", [1]),
        ("Create an expense entry with the hotel room as the category.", [1]),
        )
    assert removed(result) == {"uncited": 1, "plan or price": 1, "ungrounded": 1, "absence": 1}
    assert len(result.sentences) == 1


def test_removed_ignores_other_notices():
    assert removed(answered(notices=[Notice("sent_as_question", "m"), Notice("stale_plan_facts", "m")])) == {}


def test_cited_urls_are_those_of_kept_sentences_only():
    result = answered([Sentence("a", [2]), Sentence("b", [2, 1, 9])])
    assert cited_urls(result) == [PLANS_PAGE.url, COUPONS.url]


def test_a_routed_result_is_a_miss():
    routed = Routed("off_topic", "abc", datetime.now(timezone.utc), [])
    assert check(COUPON_CASE, routed) == ["not answered as a question (Routed)"]
    assert describe(routed) == "no answer (off_topic)"


def test_cases_are_read_from_csv(tmp_path):
    path = tmp_path / "cases.csv"
    path.write_text(
        "name,question,should_answer,expected_features,must_not_features,expected_pages,must_notices,"
        "must_not_notices,note\n"
        "1,How?,yes,Zoho Books: Budgeting | Zoho Billing: Add-ons,Zoho Books: e-Invoicing,budgets; other,"
        "a_code; b_code,c_code,\n"
        "2,Why?,No,,,,,,\n",
        encoding="utf-8",
    )
    first, second = load_cases(path)
    assert first.should_answer and not second.should_answer
    assert first.expected_features == [("Zoho Books", "Budgeting"), ("Zoho Billing", "Add-ons")]
    assert first.must_not_features == [("Zoho Books", "e-Invoicing")]
    assert first.expected_pages == ["budgets", "other"]
    assert first.must_notices == ["a_code", "b_code"] and first.must_not_notices == ["c_code"]
    assert second.expected_features == [] and second.expected_pages == []


def test_should_answer_must_be_yes_or_no(tmp_path):
    path = tmp_path / "cases.csv"
    path.write_text("name,question,should_answer\n1,How?,maybe\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_cases(path)


def test_case_names_must_be_unique(tmp_path):
    path = tmp_path / "cases.csv"
    path.write_text("name,question,should_answer\n1,a,yes\n1,b,no\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_cases(path)


def test_the_shipped_case_file_loads():
    cases = load_cases(DEFAULT)
    assert len(cases) >= 15
    assert any(not case.should_answer for case in cases)


def test_history_is_saved_and_read_back(tmp_path):
    history = tmp_path / "history.csv"
    row = lambda run_at, ok: {"run_at": run_at, "note": "n", "case_file": "cases.csv", "case_file_hash": "h",
                              "llm_model": "m", "case": "Coupons", "ok": ok, "got": "g", "problems": "",
                              "removed": "ungrounded: 1"}
    save_run(history, [row("2026-11-14T10:00:00", False)])
    save_run(history, [row("2026-11-14T11:00:00", True)])
    latest = last_run(history, "cases.csv")["Coupons"]
    assert latest["ok"] == "True" and latest["removed"] == "ungrounded: 1"
