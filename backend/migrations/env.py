from alembic import context
from sqlalchemy import create_engine, pool

from app.config import settings
from app.db.models import Base

# Tests pass their own URL so they can never touch the development database.
url = context.config.get_main_option("sqlalchemy.url") or settings.database_url

engine = create_engine(url, poolclass=pool.NullPool)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()
