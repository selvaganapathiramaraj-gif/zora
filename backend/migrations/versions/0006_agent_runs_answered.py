"""agent_runs: allow status 'answered' (a question about Zoho was answered instead of a draft)

Revision ID: 0006
Revises: 0005
"""
from alembic import op


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None

TABLE = "agent_runs"


def _replace(status_values: str) -> None:
    op.drop_constraint(op.f("ck_agent_runs_status_valid"), TABLE, type_="check")
    op.create_check_constraint("status_valid", TABLE, f"status IN ({status_values})")


def upgrade() -> None:
    _replace("'succeeded', 'routed', 'answered', 'failed'")


def downgrade() -> None:
    op.execute("DELETE FROM agent_runs WHERE status = 'answered'")
    _replace("'succeeded', 'routed', 'failed'")
