"""The agent's fixed steps, in order. Each step is a separate module.

Client notes are commercially sensitive: they are not stored or logged here.
Only a short fingerprint is kept, so a report can be matched to its input.
"""

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent import answer, eligibility, evidence, extract, guardrails, router
from app.agent.eligibility import CONDITIONAL, ProductResult
from app.agent.llm import LLM
from app.agent.schemas import Extraction, Notice, Question
from app.config import settings
from app.db.models import Feature, IngestionRun, Plan, PlanFeature, Product
from app.ingestion.plan_facts import ALLOWED_PRODUCTS
from app.retrieval.embeddings import Embedder
from app.retrieval.search import MIN_SIMILARITY, has_good_evidence


@dataclass
class DataVersion:
    plan_facts: int
    plan_facts_needing_review: int
    latest_verified_at: date | None
    last_plan_facts_load: datetime | None
    last_documents_run: datetime | None
    last_embeddings_run: datetime | None
    llm_model: str
    embedding_model: str
    min_similarity: float | None


@dataclass
class Assessment:
    notes_fingerprint: str
    created_at: datetime
    extraction: Extraction
    warnings: list[Notice]
    products: list[ProductResult]
    evidence: list[evidence.Evidence]
    questions: list[Question]
    data_version: DataVersion
    timings: dict[str, float] = field(default_factory=dict)


@dataclass
class Routed:
    """The router judged the text not to be client notes, so no draft was made."""

    route: str
    notes_fingerprint: str
    created_at: datetime
    warnings: list[Notice]
    timings: dict[str, float] = field(default_factory=dict)


def catalogue(session: Session) -> list[tuple[str, str]]:
    """Features with at least one verified plan fact, as (product, feature)."""
    rows = session.execute(
        select(Product.name, Feature.name)
        .join(Feature, Feature.product_id == Product.id)
        .where(Product.name.in_(ALLOWED_PRODUCTS))
        .where(select(PlanFeature.id).where(PlanFeature.feature_id == Feature.id).exists())
        .order_by(Product.name, Feature.name)
    ).all()
    return [(product, feature) for product, feature in rows]


def plan_names(session: Session) -> set[str]:
    return set(session.scalars(select(Plan.name).distinct()))


def descriptions(session: Session) -> dict[tuple[str, str], str]:
    rows = session.execute(
        select(Product.name, Feature.name, Feature.description)
        .join(Feature, Feature.product_id == Product.id)
        .where(Feature.description.is_not(None))
    ).all()
    return {(product, feature): text for product, feature, text in rows}


def data_version(session: Session, llm: LLM, embedder: Embedder) -> DataVersion:
    def last_run(run_type: str):
        return session.scalar(
            select(func.max(IngestionRun.finished_at)).where(
                IngestionRun.run_type == run_type, IngestionRun.status == "succeeded"
            )
        )

    return DataVersion(
        plan_facts=session.scalar(select(func.count()).select_from(PlanFeature)) or 0,
        plan_facts_needing_review=session.scalar(
            select(func.count()).select_from(PlanFeature).where(PlanFeature.needs_review)
        )
        or 0,
        latest_verified_at=session.scalar(select(func.max(PlanFeature.verified_at))),
        last_plan_facts_load=last_run("plan_facts"),
        last_documents_run=last_run("documents"),
        last_embeddings_run=last_run("embeddings"),
        llm_model=llm.model,
        embedding_model=embedder.model,
        min_similarity=MIN_SIMILARITY.get(embedder.model),
    )


def _limit_questions(products: list[ProductResult], extraction: Extraction) -> list[Question]:
    """Ask for a quantity when a limited feature cannot be judged without it."""
    questions = []
    for product in products:
        for plan in product.plans:
            for check in plan.checks:
                requirement = extraction.requirements[check.requirement - 1]
                # A stated number is not asked again; a plan with no published limit is a
                # question for Zoho, which the plan check already says.
                # A limit with no number (such as "2-way matching only") is not a quantity to ask for.
                if (check.availability == "limited" and check.outcome == CONDITIONAL
                        and requirement.quantity is None and check.limit_value is not None):
                    questions.append(
                        Question(
                            question=f"How much does the client need for {check.feature} (requirement "
                            f"{check.requirement}: {requirement.text})?",
                            why=f"{product.product} limits this by plan, so the answer can change the plan.",
                        )
                    )
    return list({q.question: q for q in questions}.values())


def fingerprint(notes: str) -> str:
    return hashlib.sha256(notes.encode()).hexdigest()[:12]


