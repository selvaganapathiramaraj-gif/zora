"""Hybrid search over help-page chunks: meaning (vectors) plus exact words.

Usage: python -m app.retrieval.search "question" [--product "Zoho Books"] [-k 5] [--mode hybrid]

Results are evidence only. They never decide whether a plan has a feature.
Only chunks from current, approved, India pages are searched.
"""

import argparse
import sys
from dataclasses import dataclass

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.config import settings
from app.retrieval.embeddings import Embedder, OllamaEmbedder, embed_query

MODES = ("hybrid", "vector", "keyword")
CANDIDATES = 20
# Standard reciprocal rank fusion constant; dampens the weight of top ranks.
RRF_K = 60
# Stops one long page filling every slot and hiding short, relevant pages.
MAX_PER_PAGE = 2
# How much each list counts when hybrid results are merged. Exact-word matches
# pulled in loosely related pages ("bills", "invoice"), so they count half.
# Chosen on 45 questions (2026-11-07); 0.5 was no worse than 1.0 on any score.
# 0.0 found two more pages in the top 5 but ranked fewer first; too close to
# call on so few questions, and exact words still help with rare terms.
VECTOR_WEIGHT = 1.0
KEYWORD_WEIGHT = 0.5
# Below this best meaning similarity, search has no good evidence for the
# question. Similarity depends on the embedding model, so each model needs its
# own value. nomic-embed-text, calibrated 2026-11-07 on 182 pages: the best
# match for 45 answerable questions was 0.673 or more; for 14 unanswerable
# ones (hotel bookings, GPS tracking, "bake a cake") it was 0.656 or less, so
# 0.65 blocked 13 of 14. The margin is small: recalibrate after page changes.
MIN_SIMILARITY = {"nomic-embed-text": 0.65}

_ELIGIBLE = """
    FROM document_chunks c
    JOIN documents d ON d.id = c.document_id AND d.is_current AND d.status = 'processed'
    JOIN sources s ON s.id = d.source_id AND s.approved
    JOIN products p ON p.id = c.product_id
    WHERE c.region = :region
      AND (CAST(:product AS text) IS NULL OR p.name = :product)
"""

_VECTOR_SQL = text(
    f"""SELECT c.id {_ELIGIBLE}
      AND c.embedding_model = :model
    ORDER BY c.embedding <=> CAST(:vector AS vector)
    LIMIT :limit"""
)

# Questions are natural language, so match any meaningful word (OR), not all of them.
_KEYWORD_SQL = text(
    f"""SELECT c.id {_ELIGIBLE}
      AND c.search_vector @@ q.query
    ORDER BY ts_rank_cd(c.search_vector, q.query, 32) DESC, c.id
    LIMIT :limit"""
    .replace(
        "FROM document_chunks c",
        "FROM (SELECT NULLIF(replace(plainto_tsquery('english', :question)::text, '&', '|'), '')"
        "::tsquery AS query) q, document_chunks c",
    )
)

_DETAILS_SQL = text(
    """SELECT c.id, p.name AS product, s.url, s.title, c.heading_path, c.content,
        CASE WHEN CAST(:vector AS text) IS NOT NULL AND c.embedding_model = :model
             THEN 1 - (c.embedding <=> CAST(:vector AS vector)) END AS similarity
    FROM document_chunks c
    JOIN documents d ON d.id = c.document_id
    JOIN sources s ON s.id = d.source_id
    JOIN products p ON p.id = c.product_id
    WHERE c.id = ANY(:ids)"""
)


@dataclass
class SearchResult:
    product: str
    url: str
    title: str | None
    heading_path: str | None
    content: str
    score: float
    vector_rank: int | None
    keyword_rank: int | None
    # Meaning similarity to the question (0 to 1); None in keyword mode.
    similarity: float | None = None


class UncalibratedModelError(Exception):
    pass


def has_good_evidence(results: list[SearchResult], model: str) -> bool:
    """False when even the best result is too far from the question to cite.

    Ranking scores are relative, so this uses meaning similarity, which can be
    compared across questions. Results without a similarity (keyword mode)
    never count as good evidence.
    """
    if model not in MIN_SIMILARITY:
        raise UncalibratedModelError(f"no MIN_SIMILARITY for {model}; calibrate it before use")
    best = max((r.similarity for r in results if r.similarity is not None), default=None)
    return best is not None and best >= MIN_SIMILARITY[model]


