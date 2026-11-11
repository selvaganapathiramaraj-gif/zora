import json
from datetime import date
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.agent import pipeline, report, router
from app.agent.eligibility import CONDITIONAL, FAIL, PASS, assess, evaluate, load_unit_synonyms, same_unit
from app.agent.extract import ExtractionError, build_prompt, check, extract, numbers_in
from app.ingestion import feature_descriptions
from app.agent.llm import LLMError, OllamaLLM
from app.agent.schemas import Extraction, FeatureRef, Requirement, output_schema
from app.db.models import EMBEDDING_DIMENSION, Base, Feature, Plan, PlanFeature, Product, Source
from app.retrieval import search as search_module

# Test data only: invented plan names, never real Zoho facts.
BOOKS = "Zoho Books"


class FakeLLM:
    model = "fake-llm"

    def __init__(self, *responses):
        self.responses = list(responses)
        self.prompts = []

    def complete_json(self, system, user, schema):
        if system == router.SYSTEM:
            return {"describes_client": True, "asks_about_zoho": False, "finance_related": True}  # the router, when a test is not about it
        self.prompts.append((system, user, schema))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class FlatEmbedder:
    model = "fake-model"

    def embed(self, texts):
        return [[1.0] + [0.0] * (EMBEDDING_DIMENSION - 1) for _ in texts]


@pytest.fixture(autouse=True)
def clean_tables(engine):
    def truncate():
        names = ", ".join(table.name for table in Base.metadata.sorted_tables)
        with engine.begin() as connection:
            connection.execute(text(f"TRUNCATE {names} CASCADE"))

    truncate()
    yield
    truncate()


def add_facts(engine, facts, product=BOOKS):
    """facts: {plan_name: {feature: availability or (availability, limit, unit)}}, in plan order."""
    with Session(engine) as session, session.begin():
        record = Product(name=product)
        session.add(record)
        session.flush()
        source = Source(url=f"https://www.zoho.com/in/{product}/test-plans", source_type="plan_comparison",
                        product_id=record.id, approved=True)
        session.add(source)
        session.flush()
        features = {}
        for order, (plan_name, plan_facts) in enumerate(facts.items(), 1):
            plan = Plan(product_id=record.id, name=plan_name, plan_order=order)
            session.add(plan)
            session.flush()
            for feature_name, value in plan_facts.items():
                if feature_name not in features:
                    features[feature_name] = Feature(product_id=record.id, name=feature_name)
                    session.add(features[feature_name])
                    session.flush()
                availability, limit, unit, review = value if isinstance(value, tuple) else (value, None, None, False)
                session.add(PlanFeature(plan_id=plan.id, feature_id=features[feature_name].id,
                                        availability=availability, limit_value=limit, limit_unit=unit,
                                        source_id=source.id, verified_at=date(2026, 11, 1), needs_review=review))


def requirement(text_, feature=None, mandatory=True, quantity=None, unit=None, product=BOOKS):
    return Requirement(text=text_, quote=text_, kind="explicit", mandatory=mandatory, quantity=quantity,
                       quantity_unit=unit, features=[FeatureRef(product=product, feature=feature)] if feature else [])


def checked(engine, requirements):
    with Session(engine) as session:
        return assess(session, requirements)


# Eligibility rules


@pytest.mark.parametrize(
    "args, outcome, unverified",
    [
        (("included",), PASS, False),
        (("not_included",), FAIL, False),
        (("not_applicable",), FAIL, False),
        (("unknown",), FAIL, True),
        ((None,), FAIL, True),
        (("included", True), FAIL, True),
        (("available_as_addon",), CONDITIONAL, False),
        (("requires_integration",), CONDITIONAL, False),
        (("requires_custom_development",), CONDITIONAL, False),
        (("limited", False, Decimal(10), "users"), CONDITIONAL, False),
        (("limited", False, Decimal(10), "users", 8, "Users"), PASS, False),
        (("limited", False, Decimal(10), "users", 10, "users"), PASS, False),
        (("limited", False, Decimal(10), "users", 11, "users"), FAIL, False),
        (("limited", False, Decimal(10), "users", 5, "branches"), CONDITIONAL, False),
        (("something_new",), FAIL, True),
    ],
)
def test_each_availability_has_a_fixed_outcome(args, outcome, unverified):
    result, _, flagged = evaluate(*args)
    assert (result, flagged) == (outcome, unverified)


