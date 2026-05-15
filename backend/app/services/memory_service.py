"""
Memory service: pgvector-backed similarity search for past incidents.

Embeddings are stored as vector(1536) in PostgreSQL.  Cosine similarity is
computed entirely in the database using the <=> operator — no Python loops,
no in-process scoring, no LIMIT-then-filter.
"""
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from app.core.logging import logger
from app.config import get_settings
import math

settings = get_settings()


def _vec_literal(embedding: list[float]) -> str:
    """Format a Python float list as a pgvector literal: '[0.1,0.2,...]'."""
    return "[" + ",".join(str(x) for x in embedding) + "]"


class MemoryService:
    async def store_incident(
        self,
        db: AsyncSession,
        alert_id: str,
        title: str,
        description: str,
        resolution: str | None,
        embedding: list[float],
    ) -> None:
        """Upsert an incident with its embedding into incident_memories."""
        vec = _vec_literal(embedding)
        # asyncpg treats ':' as a parameter prefix, so ':vec::vector' is ambiguous.
        # Embed the numeric literal directly — _vec_literal only produces floats and brackets.
        await db.execute(
            text(f"""
                INSERT INTO incident_memories
                    (alert_id, title, description, resolution, embedding, created_at)
                VALUES
                    (:alert_id, :title, :description, :resolution, '{vec}'::vector, NOW())
                ON CONFLICT (alert_id) DO UPDATE SET
                    description = EXCLUDED.description,
                    resolution  = EXCLUDED.resolution,
                    embedding   = EXCLUDED.embedding
            """),
            {
                "alert_id": str(alert_id),
                "title": title[:512],
                "description": description,
                "resolution": resolution,
            },
        )
        await db.commit()

    async def find_similar(
        self,
        db: AsyncSession,
        query_embedding: list[float],
        limit: int = 5,
        threshold: float = 0.6,
    ) -> list[dict]:
        """
        Return incidents whose cosine similarity to query_embedding >= threshold.

        Cosine distance (<=>): 0 = identical, 2 = opposite.
        Cosine similarity = 1 - cosine_distance.
        The HNSW index on embedding vector_cosine_ops accelerates this query.
        """
        vec = _vec_literal(query_embedding)
        max_distance = 1.0 - threshold  # similarity >= threshold ↔ distance <= max_distance

        result = await db.execute(
            text(f"""
                SELECT
                    im.alert_id,
                    im.title,
                    im.description,
                    im.resolution,
                    1 - (im.embedding <=> '{vec}'::vector) AS similarity,
                    a.gitlab_issue_url,
                    a.gitlab_issue_id
                FROM incident_memories im
                LEFT JOIN alerts a ON a.id::text = im.alert_id
                WHERE im.embedding <=> '{vec}'::vector <= :max_dist
                ORDER BY im.embedding <=> '{vec}'::vector
                LIMIT :lim
            """),
            {"max_dist": max_distance, "lim": limit},
        )
        return [
            {
                "alert_id": row.alert_id,
                "title": row.title,
                "description": row.description,
                "resolution": row.resolution,
                "similarity": float(row.similarity),
                "gitlab_issue_url": row.gitlab_issue_url,
                "gitlab_issue_id": row.gitlab_issue_id,
            }
            for row in result.fetchall()
        ]

    async def generate_embedding(self, text_input: str) -> list[float]:
        """
        Generate a 1536-dim semantic embedding via OpenAI text-embedding-3-small.
        Falls back to a deterministic character-frequency vector (same dimension)
        if the API call fails so the triage workflow never hard-errors.
        """
        if settings.openai_api_key:
            try:
                from openai import AsyncOpenAI
                client = AsyncOpenAI(api_key=settings.openai_api_key)
                response = await client.embeddings.create(
                    input=text_input[:8000],
                    model="text-embedding-3-small",
                )
                return response.data[0].embedding
            except Exception as exc:
                logger.warning("embedding_api_failed", error=str(exc))

        # Fallback: 1536-dim character-frequency vector (same dim as the real
        # model so stored embeddings stay shape-compatible).
        vec = [0.0] * 1536
        for i, char in enumerate(text_input):
            vec[i % 1536] += ord(char) / 10000.0
        mag = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / mag for x in vec]
