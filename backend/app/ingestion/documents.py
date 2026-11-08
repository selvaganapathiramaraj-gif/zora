"""Fetch approved Zoho help pages, clean them, and store search chunks.

Usage: python -m app.ingestion.documents PATH [--force]

Runs slowly and obeys robots.txt. The source file is the approved list: pages
not in it are retired from search. Each page is saved in its own transaction,
so one failure never affects the others, and failures are recorded. Pricing
pages are refused so old prices or plan claims cannot surface as evidence.
Embeddings are added by a later step.
"""

import argparse
import csv
import hashlib
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator
from sqlalchemy import create_engine, delete, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Document, DocumentChunk, IngestionRun, PlanFeature, Product, Source
from app.ingestion.chunking import CleanPage, ContentError, chunk_page, clean_html
from app.ingestion.plan_facts import ALLOWED_PRODUCTS, _get_or_create, _one_of, is_official_url

COLUMNS = ("product", "url", "source_type")
DOCUMENT_SOURCE_TYPES = ("help_doc", "feature_page", "api_doc")
REGION = "IN"
USER_AGENT = "ZORA-internal-docs/0.1"
ROBOTS_URL = "https://www.zoho.com/robots.txt"
DELAY_SECONDS = 3.0
TIMEOUT_SECONDS = 30.0
MAX_ATTEMPTS = 3
RAW_DIR = Path("data/raw")