def test_lowest_plan_passing_every_mandatory_requirement_is_recommended(engine):
    add_facts(engine, {
        "Test Plan 1": {"Approvals": "not_included", "Portal": "included"},
        "Test Plan 2": {"Approvals": "included", "Portal": "included"},
        "Test Plan 3": {"Approvals": "included", "Portal": "included"},
    })
    [product] = checked(engine, [requirement("approvals", "Approvals"), requirement("portal", "Portal")])
    assert [p.outcome for p in product.plans] == [FAIL, PASS, PASS]
    assert product.recommended.plan == "Test Plan 2"


def test_one_failed_mandatory_requirement_fails_the_plan(engine):
    add_facts(engine, {"Test Plan 1": {"Approvals": "included", "Portal": "not_included"}})
    [product] = checked(engine, [requirement("approvals", "Approvals"), requirement("portal", "Portal")])
    assert product.plans[0].outcome == FAIL and product.recommended is None


def test_unknown_and_missing_facts_never_count_as_supported(engine):
    add_facts(engine, {"Test Plan 1": {"Approvals": "unknown"}, "Test Plan 2": {"Portal": "included"}})
    [product] = checked(engine, [requirement("approvals", "Approvals")])
    assert [p.outcome for p in product.plans] == [FAIL, FAIL]
    assert all(c.unverified for p in product.plans for c in p.checks)
    assert product.recommended is None


def test_fact_needing_review_fails_closed(engine):
    add_facts(engine, {"Test Plan 1": {"Approvals": ("included", None, None, True)}})
    [product] = checked(engine, [requirement("approvals", "Approvals")])
    assert product.recommended is None and product.plans[0].checks[0].unverified


def test_optional_requirements_do_not_decide_the_plan(engine):
    add_facts(engine, {"Test Plan 1": {"Approvals": "included", "Portal": "not_included"}})
    [product] = checked(engine, [requirement("approvals", "Approvals"), requirement("portal", "Portal", mandatory=False)])
    plan = product.plans[0]
    assert plan.outcome == PASS and product.recommended.plan == "Test Plan 1"
    assert [c.outcome for c in plan.optional_checks] == [FAIL]


def test_conditional_plan_is_offered_only_when_nothing_passes(engine):
    add_facts(engine, {
        "Test Plan 1": {"Approvals": "available_as_addon"},
        "Test Plan 2": {"Approvals": "available_as_addon"},
    })
    [product] = checked(engine, [requirement("approvals", "Approvals")])
    assert product.recommended.plan == "Test Plan 1" and product.recommended.outcome == CONDITIONAL


def test_limits_use_the_client_quantity(engine):
    add_facts(engine, {
        "Test Plan 1": {"Users": ("limited", Decimal(3), "users", False)},
        "Test Plan 2": {"Users": ("limited", Decimal(15), "users", False)},
    })
    [product] = checked(engine, [requirement("12 users", "Users", quantity=12, unit="users")])
    assert [p.outcome for p in product.plans] == [FAIL, PASS]


def test_a_stated_quantity_is_always_a_hard_limit(engine):
    add_facts(engine, {
        "Test Plan 1": {"Users": ("limited", Decimal(5), "users", False)},
        "Test Plan 2": {"Users": ("limited", Decimal(10), "users", False)},
    })
    [product] = checked(engine, [requirement("8 users", "Users", mandatory=False, quantity=8, unit="users")])
    assert [p.outcome for p in product.plans] == [FAIL, PASS]
    assert product.recommended.plan == "Test Plan 2" and product.mandatory == [1]


def test_only_optional_requirements_means_no_suggested_plan(engine):
    add_facts(engine, {"Test Plan 1": {"Portal": "included"}})
    [product] = checked(engine, [requirement("portal", "Portal", mandatory=False)])
    assert product.mandatory == [] and product.recommended is None


def test_unit_synonyms_let_offices_count_as_locations(tmp_path):
    path = tmp_path / "units.csv"
    path.write_text("word,means\noffices,locations\nStaff,users\n")
    synonyms = load_unit_synonyms(path)
    assert evaluate("limited", False, Decimal(3), "locations", 2, "offices", synonyms)[0] == PASS
    assert evaluate("limited", False, Decimal(3), "locations", 4, "Offices", synonyms)[0] == FAIL
    assert evaluate("limited", False, Decimal(3), "locations", 2, "offices")[0] == CONDITIONAL
    assert evaluate("limited", False, Decimal(5), "users", 4, "staff", synonyms)[0] == PASS
    assert load_unit_synonyms(tmp_path / "missing.csv") == {}


