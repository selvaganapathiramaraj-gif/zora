"""The /stats page: how the agent is doing, from agent_runs only (no client content)."""

import html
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
    "quantity_made_mandatory": "Stated number made a must-have limit",
    "possible_personal_data": "Notes looked like real client data",
    "instruction_like_text": "Notes contained instruction-like text",
    "model_product_claim": "Model stated a product or price fact (removed or flagged)",
    "evidence_example_amounts": "Evidence contained example amounts",
    "stale_plan_facts": "Plan facts older than the limit",
    "stale_help_pages": "Help pages older than the limit",
    "unused_count": "Count in notes not used by any requirement",
}


def collect(engine: Engine, window: int = WINDOW) -> dict:
    with Session(engine) as session:
        runs = session.scalars(select(AgentRun).order_by(AgentRun.created_at.desc()).limit(window)).all()
        session.expunge_all()
    ok = [r for r in runs if r.status == "succeeded"]
    total = lambda key: sum(r.counts.get(key, 0) for r in ok)
    requirements = total("requirements")
    evidence = total("evidence_good") + total("evidence_weak")
    notices = Counter()
    for r in ok:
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
        "failed": len(runs) - len(ok),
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


def _pct(value) -> str:
    return "–" if value is None else f"{value:.0%}"


def render(data: dict, recent: int = 20) -> str:
    e = html.escape
    tiles = [
        ("Drafts", str(data["count"])),
        ("Failed", f"{data['failed']}" + (f" ({', '.join(f'{k}: {v}' for k, v in data['failed_steps'].items())})"
                                          if data["failed"] else "")),
        ("Median time", "–" if data["median_seconds"] is None else f"{data['median_seconds']} s"),
        ("Median reading time", "–" if data["median_extract"] is None else f"{data['median_extract']} s"),
        ("Requirements read", str(data["requirements"])),
        ("Matched no feature", _pct(data["unmapped_share"])),
        ("No good evidence", _pct(data["weak_evidence_share"])),
    ]
    out = ['<p class="note">From the last %d drafts. No client notes or requirement wording are stored.</p>'
           % data["count"]]
    out.append('<div class="tiles">' + "".join(
        f'<div class="tile"><div class="label">{e(k)}</div><div class="value">{e(v)}</div></div>' for k, v in tiles
    ) + "</div>")

    out.append("<h2>Guardrails and warnings</h2>")
    if data["notices"]:
        out.append("<table><tr><th>Warning</th><th>Times</th></tr>" + "".join(
            f"<tr><td>{e(NOTICE_LABELS.get(code, code))}</td><td>{n}</td></tr>"
            for code, n in data["notices"].most_common()
        ) + "</table>")
    else:
        out.append("<p>None yet.</p>")

    out.append("<h2>Recommendations</h2>")
    if data["recommendations"]:
        out.append("<table><tr><th>Product and plan</th><th>Times</th></tr>" + "".join(
            f"<tr><td>{e(k)}</td><td>{n}</td></tr>" for k, n in data["recommendations"].most_common()
        ) + "</table>")
    else:
        out.append("<p>None yet.</p>")

    out.append("<h2>Recent drafts</h2>")
    if not data["runs"]:
        out.append("<p>No drafts yet.</p>")
    else:
        rows = []
        for r in data["runs"][:recent]:
            c = r.counts
            status = "OK" if r.status == "succeeded" else f"Failed at {r.failed_step} ({r.error_kind})"
            plans = "; ".join(f"{i['product']}: {i['recommended'] or 'none'}" for i in r.results) or "–"
            reqs = f"{c.get('requirements', '–')} ({c.get('unmapped', 0)} unmatched)" if c else "–"
            weak = str(c.get("evidence_weak", "–")) if c else "–"
            notice_count = sum(r.notices.values()) if r.notices else 0
            rows.append(
                f"<tr><td>{r.created_at:%Y-%m-%d %H:%M}</td><td>{e(status)}</td><td>{float(r.duration_seconds):.0f} s</td>"
                f"<td>{e(reqs)}</td><td>{e(weak)}</td><td>{notice_count}</td><td>{e(plans)}</td>"
                f"<td><code>{e(r.notes_fingerprint)}</code></td></tr>"
            )
        out.append(
            "<table><tr><th>When (UTC)</th><th>Result</th><th>Time</th><th>Requirements</th>"
            "<th>No good evidence</th><th>Warnings</th><th>Suggested plans</th><th>Fingerprint</th></tr>"
            + "".join(rows) + "</table>"
        )
    return "\n".join(out)
