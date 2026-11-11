"""Score the router on labelled texts: python -m app.evaluation.router [CSV].

The serious mistake is client notes judged not to be client notes (no draft is
made), so those are counted and listed separately. Texts are fictional.
"""

import argparse
import csv
from pathlib import Path

from app.agent import router
from app.agent.llm import OllamaLLM
from app.config import settings

DEFAULT = Path(__file__).resolve().parents[2] / "data/evaluation/router_questions.csv"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", nargs="?", type=Path, default=DEFAULT)
    args = parser.parse_args(argv)
    llm = OllamaLLM(settings.ollama_url, settings.llm_model)
    with args.csv.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    right, blocked = 0, 0
    for number, row in enumerate(rows, 1):
        result = router.route(llm, row["text"])
        ok = result.route == row["expected"]
        right += ok
        if row["expected"] == router.CLIENT_NOTES and result.route != router.CLIENT_NOTES:
            blocked += 1
        if not ok:
            first_line = row["text"].splitlines()[0][:70]
            print(f"  miss {number:>2}: expected {row['expected']}, got {result.route}"
                  f"{' (fallback)' if result.fallback else ''}  [{first_line}] {row['note']}")
    print(f"{right}/{len(rows)} right; client notes wrongly stopped: {blocked}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