def test_project_unit_list_does_not_merge_users_and_locations():
    synonyms = load_unit_synonyms()
    assert synonyms["offices"] == "locations" and synonyms["staff"] == "users"
    assert not same_unit("users", "locations", synonyms)


# Extraction checks


@pytest.mark.parametrize(
    "quote, quantity, kept",
    [
        ("We have two offices", 2, True),
        ("8 people will use the system", 8, True),
        ("anything above 50,000 rupees", 50000, True),
        ("Stock in the Coimbatore warehouse", 1, False),
        ("We have two offices", 3, False),
    ],
)
def test_quantity_must_be_stated_in_the_quote(quote, quantity, kept):
    notes = "We have two offices. 8 people will use the system. Approve anything above 50,000 rupees. " \
            "Stock in the Coimbatore warehouse."
    extraction = Extraction(requirements=[
        Requirement(text="x", quote=quote, kind="explicit", mandatory=True, quantity=quantity, quantity_unit="u")
    ])
    warnings = check(extraction, notes, [])
    assert (extraction.requirements[0].quantity == quantity) is kept
    assert bool(warnings) is not kept


def test_quantity_from_an_unchecked_quote_is_dropped():
    extraction = Extraction(requirements=[
        Requirement(text="x", quote="we have 9 offices", kind="explicit", mandatory=True, quantity=9, quantity_unit="offices")
    ])
    check(extraction, "We have two offices.", [])
    assert extraction.requirements[0].quantity is None and extraction.requirements[0].quantity_unit is None


def test_numbers_in_reads_digits_and_words():
    assert numbers_in("Two offices, 1,200 invoices and 8 users") == {2, 1200, 8}


def test_prompt_shows_feature_descriptions():
    prompt = build_prompt("notes", [(BOOKS, "Warehouse management"), (BOOKS, "Users")],
                          {(BOOKS, "Warehouse management"): "More than one warehouse."})
    assert "- Zoho Books: Warehouse management (means: More than one warehouse.)" in prompt
    assert "- Zoho Books: Users\n" in prompt


def test_explicit_requirement_without_a_real_quote_becomes_inferred():
    extraction = Extraction(requirements=[
        Requirement(text="approvals", quote="managers must approve", kind="explicit", mandatory=True),
        Requirement(text="portal", quote="invented words", kind="explicit", mandatory=True),
    ])
    warnings = check(extraction, "Our  “Managers must\napprove” every order.", [])
    first, second = extraction.requirements
    assert first.quote_found and first.kind == "explicit"
    assert not second.quote_found and second.kind == "inferred" and "Requirement 2" in warnings[0].message
    assert warnings[0].code == "quote_not_found"


def test_features_outside_the_catalogue_are_dropped():
    extraction = Extraction(requirements=[
        Requirement(text="x", kind="inferred", mandatory=True,
                    features=[FeatureRef(product=BOOKS, feature="Approvals"),
                              FeatureRef(product=BOOKS, feature="Invented")]),
    ])
    warnings = check(extraction, "notes", [(BOOKS, "Approvals")])
    assert [f.feature for f in extraction.requirements[0].features] == ["Approvals"]
    assert "Invented" in warnings[0].message and warnings[0].code == "unknown_feature"


VALID = {
    "requirements": [{"text": "Approve orders", "quote": "approve orders", "kind": "explicit", "mandatory": True,
                      "quantity": None, "quantity_unit": None, "features": []}],
    "unknowns": [],
    "questions": [],
}


def test_invalid_output_is_retried_once():
    llm = FakeLLM({"requirements": "not a list"}, VALID)
    extraction, _ = extract(llm, "We approve orders.", [])
    assert extraction.requirements[0].text == "Approve orders" and len(llm.prompts) == 2
    assert "previous answer was invalid" in llm.prompts[1][1]


def test_extraction_fails_after_repeated_invalid_output():
    with pytest.raises(ExtractionError):
        extract(FakeLLM(LLMError("down"), {"bad": 1}), "notes", [])


def test_empty_notes_are_rejected_without_calling_the_model():
    llm = FakeLLM()
    with pytest.raises(ExtractionError):
        extract(llm, "  ", [])
    assert llm.prompts == []


