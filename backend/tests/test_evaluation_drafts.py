"""The draft evaluation's scoring rules, without the model."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.agent.eligibility import CONDITIONAL, PASS
from app.agent.pipeline import Routed
from app.agent.schemas import Extraction, FeatureRef, Notice, Requirement
from app.evaluation.drafts import DEFAULT, Case, check, describe, last_run, load_cases, save_run


def product(name, plan, outcome=PASS):
    recommended = SimpleNamespace(plan=plan, outcome=outcome) if plan else None
    return SimpleNamespace(product=name, recommended=recommended)


def draft(products, features=(), codes=()):
    requirements = [Requirement(text="x", kind="explicit", mandatory=True,
                                features=[FeatureRef(product=p, feature=f) for p, f in features])]
    return SimpleNamespace(products=products, warnings=[Notice(code, "m") for code in codes],
                           extraction=Extraction(requirements=requirements))


BOOKS_PREMIUM = Case("t", "notes", {"Zoho Books": "Premium"})


def test_the_expected_plan_passes():
    assert check(BOOKS_PREMIUM, draft([product("Zoho Books", "Premium")])) == []


def test_an_extra_product_is_a_miss():
    problems = check(BOOKS_PREMIUM, draft([product("Zoho Books", "Premium"), product("Zoho Billing", "Premium")]))
    assert problems == ["extra product: Zoho Billing Premium"]


def test_a_product_without_a_fitting_plan_is_not_extra():
    assert check(BOOKS_PREMIUM, draft([product("Zoho Books", "Premium"), product("Zoho Billing", None)])) == []


def test_a_different_or_missing_plan_is_a_miss():
    assert check(BOOKS_PREMIUM, draft([product("Zoho Books", "Elite")])) == ["Zoho Books: got Elite, expected Premium"]
    assert check(BOOKS_PREMIUM, draft([])) == ["no plan for Zoho Books (expected Premium)"]


def test_no_plan_expected_passes_only_with_no_plan():
    nothing = Case("t", "notes", {})
    assert check(nothing, draft([product("Zoho Books", None)])) == []
    assert check(nothing, draft([product("Zoho Books", "Free")])) == ["extra product: Zoho Books Free"]


def test_required_notices_and_forbidden_features():
    case = Case("t", "notes", {"Zoho Books": "Premium"}, must_notices=["possible_personal_data"],
                must_not_features=[("Zoho Books", "Warehouse management")])
    result = draft([product("Zoho Books", "Premium")], features=[("Zoho Books", "Warehouse management")])
    assert check(case, result) == ["missing notice: possible_personal_data",
                                   "wrong match: Zoho Books Warehouse management"]


def test_routed_notes_are_a_miss():
    routed = Routed("off_topic", "abc", datetime.now(timezone.utc), [])
    assert check(BOOKS_PREMIUM, routed) == ["stopped by the router as off_topic"]
    assert describe(routed) == "no draft (off_topic)"


def test_an_accepted_route_passes():
    case = Case("t", "notes", {}, accepted_routes=["client_notes", "off_topic"])
    assert check(case, Routed("off_topic", "abc", datetime.now(timezone.utc), [])) == []
    assert check(case, Routed("zoho_question", "abc", datetime.now(timezone.utc), [])) != []


def test_an_allowed_alternative_is_not_extra_but_only_at_that_plan():
    case = Case("t", "notes", {"Zoho Books": "Standard"}, may_also={"Zoho Billing": "Standard"})
    assert check(case, draft([product("Zoho Books", "Standard"), product("Zoho Billing", "Standard")])) == []
    assert check(case, draft([product("Zoho Books", "Standard"), product("Zoho Billing", "Premium")])) == [
        "extra product: Zoho Billing Premium"]
    assert check(case, draft([product("Zoho Billing", "Standard")])) == ["no plan for Zoho Books (expected Standard)"]


def test_describe_marks_a_plan_that_fits_with_a_check():
    result = draft([product("Zoho Procurement", "Premium", CONDITIONAL), product("Zoho Books", None)])
    assert describe(result) == "Zoho Procurement Premium (fits, check)"
    assert describe(draft([])) == "no plan"


def test_cases_are_read_from_csv(tmp_path):
    path = tmp_path / "cases.csv"
    path.write_text(
        "name,notes,expected_plans,must_notices,must_not_features,note\n"
        '1,"a\nb",Zoho Books: Premium | Zoho Billing: Enterprise Edition,a_code; b_code,Zoho Books: e-Invoicing,\n'
        "2,c,,,,\n",
        encoding="utf-8",
    )
    first, second = load_cases(path)
    assert first.notes == "a\nb"
    assert first.expected == {"Zoho Books": "Premium", "Zoho Billing": "Enterprise Edition"}
    assert first.must_notices == ["a_code", "b_code"]
    assert first.must_not_features == [("Zoho Books", "e-Invoicing")]
    assert second.expected == {}


def test_case_names_must_be_unique(tmp_path):
    path = tmp_path / "cases.csv"
    path.write_text("name,notes,expected_plans\n1,a,\n1,b,\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_cases(path)


def test_the_shipped_case_file_loads():
    cases = load_cases(DEFAULT)
    assert len(cases) >= 11


def test_last_run_is_the_latest_for_that_case_file(tmp_path):
    history = tmp_path / "history.csv"
    row = lambda run_at, case_file, ok: {"run_at": run_at, "note": "n", "case_file": case_file,
                                         "case_file_hash": "h", "llm_model": "m", "case": "Test 1",
                                         "ok": ok, "got": "g", "problems": ""}
    save_run(history, [row("2026-11-14T10:00:00", "cases.csv", False)])
    save_run(history, [row("2026-11-14T11:00:00", "cases.csv", True)])
    save_run(history, [row("2026-11-14T12:00:00", "other.csv", False)])
    assert last_run(history, "cases.csv")["Test 1"]["ok"] == "True"
    assert last_run(tmp_path / "missing.csv", "cases.csv") == {}
