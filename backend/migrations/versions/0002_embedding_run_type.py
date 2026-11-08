"""allow embedding runs in ingestion_runs

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

NAME = "ck_ingestion_runs_run_type_valid"


def upgrade() -> None:
    op.drop_constraint(op.f(NAME), "ingestion_runs", type_="check")
    op.create_check_constraint(
        op.f(NAME), "ingestion_runs", "run_type IN ('plan_facts', 'documents', 'embeddings')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM ingestion_runs WHERE run_type = 'embeddings'")
    op.drop_constraint(op.f(NAME), "ingestion_runs", type_="check")
    op.create_check_constraint(op.f(NAME), "ingestion_runs", "run_type IN ('plan_facts', 'documents')")
