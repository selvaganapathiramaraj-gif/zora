"""Embed every chunk that has no embedding from the configured model.

Usage: python -m app.ingestion.embed

Run after app.ingestion.documents. Chunks embedded by a different model are
re-embedded. If the embedding service fails, the run stops and is recorded as
failed; nothing is skipped silently.
"""

import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import create_engine, func, or_, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import DocumentChunk, IngestionRun
from app.retrieval.embeddings import Embedder, EmbeddingError, OllamaEmbedder, embed_documents

BATCH_SIZE = 32


@dataclass
class EmbedResult:
    status: str
    counts: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def _pending(embedder: Embedder):
    return or_(DocumentChunk.embedding.is_(None), DocumentChunk.embedding_model != embedder.model)


def embed_chunks(engine: Engine, embedder: Embedder, batch_size: int = BATCH_SIZE) -> EmbedResult:
    with Session(engine) as session, session.begin():
        record = IngestionRun(run_type="embeddings")
        session.add(record)
        session.flush()
        run_id = record.id

    counts = {"embedded": 0, "batches": 0}
    errors: list[str] = []
    while True:
        try:
            with Session(engine) as session, session.begin():
                batch = session.execute(
                    select(DocumentChunk.id, DocumentChunk.content)
                    .where(_pending(embedder))
                    .order_by(DocumentChunk.id)
                    .limit(batch_size)
                ).all()
                if not batch:
                    break
                vectors = embed_documents(embedder, [content for _, content in batch])
                for (chunk_id, _), vector in zip(batch, vectors, strict=True):
                    session.execute(
                        update(DocumentChunk)
                        .where(DocumentChunk.id == chunk_id)
                        .values(embedding=vector, embedding_model=embedder.model)
                    )
            counts["embedded"] += len(batch)
            counts["batches"] += 1
        except (EmbeddingError, SQLAlchemyError) as exc:
            errors.append(str(exc))
            break

    with Session(engine) as session, session.begin():
        counts["remaining"] = session.scalar(
            select(func.count()).select_from(DocumentChunk).where(_pending(embedder))
        )
        record = session.get_one(IngestionRun, run_id)
        record.status = "failed" if errors else "succeeded"
        record.counts = counts
        record.error = "\n".join(errors) or None
        record.finished_at = datetime.now(timezone.utc)

    return EmbedResult("failed" if errors else "succeeded", counts, errors)


def main() -> int:
    embedder = OllamaEmbedder(settings.ollama_url, settings.embedding_model)
    result = embed_chunks(create_engine(settings.database_url), embedder)
    print(result.status, result.counts)
    for error in result.errors:
        print(error, file=sys.stderr)
    return 1 if result.errors else 0


if __name__ == "__main__":
    sys.exit(main())
