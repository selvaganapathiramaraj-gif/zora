"""Embedding provider behind a small interface, so the model can be swapped."""

from typing import Protocol

import httpx

from app.db.models import EMBEDDING_DIMENSION

# nomic-embed-text expects different prefixes for stored text and for questions.
DOCUMENT_PREFIX = "search_document: "
QUERY_PREFIX = "search_query: "


class EmbeddingError(Exception):
    pass


class Embedder(Protocol):
    model: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def embed_documents(embedder: Embedder, texts: list[str]) -> list[list[float]]:
    return embedder.embed([DOCUMENT_PREFIX + text for text in texts])


def embed_query(embedder: Embedder, question: str) -> list[float]:
    return embedder.embed([QUERY_PREFIX + question])[0]


class OllamaEmbedder:
    def __init__(self, url: str, model: str, client: httpx.Client | None = None) -> None:
        self.url = url.rstrip("/")
        self.model = model
        self.client = client or httpx.Client(timeout=120)

    def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            response = self.client.post(
                f"{self.url}/api/embed",
                # truncate=False makes over-long input an error instead of silently cut.
                json={"model": self.model, "input": texts, "truncate": False},
            )
            response.raise_for_status()
            vectors = response.json()["embeddings"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise EmbeddingError(f"embedding request to {self.url} failed: {exc}") from exc

        if len(vectors) != len(texts):
            raise EmbeddingError(f"expected {len(texts)} embeddings, got {len(vectors)}")
        if any(len(vector) != EMBEDDING_DIMENSION for vector in vectors):
            raise EmbeddingError(f"{self.model} did not return {EMBEDDING_DIMENSION} dimensions")
        return vectors
