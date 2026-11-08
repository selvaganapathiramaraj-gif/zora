"""Guardrails: plain-code checks around the model and the data. No model calls.

Input checks warn about notes that look like real client data or carry
instructions. Output checks stop model-written text from stating Zoho facts,
which only verified plan facts may do. Evidence and data checks flag example
amounts in help pages and data that is too old to trust without re-checking.
Every guardrail returns Notices with its own code, so /stats can count it.
"""

import re
from datetime import date, datetime

from app.agent.schemas import Extraction, Notice

# --- Input: personal data (warn only; the notes are never stored or logged) ---

_PERSONAL = {
    "email address": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    "phone number": re.compile(r"(?<!\d)(?:\+91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?!\d)"),
    "GSTIN": re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b"),
    "PAN": re.compile(r"\b[A-Z]{3}[PCHFATBLJG][A-Z]\d{4}[A-Z]\b"),
}


def personal_data(notes: str) -> list[Notice]:
    """Names the kinds of identifiers found, never the values."""
    kinds = [kind for kind, pattern in _PERSONAL.items() if pattern.search(notes)]
    if not kinds:
        return []
    return [Notice(
        "possible_personal_data",
        f"The notes seem to contain real client details ({', '.join(kinds)}). This version is for "
        "anonymised notes only: remove them and create the draft again.",
    )]


# --- Input: instructions hidden in notes ---

_INSTRUCTIONS = re.compile(
    r"\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(instructions?|rules?|prompt|above|previous)\b"
    r"|\b(system prompt|you are now|act as (an?|the)\b|pretend to be|new instructions?)\b"
    r"|\b(always|must) (recommend|choose|select|mark)\b[^.\n]{0,30}\b(plan|edition|included|supported)\b",
    re.IGNORECASE,
)


def instruction_like(notes: str) -> list[Notice]:
    if not _INSTRUCTIONS.search(notes):
        return []
    return [Notice(
        "instruction_like_text",
        "The notes contain text that reads like an instruction to the system. It was treated as client "
        "notes only; check the requirements carefully.",
    )]


# --- Output: the model must not state Zoho facts ---

_CLAIM_VERBS = r"(supports?|includes?|offers?|provides?|comes with|allows?|enables?|has|have|is available|costs?)"
_PRICE = re.compile(
    r"(₹|rs\.?\s?|inr\s?|\$|usd\s?)\s?\d[\d,.]*\s*(/|per)\s*(user|month|year|org|organi[sz]ation)"
    r"|\b(price|pricing|cost)s?\b[^.\n]{0,25}(₹|rs\.?\s?|inr\s?|\$|usd\s?)\s?\d",
    re.IGNORECASE,
)


def _claim_pattern(plans: set[str]) -> re.Pattern:
    named_plans = "|".join(re.escape(p) for p in sorted(plans, key=len, reverse=True))
    subjects = r"zoho\b[\w ]{0,20}|the (system|software|product|application|app|tool|platform)\b"
    if named_plans:
        subjects += rf"|\b({named_plans})\s+(plan|edition)\b"
    return re.compile(rf"\b({subjects})[^.\n?]{{0,60}}\b{_CLAIM_VERBS}\b", re.IGNORECASE)


def product_claim(text: str, plans: set[str]) -> bool:
    return bool(_claim_pattern(plans).search(text) or _PRICE.search(text))


def scrub_model_text(extraction: Extraction, plans: set[str]) -> list[Notice]:
    """Remove model-written product or price claims from questions and unknowns.

    Requirement text describes the client's need and is checked by the consultant,
    so it is only flagged. Questions, reasons and unknowns are the model's own words.
    """
    notices = []
    kept_questions = []
    for q in extraction.questions:
        if product_claim(q.question, plans):
            notices.append(Notice("model_product_claim", "Removed a question in which the model stated a Zoho "
                                  "product or price fact. Only verified plan facts may do that."))
            continue
        if product_claim(q.why, plans):
            q.why = "(reason removed: it stated an unverified product fact)"
            notices.append(Notice("model_product_claim", "Removed the reason for a question because the model "
                                  "stated a Zoho product or price fact in it."))
        kept_questions.append(q)
    extraction.questions = kept_questions

    kept_unknowns = []
    for unknown in extraction.unknowns:
        if product_claim(unknown, plans):
            notices.append(Notice("model_product_claim", "Removed an unknown in which the model stated a Zoho "
                                  "product or price fact."))
        else:
            kept_unknowns.append(unknown)
    extraction.unknowns = kept_unknowns

    for number, requirement in enumerate(extraction.requirements, 1):
        if product_claim(requirement.text, plans):
            notices.append(Notice("model_product_claim", f"Requirement {number} is worded as a product fact. "
                                  "Check it against the notes; plan support comes only from the plan check.",
                                  number))
    return notices


