"""Add human_required_params and human_param_prompts to operators table

Revision ID: 004
Revises: 003
Create Date: 2026-05-01
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '004'
down_revision = '003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        'operators',
        sa.Column(
            'human_required_params',
            postgresql.JSON(astext_type=sa.Text()),
            nullable=True,
            server_default='[]',
        ),
    )
    op.add_column(
        'operators',
        sa.Column(
            'human_param_prompts',
            postgresql.JSON(astext_type=sa.Text()),
            nullable=True,
            server_default='{}',
        ),
    )


def downgrade() -> None:
    op.drop_column('operators', 'human_param_prompts')
    op.drop_column('operators', 'human_required_params')
