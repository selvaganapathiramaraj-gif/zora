"""Step 2: decide plan eligibility from verified plan facts. Deterministic, no model.

Mandatory requirements are a hard constraint: one failed requirement fails the
plan. A fact that is unknown, missing, or flagged for review fails closed and
is reported as unverified, because claiming a plan has a feature it lacks is
the worst mistake this system can make.
"""

import csv
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.schemas import Requirement
from app.db.models import Feature, Plan, PlanFeature, Product, Source

PASS, CONDITIONAL, FAIL = "pass", "conditional", "fail"
_SEVERITY = {PASS: 0, CONDITIONAL: 1, FAIL: 2}

# Words in client notes that mean the same unit as a plan limit ("2 offices" = 2 locations).
UNIT_SYNONYMS_PATH = Path(__file__).resolve().parents[2] / "data/plan_facts/unit_synonyms.csv"


def load_unit_synonyms(path: Path = UNIT_SYNONYMS_PATH) -> dict[str, str]:
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return {
            row["word"].strip().lower(): row["means"].strip().lower()
            for row in csv.DictReader(handle)
            if row.get("word") and row.get("means")
        }


def same_unit(a: str | None, b: str | None, synonyms: dict[str, str]) -> bool:
    if not a or not b:
        return False
    a, b = a.strip().lower(), b.strip().lower()
    return synonyms.get(a, a) == synonyms.get(b, b)


@dataclass
class Check:
    requirement: int  # 1-based number in the extraction
    feature: str
    outcome: str
    reason: str
    unverified: bool = False
    availability: str | None = None
    source_url: str | None = None
    verified_at: date | None = None
    # The plan's numeric limit, when the fact has one (used to decide whether to ask for a number).
    limit_value: Decimal | None = None


@dataclass
class PlanResult:
    plan: str
    plan_order: int
    outcome: str
    checks: list[Check]
    optional_checks: list[Check] = field(default_factory=list)


@dataclass
class ProductResult:
    product: str
    mandatory: list[int]
    optional: list[int]
    plans: list[PlanResult]
    recommended: PlanResult | None


def evaluate(
    availability: str | None,
    needs_review: bool = False,
    limit_value: Decimal | None = None,
    limit_unit: str | None = None,
    quantity: int | None = None,
    quantity_unit: str | None = None,
    synonyms: dict[str, str] | None = None,
) -> tuple[str, str, bool]:
    """One requirement against one stored fact: (outcome, reason, unverified)."""
    if availability is None:
        return FAIL, "No verified plan fact.", True
    if needs_review:
        return FAIL, f"Stored as {availability}, but its source changed; needs re-verification.", True
    if availability == "unknown":
        return FAIL, "Availability is unknown.", True
    if availability == "included":
        return PASS, "Included.", False
    if availability == "limited":
        if quantity is not None and limit_value is None:
            unit = f" {quantity_unit}" if quantity_unit else ""
            return CONDITIONAL, (
                f"No published limit for this plan; confirm with Zoho that it covers {quantity}{unit}."
            ), False
        if limit_value is None:
            return CONDITIONAL, "Only partly included in this plan; check the source for what it covers.", False
        limit = f"{limit_value.normalize():f} {limit_unit}"
        if quantity is None or not same_unit(quantity_unit, limit_unit, synonyms or {}):
            return CONDITIONAL, f"Limited to {limit}; the client's need is not known in the same unit.", False
        if quantity <= limit_value:
            return PASS, f"Limited to {limit}; the client needs {quantity}.", False
        return FAIL, f"Limited to {limit}; the client needs {quantity}.", False
    if availability == "available_as_addon":
        return CONDITIONAL, "Needs a paid add-on.", False
    if availability == "requires_integration":
        return CONDITIONAL, "Needs an integration with another app.", False
    if availability == "requires_custom_development":
        return CONDITIONAL, "Needs custom development (a delivery risk).", False
    if availability in ("not_included", "not_applicable"):
        return FAIL, "Not included in this plan." if availability == "not_included" else "Not applicable.", False
    return FAIL, f"Unrecognised availability {availability!r}.", True


def _worst(outcomes: list[str]) -> str:
    return max(outcomes, key=_SEVERITY.__getitem__, default=PASS)


def assess(
    session: Session,
    requirements: list[Requirement],
    region: str = "IN",
    synonyms: dict[str, str] | None = None,
) -> list[ProductResult]:
    """Every product a requirement maps to, with every plan checked against its requirements."""
    by_product: dict[str, list[tuple[int, Requirement, str]]] = {}
    for number, requirement in enumerate(requirements, 1):
        # A stated number (8 users, 2 offices) is a capacity the client has, so a plan
        # below it cannot work, whatever the model called it. Quantities reach here only
        # when extraction found the number in the requirement's own quote.
        if requirement.quantity is not None and not requirement.mandatory:
            requirement.mandatory = True
        for ref in requirement.features:
            by_product.setdefault(ref.product, []).append((number, requirement, ref.feature))

    results = []
    for product, needs in sorted(by_product.items()):
        mandatory = sorted({n for n, r, _ in needs if r.mandatory})
        optional = sorted({n for n, r, _ in needs if not r.mandatory} - set(mandatory))
        plans = session.scalars(
            select(Plan).join(Product).where(Product.name == product, Plan.region == region).order_by(Plan.plan_order)
        ).all()
        facts = {
            (row.plan_id, row.name): row
            for row in session.execute(
                select(
                    PlanFeature.plan_id, Feature.name, PlanFeature.availability, PlanFeature.needs_review,
                    PlanFeature.limit_value, PlanFeature.limit_unit, PlanFeature.verified_at, Source.url,
                )
                .join(Feature, Feature.id == PlanFeature.feature_id)
                .join(Source, Source.id == PlanFeature.source_id)
                .where(PlanFeature.plan_id.in_([p.id for p in plans]), PlanFeature.region == region)
            )
        }
        plan_results = []
        for plan in plans:
            checks, optional_checks = [], []
            for number, requirement, feature in needs:
                fact = facts.get((plan.id, feature))
                outcome, reason, unverified = evaluate(
                    fact.availability if fact else None,
                    fact.needs_review if fact else False,
                    fact.limit_value if fact else None,
                    fact.limit_unit if fact else None,
                    requirement.quantity,
                    requirement.quantity_unit,
                    synonyms,
                )
                check = Check(
                    number, feature, outcome, reason, unverified,
                    fact.availability if fact else None,
                    fact.url if fact else None,
                    fact.verified_at if fact else None,
                    fact.limit_value if fact else None,
                )
                (checks if requirement.mandatory else optional_checks).append(check)
            plan_results.append(
                PlanResult(plan.name, plan.plan_order, _worst([c.outcome for c in checks]), checks, optional_checks)
            )
        # Lowest plan that passes every mandatory requirement; otherwise the lowest conditional one.
        recommended = None
        if mandatory:
            recommended = next((p for p in plan_results if p.outcome == PASS), None) or next(
                (p for p in plan_results if p.outcome == CONDITIONAL), None
            )
        results.append(ProductResult(product, mandatory, optional, plan_results, recommended))
    return results
