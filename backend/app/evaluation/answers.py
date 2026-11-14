"""Score "Ask about Zoho" answers on test questions: python -m app.evaluation.answers [CSV].

Each case gives a question and what a right answer looks like:

- expected_features: catalogue features that must be in the plan table.
- must_not_features: features that must not be there (a loose match by the model).
- expected_pages: parts of help-page addresses; an answered case must cite at least one.
- should_answer: yes when the help pages answer the question, so at least one sentence
  must survive the checks; no when they do not, so no sentence may reach the screen.
- must_notices, must_not_notices: notice codes that must, or must not, appear.

The run also counts the sentences each check removed (uncited, plan or price, not
supported by its extract, absence claim), so a change to a check or a model shows up.

The real model runs, so results can vary between runs. Answers made here are not
recorded in agent_runs, so they do not change the app's stats. The router is skipped,
as with the "Ask a question" button.

With --note, the run is saved to answer_history.csv (one row per case). Each run is
compared with the last saved run for the same case file, case by case.
"""

import argparse
import csv
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.agent import pipeline
from app.agent.answer import Answered
from app.agent.llm import OllamaLLM
from app.config import settings
from app.evaluation.drafts import _pair, _split, file_hash, last_run
from app.retrieval.embeddings import OllamaEmbedder

DATA = Path(__file__).resolve().parents[2] / "data/evaluation"
DEFAULT = DATA / "answer_questions.csv"
HISTORY = DATA / "answer_history.csv"
HISTORY_COLUMNS = ("run_at", "note", "case_file", "case_file_hash", "llm_model", "case", "ok", "got",
                   "problems", "removed")
# Notice code of each sentence check -> short name used in the totals.
REMOVAL_CODES = {
    "answer_uncited_removed": "uncited",
    "answer_plan_or_price_removed": "plan or price",
    "answer_ungrounded_removed": "ungrounded",
    "answer_absence_removed": "absence",
}
_REMOVED_COUNT = re.compile(r"Removed (\d+) sentence")


@dataclass
class Case:
    name: str
    question: str
    should_answer: bool
    expected_features: list[tuple[str, str]] = field(default_factory=list)
    must_not_features: list[tuple[str, str]] = field(default_factory=list)
    # Parts of help-page addresses, such as "product-catalog/coupons".
    expected_pages: list[str] = field(default_factory=list)
    must_notices: list[str] = field(default_factory=list)
    must_not_notices: list[str] = field(default_factory=list)


def _yes_no(text: str) -> bool:
    value = text.strip().lower()
    if value not in {"yes", "no"}:
        raise ValueError(f"should_answer must be yes or no, got {text!r}")
    return value == "yes"


def load_cases(path: Path) -> list[Case]:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    cases = [
        Case(
            name=row["name"].strip(),
            question=row["question"].strip(),
            should_answer=_yes_no(row["should_answer"]),
            expected_features=[_pair(p) for p in _split(row.get("expected_features") or "", "|")],
            must_not_features=[_pair(p) for p in _split(row.get("must_not_features") or "", "|")],
            expected_pages=_split(row.get("expected_pages") or "", ";"),
            must_notices=_split(row.get("must_notices") or "", ";"),
            must_not_notices=_split(row.get("must_not_notices") or "", ";"),
        )
        for row in rows
    ]
    names = [case.name for case in cases]
    if len(set(names)) != len(names):
        raise ValueError("case names must be unique, so their history can be followed")
    return cases


def cited_urls(result: Answered) -> list[str]:
    """Addresses of the extracts the kept sentences cite, in order, without repeats."""
    urls = []
    for sentence in result.sentences:
        for number in sentence.sources:
            if 1 <= number <= len(result.sources):
                url = result.sources[number - 1].url
                if url not in urls:
                    urls.append(url)
    return urls


def _short(url: str) -> str:
    """A help-page address without the site, such as "books/help/accountant/budgets.html"."""
    return url.split("/in/", 1)[-1]


