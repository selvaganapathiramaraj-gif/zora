"""The assessment as JSON for the React app. Mirrors frontend/src/types.ts.

This goes to the browser that sent the notes and is never stored. It has
the same content as the Markdown report, in a shape the screens can lay out.
"""

from app.agent.answer import Answered
from app.agent.guardrails import has_amounts
from app.agent.pipeline import Assessment, Routed

# How prominently the app shows each notice.
SEVERITY = {
    "unused_count": "high",
    "possible_personal_data": "high",
    "instruction_like_text": "high",
    "no_plan_facts": "high",
    "model_product_claim": "medium",
    "quote_not_found": "medium",
    "quantity_dropped": "medium",
    "unknown_feature": "medium",
    "second_look_match": "medium",
    "catch_all_feature_removed": "medium",
    "specific_feature_removed": "medium",
    "count_added": "medium",
    "count_only_product_removed": "info",
    "stale_plan_facts": "medium",
    "stale_help_pages": "medium",
    "quantity_made_mandatory": "info",
    "count_attached": "info",
    "evidence_example_amounts": "info",
    "sent_as_notes": "info",
    "router_unavailable": "info",
    "sent_as_question": "info",
    "answer_uncited_removed": "medium",
    "answer_plan_or_price_removed": "medium",
    "answer_absence_removed": "medium",
    "answer_ungrounded_removed": "medium",
}


def _notices(warnings) -> list[dict]:
    return [
        {"code": n.code, "message": n.message, "requirement": n.requirement, "severity": SEVERITY.get(n.code, "medium")}
        for n in warnings
    ]


def routed_dict(r: Routed) -> dict:
    """No draft: the router judged the text not to be client notes. The screen words it."""
    return {
        "kind": "routed",
        "route": r.route,
        "notes_fingerprint": r.notes_fingerprint,
        "created_at": r.created_at.isoformat(),
        "notices": _notices(r.warnings),
    }


def _check(c) -> dict:
    return {
        "requirement": c.requirement,
        "feature": c.feature,
        "outcome": c.outcome,
        "reason": c.reason,
        "unverified": c.unverified,
        "availability": c.availability,
        "source_url": c.source_url,
        "verified_at": c.verified_at.isoformat() if c.verified_at else None,
    }


def answer_dict(a: Answered) -> dict:
    """An answer to a question about Zoho. Plan rows come from verified facts, never the model."""
    return {
        "kind": "answer",
        "notes_fingerprint": a.question_fingerprint,
        "created_at": a.created_at.isoformat(),
        "notices": _notices(a.warnings),
        "good_evidence": a.good_evidence,
        "sentences": [{"text": s.text, "sources": s.sources} for s in a.sentences],
        "sources": [
            {
                "number": number,
                "product": hit.product,
                "url": hit.url,
                "title": hit.title,
                "heading_path": hit.heading_path,
                "example_amounts": has_amounts(hit.content),
            }
            for number, hit in enumerate(a.sources, 1)
        ],
        "facts": [
            {
                "product": f.product,
                "feature": f.feature,
                "plans": [
                    {
                        "plan": p.plan,
                        "availability": p.availability,
                        "limit_value": float(p.limit_value) if p.limit_value is not None else None,
                        "limit_unit": p.limit_unit,
                        "needs_review": p.needs_review,
                        "source_url": p.source_url,
                        "verified_at": p.verified_at.isoformat(),
                    }
                    for p in f.plans
                ],
            }
            for f in a.facts
        ],
        "timings": a.timings,
    }


def to_dict(a: Assessment | Routed | Answered) -> dict:
    if isinstance(a, Answered):
        return answer_dict(a)
    if isinstance(a, Routed):
        return routed_dict(a)
    v = a.data_version
    iso = lambda value: value.isoformat() if value else None
    return {
        "kind": "assessment",
        "notes_fingerprint": a.notes_fingerprint,
        "created_at": a.created_at.isoformat(),
        "notices": _notices(a.warnings),
        "requirements": [
            {
                "number": number,
                "text": r.text,
                "quote": r.quote,
                "quote_found": r.quote_found,
                "kind": r.kind,
                "mandatory": r.mandatory,
                "quantity": r.quantity,
                "quantity_unit": r.quantity_unit,
                "features": [{"product": f.product, "feature": f.feature} for f in r.features],
            }
            for number, r in enumerate(a.extraction.requirements, 1)
        ],
        "products": [
            {
                "product": p.product,
                "mandatory": p.mandatory,
                "optional": p.optional,
                "recommended": p.recommended.plan if p.recommended else None,
                "recommended_outcome": p.recommended.outcome if p.recommended else None,
                "plans": [
                    {
                        "plan": plan.plan,
                        "plan_order": plan.plan_order,
                        "outcome": plan.outcome,
                        "checks": [_check(c) for c in plan.checks],
                        "optional_checks": [_check(c) for c in plan.optional_checks],
                    }
                    for plan in p.plans
                ],
            }
            for p in a.products
        ],
        "evidence": [
            {
                "requirement": e.requirement,
                "good": e.good,
                "results": [
                    {
                        "product": hit.product,
                        "url": hit.url,
                        "heading_path": hit.heading_path,
                        "similarity": round(hit.similarity, 3) if hit.similarity is not None else None,
                        "example_amounts": has_amounts(hit.content),
                    }
                    for hit in (e.results if e.good else [])
                ],
            }
            for e in a.evidence
        ],
        "questions": [{"question": q.question, "why": q.why} for q in a.questions],
        "unknowns": list(a.extraction.unknowns),
        "data_version": {
            "plan_facts": v.plan_facts,
            "plan_facts_needing_review": v.plan_facts_needing_review,
            "latest_verified_at": iso(v.latest_verified_at),
            "last_plan_facts_load": iso(v.last_plan_facts_load),
            "last_documents_run": iso(v.last_documents_run),
            "last_embeddings_run": iso(v.last_embeddings_run),
            "llm_model": v.llm_model,
            "embedding_model": v.embedding_model,
            "min_similarity": v.min_similarity,
        },
        "timings": a.timings,
    }
