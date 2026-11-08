"""Load plain descriptions of catalogue features, to help the model map notes to features.

Usage: python -m app.ingestion.feature_descriptions [PATH] [--dry-run]

Descriptions only explain what a feature means. They never say which plans
include it; that comes only from plan facts. Every feature must already
exist (load plan facts first). The source column records where the wording
came from: pricing_page, help_page, or drafted (written by us; review it).
"""

import argparse
import csv
import sys
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Feature, Product

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "data/plan_facts/feature_descriptions.csv"
COLUMNS = ("product", "feature", "description", "source")
SOURCES = ("pricing_page", "help_page", "drafted")
MAX_LENGTH = 300


def parse(path: Path) -> tuple[list[dict], list[str]]:
    errors, rows, seen = [], [], set()
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            return [], [f"header must be exactly: {','.join(COLUMNS)}"]
        for line, row in enumerate(reader, 2):
            row = {k: (v or "").strip() for k, v in row.items()}
            if not all(row[c] for c in COLUMNS):
                errors.append(f"line {line}: every column needs a value")
            elif row["source"] not in SOURCES:
                errors.append(f"line {line}: source must be one of {', '.join(SOURCES)}")
            elif len(row["description"]) > MAX_LENGTH:
                errors.append(f"line {line}: description is longer than {MAX_LENGTH} characters")
            elif (row["product"], row["feature"]) in seen:
                errors.append(f"line {line}: {row['product']} / {row['feature']} appears twice")
            else:
                seen.add((row["product"], row["feature"]))
                rows.append(row)
    return rows, errors


def load(path: Path, engine: Engine, dry_run: bool = False) -> tuple[int, list[str]]:
    rows, errors = parse(path)
    if errors:
        return 0, errors
    with Session(engine) as session, session.begin():
        features = {
            (product, feature.name): feature
            for product, feature in session.execute(
                select(Product.name, Feature).join(Feature, Feature.product_id == Product.id)
            )
        }
        missing = [f"{r['product']} / {r['feature']}" for r in rows if (r["product"], r["feature"]) not in features]
        if missing:
            return 0, [f"not in the catalogue (load plan facts first, and match names exactly): {m}" for m in missing]
        if dry_run:
            session.rollback()
            return len(rows), []
        for r in rows:
            features[(r["product"], r["feature"])].description = r["description"]
    return len(rows), []


def main() -> int:
    parser = argparse.ArgumentParser(description="Load feature descriptions.")
    parser.add_argument("path", type=Path, nargs="?", default=DEFAULT_PATH)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    count, errors = load(args.path, create_engine(settings.database_url), args.dry_run)
    for error in errors:
        print(error, file=sys.stderr)
    print(("failed" if errors else "valid" if args.dry_run else "loaded"), {"rows": count})
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