def removed(result: Answered) -> dict[str, int]:
    """Sentences each check removed, read from the notices: {"ungrounded": 2}."""
    counts = {}
    for notice in result.warnings:
        name = REMOVAL_CODES.get(notice.code)
        if name:
            found = _REMOVED_COUNT.search(notice.message)
            counts[name] = counts.get(name, 0) + (int(found.group(1)) if found else 1)
    return counts


def check(case: Case, result) -> list[str]:
    """What is wrong with the answer for this case; an empty list means it passed."""
    if not isinstance(result, Answered):
        return [f"not answered as a question ({type(result).__name__})"]
    problems = []
    shown = {(item.product, item.feature) for item in result.facts}
    problems += [f"missing feature: {product} {feature}" for product, feature in case.expected_features
                 if (product, feature) not in shown]
    problems += [f"wrong feature: {product} {feature}" for product, feature in case.must_not_features
                 if (product, feature) in shown]
    if case.should_answer:
        if not result.sentences:
            problems.append("no answer (expected one)" if result.good_evidence
                            else "no answer (expected one): no good evidence found")
        elif case.expected_pages:
            urls = cited_urls(result)
            if not any(page in url for page in case.expected_pages for url in urls):
                problems.append("no expected page cited (cited: " + ", ".join(_short(url) for url in urls) + ")")
    elif result.sentences:
        problems.append(f"answered with {len(result.sentences)} sentence(s) (expected no answer)")
    codes = {notice.code for notice in result.warnings}
    problems += [f"missing notice: {code}" for code in case.must_notices if code not in codes]
    problems += [f"unwanted notice: {code}" for code in case.must_not_notices if code in codes]
    return problems


def describe(result) -> str:
    """Short text of what came back, such as '2 sentences, 1 feature, removed 1 ungrounded'."""
    if not isinstance(result, Answered):
        return f"no answer ({getattr(result, 'route', type(result).__name__)})"
    count = len(result.sentences)
    parts = [f"{count} sentence{'' if count == 1 else 's'}" if count else
             ("no answer" if result.good_evidence else "no answer (no good evidence)")]
    if result.facts:
        parts.append(f"{len(result.facts)} feature{'' if len(result.facts) == 1 else 's'}")
    gone = removed(result)
    if gone:
        parts.append("removed " + ", ".join(f"{n} {name}" for name, n in gone.items()))
    return ", ".join(parts)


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
    rows, right, totals, began = [], 0, Counter(), time.monotonic()

    for case in cases:
        started = time.monotonic()
        gone = {}
        try:
            with Session(engine) as session:
                result = pipeline.run(session, llm, embedder, case.question, as_question=True)
            got, problems = describe(result), check(case, result)
            if isinstance(result, Answered):
                gone = removed(result)
        except Exception as exc:  # one failed answer must not stop the others
            step = getattr(exc, "zora_step", "?")
            got, problems = "failed", [f"failed at {step}: {type(exc).__name__}"]
        ok = not problems
        right += ok
        totals.update(gone)
        before = previous.get(case.name)
        change = ""
        if before and (before["ok"] == "True") != ok:
            change = "  (was right)" if not ok else "  (was wrong)"
        print(f"{'✓' if ok else '✗'} {case.name:<{width}}  {got}  [{time.monotonic() - started:.0f}s]{change}")
        for problem in problems:
            print(f"    {problem}")
        rows.append({"run_at": run_at, "note": args.note or "", "case_file": args.csv.name,
                     "case_file_hash": file_hash(args.csv), "llm_model": settings.llm_model,
                     "case": case.name, "ok": ok, "got": got, "problems": "; ".join(problems),
                     "removed": "; ".join(f"{name}: {n}" for name, n in gone.items())})

    minutes = (time.monotonic() - began) / 60
    print("─" * 50)
    print(f"{right}/{len(cases)} right · {minutes:.1f} minutes")
    print("sentences removed: " + (", ".join(f"{n} {name}" for name, n in totals.items()) or "none"))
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
