"""Initial schema

Revision ID: 001
Revises:
Create Date: 2024-01-01 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS \"uuid-ossp\"")

    op.create_table(
        'alerts',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuid_generate_v4()")),
        sa.Column('external_id', sa.String(255), unique=True, nullable=True),
        sa.Column('source', sa.String(50), nullable=False, server_default='manual'),
        sa.Column('status', sa.String(50), nullable=False, server_default='pending'),
        sa.Column('raw_payload', postgresql.JSONB, nullable=False),
        sa.Column('title', sa.String(500), nullable=True),
        sa.Column('severity', sa.String(50), nullable=True),
        sa.Column('affected_service', sa.String(255), nullable=True),
        sa.Column('affected_environment', sa.String(100), nullable=True),
        sa.Column('context', postgresql.JSONB, nullable=True),
        sa.Column('classification', postgresql.JSONB, nullable=True),
        sa.Column('root_cause', postgresql.JSONB, nullable=True),
        sa.Column('confidence', sa.Float, nullable=True),
        sa.Column('similar_incidents', postgresql.JSONB, nullable=True),
        sa.Column('gitlab_issue_id', sa.Integer, nullable=True),
        sa.Column('gitlab_issue_url', sa.String(500), nullable=True),
        sa.Column('embedding', postgresql.JSONB, nullable=True),
        sa.Column('created_at', sa.DateTime, server_default=sa.text("NOW()")),
        sa.Column('updated_at', sa.DateTime, server_default=sa.text("NOW()")),
    )
    op.create_index('idx_alerts_status', 'alerts', ['status'])
    op.create_index('idx_alerts_created_at', 'alerts', ['created_at'])
    op.create_index('idx_alerts_external_id', 'alerts', ['external_id'])

    op.create_table(
        'jobs',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuid_generate_v4()")),
        sa.Column('alert_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('issue_id', sa.String(255), nullable=True),
        sa.Column('type', sa.String(50), nullable=False),
        sa.Column('status', sa.String(50), nullable=False, server_default='pending'),
        sa.Column('step', sa.String(100), nullable=True),
        sa.Column('payload', postgresql.JSONB, server_default='{}'),
        sa.Column('result', postgresql.JSONB, nullable=True),
        sa.Column('error', sa.Text, nullable=True),
        sa.Column('retry_count', sa.Integer, server_default='0'),
        sa.Column('max_retries', sa.Integer, server_default='3'),
        sa.Column('worker_id', sa.String(255), nullable=True),
        sa.Column('created_at', sa.DateTime, server_default=sa.text("NOW()")),
        sa.Column('updated_at', sa.DateTime, server_default=sa.text("NOW()")),
        sa.Column('claimed_at', sa.DateTime, nullable=True),
        sa.Column('completed_at', sa.DateTime, nullable=True),
    )
    op.create_index('idx_jobs_status_type', 'jobs', ['status', 'type'])
    op.create_index('idx_jobs_created_at', 'jobs', ['created_at'])

    op.create_table(
        'operators',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuid_generate_v4()")),
        sa.Column('operator_id', sa.String(255), nullable=False),
        sa.Column('version', sa.String(50), nullable=False, server_default='1.0.0'),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('description', sa.Text, nullable=False),
        sa.Column('parameters_schema', postgresql.JSONB, nullable=False),
        sa.Column('constraints', postgresql.JSONB, server_default='{}'),
        sa.Column('safety_rules', postgresql.JSONB, server_default='{}'),
        sa.Column('adapter_type', sa.String(100), nullable=False),
        sa.Column('adapter_config', postgresql.JSONB, server_default='{}'),
        sa.Column('allowed_environments', postgresql.JSONB, server_default='[]'),
        sa.Column('airflow_operator_class', sa.String(255), nullable=True),
        sa.Column('is_active', sa.Boolean, server_default='true'),
        sa.Column('requires_approval', sa.Boolean, server_default='false'),
        sa.Column('created_at', sa.DateTime, server_default=sa.text("NOW()")),
        sa.Column('updated_at', sa.DateTime, server_default=sa.text("NOW()")),
        sa.UniqueConstraint('operator_id', 'version', name='uq_operator_id_version'),
    )

    op.create_table(
        'executions',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuid_generate_v4()")),
        sa.Column('alert_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('gitlab_issue_id', sa.Integer, nullable=True),
        sa.Column('gitlab_pipeline_id', sa.Integer, nullable=True),
        sa.Column('status', sa.String(50), nullable=False, server_default='pending'),
        sa.Column('dag_config', postgresql.JSONB, nullable=True),
        sa.Column('compiled_dag', sa.Text, nullable=True),
        sa.Column('validation_errors', postgresql.JSONB, server_default='[]'),
        sa.Column('validation_passed', sa.Boolean, nullable=True),
        sa.Column('execution_logs', postgresql.JSONB, server_default='[]'),
        sa.Column('resolution_plan', postgresql.JSONB, nullable=True),
        sa.Column('retry_count', sa.Integer, server_default='0'),
        sa.Column('created_at', sa.DateTime, server_default=sa.text("NOW()")),
        sa.Column('updated_at', sa.DateTime, server_default=sa.text("NOW()")),
        sa.Column('completed_at', sa.DateTime, nullable=True),
    )
    op.create_index('idx_executions_status', 'executions', ['status'])
    op.create_index('idx_executions_gitlab_issue', 'executions', ['gitlab_issue_id'])

    op.create_table(
        'audit_logs',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuid_generate_v4()")),
        sa.Column('entity_type', sa.String(100), nullable=False),
        sa.Column('entity_id', sa.String(255), nullable=False),
        sa.Column('action', sa.String(100), nullable=False),
        sa.Column('actor', sa.String(255), nullable=True),
        sa.Column('details', postgresql.JSONB, nullable=True),
        sa.Column('timestamp', sa.DateTime, server_default=sa.text("NOW()")),
    )
    op.create_index('idx_audit_entity', 'audit_logs', ['entity_type', 'entity_id'])
    op.create_index('idx_audit_timestamp', 'audit_logs', ['timestamp'])

    op.create_table(
        'incident_memories',
        sa.Column('id', sa.Integer, primary_key=True, autoincrement=True),
        sa.Column('alert_id', sa.Text, unique=True, nullable=False),
        sa.Column('title', sa.Text, nullable=False),
        sa.Column('description', sa.Text, nullable=True),
        sa.Column('resolution', sa.Text, nullable=True),
        sa.Column('embedding', postgresql.JSONB, nullable=True),
        sa.Column('created_at', sa.DateTime, server_default=sa.text("NOW()")),
    )
    op.create_index('idx_memories_alert_id', 'incident_memories', ['alert_id'])


def downgrade() -> None:
    op.drop_table('incident_memories')
    op.drop_table('audit_logs')
    op.drop_table('executions')
    op.drop_table('operators')
    op.drop_table('jobs')
    op.drop_table('alerts')
