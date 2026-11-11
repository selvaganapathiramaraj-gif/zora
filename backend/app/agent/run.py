"""Run the agent on a notes file and write a draft report.

Usage: python -m app.agent.run NOTES.txt [--out report.md] [--as-notes]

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
from app.agent.pipeline import Routed
from app.config import settings
from app.retrieval.embeddings import EmbeddingError, OllamaEmbedder


def main() -> int:
    parser = argparse.ArgumentParser(description="Draft a recommendation from client notes.")
    parser.add_argument("notes", type=Path)
    parser.add_argument("--out", type=Path, help="write the report here instead of printing it")
    parser.add_argument("--as-notes", action="store_true", help="skip the router: treat the text as client notes")
    args = parser.parse_args()

    notes = args.notes.read_text(encoding="utf-8")
    llm = OllamaLLM(settings.ollama_url, settings.llm_model)
    embedder = OllamaEmbedder(settings.ollama_url, settings.embedding_model)
    try:
        assessment = observe.run_and_record(create_engine(settings.database_url), llm, embedder, notes,
                                            as_notes=args.as_notes)
    except (ExtractionError, EmbeddingError, LLMError) as exc:
        print(f"failed: {exc}", file=sys.stderr)
        return 1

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
