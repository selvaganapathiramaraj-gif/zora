"""A ready-made assessment for web tests. Invented test data, never real Zoho facts."""

from datetime import date, datetime, timezone

from app.agent.eligibility import Check, PlanResult, ProductResult
from app.agent.evidence import Evidence
from app.agent.pipeline import Assessment, DataVersion
from app.agent.schemas import Extraction, FeatureRef, Notice, Question, Requirement
from app.retrieval.search import SearchResult


def fake_assessment(requirement_text: str = "Managers approve sales orders") -> Assessment:
    check = Check(1, "Approvals", "pass", "Included.", False, "included",
                  "https://www.zoho.com/in/test-plans", date(2026, 11, 1))
    failed = Check(1, "Approvals", "fail", "Not included in this plan.", False, "not_included",
                   "https://www.zoho.com/in/test-plans", date(2026, 11, 1))
    hit = SearchResult("Zoho Books", "https://www.zoho.com/in/books/help/x/", "Approvals", "Approvals > Set up",
                       "Zylker pays $98 per month", 0.03, 1, 2, 0.81)
    return Assessment(
        notes_fingerprint="abc123",
        created_at=datetime(2026, 11, 8, 10, 0, tzinfo=timezone.utc),
        extraction=Extraction(
            requirements=[Requirement(text=requirement_text, quote="approve", kind="explicit", mandatory=True,
                                      features=[FeatureRef(product="Zoho Books", feature="Approvals")],
                                      quote_found=True)],
            unknowns=["Number of branches"],
            questions=[Question(question="How many users?", why="Plans limit users.")],
        ),
        warnings=[Notice("quote_not_found", "Requirement 1 quote not found.", 1)],
        products=[ProductResult("Zoho Books", [1], [], [
            PlanResult("Test Plan 1", 1, "fail", [failed]),
            PlanResult("Test Plan 2", 2, "pass", [check]),
        ], None)],
        evidence=[Evidence(1, True, [hit])],
        questions=[Question(question="How many users?", why="Plans limit users.")],
        data_version=DataVersion(2, 0, date(2026, 11, 1), None, None, None, "fake-llm", "fake-model", 0.65),
        timings={"extract": 1.0, "eligibility": 0.0, "evidence": 0.1},
    )


def with_recommendation(assessment: Assessment) -> Assessment:
    product = assessment.products[0]
    product.recommended = product.plans[1]
    return assessment
