"""Run the agent on a notes file and write a draft report.

Usage: python -m app.agent.run NOTES.txt [--out report.md] [--as-notes | --as-question]

Notes are read from the file and not stored. Use anonymised notes only in
this version.
"""

import argparse
import sys
from pathlib import Path

from sqlalchemy import create_engine

from app.agent import observe, report
from app.agent.extract import ExtractionError
from app.agent.llm import LLMError, OllamaLLM
from app.agent.answer import Answered
from app.agent.pipeline import Routed
from app.config import settings
from app.retrieval.embeddings import EmbeddingError, OllamaEmbedder


def render_answer(answer: Answered) -> str:
    """Plain text of an answer: AI sentences with cited extracts, then plan facts from code."""
    lines = ["AI answer from Zoho help pages (check the sources):"]
    lines += [f"- {s.text} [{', '.join(map(str, s.sources))}]" for s in answer.sentences] or [
        "- No help-page extract answers this closely enough."]
    lines += [f"  [{n}] {hit.title or hit.url} {hit.url}" for n, hit in enumerate(answer.sources, 1)]
    for item in answer.facts:
        lines.append(f"\nVerified plan facts: {item.product}: {item.feature}")
        for fact in item.plans:
            limit = f" ({fact.limit_value.normalize():f} {fact.limit_unit})" if fact.limit_value is not None else ""
            review = " NEEDS REVIEW" if fact.needs_review else ""
            lines.append(f"  {fact.plan}: {fact.availability}{limit}{review} (verified {fact.verified_at}, {fact.source_url})")
    lines += [f"\nNote: {n.message}" for n in answer.warnings]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Draft a recommendation from client notes.")
    parser.add_argument("notes", type=Path)
    parser.add_argument("--out", type=Path, help="write the report here instead of printing it")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--as-notes", action="store_true", help="skip the router: treat the text as client notes")
    choice.add_argument("--as-question", action="store_true", help="skip the router: answer it as a question about Zoho")
    args = parser.parse_args()

    notes = args.notes.read_text(encoding="utf-8")
    llm = OllamaLLM(settings.ollama_url, settings.llm_model)
    embedder = OllamaEmbedder(settings.ollama_url, settings.embedding_model)
    try:
        assessment = observe.run_and_record(create_engine(settings.database_url), llm, embedder, notes,
                                            as_notes=args.as_notes, as_question=args.as_question)
    except (ExtractionError, EmbeddingError, LLMError) as exc:
        print(f"failed: {exc}", file=sys.stderr)
        return 1

    if isinstance(assessment, Answered):
        print(render_answer(assessment))
        return 0

    if isinstance(assessment, Routed):
        what = {"zoho_question": "a question about Zoho", "off_topic": "not about Books, Billing or Procurement"}
        print(f"no draft: this looks like {what[assessment.route]}, not client notes. "
              "Use --as-notes to draft it anyway.", file=sys.stderr)
        return 2

    text = report.render(assessment)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"report written to {args.out}", file=sys.stderr)
    else:
        print(text)
    steps = ", ".join(f"{name} {seconds:.1f}s" for name, seconds in assessment.timings.items())
    print(f"timings: {steps}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
