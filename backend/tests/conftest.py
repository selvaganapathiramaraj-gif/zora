import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine

from app.config import settings

TEST_URL = settings.test_database_url
assert TEST_URL != settings.database_url, "tests must not run against the dev database"


def alembic_config() -> Config:
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", TEST_URL)
    return config


@pytest.fixture(scope="session")
def engine():
    config = alembic_config()
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    engine = create_engine(TEST_URL)
    yield engine
    engine.dispose()
    command.downgrade(config, "base")


def pytest_collection_modifyitems(config, items):
    """Tests marked live call the real models through Ollama. They run only when asked
    (ZORA_LIVE_TESTS=1) and never in CI, which has no Ollama."""
    import os

    if os.environ.get("ZORA_LIVE_TESTS") == "1" and not os.environ.get("CI"):
        return
    skip = pytest.mark.skip(reason="calls the real models; set ZORA_LIVE_TESTS=1 to run (never in CI)")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)
