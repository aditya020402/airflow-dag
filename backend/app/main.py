"""
FastAPI application entrypoint.
"""
import sqlalchemy
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from app.database import engine, Base
from app.api.routes import alerts, triage, operators, resolution, webhooks, auth
from app.api.routes import websockets
from app.registry.operator_registry import seed_operators
from app.core.logging import configure_logging, logger
from app.config import get_settings
from app.database import AsyncSessionLocal

# Import all models so Base.metadata picks them up for create_all
from app.models import alert, job, operator, execution, audit  # noqa: F401
from app.models import workflow_event, user, incident_memory  # noqa: F401

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging(settings.debug)

    # Single connection holds the advisory lock (key=0xA1E8) for the entire DDL
    # block. Other Uvicorn workers that start concurrently will wait here and
    # then proceed with all-idempotent DDL (IF NOT EXISTS / ADD COLUMN IF NOT
    # EXISTS), so they become safe no-ops once the first worker finishes.
    async with engine.begin() as conn:
        await conn.execute(sqlalchemy.text("SELECT pg_advisory_xact_lock(41448)"))

        # pgvector must be enabled before create_all so vector(1536) columns work.
        await conn.execute(sqlalchemy.text("CREATE EXTENSION IF NOT EXISTS vector"))

        # Drop legacy JSONB incident_memories if present so create_all can
        # recreate it with the correct vector(1536) column type.
        await conn.execute(sqlalchemy.text("""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name = 'incident_memories'
                      AND column_name = 'embedding'
                      AND data_type = 'USER-DEFINED'
                ) THEN
                    NULL;
                ELSIF EXISTS (
                    SELECT 1 FROM information_schema.tables
                    WHERE table_name = 'incident_memories'
                ) THEN
                    DROP TABLE incident_memories;
                END IF;
            END
            $$;
        """))

        # Create all ORM-mapped tables.
        await conn.run_sync(Base.metadata.create_all)

        # HNSW index for incident memory ANN search.
        await conn.execute(sqlalchemy.text("""
            CREATE INDEX IF NOT EXISTS idx_incident_memories_embedding
            ON incident_memories
            USING hnsw (embedding vector_cosine_ops)
        """))

        # User-ownership column on executions.
        await conn.execute(sqlalchemy.text("""
            ALTER TABLE executions
            ADD COLUMN IF NOT EXISTS triggered_by UUID REFERENCES users(id) ON DELETE SET NULL
        """))
        await conn.execute(sqlalchemy.text("""
            CREATE INDEX IF NOT EXISTS ix_executions_triggered_by
            ON executions (triggered_by)
        """))

        # Airflow tracking columns.
        await conn.execute(sqlalchemy.text(
            "ALTER TABLE executions ADD COLUMN IF NOT EXISTS airflow_dag_id VARCHAR(255)"
        ))
        await conn.execute(sqlalchemy.text(
            "ALTER TABLE executions ADD COLUMN IF NOT EXISTS airflow_dag_run_id VARCHAR(255)"
        ))

        # Widen gitlab_pipeline_id to BIGINT — GitLab IDs exceed int32 range.
        await conn.execute(sqlalchemy.text(
            "ALTER TABLE executions ALTER COLUMN gitlab_pipeline_id TYPE BIGINT"
        ))

        # Operator schema migration columns.
        await conn.execute(sqlalchemy.text(
            "ALTER TABLE operators ADD COLUMN IF NOT EXISTS code_template TEXT"
        ))
        await conn.execute(sqlalchemy.text(
            "ALTER TABLE operators ADD COLUMN IF NOT EXISTS output_schema JSON DEFAULT '{}'"
        ))

        # Remove duplicate (operator_id, version) rows, then enforce uniqueness.
        await conn.execute(sqlalchemy.text("""
            DELETE FROM operators
            WHERE id NOT IN (
                SELECT DISTINCT ON (operator_id, version) id
                FROM operators
                ORDER BY operator_id, version, created_at
            )
        """))
        await conn.execute(sqlalchemy.text("""
            CREATE UNIQUE INDEX IF NOT EXISTS uq_operators_id_version
            ON operators (operator_id, version)
        """))

        # Vector store tables for resolution patterns and operator embeddings.
        await conn.execute(sqlalchemy.text("""
            CREATE TABLE IF NOT EXISTS resolution_patterns (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                pattern_id TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                description TEXT NOT NULL,
                applicable_when TEXT NOT NULL DEFAULT '',
                steps JSONB NOT NULL DEFAULT '[]',
                tags TEXT[] DEFAULT '{}',
                rationale TEXT NOT NULL DEFAULT '',
                use_count INTEGER NOT NULL DEFAULT 0,
                success_count INTEGER NOT NULL DEFAULT 0,
                source TEXT NOT NULL DEFAULT 'builtin',
                embedding vector(1536),
                created_at TIMESTAMP DEFAULT NOW(),
                updated_at TIMESTAMP DEFAULT NOW()
            )
        """))
        await conn.execute(sqlalchemy.text("""
            CREATE INDEX IF NOT EXISTS idx_resolution_patterns_embedding
            ON resolution_patterns USING hnsw (embedding vector_cosine_ops)
        """))
        await conn.execute(sqlalchemy.text("""
            CREATE TABLE IF NOT EXISTS operator_embeddings (
                id SERIAL PRIMARY KEY,
                operator_id TEXT UNIQUE NOT NULL,
                rationale TEXT NOT NULL DEFAULT '',
                embedding vector(1536),
                created_at TIMESTAMP DEFAULT NOW()
            )
        """))
        await conn.execute(sqlalchemy.text("""
            CREATE INDEX IF NOT EXISTS idx_operator_embeddings_embedding
            ON operator_embeddings USING hnsw (embedding vector_cosine_ops)
        """))

    # Seed operator registry with built-in operators
    async with AsyncSessionLocal() as db:
        await seed_operators(db)

    # Seed pattern library and operator embeddings (runs in background to avoid blocking startup)
    import asyncio as _asyncio
    async def _seed_vector_stores() -> None:
        try:
            from app.services.pattern_store import PatternStore
            from app.services.operator_store import OperatorStore
            from app.registry.operator_registry import SEED_OPERATORS
            async with AsyncSessionLocal() as db:
                await PatternStore().seed_builtin_patterns(db)
            async with AsyncSessionLocal() as db:
                await OperatorStore().seed_embeddings(db, SEED_OPERATORS)
        except Exception as exc:
            logger.warning("vector_store_seed_failed", error=str(exc))

    _asyncio.ensure_future(_seed_vector_stores())

    # Orphan recovery: any execution left in RUNNING or COMPILING from a previous
    # server instance (e.g. container restart) will never complete — mark them FAILED
    # and propagate that failure to the parent alert (unless another active execution
    # on the same alert is still live, which is guarded by the subquery).
    from app.models.execution import Execution, ExecutionStatus
    from app.models.alert import Alert, AlertStatus
    from sqlalchemy import update as sa_update, text as sa_text
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            sa_update(Execution)
            .where(Execution.status.in_([ExecutionStatus.RUNNING, ExecutionStatus.COMPILING]))
            .values(status=ExecutionStatus.FAILED)
            .returning(Execution.id)
        )
        recovered = result.fetchall()

        # Mark parent alerts FAILED when no other active execution remains on them.
        await db.execute(sa_text("""
            UPDATE alerts SET status = 'FAILED'
            WHERE status = 'RESOLVING'
            AND id NOT IN (
                SELECT DISTINCT alert_id FROM executions
                WHERE alert_id IS NOT NULL
                  AND status IN ('PENDING', 'VALIDATING', 'RUNNING', 'COMPILING')
            )
        """))

        await db.commit()
        if recovered:
            logger.warning("orphaned_executions_recovered", count=len(recovered),
                           ids=[str(r[0]) for r in recovered])

    logger.info("application_started", debug=settings.debug)
    yield
    logger.info("application_stopped")


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# REST routes
app.include_router(auth.router, prefix="/api/v1")
app.include_router(alerts.router, prefix="/api/v1")
app.include_router(triage.router, prefix="/api/v1")
app.include_router(operators.router, prefix="/api/v1")
app.include_router(resolution.router, prefix="/api/v1")
app.include_router(webhooks.router, prefix="/api/v1")

# WebSocket routes (no prefix — WS paths live at root)
app.include_router(websockets.router)


@app.get("/health")
async def health():
    return {"status": "ok", "version": "1.0.0"}
