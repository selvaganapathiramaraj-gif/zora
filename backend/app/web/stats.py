"""Stats for the React app: how the agent is doing, from agent_runs only (no client content)."""

import statistics
from collections import Counter

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db.models import AgentRun

WINDOW = 200

# Plain-language names for notice codes.
NOTICE_LABELS = {
    "no_plan_facts": "No plan facts loaded",
    "quote_not_found": "Quote not found in notes (stated → inferred)",
    "quantity_dropped": "Quantity ignored (number not in the quote)",
    "unknown_feature": "Unknown feature ignored",
    "catch_all_feature_removed": "Catch-all feature match removed (notes did not ask for it)",
    "count_only_product_removed": "Product linked only by a user or location count removed",
    "count_added": "Count of users or locations added by code",
    "specific_feature_removed": "Specific feature match removed (notes did not name it)",
    "second_look_match": "Unmatched need matched on a second, focused reading",
    "quantity_made_mandatory": "Stated number made a must-have limit",
    "possible_personal_data": "Notes looked like real client data",
    "instruction_like_text": "Notes contained instruction-like text",
    "model_product_claim": "Model stated a product or price fact (removed or flagged)",
    "evidence_example_amounts": "Evidence contained example amounts",
    "stale_plan_facts": "Plan facts older than the limit",
    "stale_help_pages": "Help pages older than the limit",
    "unused_count": "Count in notes not used by any requirement",
    "routed_zoho_question": "Router: a question about Zoho, no draft",
    "routed_off_topic": "Router: not about Books, Billing or Procurement, no draft",
    "sent_as_notes": "Sent as client notes anyway (router skipped)",
    "router_unavailable": "Router did not answer; treated as client notes",
    "count_attached": "Stated count linked to a users or locations limit by code",
    "sent_as_question": "Asked as a question (router skipped)",
    "answer_uncited_removed": "Answer sentence without a help-page citation removed",
    "answer_plan_or_price_removed": "Answer sentence naming a plan or amount removed",
    "answer_absence_removed": "Answer sentence saying Zoho lacks something removed",
    "answer_ungrounded_removed": "Answer sentence its cited extract does not support removed",
}


def collect(engine: Engine, window: int = WINDOW) -> dict:
    with Session(engine) as session:
        runs = session.scalars(select(AgentRun).order_by(AgentRun.created_at.desc()).limit(window)).all()
        session.expunge_all()
    ok = [r for r in runs if r.status == "succeeded"]
    answered = [r for r in runs if r.status == "answered"]
    total = lambda key: sum(r.counts.get(key, 0) for r in ok)
    requirements = total("requirements")
    evidence = total("evidence_good") + total("evidence_weak")
    notices = Counter()
    for r in ok + answered:
        notices.update(r.notices)
    recommendations = Counter(
        f"{item['product']}: {item['recommended'] or 'no plan'}"
        + (" (conditional)" if item.get("outcome") == "conditional" else "")
        for r in ok
        for item in r.results
    )
    median = lambda values: round(statistics.median(values), 1) if values else None
    return {
        "runs": runs,
        "count": len(runs),
        "failed": sum(r.status == "failed" for r in runs),
        "answered": len(answered),
        "answered_without_evidence": sum(not r.counts.get("evidence_good") for r in answered),
        "routed": Counter(code for r in runs if r.status == "routed" for code in r.notices if code.startswith("routed_")),
        "failed_steps": Counter(r.failed_step for r in runs if r.status == "failed"),
        "median_seconds": median([float(r.duration_seconds) for r in ok]),
        "median_extract": median([r.timings["extract"] for r in ok if "extract" in r.timings]),
        "requirements": requirements,
        "unmapped_share": total("unmapped") / requirements if requirements else None,
        "weak_evidence_share": total("evidence_weak") / evidence if evidence else None,
        "notices": notices,
        "recommendations": recommendations,
    }


def to_json(data: dict, recent: int = 20) -> dict:
    """The same summary for the React app."""
    return {
        "count": data["count"],
        "failed": data["failed"],
        "routed": sum(data["routed"].values()),
        "answered": data["answered"],
        "answered_without_evidence": data["answered_without_evidence"],
        "failed_steps": dict(data["failed_steps"]),
        "median_seconds": data["median_seconds"],
        "median_extract": data["median_extract"],
        "requirements": data["requirements"],
        "unmapped_share": data["unmapped_share"],
        "weak_evidence_share": data["weak_evidence_share"],
        "notices": [
            {"code": code, "label": NOTICE_LABELS.get(code, code), "count": n}
            for code, n in data["notices"].most_common()
        ],
        "recommendations": [{"label": k, "count": n} for k, n in data["recommendations"].most_common()],
        "recent": [
            {
                "created_at": r.created_at.isoformat(),
                "status": r.status,
                "failed_step": r.failed_step,
                "error_kind": r.error_kind,
                "duration_seconds": float(r.duration_seconds),
                "requirements": r.counts.get("requirements"),
                "unmapped": r.counts.get("unmapped"),
                "evidence_weak": r.counts.get("evidence_weak"),
                "notices": sum(r.notices.values()) if r.notices else 0,
                "results": r.results,
                "notes_fingerprint": r.notes_fingerprint,
            }
            for r in data["runs"][:recent]
        ],
    }
