"""Observability: one record per draft, holding no client content.

Each run records timings, versions, counts, guardrail codes and outcomes in
`agent_runs`, and writes one log line. Never the notes, the requirement
wording, quotes, questions, or error messages (which can quote model output).
Recording must never break a draft: a recording failure is logged and ignored.
"""

import logging
import time
from collections import Counter
from collections.abc import Callable

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.agent import pipeline
from app.agent.answer import Answered
from app.agent.llm import LLM
from app.agent.pipeline import Assessment, Routed
from app.db.models import AgentRun
from app.retrieval.embeddings import Embedder

log = logging.getLogger("zora.agent")


def summary(assessment: Assessment) -> dict:
    """Counts, guardrail codes and outcomes for one draft. No client text."""
    requirements = assessment.extraction.requirements
    counts = {
        "requirements": len(requirements),
        "mandatory": sum(r.mandatory for r in requirements),
        "explicit": sum(r.kind == "explicit" for r in requirements),
        "inferred": sum(r.kind == "inferred" for r in requirements),
        "assumption": sum(r.kind == "assumption" for r in requirements),
        "quote_found": sum(r.quote_found for r in requirements),
        "with_quantity": sum(r.quantity is not None for r in requirements),
        "mapped": sum(bool(r.features) for r in requirements),
        "unmapped": sum(not r.features for r in requirements),
        "evidence_good": sum(e.good for e in assessment.evidence),
        "evidence_weak": sum(not e.good for e in assessment.evidence),
        "questions": len(assessment.questions),
        "unknowns": len(assessment.extraction.unknowns),
    }
    results = [
        {
            "product": p.product,
            "recommended": p.recommended.plan if p.recommended else None,
            "outcome": p.recommended.outcome if p.recommended else "none",
            "plans_checked": len(p.plans),
            "unverified_checks": sum(c.unverified for plan in p.plans for c in plan.checks),
        }
        for p in assessment.products
    ]
    return {"counts": counts, "notices": dict(Counter(n.code for n in assessment.warnings)), "results": results}


def _save(engine: Engine, record: AgentRun) -> None:
    try:
        with Session(engine) as session, session.begin():
            session.add(record)
    except Exception as exc:  # observability must not break the draft
        log.warning("could not record agent run: %s", type(exc).__name__)


def run_and_record(
    engine: Engine,
    llm: LLM,
    embedder: Embedder,
    notes: str,
    run: Callable = pipeline.run,
    user_id: str | None = None,
    as_notes: bool = False,
    as_question: bool = False,
) -> Assessment | Routed | Answered:
    """Run the agent, record the outcome, and return the result or re-raise the error.
    A question is recorded as counts and codes only, like a draft: never its wording."""
    started = time.perf_counter()
    base = {
        "user_id": user_id,
        "notes_fingerprint": pipeline.fingerprint(notes),
        "notes_chars": len(notes),
        "llm_model": llm.model,
        "embedding_model": embedder.model,
    }
    try:
        with Session(engine) as session:
            if as_question:
                assessment = run(session, llm, embedder, notes, as_notes=as_notes, as_question=True)
            else:
                assessment = run(session, llm, embedder, notes, as_notes=as_notes)
    except Exception as exc:
        duration = round(time.perf_counter() - started, 2)
        step = getattr(exc, "zora_step", "unknown")
        _save(engine, AgentRun(
            status="failed", failed_step=step, error_kind=type(exc).__name__,
            duration_seconds=duration, timings=getattr(exc, "zora_timings", {}), **base,
        ))
        log.warning("draft failed step=%s error=%s seconds=%s fingerprint=%s",
                    step, type(exc).__name__, duration, base["notes_fingerprint"])
        raise

    duration = round(time.perf_counter() - started, 2)
    if isinstance(assessment, Answered):
        counts = {
            "features": len(assessment.facts),
            "sources": len(assessment.sources),
            "sentences": len(assessment.sentences),
            "evidence_good": int(assessment.good_evidence),
        }
        notices = dict(Counter(n.code for n in assessment.warnings))
        _save(engine, AgentRun(status="answered", duration_seconds=duration, timings=assessment.timings,
                               counts=counts, notices=notices, **base))
        log.info("question answered seconds=%s counts=%s notices=%s fingerprint=%s",
                 duration, counts, notices, base["notes_fingerprint"])
        return assessment
    if isinstance(assessment, Routed):
        notices = dict(Counter(n.code for n in assessment.warnings))
        notices[f"routed_{assessment.route}"] = 1
        _save(engine, AgentRun(status="routed", duration_seconds=duration, timings=assessment.timings,
                               notices=notices, **base))
        log.info("draft routed route=%s seconds=%s fingerprint=%s",
                 assessment.route, duration, base["notes_fingerprint"])
        return assessment
    facts = summary(assessment)
    version = assessment.data_version
    _save(engine, AgentRun(
        status="succeeded", duration_seconds=duration, timings=assessment.timings,
        plan_facts=version.plan_facts, plan_facts_needing_review=version.plan_facts_needing_review,
        latest_verified_at=version.latest_verified_at, **facts, **base,
    ))
    log.info("draft ok seconds=%s requirements=%s unmapped=%s weak_evidence=%s notices=%s fingerprint=%s",
             duration, facts["counts"]["requirements"], facts["counts"]["unmapped"],
             facts["counts"]["evidence_weak"], facts["notices"], base["notes_fingerprint"])
    return assessment