def search(
    session: Session,
    embedder: Embedder,
    question: str,
    product: str | None = None,
    region: str = "IN",
    k: int = 5,
    mode: str = "hybrid",
    max_per_page: int = MAX_PER_PAGE,
    vector_weight: float | None = None,
    keyword_weight: float | None = None,
) -> list[SearchResult]:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    vector_weight = VECTOR_WEIGHT if vector_weight is None else vector_weight
    keyword_weight = KEYWORD_WEIGHT if keyword_weight is None else keyword_weight
    if vector_weight < 0 or keyword_weight < 0:
        raise ValueError("weights cannot be negative")
    if not question.strip():
        return []

    params = {"region": region, "product": product, "limit": CANDIDATES}
    vector_ids: list = []
    keyword_ids: list = []
    vector_text = None
    if mode in ("hybrid", "vector"):
        vector_text = str(embed_query(embedder, question))
        vector_ids = session.scalars(
            _VECTOR_SQL, params | {"model": embedder.model, "vector": vector_text}
        ).all()
    if mode in ("hybrid", "keyword"):
        keyword_ids = session.scalars(_KEYWORD_SQL, params | {"question": question}).all()

    vector_rank = {chunk_id: rank for rank, chunk_id in enumerate(vector_ids, 1)}
    keyword_rank = {chunk_id: rank for rank, chunk_id in enumerate(keyword_ids, 1)}
    weighted = ((vector_rank, vector_weight), (keyword_rank, keyword_weight))
    scores = {
        chunk_id: sum(weight / (RRF_K + ranks[chunk_id]) for ranks, weight in weighted if chunk_id in ranks)
        for chunk_id in vector_rank | keyword_rank
    }
    if not scores:
        return []
    ranked = sorted(scores, key=lambda chunk_id: (-scores[chunk_id], str(chunk_id)))
    details = {
        row.id: row
        for row in session.execute(
            _DETAILS_SQL, {"ids": ranked, "vector": vector_text, "model": embedder.model}
        )
    }
    per_page: dict[str, int] = {}
    top = []
    for chunk_id in ranked:
        url = details[chunk_id].url
        if per_page.get(url, 0) < max_per_page:
            per_page[url] = per_page.get(url, 0) + 1
            top.append(chunk_id)
        if len(top) == k:
            break
    return [
        SearchResult(
            product=details[chunk_id].product,
            url=details[chunk_id].url,
            title=details[chunk_id].title,
            heading_path=details[chunk_id].heading_path,
            content=details[chunk_id].content,
            score=scores[chunk_id],
            vector_rank=vector_rank.get(chunk_id),
            keyword_rank=keyword_rank.get(chunk_id),
            similarity=details[chunk_id].similarity,
        )
        for chunk_id in top
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Search Zoho help-page chunks.")
    parser.add_argument("question")
    parser.add_argument("--product", help='for example "Zoho Books"')
    parser.add_argument("-k", type=int, default=5)
    parser.add_argument("--mode", choices=MODES, default="hybrid")
    args = parser.parse_args()

    embedder = OllamaEmbedder(settings.ollama_url, settings.embedding_model)
    with Session(create_engine(settings.database_url)) as session:
        results = search(session, embedder, args.question, args.product, k=args.k, mode=args.mode)
    if not results:
        print("No results.")
    elif args.mode != "keyword" and not has_good_evidence(results, embedder.model):
        print("WARNING: no good evidence for this question; these are only the closest pages.\n")
    for number, result in enumerate(results, 1):
        similarity = "-" if result.similarity is None else f"{result.similarity:.2f}"
        print(f"{number}. [{result.product}] {result.heading_path}")
        print(f"   {result.url}")
        print(f"   ranks: meaning={result.vector_rank} words={result.keyword_rank}  similarity={similarity}")
        print("   " + result.content.split("\n\n", 1)[-1][:240].replace("\n", " "))
    return 0


if __name__ == "__main__":
    sys.exit(main())