def ask(session: Session, llm: LLM, embedder: Embedder, question: str, warnings: list[Notice],
        started: datetime, timings: dict[str, float], clock=datetime.now) -> answer.Answered:
    """Answer a question about Zoho: plan facts by code, explanation from help pages only.
    On failure the exception gains `zora_step` and `zora_timings`."""
    step = "features"
    mark = clock(timezone.utc)

    def lap(name: str) -> None:
        nonlocal mark
        now = clock(timezone.utc)
        timings[name] = (now - mark).total_seconds()
        mark = now

    try:
        known = catalogue(session)
        features = answer.pick_features(llm, question, known, descriptions(session))
        facts = answer.plan_facts(session, features)
        lap("features")
        step = "search"
        products = answer.named_products(question) or sorted({product for product, _ in features})
        sources = answer.find_sources(session, embedder, question, products)
        good = has_good_evidence(sources, embedder.model)
        lap("search")
        sentences = []
        if good:
            step = "answer"
            sentences, notices = answer.check_sentences(
                answer.explain(llm, question, sources), len(sources), plan_names(session),
                extracts=[hit.content for hit in sources], question=question)
            warnings = warnings + notices
            lap("answer")
    except Exception as exc:
        exc.zora_step = step
        exc.zora_timings = timings
        raise
    old = [f for item in facts for f in item.plans
           if (started.date() - f.verified_at).days > settings.plan_facts_max_age_days]
    if old:
        warnings = warnings + [Notice("stale_plan_facts", f"{len(old)} plan fact(s) shown here were verified more "
                                      f"than {settings.plan_facts_max_age_days} days ago; re-check them on Zoho's site.")]
    return answer.Answered(fingerprint(question), started, sentences, sources if good else [], good, facts,
                           warnings, timings)


def run(session: Session, llm: LLM, embedder: Embedder, notes: str, clock=datetime.now,
        as_notes: bool = False, as_question: bool = False) -> Assessment | Routed | answer.Answered:
    """Run every step. On failure the exception gains `zora_step` and `zora_timings`.

    The router goes first, unless the consultant chose to send the text as client notes
    (`as_notes`) or as a question (`as_question`). A question about Zoho is answered; other
    text that is not client notes returns a Routed, with no draft.
    """
    timings = {}
    started = clock(timezone.utc)
    step = "catalogue"

    def lap(name: str, began: datetime) -> datetime:
        now = clock(timezone.utc)
        timings[name] = (now - began).total_seconds()
        return now

    try:
        input_notices = guardrails.personal_data(notes) + guardrails.instruction_like(notes)
        mark = started
        if as_notes:
            input_notices.append(Notice("sent_as_notes", "You chose to treat this text as client notes."))
        elif as_question:
            input_notices.append(Notice("sent_as_question", "You chose to ask this as a question about Zoho."))
            return ask(session, llm, embedder, notes, input_notices, started, timings, clock)
        else:
            step = "route"
            decision = router.route(llm, notes)
            mark = lap("route", started)
            if decision.fallback:
                input_notices.append(Notice(
                    "router_unavailable",
                    "The check for what kind of text this is did not answer, so it was treated as client notes.",
                ))
            elif decision.route == router.ZOHO_QUESTION:
                return ask(session, llm, embedder, notes, input_notices, started, timings, clock)
            elif decision.route != router.CLIENT_NOTES:
                return Routed(decision.route, fingerprint(notes), started, input_notices, timings)
        step = "catalogue"
        known = catalogue(session)
        step = "extract"
        meanings = descriptions(session)
        extraction, warnings = extract.extract(llm, notes, known, descriptions=meanings)
        warnings = input_notices + warnings + guardrails.scrub_model_text(extraction, plan_names(session))
        warnings += extract.second_look(llm, extraction, known, meanings)
        warnings += guardrails.catch_all_features(extraction)
        warnings += guardrails.specific_features(extraction)
        mark = lap("extract", mark)
        step = "eligibility"
        for number, requirement in enumerate(extraction.requirements, 1):
            if requirement.quantity is not None and not requirement.mandatory:
                unit = f" {requirement.quantity_unit}" if requirement.quantity_unit else ""
                warnings.append(Notice(
                    "quantity_made_mandatory",
                    f"Requirement {number} states a number ({requirement.quantity}{unit}), "
                    "so it is treated as a must-have limit.",
                    number,
                ))
        synonyms = eligibility.load_unit_synonyms()
        warnings += guardrails.count_only_products(extraction)
        warnings += guardrails.add_stated_counts(notes, extraction, synonyms)
        warnings += guardrails.attach_counts(extraction, known, synonyms)
        warnings += guardrails.unused_counts(notes, extraction, synonyms)
        products = eligibility.assess(session, extraction.requirements, synonyms=synonyms)
        mark = lap("eligibility", mark)
        step = "evidence"
        found = evidence.gather(session, embedder, extraction.requirements)
        lap("evidence", mark)
        warnings += guardrails.example_amounts(found)
        step = "report"
        version = data_version(session, llm, embedder)
        warnings += guardrails.stale_data(
            products,
            version.last_documents_run,
            started.date(),
            settings.plan_facts_max_age_days,
            settings.help_pages_max_age_days,
        )
    except Exception as exc:
        if not hasattr(exc, "zora_step"):  # ask() sets its own step
            exc.zora_step = step
            exc.zora_timings = timings
        raise

    if not known:
        warnings.insert(0, Notice(
            "no_plan_facts",
            "No plan facts are loaded, so no requirement could be matched to a catalogue feature "
            "and no plan could be checked.",
        ))
    same = lambda text: " ".join(text.lower().split()).rstrip("?. ")
    questions = list({same(q.question): q for q in extraction.questions + _limit_questions(products, extraction)}.values())
    # The model sometimes writes the same point as a question and as an unknown.
    asked = {same(q.question) for q in questions}
    extraction.unknowns = list({same(u): u for u in extraction.unknowns if same(u) not in asked}.values())
    return Assessment(
        notes_fingerprint=fingerprint(notes),
        created_at=started,
        extraction=extraction,
        warnings=warnings,
        products=products,
        evidence=found,
        questions=questions,
        data_version=version,
        timings=timings,
    )
