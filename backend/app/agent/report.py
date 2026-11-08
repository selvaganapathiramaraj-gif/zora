"""Step 4: write the draft report. Plain code, so it can only say what the steps found."""

from app.agent.eligibility import CONDITIONAL, FAIL, PASS
from app.agent.guardrails import has_amounts
from app.agent.pipeline import Assessment

_LABEL = {PASS: "Pass", CONDITIONAL: "Conditional", FAIL: "Fail"}
_KIND = {"explicit": "Stated", "inferred": "Inferred", "assumption": "Assumption"}


def _cell(value: str) -> str:
    return value.replace("|", "/").replace("\n", " ")


def render(assessment: Assessment) -> str:
    a = assessment
    requirements = a.extraction.requirements
    out = [
        "# Draft recommendation",
        "",
        "> **Draft for consultant review.** Not a final proposal until a consultant approves it.",
        "> Plan eligibility comes only from verified plan facts. Help pages are supporting evidence.",
        "",
        f"Notes fingerprint `{a.notes_fingerprint}` · created {a.created_at:%Y-%m-%d %H:%M} UTC",
        "",
    ]
    if a.warnings:
        out += ["## Warnings", ""] + [f"- {w.message}" for w in a.warnings] + [""]

    out += ["## Recommendation", ""]
    if not a.products:
        out += ["No product could be checked: no requirement matched a verified catalogue feature.", ""]
    for product in a.products:
        if not product.mandatory:
            out.append(f"- **{product.product}:** only optional requirements map here, so no plan is suggested.")
        elif not product.plans:
            out.append(f"- **{product.product}:** no plans are loaded for this product.")
        elif product.recommended is None:
            out.append(f"- **{product.product}:** no plan meets every mandatory requirement with verified facts.")
        else:
            plan = product.recommended
            note = "" if plan.outcome == PASS else " (conditional: see the conditions below)"
            out.append(f"- **{product.product}: {plan.plan}**, the lowest plan that fits{note}.")
    if any(w.code == "unused_count" for w in a.warnings):
        out.append("")
        out.append("**Caution:** the notes mention a number of users or locations that the plan check did not "
                   "use. A higher plan may be needed. See Warnings.")
    out.append("")

    out += [
        "## Requirements",
        "",
        "| # | Requirement | Source | Must have | Quantity | Mapped features |",
        "|---|---|---|---|---|---|",
    ]
    for n, r in enumerate(requirements, 1):
        quantity = f"{r.quantity} {r.quantity_unit or ''}".strip() if r.quantity is not None else ""
        features = ", ".join(f"{f.product}: {f.feature}" for f in r.features) or "none"
        source = _KIND[r.kind] + (" (quote checked)" if r.quote_found else "")
        out.append(
            f"| {n} | {_cell(r.text)} | {source} | {'Yes' if r.mandatory else 'No'} | {quantity} | {_cell(features)} |"
        )
    out.append("")

    for product in a.products:
        if not product.plans:
            continue
        out += [f"## {product.product}: plan check", ""]
        for plan in product.plans:
            out.append(f"**{plan.plan}** (order {plan.plan_order}): {_LABEL[plan.outcome]}")
            labelled = [(c, "") for c in plan.checks] + [(c, " (optional)") for c in plan.optional_checks]
            for c, optional in labelled:
                source = f" Source: {c.source_url}, verified {c.verified_at}." if c.source_url else ""
                out.append(f"- Req {c.requirement}{optional}, {c.feature}: {_LABEL[c.outcome]}. {c.reason}{source}")
            out.append("")

    out += ["## Evidence from Zoho help pages", ""]
    for e in a.evidence:
        out.append(f"**Req {e.requirement}: {_cell(requirements[e.requirement - 1].text)}**")
        if not e.good:
            out.append("- No good evidence found in the help pages.")
        for hit in e.results if e.good else []:
            similarity = f", similarity {hit.similarity:.2f}" if hit.similarity is not None else ""
            amounts = " *Contains example amounts, not Zoho prices.*" if has_amounts(hit.content) else ""
            out.append(f"- {hit.heading_path} ({hit.product}{similarity}): {hit.url}{amounts}")
        out.append("")

    unverified = [
        (product.product, plan.plan, c)
        for product in a.products
        for plan in product.plans
        for c in plan.checks
        if c.unverified
    ]
    out += ["## Unverified items", ""]
    if unverified:
        out += [f"- {p} {plan}, {c.feature}: {c.reason}" for p, plan, c in unverified]
    unmapped = [n for n, r in enumerate(requirements, 1) if not r.features]
    if unmapped:
        out.append(f"- Requirements {', '.join(map(str, unmapped))} matched no verified feature and were not checked.")
    if not unverified and not unmapped:
        out.append("- None.")
    out.append("")

    out += ["## Open questions", ""]
    out += [f"- {q.question} *Why: {q.why}*" for q in a.questions] or ["- None."]
    out += ["", "## Unknowns", ""]
    out += [f"- {u}" for u in a.extraction.unknowns] or ["- None."]

    v = a.data_version

    def when(value) -> str:
        return value.strftime("%Y-%m-%d %H:%M") if value else "never"

    out += [
        "",
        "## Limitations",
        "",
        "- No prices or costs are calculated in this version.",
        "- Amounts in help pages are examples (often for a sample company), not Zoho prices.",
        "- Requirements were read by a local language model and may be incomplete; check them against the notes.",
        "",
        "## Data used",
        "",
        f"- Plan facts: {v.plan_facts} ({v.plan_facts_needing_review} needing review), latest verified "
        f"{v.latest_verified_at or 'n/a'}, last loaded {when(v.last_plan_facts_load)}",
        f"- Help pages: last fetched {when(v.last_documents_run)}, last embedded {when(v.last_embeddings_run)}",
        f"- Models: {v.llm_model} (reading notes), {v.embedding_model} (search, evidence threshold {v.min_similarity})",
        "",
    ]
    return "\n".join(out)
