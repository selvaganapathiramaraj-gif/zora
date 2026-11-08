"""Load human-verified plan facts from CSV into the catalogue.

Usage: python -m app.ingestion.plan_facts PATH [--dry-run]

The load is all-or-nothing: any invalid row stops the whole file. Facts missing
from the file are kept but flagged for review, so a partial file cannot erase
data and an outdated fact cannot stay silently trusted.
"""

import argparse
import csv
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import (
    AVAILABILITY_VALUES,
    SOURCE_TYPES,
    Feature,
    IngestionRun,
    Plan,
    PlanFeature,
    Product,
    Source,
)

COLUMNS = (
    "product",
    "plan",
    "plan_order",
    "feature",
    "feature_category",
    "availability",
    "limit_value",
    "limit_unit",
    "region",
    "source_url",
    "source_type",
    "verified_at",
    "notes",
)
ALLOWED_PRODUCTS = ("Zoho Books", "Zoho Procurement", "Zoho Billing")
ALLOWED_REGIONS = ("IN",)
OFFICIAL_DOMAINS = ("zoho.com", "zoho.in")
PRE_RELEASE_MARKERS = ("coming soon", "early access")
# A pre-release feature may not be claimed as available in any form.
PRE_RELEASE_ALLOWED = ("unknown", "not_included", "not_applicable")

NonEmpty = Field(min_length=1)


def is_official_url(url: str) -> bool:
    parts = urlsplit(url)
    host = parts.hostname or ""
    official = any(host == d or host.endswith(f".{d}") for d in OFFICIAL_DOMAINS)
    return parts.scheme == "https" and official


