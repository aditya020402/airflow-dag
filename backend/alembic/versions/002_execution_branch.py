"""Add branch_name and gitlab_mr_url to executions

Revision ID: 002
Revises: 001
Create Date: 2026-04-23
"""
from alembic import op
import sqlalchemy as sa

revision = '002'
down_revision = '001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('executions', sa.Column('branch_name', sa.String(255), nullable=True))
    op.add_column('executions', sa.Column('gitlab_mr_url', sa.String(1024), nullable=True))
    op.add_column('executions', sa.Column('gitlab_mr_iid', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('executions', 'gitlab_mr_iid')
    op.drop_column('executions', 'gitlab_mr_url')
    op.drop_column('executions', 'branch_name')
