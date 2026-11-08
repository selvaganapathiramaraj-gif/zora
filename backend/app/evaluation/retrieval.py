"""Score search against questions with known correct pages, and keep a history.

Usage: python -m app.evaluation.retrieval [PATH] [-k 5] [--note "what changed"]

Each question lists the page URLs that count as a correct answer, separated
by "|". A question is a hit if any of them appears in the top k results.
All three search modes are scored so they can be compared.

Every run is compared with the last saved run for the same question file.
With --note, the run is saved: totals go to history.csv and each question's
rank to question_history.csv, along with the page and chunk counts, search
settings and a fingerprint of the question file. A changed fingerprint means
the answer lists were edited, so the scores are not directly comparable.
"""

import argparse
import csv
import hashlib
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.config import settings
from app.retrieval import search as search_module
from app.retrieval.embeddings import Embedder, OllamaEmbedder
from app.retrieval.search import MODES, search

DEFAULT_PATH = Path("data/evaluation/retrieval_questions.csv")
HISTORY_PATH = Path("data/evaluation/history.csv")
QUESTION_HISTORY_PATH = Path("data/evaluation/question_history.csv")
COLUMNS = ("question", "product", "expected_urls")
HISTORY_COLUMNS = (
    "run_id", "note", "question_set", "questions_hash", "questions", "k", "pages", "chunks",
    "embedding_model", "search_settings", "mode", "hit_at_1", "hit_at_k", "mrr",
)
QUESTION_COLUMNS = ("run_id", "question_set", "mode", "question", "rank")


@dataclass
class Question:
    question: str
    product: str | None
    expected: set[str]


@dataclass
class Score:
    mode: str
    hit_at_1: float
    hit_at_k: float
    mrr: float
    misses: list[tuple[str, list[str]]]
    ranks: dict[str, int | None]


@dataclass
class RunInfo:
    run_id: str
    note: str
    question_set: str
    questions_hash: str
    questions: int
    k: int
    pages: int
    chunks: int
    embedding_model: str
    search_settings: str


def load_questions(path: Path) -> list[Question]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError(f"header must be exactly: {','.join(COLUMNS)}")
        questions = [
            Question(
                row["question"].strip(),
                row["product"].strip() or None,
                {url.strip() for url in row["expected_urls"].split("|") if url.strip()},
            )
            for row in reader
        ]
    if not questions or any(not q.question or not q.expected for q in questions):
        raise ValueError("every row needs a question and at least one expected URL")
    if len({q.question for q in questions}) != len(questions):
        raise ValueError("questions must be unique, so their history can be followed")
    return questions


def score(session: Session, embedder: Embedder, questions: list[Question], mode: str, k: int) -> Score:
    first = within_k = reciprocal = 0.0
    misses = []
    ranks: dict[str, int | None] = {}
    for item in questions:
        urls = [r.url for r in search(session, embedder, item.question, item.product, k=k, mode=mode)]
        rank = next((n for n, url in enumerate(urls, 1) if url in item.expected), None)
        ranks[item.question] = rank
        if rank is None:
            misses.append((item.question, urls[:3]))
            continue
        first += rank == 1
        within_k += 1
        reciprocal += 1 / rank
    total = len(questions)
    return Score(mode, first / total, within_k / total, reciprocal / total, misses, ranks)


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def search_settings() -> str:
    names = ("CANDIDATES", "RRF_K", "MAX_PER_PAGE", "VECTOR_WEIGHT", "KEYWORD_WEIGHT")
    return " ".join(
        f"{name.lower()}={getattr(search_module, name)}" for name in names if hasattr(search_module, name)
    )


def corpus_size(session: Session, region: str = "IN") -> tuple[int, int]:
    pages, chunks = session.execute(
        text(
            """SELECT count(DISTINCT s.id), count(c.id)
            FROM document_chunks c
            JOIN documents d ON d.id = c.document_id AND d.is_current AND d.status = 'processed'
            JOIN sources s ON s.id = d.source_id AND s.approved
            WHERE c.region = :region"""
        ),
        {"region": region},
    ).one()
    return pages, chunks


def _append(path: Path, columns: tuple[str, ...], rows: list[dict]) -> None:
    new = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        if new:
            writer.writeheader()
        writer.writerows(rows)


def save_run(info: RunInfo, scores: list[Score], history: Path, question_history: Path) -> None:
    base = {name: getattr(info, name) for name in HISTORY_COLUMNS if hasattr(info, name)}
    _append(
        history,
        HISTORY_COLUMNS,
        [
            base | {"mode": s.mode, "hit_at_1": f"{s.hit_at_1:.4f}", "hit_at_k": f"{s.hit_at_k:.4f}", "mrr": f"{s.mrr:.4f}"}
            for s in scores
        ],
    )
    _append(
        question_history,
        QUESTION_COLUMNS,
        [
            {"run_id": info.run_id, "question_set": info.question_set, "mode": s.mode, "question": q, "rank": rank or ""}
            for s in scores
            for q, rank in s.ranks.items()
        ],
    )


