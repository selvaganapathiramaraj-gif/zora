"""agent_runs: allow status 'routed' (the router judged the text not to be client notes)

Revision ID: 0005
Revises: 0004
"""
from alembic import op


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None

TABLE = "agent_runs"


def _replace(status_values: str, failed_rule: str) -> None:
    op.drop_constraint(op.f("ck_agent_runs_status_valid"), TABLE, type_="check")
    op.drop_constraint(op.f("ck_agent_runs_failed_has_step"), TABLE, type_="check")
    op.create_check_constraint("status_valid", TABLE, f"status IN ({status_values})")
    op.create_check_constraint("failed_has_step", TABLE, failed_rule)


def upgrade() -> None:
    _replace("'succeeded', 'routed', 'failed'", "status <> 'failed' OR failed_step IS NOT NULL")


def downgrade() -> None:
    op.execute("DELETE FROM agent_runs WHERE status = 'routed'")
    _replace("'succeeded', 'failed'", "status = 'succeeded' OR failed_step IS NOT NULL")