class PlanFactRow(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    product: str
    plan: str = NonEmpty
    plan_order: int = Field(gt=0)
    feature: str = NonEmpty
    feature_category: str | None = None
    availability: str
    limit_value: Decimal | None = Field(default=None, ge=0)
    limit_unit: str | None = None
    region: str
    source_url: str
    source_type: str
    verified_at: date
    notes: str | None = None

    @field_validator("feature_category", "limit_value", "limit_unit", "notes", mode="before")
    @classmethod
    def blank_is_none(cls, value):
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("verified_at", mode="before")
    @classmethod
    def iso_date(cls, value):
        return date.fromisoformat(value.strip()) if isinstance(value, str) else value

    @field_validator("product")
    @classmethod
    def known_product(cls, value: str) -> str:
        return _one_of(value, ALLOWED_PRODUCTS, "product")

    @field_validator("availability")
    @classmethod
    def known_availability(cls, value: str) -> str:
        return _one_of(value, AVAILABILITY_VALUES, "availability")

    @field_validator("region")
    @classmethod
    def known_region(cls, value: str) -> str:
        return _one_of(value, ALLOWED_REGIONS, "region")

    @field_validator("source_type")
    @classmethod
    def known_source_type(cls, value: str) -> str:
        return _one_of(value, SOURCE_TYPES, "source_type")

    @field_validator("source_url")
    @classmethod
    def official_source(cls, value: str) -> str:
        if not is_official_url(value):
            raise ValueError(f"source_url must be an https official Zoho URL, got {value!r}")
        return value

    @field_validator("verified_at")
    @classmethod
    def not_in_future(cls, value: date) -> date:
        if value > date.today():
            raise ValueError(f"verified_at is in the future: {value}")
        return value

    @model_validator(mode="after")
    def consistent_row(self) -> Self:
        if (self.limit_value is None) != (self.limit_unit is None):
            raise ValueError("limit_value and limit_unit must be given together")
        text = f"{self.notes or ''} {self.feature}".lower()
        if (
            any(marker in text for marker in PRE_RELEASE_MARKERS)
            and self.availability not in PRE_RELEASE_ALLOWED
        ):
            raise ValueError(
                "pre-release feature must be unknown, not_included or not_applicable, "
                f"got {self.availability!r}"
            )
        return self


def _one_of(value: str, allowed: tuple[str, ...], name: str) -> str:
    if value not in allowed:
        raise ValueError(f"{name} must be one of {', '.join(allowed)}; got {value!r}")
    return value


class LoadError(Exception):
    pass


@dataclass
class LoadResult:
    status: str
    counts: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def parse_file(path: Path) -> tuple[list[PlanFactRow], list[str]]:
    """Return valid rows and every problem found, so one pass reports them all."""
    try:
        # utf-8-sig accepts the byte-order mark Excel adds to CSV exports.
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if tuple(reader.fieldnames or ()) != COLUMNS:
                return [], [f"header must be exactly: {','.join(COLUMNS)}"]
            rows: list[tuple[int, PlanFactRow]] = []
            errors: list[str] = []
            for raw in reader:
                line = reader.line_num
                if None in raw or None in raw.values():
                    errors.append(f"line {line}: wrong number of columns")
                    continue
                if not any(value.strip() for value in raw.values()):
                    continue
                try:
                    rows.append((line, PlanFactRow(**raw)))
                except ValidationError as exc:
                    for problem in exc.errors():
                        column = ".".join(str(part) for part in problem["loc"]) or "row"
                        errors.append(f"line {line}: {column}: {problem['msg']}")
    except (OSError, UnicodeDecodeError) as exc:
        return [], [f"cannot read {path}: {exc}"]

    if not rows and not errors:
        errors.append("file has no data rows")
    errors.extend(_cross_row_errors(rows))
    return [row for _, row in rows], errors


def _cross_row_errors(rows: list[tuple[int, PlanFactRow]]) -> list[str]:
    errors: list[str] = []
    facts: dict[tuple, int] = {}
    plan_orders: dict[tuple, int] = {}
    orders_used: dict[tuple, str] = {}
    source_types: dict[str, str] = {}
    spellings: dict[tuple, str] = {}

    for line, row in rows:
        key = (row.product, row.plan.casefold(), row.feature.casefold(), row.region)
        if key in facts:
            errors.append(f"line {line}: duplicate of line {facts[key]}")
        facts.setdefault(key, line)

        plan_key = (row.product, row.plan, row.region)
        if plan_orders.setdefault(plan_key, row.plan_order) != row.plan_order:
            errors.append(f"line {line}: {row.plan} has conflicting plan_order")

        order_key = (row.product, row.plan_order, row.region)
        if orders_used.setdefault(order_key, row.plan) != row.plan:
            errors.append(f"line {line}: plan_order {row.plan_order} used by two plans")

        if source_types.setdefault(row.source_url, row.source_type) != row.source_type:
            errors.append(f"line {line}: source_url has conflicting source_type")

        for kind, name in (("plan", row.plan), ("feature", row.feature)):
            spelled = spellings.setdefault((kind, row.product, name.casefold()), name)
            if spelled != name:
                errors.append(f"line {line}: {kind} {name!r} differs from {spelled!r}")
    return errors


def _get_or_create(session: Session, model, key: dict, **values):
    record = session.scalar(select(model).filter_by(**key))
    if record is None:
        record = model(**key)
        session.add(record)
    for name, value in values.items():
        setattr(record, name, value)
    session.flush()
    return record


def sync(session: Session, rows: list[PlanFactRow]) -> dict[str, int]:
    counts = {"inserted": 0, "updated": 0, "unchanged": 0, "flagged_missing": 0}
    seen = []

    for row in rows:
        product = _get_or_create(session, Product, {"name": row.product})
        plan = _get_or_create(
            session,
            Plan,
            {"product_id": product.id, "name": row.plan, "region": row.region},
            plan_order=row.plan_order,
        )
        feature = _get_or_create(
            session,
            Feature,
            {"product_id": product.id, "name": row.feature},
            category=row.feature_category,
        )
        source = _get_or_create(
            session,
            Source,
            {"url": row.source_url},
            source_type=row.source_type,
            product_id=product.id,
            region=row.region,
            approved=True,
        )
        values = {
            "availability": row.availability,
            "limit_value": row.limit_value,
            "limit_unit": row.limit_unit,
            "source_id": source.id,
            "verified_at": row.verified_at,
            "notes": row.notes,
        }
        key = {"plan_id": plan.id, "feature_id": feature.id, "region": row.region}
        fact = session.scalar(select(PlanFeature).filter_by(**key))

        if fact is None:
            fact = PlanFeature(**key, **values)
            session.add(fact)
            counts["inserted"] += 1
        elif row.verified_at < fact.verified_at:
            raise LoadError(
                f"{row.product} / {row.plan} / {row.feature}: verified_at {row.verified_at} "
                f"is older than stored {fact.verified_at}"
            )
        elif any(getattr(fact, name) != value for name, value in values.items()):
            # Only a newer verification clears a review flag.
            if row.verified_at > fact.verified_at:
                fact.needs_review = False
            for name, value in values.items():
                setattr(fact, name, value)
            counts["updated"] += 1
        else:
            counts["unchanged"] += 1

        session.flush()
        seen.append(fact.id)

    missing = session.scalars(
        select(PlanFeature).where(PlanFeature.id.not_in(seen), PlanFeature.needs_review.is_(False))
    ).all()
    for fact in missing:
        fact.needs_review = True
    counts["flagged_missing"] = len(missing)
    return counts


def load(path: Path, engine: Engine, dry_run: bool = False) -> LoadResult:
    rows, errors = parse_file(path)
    if dry_run:
        return LoadResult("failed" if errors else "valid", {"rows": len(rows)}, errors)

    # The run record commits separately so a failed load is still recorded.
    with Session(engine) as session, session.begin():
        run = IngestionRun(run_type="plan_facts")
        session.add(run)
        session.flush()
        run_id = run.id

    counts: dict[str, int] = {}
    if not errors:
        try:
            with Session(engine) as session, session.begin():
                counts = sync(session, rows)
        except (LoadError, SQLAlchemyError) as exc:
            errors = [str(exc)]

    with Session(engine) as session, session.begin():
        run = session.get_one(IngestionRun, run_id)
        run.status = "failed" if errors else "succeeded"
        run.counts = counts
        run.error = "\n".join(errors) or None
        run.finished_at = datetime.now(timezone.utc)

    return LoadResult("failed" if errors else "succeeded", counts, errors)


def main() -> int:
    parser = argparse.ArgumentParser(description="Load verified plan facts from CSV.")
    parser.add_argument("path", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="validate without writing")
    args = parser.parse_args()

    result = load(args.path, create_engine(settings.database_url), dry_run=args.dry_run)
    print(result.status, result.counts)
    for error in result.errors:
        print(error, file=sys.stderr)
    return 1 if result.errors else 0


if __name__ == "__main__":
    sys.exit(main())
