"""Guardrails: plain-code checks around the model and the data. No model calls.

Input checks warn about notes that look like real client data or carry
instructions. Output checks stop model-written text from stating Zoho facts,
which only verified plan facts may do. Evidence and data checks flag example
amounts in help pages and data that is too old to trust without re-checking.
Every guardrail returns Notices with its own code, so /stats can count it.
"""

import re
from datetime import date, datetime

from app.agent.schemas import Extraction, FeatureRef, Notice, Requirement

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


COUNT_FEATURES = {"users": "Users", "locations": "Locations"}


# Features that could be stretched to cover almost any need, so the small model uses them as a
# catch-all ("room booking" -> Custom modules). A match is kept only if the requirement's own
# words ask for it.
CATCH_ALL_FEATURES = {"Custom modules": ("custom",)}


def catch_all_features(extraction: Extraction) -> list[Notice]:
    """Remove catch-all feature matches the notes do not ask for. Fails safe: the need is then
    reported as not checked, never as fitting."""
    notices = []
    for number, requirement in enumerate(extraction.requirements, 1):
        words = f"{requirement.text} {requirement.quote}".lower()
        removed = [
            ref for ref in requirement.features
            if ref.feature in CATCH_ALL_FEATURES and not any(w in words for w in CATCH_ALL_FEATURES[ref.feature])
        ]
        if not removed:
            continue
        requirement.features = [ref for ref in requirement.features if ref not in removed]
        names = sorted({ref.feature for ref in removed})
        notices.append(Notice(
            "catch_all_feature_removed",
            f"Requirement {number} was matched to {', '.join(names)}, which could be stretched to cover "
            "almost any need, but the notes do not ask for anything custom. The match was removed; "
            "if a custom build is wanted, check it yourself.",
            number,
        ))
    return notices


# Features the model reaches for when the notes name something broader. "GST invoices" are
# ordinary tax invoices; e-invoicing (reporting to the IRP for an IRN) is a separate duty.
# A match is kept only when the requirement uses one of these words.
SPECIFIC_FEATURES = {
    "e-Invoicing": ("e-invoic", "einvoic", "e invoic", "irn", "irp", "invoice registration"),
    "E-Invoicing": ("e-invoic", "einvoic", "e invoic", "irn", "irp", "invoice registration"),
}


def specific_features(extraction: Extraction) -> list[Notice]:
    """Remove matches to a specific feature that the notes do not name. Fails safe: the need
    is then reported as not checked, never as fitting."""
    notices = []
    for number, requirement in enumerate(extraction.requirements, 1):
        words = f"{requirement.text} {requirement.quote}".lower()
        removed = [
            ref for ref in requirement.features
            if ref.feature in SPECIFIC_FEATURES
            and not any(re.search(rf"\b{re.escape(w)}", words) for w in SPECIFIC_FEATURES[ref.feature])
        ]
        if not removed:
            continue
        requirement.features = [ref for ref in requirement.features if ref not in removed]
        names = sorted({ref.feature for ref in removed})
        notices.append(Notice(
            "specific_feature_removed",
            f"Requirement {number} was matched to {', '.join(names)}, but the notes do not mention it "
            "by name. The match was removed; ask the client if they need it.",
            number,
        ))
    return notices


def attach_counts(
    extraction: Extraction, catalogue: list[tuple[str, str]], synonyms: dict[str, str]
) -> list[Notice]:
    """Check every stated count of users or locations against those limits.

    The model sometimes reads "6 people" correctly but links it to no feature,
    so the plan check never sees the limit. A licence count applies to every
    product in the draft, so code links it to each product's Users or
    Locations feature. This only adds limits, so it can never make a plan fit
    that otherwise would not.
    """
    known = set(catalogue)
    products = sorted({ref.product for r in extraction.requirements for ref in r.features})
    notices = []
    for number, requirement in enumerate(extraction.requirements, 1):
        if requirement.quantity is None:
            continue
        unit = (requirement.quantity_unit or "").strip().lower()
        feature = COUNT_FEATURES.get(synonyms.get(unit, unit))
        if feature is None:
            continue
        linked = {(ref.product, ref.feature) for ref in requirement.features}
        added = [p for p in products if (p, feature) in known and (p, feature) not in linked]
        requirement.features.extend(FeatureRef(product=p, feature=feature) for p in added)
        if added:
            notices.append(Notice(
                "count_attached",
                f"Requirement {number} ({requirement.quantity} {unit}) was checked against the "
                f"{feature.lower()} limit of {', '.join(added)}.",
                number,
            ))
    return notices


