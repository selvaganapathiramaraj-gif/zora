"""Run whole drafts on test notes and check the plans: python -m app.evaluation.drafts [CSV].

Each case gives fictional notes and the plan expected for each product, read from
the verified plan facts. A case passes only when the draft suggests exactly those
products and plans: an extra product, a missing one, or a different plan is a miss.
A case can also require notice codes (such as a guardrail warning), forbid
feature matches (such as "Warehouse management" for one warehouse), allow a fair
alternative product (may_also_plans), and accept the router stopping text that
has no finance need (accepted_routes).

The real model runs, so results can vary between runs. Drafts made here are not
recorded in agent_runs, so they do not change the app's stats.

With --note, the run is saved to draft_history.csv (one row per case). Each run is
compared with the last saved run for the same case file, case by case.
"""

import argparse
import csv
import hashlib
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.agent import pipeline, router
from app.agent.answer import Answered
from app.agent.eligibility import PASS
from app.agent.llm import OllamaLLM
from app.config import settings
from app.retrieval.embeddings import OllamaEmbedder

DATA = Path(__file__).resolve().parents[2] / "data/evaluation"
DEFAULT = DATA / "draft_cases.csv"
HISTORY = DATA / "draft_history.csv"
HISTORY_COLUMNS = ("run_at", "note", "case_file", "case_file_hash", "llm_model", "case", "ok", "got", "problems")


@dataclass
class Case:
    name: str
    notes: str
    expected: dict[str, str]  # product -> plan; empty means no plan should be suggested
    must_notices: list[str] = field(default_factory=list)
    must_not_features: list[tuple[str, str]] = field(default_factory=list)
    # Other products that may also be suggested without a miss, such as a fair alternative.
    may_also: dict[str, str] = field(default_factory=dict)
    # Routes that count as right: off_topic is right for notes with no finance need.
    accepted_routes: list[str] = field(default_factory=lambda: [router.CLIENT_NOTES])


def _split(text: str, sep: str) -> list[str]:
    return [part.strip() for part in text.split(sep) if part.strip()]


def _pair(text: str) -> tuple[str, str]:
    product, _, rest = text.partition(":")
    if not rest.strip():
        raise ValueError(f"expected 'Product: name', got {text!r}")
    return product.strip(), rest.strip()


def load_cases(path: Path) -> list[Case]:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    cases = [
        Case(
            name=row["name"].strip(),
            notes=row["notes"],
            expected=dict(_pair(p) for p in _split(row["expected_plans"], "|")),
            must_notices=_split(row.get("must_notices") or "", ";"),
            must_not_features=[_pair(p) for p in _split(row.get("must_not_features") or "", ";")],
            may_also=dict(_pair(p) for p in _split(row.get("may_also_plans") or "", "|")),
            accepted_routes=_split(row.get("accepted_routes") or "", ";") or [router.CLIENT_NOTES],
        )
        for row in rows
    ]
    names = [case.name for case in cases]
    if len(set(names)) != len(names):
        raise ValueError("case names must be unique, so their history can be followed")
    return cases


def suggested(result) -> dict[str, str]:
    """Product -> recommended plan. A routed or answered result (no draft) suggests nothing."""
    if isinstance(result, (pipeline.Routed, Answered)):
        return {}
    return {p.product: p.recommended.plan for p in result.products if p.recommended}


def check(case: Case, result) -> list[str]:
    """What is wrong with the draft for this case; an empty list means it passed."""
    if isinstance(result, (pipeline.Routed, Answered)):  # routed, or answered as a question
        return [] if result.route in case.accepted_routes else [f"stopped by the router as {result.route}"]
    problems = []
    got = suggested(result)
    for product, plan in got.items():
        if product not in case.expected and case.may_also.get(product) != plan:
            problems.append(f"extra product: {product} {plan}")
    for product, plan in case.expected.items():
        if product not in got:
            problems.append(f"no plan for {product} (expected {plan})")
        elif got[product] != plan:
            problems.append(f"{product}: got {got[product]}, expected {plan}")
    codes = {notice.code for notice in result.warnings}
    problems += [f"missing notice: {code}" for code in case.must_notices if code not in codes]
    matched = {(ref.product, ref.feature) for r in result.extraction.requirements for ref in r.features}
    problems += [f"wrong match: {product} {feature}" for product, feature in case.must_not_features
                 if (product, feature) in matched]
    return problems


