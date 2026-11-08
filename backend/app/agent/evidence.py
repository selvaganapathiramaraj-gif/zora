"""Step 3: find help-page evidence for each requirement. Evidence never decides eligibility."""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.agent.schemas import Requirement
from app.retrieval.embeddings import Embedder
from app.retrieval.search import SearchResult, has_good_evidence, search


@dataclass
class Evidence:
    requirement: int  # 1-based number in the extraction
    good: bool
    results: list[SearchResult]


def gather(session: Session, embedder: Embedder, requirements: list[Requirement], k: int = 2) -> list[Evidence]:
    found = []
    for number, requirement in enumerate(requirements, 1):
        products = sorted({ref.product for ref in requirement.features}) or [None]
        results, good = [], False
        for product in products:
            hits = search(session, embedder, requirement.text, product=product, k=k)
            good = good or has_good_evidence(hits, embedder.model)
            results.extend(hits)
        found.append(Evidence(number, good, results))
    return found