def last_run(history: Path, question_history: Path, question_set: str):
    """The most recent saved run for this question set: (totals by mode, ranks by (mode, question))."""
    if not history.exists():
        return None
    with history.open(newline="", encoding="utf-8") as handle:
        rows = [row for row in csv.DictReader(handle) if row["question_set"] == question_set]
    if not rows:
        return None
    run_id = rows[-1]["run_id"]
    totals = {row["mode"]: row for row in rows if row["run_id"] == run_id}
    ranks = {}
    if question_history.exists():
        with question_history.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                if row["run_id"] == run_id and row["question_set"] == question_set:
                    ranks[(row["mode"], row["question"])] = int(row["rank"]) if row["rank"] else None
    return totals, ranks


def rank_changes(score: Score, previous_ranks: dict) -> list[tuple[str, str, int | None, int | None]]:
    """Questions whose rank moved since the previous run, as (kind, question, before, after)."""
    changes = []
    for question, after in score.ranks.items():
        key = (score.mode, question)
        if key not in previous_ranks:
            changes.append(("new", question, None, after))
            continue
        before = previous_ranks[key]
        if before == after:
            continue
        better = after is not None and (before is None or after < before)
        changes.append(("better" if better else "worse", question, before, after))
    return changes


def _rank(value: int | None) -> str:
    return "miss" if value is None else str(value)


def main() -> int:
    parser = argparse.ArgumentParser(description="Score retrieval quality.")
    parser.add_argument("path", type=Path, nargs="?", default=DEFAULT_PATH)
    parser.add_argument("-k", type=int, default=5)
    parser.add_argument("--show-misses", choices=MODES, default="hybrid")
    parser.add_argument("--note", help="what changed since the last run; saves this run to the history")
    args = parser.parse_args()

    questions = load_questions(args.path)
    embedder = OllamaEmbedder(settings.ollama_url, settings.embedding_model)
    with Session(create_engine(settings.database_url)) as session:
        scores = [score(session, embedder, questions, mode, args.k) for mode in MODES]
        pages, chunks = corpus_size(session)

    info = RunInfo(
        run_id=datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        note=(args.note or "").strip(),
        question_set=args.path.name,
        questions_hash=file_hash(args.path),
        questions=len(questions),
        k=args.k,
        pages=pages,
        chunks=chunks,
        embedding_model=embedder.model,
        search_settings=search_settings(),
    )
    previous = last_run(HISTORY_PATH, QUESTION_HISTORY_PATH, info.question_set)
    totals, previous_ranks = previous or ({}, {})

    print(f"{len(questions)} questions, top {args.k}, {pages} pages, {chunks} chunks")
    print(f"settings: {info.search_settings}\n")
    print(f"{'mode':<8}  {'hit@1':>6}  {f'hit@{args.k}':>6}  {'MRR':>5}   previous hit@{args.k}")
    for item in scores:
        before = totals.get(item.mode)
        was = f"{float(before['hit_at_k']):.0%}" if before else "-"
        print(f"{item.mode:<8}  {item.hit_at_1:>6.0%}  {item.hit_at_k:>6.0%}  {item.mrr:>5.2f}   {was}")

    if previous:
        last = next(iter(totals.values()))
        print(f"\nCompared with run {last['run_id']} ({last['note'] or 'no note'}).")
        if last["questions_hash"] != info.questions_hash:
            print("WARNING: the question file has changed since then, so scores are not directly comparable.")
        if last["k"] != str(args.k):
            print(f"WARNING: that run used top {last['k']}.")
        if (last["pages"], last["chunks"]) != (str(pages), str(chunks)):
            print(f"Data changed: {last['pages']} pages, {last['chunks']} chunks then.")
        if last["search_settings"] != info.search_settings:
            print(f"Settings changed: {last['search_settings']} then.")
        shown = next(item for item in scores if item.mode == args.show_misses)
        changes = rank_changes(shown, previous_ranks)
        print(f"\nRank changes in {shown.mode} ({len(changes)}):")
        for kind, question, before, after in changes:
            print(f"- {kind:<6} {_rank(before):>4} -> {_rank(after):<4} {question}")
    else:
        print("\nNo saved run to compare with yet.")

    shown = next(item for item in scores if item.mode == args.show_misses)
    print(f"\nMissed by {shown.mode} ({len(shown.misses)}):")
    for question, urls in shown.misses:
        print(f"- {question}")
        for url in urls:
            print(f"    got {url}")

    if info.note:
        save_run(info, scores, HISTORY_PATH, QUESTION_HISTORY_PATH)
        print(f"\nSaved to {HISTORY_PATH} and {QUESTION_HISTORY_PATH}.")
    else:
        print('\nNot saved. Add --note "what changed" to save this run.')
    return 0


if __name__ == "__main__":
    sys.exit(main())