class SourceRow(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    product: str
    url: str
    source_type: str

    @field_validator("product")
    @classmethod
    def known_product(cls, value: str) -> str:
        return _one_of(value, ALLOWED_PRODUCTS, "product")

    @field_validator("source_type")
    @classmethod
    def document_type(cls, value: str) -> str:
        return _one_of(value, DOCUMENT_SOURCE_TYPES, "source_type")

    @field_validator("url")
    @classmethod
    def india_official_url(cls, value: str) -> str:
        if not is_india_url(value):
            raise ValueError(f"url must be an https official Zoho India URL, got {value!r}")
        return value


def is_india_url(url: str) -> bool:
    return is_official_url(url) and urlsplit(url).path.startswith("/in/")


class FetchError(Exception):
    pass


@dataclass
class RunResult:
    status: str
    counts: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def parse_sources(path: Path) -> tuple[list[SourceRow], list[str]]:
    try:
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if tuple(reader.fieldnames or ()) != COLUMNS:
                return [], [f"header must be exactly: {','.join(COLUMNS)}"]
            rows: list[SourceRow] = []
            errors: list[str] = []
            seen: set[str] = set()
            for raw in reader:
                line = reader.line_num
                if None in raw or None in raw.values():
                    errors.append(f"line {line}: wrong number of columns")
                    continue
                try:
                    row = SourceRow(**raw)
                except ValidationError as exc:
                    errors.extend(
                        f"line {line}: {'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()
                    )
                    continue
                if row.url in seen:
                    errors.append(f"line {line}: duplicate url")
                seen.add(row.url)
                rows.append(row)
    except (OSError, UnicodeDecodeError) as exc:
        return [], [f"cannot read {path}: {exc}"]
    if not rows and not errors:
        errors.append("file has no sources")
    return rows, errors


def load_robots(client: httpx.Client) -> RobotFileParser:
    """Fail closed: without readable rules, nothing is fetched."""
    response = client.get(ROBOTS_URL)
    response.raise_for_status()
    robots = RobotFileParser()
    robots.parse(response.text.splitlines())
    return robots


def fetch_page(client: httpx.Client, url: str, retry_delay: float) -> str:
    last_error = ""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = client.get(url)
        except httpx.TransportError as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        else:
            if response.status_code == 200:
                if not is_india_url(str(response.url)):
                    raise FetchError(f"redirected away from India page to {response.url}")
                return response.text
            last_error = f"HTTP {response.status_code}"
            if response.status_code != 429 and response.status_code < 500:
                break
        if attempt < MAX_ATTEMPTS:
            time.sleep(retry_delay * 2**attempt)
    raise FetchError(last_error)


def save_raw(raw_dir: Path, product: str, html: str) -> str:
    folder = raw_dir / product.lower().replace(" ", "_")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{_sha256(html)}.html"
    path.write_text(html, encoding="utf-8")
    return str(path)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def register_sources(session: Session, rows: list[SourceRow]) -> tuple[dict, int]:
    """Record the approved list and retire document sources that left it."""
    ids = {}
    for row in rows:
        product = _get_or_create(session, Product, {"name": row.product})
        source = _get_or_create(
            session,
            Source,
            {"url": row.url},
            source_type=row.source_type,
            product_id=product.id,
            region=REGION,
            approved=True,
        )
        ids[row.url] = (source.id, product.id)

    retired = session.scalars(
        select(Source).where(
            Source.url.not_in(list(ids)),
            Source.source_type.in_(DOCUMENT_SOURCE_TYPES),
            Source.approved.is_(True),
        )
    ).all()
    for source in retired:
        source.approved = False
        for document in session.scalars(select(Document).filter_by(source_id=source.id, is_current=True)):
            session.execute(delete(DocumentChunk).filter_by(document_id=document.id))
            document.is_current = False
    return ids, len(retired)


def _add_chunks(session: Session, document: Document, page: CleanPage, row, product_id) -> None:
    for index, chunk in enumerate(chunk_page(page)):
        session.add(
            DocumentChunk(
                document_id=document.id,
                chunk_index=index,
                heading_path=chunk.heading_path,
                content=chunk.content,
                token_count=chunk.token_count,
                product_id=product_id,
                region=REGION,
                document_type=row.source_type,
            )
        )


def store_page(
    session: Session,
    row: SourceRow,
    ids: tuple,
    page: CleanPage,
    raw_path: str,
    run_id,
    force: bool = False,
) -> str:
    source_id, product_id = ids
    now = datetime.now(timezone.utc)
    content_hash = _sha256(page.text)
    session.get_one(Source, source_id).title = page.title
    current = session.scalar(select(Document).filter_by(source_id=source_id, is_current=True))

    if current is not None and current.content_hash == content_hash:
        current.retrieved_at = now
        if not force:
            return "unchanged"
        session.execute(delete(DocumentChunk).filter_by(document_id=current.id))
        session.flush()
        _add_chunks(session, current, page, row, product_id)
        return "rechunked"

    if current is not None:
        session.execute(delete(DocumentChunk).filter_by(document_id=current.id))
        current.is_current = False
        session.flush()
        # A changed page may invalidate facts that cite it.
        session.execute(
            update(PlanFeature).filter_by(source_id=source_id).values(needs_review=True)
        )

    document = _get_or_create(
        session,
        Document,
        {"source_id": source_id, "content_hash": content_hash},
        raw_path=raw_path,
        run_id=run_id,
        status="processed",
        is_current=True,
        error=None,
        retrieved_at=now,
    )
    _add_chunks(session, document, page, row, product_id)
    return "changed" if current is not None else "new"


def record_failed_page(session: Session, source_id, html: str, raw_path: str, run_id, error: str) -> None:
    _get_or_create(
        session,
        Document,
        {"source_id": source_id, "content_hash": _sha256(html)},
        raw_path=raw_path,
        run_id=run_id,
        status="failed",
        error=error,
        retrieved_at=datetime.now(timezone.utc),
    )


def run(
    path: Path,
    engine: Engine,
    client: httpx.Client,
    raw_dir: Path = RAW_DIR,
    delay: float = DELAY_SECONDS,
    force: bool = False,
) -> RunResult:
    rows, errors = parse_sources(path)
    if errors:
        return RunResult("failed", {}, errors)

    counts = {"new": 0, "changed": 0, "unchanged": 0, "rechunked": 0, "failed": 0, "retired": 0}
    with Session(engine) as session, session.begin():
        record = IngestionRun(run_type="documents")
        session.add(record)
        session.flush()
        run_id = record.id

    try:
        robots = load_robots(client)
        with Session(engine) as session, session.begin():
            ids, counts["retired"] = register_sources(session, rows)
    except (httpx.HTTPError, SQLAlchemyError) as exc:
        errors.append(f"could not start: {exc}")
        rows = []

    for index, row in enumerate(rows):
        if not robots.can_fetch(USER_AGENT, row.url):
            errors.append(f"{row.url}: blocked by robots.txt")
            counts["failed"] += 1
            continue
        if index:
            time.sleep(delay)
        try:
            html = fetch_page(client, row.url, delay)
            raw_path = save_raw(raw_dir, row.product, html)
        except (FetchError, OSError) as exc:
            errors.append(f"{row.url}: {exc}")
            counts["failed"] += 1
            continue

        try:
            page = clean_html(html)
            with Session(engine) as session, session.begin():
                outcome = store_page(session, row, ids[row.url], page, raw_path, run_id, force)
            counts[outcome] += 1
        except (ContentError, SQLAlchemyError) as exc:
            errors.append(f"{row.url}: {exc}")
            counts["failed"] += 1
            with Session(engine) as session, session.begin():
                record_failed_page(session, ids[row.url][0], html, raw_path, run_id, str(exc))

    with Session(engine) as session, session.begin():
        record = session.get_one(IngestionRun, run_id)
        record.status = "failed" if errors else "succeeded"
        record.counts = counts
        record.error = "\n".join(errors) or None
        record.finished_at = datetime.now(timezone.utc)

    return RunResult("failed" if errors else "succeeded", counts, errors)


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch and chunk approved help pages.")
    parser.add_argument("path", type=Path)
    parser.add_argument("--force", action="store_true", help="rebuild chunks for unchanged pages")
    args = parser.parse_args()

    headers = {"User-Agent": USER_AGENT}
    with httpx.Client(headers=headers, timeout=TIMEOUT_SECONDS, follow_redirects=True) as client:
        result = run(args.path, create_engine(settings.database_url), client, force=args.force)
    print(result.status, result.counts)
    for error in result.errors:
        print(error, file=sys.stderr)
    return 1 if result.errors else 0


if __name__ == "__main__":
    sys.exit(main())
