"""Smoke tests against the real local models. Marked live: skipped unless
ZORA_LIVE_TESTS=1, and always skipped in CI. Run them after changing LLM_MODEL,
EMBEDDING_MODEL or the Ollama version:

    ZORA_LIVE_TESTS=1 .venv/bin/python -m pytest -q -m live

They check that the models answer in the shape the app needs, not answer quality;
quality is measured by app.evaluation.drafts and app.evaluation.answers.
"""

import pytest

from app.agent import router
from app.agent.llm import OllamaLLM
from app.config import settings
from app.db.models import EMBEDDING_DIMENSION
from app.retrieval.embeddings import OllamaEmbedder

pytestmark = pytest.mark.live


def test_the_chat_model_follows_a_json_schema():
    llm = OllamaLLM(settings.ollama_url, settings.llm_model)
    result = router.route(llm, "Does Zoho Billing support coupons?")
    assert not result.fallback  # the model answered in the required JSON shape
    assert result.route in router.ROUTES


def test_the_embedding_model_returns_vectors_of_the_stored_size():
    embedder = OllamaEmbedder(settings.ollama_url, settings.embedding_model)
    [vector] = embedder.embed(["search_query: coupons"])
    assert len(vector) == EMBEDDING_DIMENSION