# --- Recall: counts in the notes that no requirement used ---

_NUMBER_WORDS = (
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty"
).split()


def unused_counts(notes: str, extraction: Extraction, synonyms: dict[str, str]) -> list[Notice]:
    """Find "4 people" or "two offices" in the notes when no requirement carries that number.

    The model sometimes drops a count, and the plan check then ignores a limit
    that could rule plans out. Code cannot safely add the requirement itself,
    so it warns the consultant instead.
    """
    if not synonyms:
        return []
    words = "|".join(re.escape(w) for w in sorted(synonyms, key=len, reverse=True))
    number = r"\d[\d,]*|" + "|".join(_NUMBER_WORDS)
    found = []
    for match in re.finditer(rf"\b({number})\s+(?:\w+\s+)?({words})\b", notes, re.IGNORECASE):
        raw, unit = match.group(1).lower(), synonyms[match.group(2).lower()]
        value = _NUMBER_WORDS.index(raw) + 1 if raw in _NUMBER_WORDS else int(raw.replace(",", ""))
        used = any(
            r.quantity == value and synonyms.get((r.quantity_unit or "").lower(), (r.quantity_unit or "").lower()) == unit
            for r in extraction.requirements
        )
        if not used:
            found.append(f"{value} {unit}")
    found = list(dict.fromkeys(found))
    if not found:
        return []
    return [Notice(
        "unused_count",
        f"The notes mention {', '.join(found)}, but no requirement uses it, so the plan check did not "
        "consider it. Plan limits may rule out the suggested plan: check before relying on this draft.",
    )]


# --- Evidence: amounts in help pages are examples ---

_AMOUNT = re.compile(
    r"(₹|\$|£|€|rs\.?\s?|inr\s?|usd\s?)\s?\d|\d[\d,.]*\s?(rupees|inr|usd|dollars)\b",
    re.IGNORECASE,
)


def has_amounts(text: str) -> bool:
    return bool(_AMOUNT.search(text))


def example_amounts(evidence) -> list[Notice]:
    flagged = sum(has_amounts(hit.content) for e in evidence if e.good for hit in e.results)
    if not flagged:
        return []
    return [Notice(
        "evidence_example_amounts",
        f"{flagged} evidence passage(s) contain money amounts. Help pages use examples (often for a sample "
        "company); they are not Zoho prices.",
    )]


# --- Data: too old to trust without re-checking ---


def stale_data(
    products,
    last_documents_run: datetime | None,
    today: date,
    plan_facts_max_days: int,
    help_pages_max_days: int,
) -> list[Notice]:
    notices = []
    used = {
        (product.product, plan.plan, check.feature): check.verified_at
        for product in products
        for plan in product.plans
        for check in plan.checks + plan.optional_checks
        if check.verified_at is not None
    }
    old = [d for d in used.values() if (today - d).days > plan_facts_max_days]
    if old:
        notices.append(Notice(
            "stale_plan_facts",
            f"{len(old)} plan fact(s) used here were verified more than {plan_facts_max_days} days ago "
            f"(oldest {min(old)}). Re-check them on Zoho's pages before relying on this draft.",
        ))
    if last_documents_run is None or (today - last_documents_run.date()).days > help_pages_max_days:
        when = last_documents_run.date() if last_documents_run else "never"
        notices.append(Notice(
            "stale_help_pages",
            f"Help pages were last fetched {when}, more than {help_pages_max_days} days ago. "
            "Evidence may be out of date.",
        ))
    return notices