def describe(result) -> str:
    """Short text of what the draft suggested, such as 'Zoho Books Premium (fits)'."""
    if isinstance(result, (pipeline.Routed, Answered)):
        return f"no draft ({result.route})"
    parts = [f"{p.product} {p.recommended.plan} ({'fits' if p.recommended.outcome == PASS else 'fits, check'})"
             for p in result.products if p.recommended]
    return " + ".join(parts) or "no plan"


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def last_run(history: Path, case_file: str) -> dict[str, dict]:
    """The last saved run for this case file, as case -> row."""
    if not history.exists():
        return {}
    with history.open(newline="", encoding="utf-8") as handle:
        rows = [row for row in csv.DictReader(handle) if row["case_file"] == case_file]
    if not rows:
        return {}
    latest = rows[-1]["run_at"]
    return {row["case"]: row for row in rows if row["run_at"] == latest}


def save_run(history: Path, rows: list[dict]) -> None:
    new = not history.exists()
    with history.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=HISTORY_COLUMNS)
        if new:
            writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--only", action="append", metavar="NAME", help="run only this case (repeatable)")
    parser.add_argument("--note", help="what changed since the last run; saves this run to the history")
    args = parser.parse_args(argv)

    cases = load_cases(args.csv)
    if args.only:
        unknown = set(args.only) - {case.name for case in cases}
        if unknown:
            parser.error(f"no such case: {', '.join(sorted(unknown))}")
        cases = [case for case in cases if case.name in args.only]

    llm = OllamaLLM(settings.ollama_url, settings.llm_model)
    embedder = OllamaEmbedder(settings.ollama_url, settings.embedding_model)
    engine = create_engine(settings.database_url)
    previous = last_run(HISTORY, args.csv.name)
    run_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    width = max(len(case.name) for case in cases)
    rows, right, extra, began = [], 0, 0, time.monotonic()

    for case in cases:
        started = time.monotonic()
        try:
            with Session(engine) as session:
                result = pipeline.run(session, llm, embedder, case.notes)
            got, problems = describe(result), check(case, result)
        except Exception as exc:  # one failed draft must not stop the others
            step = getattr(exc, "zora_step", "?")
            got, problems = "failed", [f"failed at {step}: {type(exc).__name__}"]
        ok = not problems
        right += ok
        extra += sum(p.startswith("extra product") for p in problems)
        before = previous.get(case.name)
        change = ""
        if before and (before["ok"] == "True") != ok:
            change = "  (was right)" if not ok else "  (was wrong)"
        print(f"{'✓' if ok else '✗'} {case.name:<{width}}  {got}  [{time.monotonic() - started:.0f}s]{change}")
        for problem in problems:
            print(f"    {problem}")
        rows.append({"run_at": run_at, "note": args.note or "", "case_file": args.csv.name,
                     "case_file_hash": file_hash(args.csv), "llm_model": settings.llm_model,
                     "case": case.name, "ok": ok, "got": got, "problems": "; ".join(problems)})

    minutes = (time.monotonic() - began) / 60
    print("─" * 50)
    print(f"{right}/{len(cases)} right · {extra} extra products · {minutes:.1f} minutes")
    if previous:
        before_right = sum(row["ok"] == "True" for name, row in previous.items()
                           if name in {case.name for case in cases})
        same_file = next(iter(previous.values()))["case_file_hash"] == file_hash(args.csv)
        print(f"last saved run: {before_right} right on these cases"
              f"{'' if same_file else ' (the case file has changed since, so compare with care)'}")
    if args.note:
        save_run(HISTORY, rows)
        print(f"saved to {HISTORY.name}")
    return 0 if right == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