def count_only_products(extraction: Extraction) -> list[Notice]:
    """Remove links to a product's Users or Locations when nothing else in the notes needs that
    product. "4 people will use the system" applies to the products the client needs; it does
    not show a need for another product, and would otherwise put that product in the draft."""
    needed = {
        ref.product for r in extraction.requirements for ref in r.features
        if ref.feature not in COUNT_FEATURES.values()
    }
    notices = []
    for number, requirement in enumerate(extraction.requirements, 1):
        removed = [ref for ref in requirement.features
                   if ref.feature in COUNT_FEATURES.values() and ref.product not in needed]
        if not removed:
            continue
        requirement.features = [ref for ref in requirement.features if ref not in removed]
        notices.append(Notice(
            "count_only_product_removed",
            f"Requirement {number} was linked to {', '.join(sorted({r.product for r in removed}))}, but nothing "
            "else in the notes needs that product, so the link was removed.",
            number,
        ))
    return notices


def _counts_in(notes: str, synonyms: dict[str, str]) -> list[tuple[int, str, str]]:
    """(value, unit, matched text) for each "4 people" or "two offices" in the notes."""
    if not synonyms:
        return []
    words = "|".join(re.escape(w) for w in sorted(synonyms, key=len, reverse=True))
    number = r"\d[\d,]*|" + "|".join(_NUMBER_WORDS)
    found = []
    for match in re.finditer(rf"\b({number})\s+(?:\w+\s+)?({words})\b", notes, re.IGNORECASE):
        raw, unit = match.group(1).lower(), synonyms[match.group(2).lower()]
        value = _NUMBER_WORDS.index(raw) + 1 if raw in _NUMBER_WORDS else int(raw.replace(",", ""))
        found.append((value, unit, match.group(0)))
    return found


def add_stated_counts(notes: str, extraction: Extraction, synonyms: dict[str, str]) -> list[Notice]:
    """Add a count of users or locations that the model dropped, when it is unambiguous.

    Only when the notes state exactly one number for that unit ("about 7 staff use the
    accounts") and no requirement carries a number in that unit. Two different numbers
    ("40 staff, 3 people in accounts") are left to the consultant (see unused_counts). A
    count only adds a limit, so it can never make a plan fit that otherwise would not; it
    may at most rule out a plan that would serve fewer people, which the notice explains.
    Nothing is added when no product is in the draft, because there is no limit to check.
    """
    if not any(r.features for r in extraction.requirements):
        return []
    carried = {
        synonyms.get((r.quantity_unit or "").strip().lower(), (r.quantity_unit or "").strip().lower())
        for r in extraction.requirements if r.quantity is not None
    }
    notices = []
    for unit in COUNT_FEATURES:
        stated = [(value, text) for value, found_unit, text in _counts_in(notes, synonyms) if found_unit == unit]
        if unit in carried or len({value for value, _ in stated}) != 1:
            continue
        value, text = stated[0]
        extraction.requirements.append(Requirement(
            text=f"{value} {unit}", quote=text, kind="explicit", mandatory=True,
            quantity=value, quantity_unit=unit,
        ))
        number = len(extraction.requirements)
        notices.append(Notice(
            "count_added",
            f"The notes say \"{text}\" but the AI did not list it, so requirement {number} ({value} {unit}) "
            f"was added by code. If fewer {unit} will need the system, change the number before relying on "
            "the plan.",
            number,
        ))
    return notices


def unused_counts(notes: str, extraction: Extraction, synonyms: dict[str, str]) -> list[Notice]:
    """Find "4 people" or "two offices" in the notes when no requirement carries that number.

    The model sometimes drops a count, and the plan check then ignores a limit
    that could rule plans out. add_stated_counts adds a single unambiguous count;
    anything left (two different numbers, or no product to check) is warned about.
    """
    found = []
    for value, unit, _ in _counts_in(notes, synonyms):
        # Used only if a requirement carries the number AND is linked to a feature;
        # a count with no feature never reaches the plan check.
        used = any(
            r.quantity == value
            and r.features
            and synonyms.get((r.quantity_unit or "").lower(), (r.quantity_unit or "").lower()) == unit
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