def test_schema_limits_features_to_the_catalogue():
    empty = output_schema([])
    assert empty["properties"]["requirements"]["items"]["properties"]["features"]["maxItems"] == 0
    loaded = output_schema([(BOOKS, "Approvals")])
    ref = loaded["properties"]["requirements"]["items"]["properties"]["features"]["items"]["properties"]
    assert ref["feature"]["enum"] == ["Approvals"] and ref["product"]["enum"] == [BOOKS]


def test_ollama_client_asks_for_json_schema_without_thinking():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.read())
        return httpx.Response(200, json={"message": {"content": json.dumps(VALID)}})

    llm = OllamaLLM("http://ollama.test", "m", httpx.Client(transport=httpx.MockTransport(handler)))
    assert llm.complete_json("s", "u", {"type": "object"}) == VALID
    assert seen["body"]["format"] == {"type": "object"} and seen["body"]["think"] is False
    assert seen["body"]["options"]["temperature"] == 0


def test_ollama_client_rejects_non_json_content():
    def handler(request):
        return httpx.Response(200, json={"message": {"content": "sure! here it is"}})

    llm = OllamaLLM("http://ollama.test", "m", httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(LLMError):
        llm.complete_json("s", "u", {})


# Feature descriptions


def descriptions_file(tmp_path, *lines):
    path = tmp_path / "descriptions.csv"
    path.write_text("product,feature,description,source\n" + "\n".join(lines) + "\n")
    return path


def test_descriptions_load_onto_existing_features_and_reach_the_prompt(engine, tmp_path):
    add_facts(engine, {"Test Plan 1": {"Approvals": "included"}})
    path = descriptions_file(tmp_path, "Zoho Books,Approvals,Orders need a manager's approval.,drafted")
    assert feature_descriptions.load(path, engine) == (1, [])
    with Session(engine) as session:
        assert pipeline.descriptions(session) == {(BOOKS, "Approvals"): "Orders need a manager's approval."}


def test_descriptions_dry_run_writes_nothing(engine, tmp_path):
    add_facts(engine, {"Test Plan 1": {"Approvals": "included"}})
    path = descriptions_file(tmp_path, "Zoho Books,Approvals,Text.,drafted")
    assert feature_descriptions.load(path, engine, dry_run=True) == (1, [])
    with Session(engine) as session:
        assert pipeline.descriptions(session) == {}


@pytest.mark.parametrize(
    "line, message",
    [
        ("Zoho Books,Invented,Text.,drafted", "not in the catalogue"),
        ("Zoho Books,Approvals,Text.,guessed", "source must be one of"),
        ("Zoho Books,Approvals,,drafted", "every column needs a value"),
    ],
)
def test_bad_descriptions_are_rejected_and_nothing_is_written(engine, tmp_path, line, message):
    add_facts(engine, {"Test Plan 1": {"Approvals": "included"}})
    count, errors = feature_descriptions.load(descriptions_file(tmp_path, line), engine)
    assert count == 0 and message in errors[0]


def test_project_descriptions_file_is_valid():
    rows, errors = feature_descriptions.parse(feature_descriptions.DEFAULT_PATH)
    assert errors == [] and len(rows) >= 1


# Whole flow


def flow(engine, response, notes="Managers must approve every sales order. We have 12 users."):
    with Session(engine) as session:
        return pipeline.run(session, FakeLLM(response), FlatEmbedder(), notes)


def test_full_flow_recommends_lowest_fitting_plan_and_writes_a_draft(engine, monkeypatch):
    monkeypatch.setitem(search_module.MIN_SIMILARITY, "fake-model", 0.5)
    add_facts(engine, {
        "Test Plan 1": {"Approvals": "not_included", "Users": ("limited", Decimal(3), "users", False)},
        "Test Plan 2": {"Approvals": "included", "Users": ("limited", Decimal(15), "users", False)},
    })
    response = {
        "requirements": [
            {"text": "Managers approve sales orders", "quote": "Managers must approve every sales order",
             "kind": "explicit", "mandatory": True, "quantity": None, "quantity_unit": None,
             "features": [{"product": BOOKS, "feature": "Approvals"}]},
            {"text": "12 users", "quote": "We have 12 users", "kind": "explicit", "mandatory": True,
             "quantity": 12, "quantity_unit": "users", "features": [{"product": BOOKS, "feature": "Users"}]},
        ],
        "unknowns": ["Number of branches"],
        "questions": [{"question": "Do branches need separate approvals?", "why": "Could change the plan."}],
    }
    assessment = flow(engine, response)
    text_out = report.render(assessment)

    assert assessment.products[0].recommended.plan == "Test Plan 2"
    assert "**Zoho Books: Test Plan 2**, the lowest plan that fits." in text_out
    assert "Draft for consultant review" in text_out
    assert "Do branches need separate approvals?" in text_out and "Number of branches" in text_out
    assert "verified 2026-11-01" in text_out
    assert assessment.data_version.plan_facts == 4
    assert "Managers must approve" not in str(assessment.data_version)


def test_flow_without_plan_facts_checks_nothing_and_says_so(engine, monkeypatch):
    monkeypatch.setitem(search_module.MIN_SIMILARITY, "fake-model", 0.5)
    response = dict(VALID, requirements=[dict(VALID["requirements"][0], quote="approve every sales order")])
    assessment = flow(engine, response)
    text_out = report.render(assessment)
    assert assessment.products == []
    assert "No plan facts are loaded" in text_out
    assert "matched no verified feature and were not checked" in text_out


def test_a_count_the_model_left_unlinked_still_limits_the_plan(engine, monkeypatch):
    """Replays manual Test 3 (2026-11-10): "6 people" read, but linked to no feature, so a
    5-user plan was suggested. Code now links the count to the Users limit."""
    monkeypatch.setitem(search_module.MIN_SIMILARITY, "fake-model", 0.5)
    add_facts(engine, {
        "Test Plan 1": {"Sales approval": "not_included", "Users": ("limited", Decimal(3), "users", False)},
        "Test Plan 2": {"Sales approval": "included", "Users": ("limited", Decimal(5), "users", False)},
        "Test Plan 3": {"Sales approval": "included", "Users": ("limited", Decimal(10), "users", False)},
    })
    notes = "6 people will use the system. A manager must approve every sales invoice before it is sent."
    response = {
        "requirements": [
            {"text": "Manager approval for sales invoices", "quote": "A manager must approve every sales invoice before it is sent",
             "kind": "explicit", "mandatory": True, "quantity": None, "quantity_unit": None,
             "features": [{"product": BOOKS, "feature": "Sales approval"}]},
            {"text": "6 users", "quote": "6 people will use the system", "kind": "explicit", "mandatory": True,
             "quantity": 6, "quantity_unit": "people", "features": []},
        ],
        "unknowns": ["Does the client need e-invoicing or e-way bills?"],
        "questions": [{"question": "Does the client need e-invoicing or e-way bills?", "why": ""}],
    }
    assessment = flow(engine, response, notes)

    assert assessment.products[0].recommended.plan == "Test Plan 3"
    assert [f.feature for f in assessment.extraction.requirements[1].features] == ["Users"]
    assert "count_attached" in {n.code for n in assessment.warnings}
    assert len(assessment.questions) == 1 and assessment.extraction.unknowns == []


def test_limited_feature_without_quantity_raises_a_question(engine, monkeypatch):
    monkeypatch.setitem(search_module.MIN_SIMILARITY, "fake-model", 0.5)
    add_facts(engine, {"Test Plan 1": {"Users": ("limited", Decimal(3), "users", False), "Approvals": "included"}})
    response = dict(VALID, requirements=[
        dict(VALID["requirements"][0], features=[{"product": BOOKS, "feature": "Approvals"}]),
        dict(VALID["requirements"][0], text="Users", quote="", kind="inferred",
             features=[{"product": BOOKS, "feature": "Users"}]),
    ])
    assessment = flow(engine, response, "Managers must approve every sales order.")  # no number stated
    assert assessment.products[0].recommended.outcome == CONDITIONAL
    assert any("How much does the client need for Users" in q.question for q in assessment.questions)


def test_a_stated_number_against_a_plan_with_no_published_limit_is_confirmed_with_zoho():
    outcome, reason, unverified = evaluate("limited", False, None, None, 5, "users")
    assert outcome == CONDITIONAL and not unverified
    assert "confirm with Zoho that it covers 5 users" in reason


def test_a_stated_number_is_not_asked_again_when_a_plan_has_no_published_limit(engine, monkeypatch):
    monkeypatch.setitem(search_module.MIN_SIMILARITY, "fake-model", 0.5)
    add_facts(engine, {"Test Plan 1": {"Users": ("limited", None, None, False), "Approvals": "included"}})
    response = dict(VALID, requirements=[dict(VALID["requirements"][0], features=[{"product": BOOKS, "feature": "Approvals"}]), {
        "text": "5 users", "quote": "5 users", "kind": "explicit", "mandatory": True,
        "quantity": 5, "quantity_unit": "users", "features": [{"product": BOOKS, "feature": "Users"}],
    }])
    assessment = flow(engine, response, "Approve orders. 5 users.")
    assert assessment.products[0].recommended.outcome == CONDITIONAL
    assert not any("How much does the client need" in q.question for q in assessment.questions)


# Second look at needs the full reading left unmatched

CATALOGUE = [("Zoho Billing", "Coupon management"), ("Zoho Billing", "Metered billing"), ("Zoho Billing", "Users")]


def unmatched_extraction():
    return Extraction(requirements=[
        Requirement(text="Bill by usage", kind="explicit", mandatory=True,
                    features=[FeatureRef(product="Zoho Billing", feature="Metered billing")]),
        Requirement(text="Offer discount coupons to new customers", quote="discount coupons",
                    kind="explicit", mandatory=True),
        Requirement(text="5 users", kind="explicit", mandatory=True, quantity=5, quantity_unit="users"),
    ])


def test_second_look_matches_an_unmatched_need_and_says_so():
    llm = FakeLLM({"feature": "Zoho Billing: Coupon management"})
    extraction = unmatched_extraction()
    [notice] = pipeline.extract.second_look(llm, extraction, CATALOGUE,
                                            {("Zoho Billing", "Coupon management"): "Discount codes."})
    assert [(f.product, f.feature) for f in extraction.requirements[1].features] == [("Zoho Billing", "Coupon management")]
    assert notice.code == "second_look_match" and notice.requirement == 2
    # One call only: matched needs and counts (linked by code) are not asked again.
    [(system, user, schema)] = llm.prompts
    assert "discount coupons" in user and "Discount codes." in user and "Bill by usage" not in user
    assert schema["properties"]["feature"]["enum"][-1] == "none"
    assert extraction.requirements[2].features == []


@pytest.mark.parametrize("answer", [{"feature": "none"}, {"feature": "Zoho Books: Invented"}, LLMError("down")])
def test_second_look_leaves_the_need_unmatched_when_nothing_fits_or_the_model_fails(answer):
    extraction = unmatched_extraction()
    assert pipeline.extract.second_look(FakeLLM(answer), extraction, CATALOGUE) == []
    assert extraction.requirements[1].features == []


def test_second_look_does_not_bring_a_new_product_into_the_draft():
    catalogue = CATALOGUE + [("Zoho Books", "Sales approval")]
    llm = FakeLLM({"feature": "none"})
    pipeline.extract.second_look(llm, unmatched_extraction(), catalogue)
    [(_, user, schema)] = llm.prompts
    # The full reading chose only Billing, so Books is not offered.
    assert "Zoho Books" not in user and "Zoho Books: Sales approval" not in schema["properties"]["feature"]["enum"]


def test_second_look_offers_every_product_when_none_was_chosen():
    extraction = Extraction(requirements=[
        Requirement(text="Offer discount coupons", quote="discount coupons", kind="explicit", mandatory=True),
    ])
    llm = FakeLLM({"feature": "none"})
    pipeline.extract.second_look(llm, extraction, CATALOGUE + [("Zoho Books", "Sales approval")])
    [(_, user, _)] = llm.prompts
    assert "Zoho Books: Sales approval" in user and "Zoho Billing: Coupon management" in user


def test_second_look_does_nothing_without_a_catalogue():
    llm = FakeLLM()
    assert pipeline.extract.second_look(llm, unmatched_extraction(), []) == []
    assert llm.prompts == []


def test_a_limit_without_a_number_is_partly_included_and_no_number_is_asked(engine, monkeypatch):
    monkeypatch.setitem(search_module.MIN_SIMILARITY, "fake-model", 0.5)
    add_facts(engine, {"Test Plan 1": {"Matching": "limited"}, "Test Plan 2": {"Matching": "included"}})
    response = dict(VALID, requirements=[dict(VALID["requirements"][0], features=[{"product": BOOKS, "feature": "Matching"}])])
    assessment = flow(engine, response)
    first, second = assessment.products[0].plans
    assert first.outcome == CONDITIONAL and "partly included" in first.checks[0].reason
    assert assessment.products[0].recommended.plan == "Test Plan 2"  # the full fit beats a partial one
    assert not any("How much does the client need" in q.question for q in assessment.questions)
