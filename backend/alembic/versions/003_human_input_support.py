"""Add human input support: awaiting_input status, human_inputs_needed column, resolution_input_resume job type

Revision ID: 003
Revises: 002
Create Date: 2026-05-01
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '003'
down_revision = '002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add 'awaiting_input' to the executionstatus enum.
    # PostgreSQL requires ALTER TYPE ... ADD VALUE outside a transaction.
    op.execute("ALTER TYPE executionstatus ADD VALUE IF NOT EXISTS 'awaiting_input'")

    # Add 'RESOLUTION_INPUT_RESUME' to the jobtype enum.
    op.execute("ALTER TYPE jobtype ADD VALUE IF NOT EXISTS 'RESOLUTION_INPUT_RESUME'")

    # Add human_inputs_needed JSON column to executions
    op.add_column(
        'executions',
        sa.Column('human_inputs_needed', postgresql.JSON(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('executions', 'human_inputs_needed')
    # PostgreSQL does not support removing enum values — downgrade is partial
