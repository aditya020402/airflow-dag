"""
Pattern Store: pgvector-backed library of resolution workflow patterns.

Patterns describe proven multi-step remediation workflows that the planner
agent can reuse when resolving new alerts. Patterns are embedded and searched
by cosine similarity so the LLM receives the most relevant templates.

Lifecycle:
  1. Built-in patterns are seeded at startup.
  2. Planner searches for similar patterns before generating a resolution plan.
  3. After a successful resolution, a new pattern is extracted and stored.
"""
from __future__ import annotations

import json
import uuid
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import logger
from app.config import get_settings

settings = get_settings()

# ── Built-in pattern library ──────────────────────────────────────────────────

BUILTIN_PATTERNS: list[dict] = [
    {
        "pattern_id": "service_restart",
        "name": "Service Restart",
        "description": "Restart a stuck or crashed systemd service via SSH, then verify recovery.",
        "applicable_when": (
            "service is unresponsive, background job stuck, process consuming high CPU, "
            "service crash loop, memory leak causing OOM, service not responding to requests"
        ),
        "steps": [
            {
                "operator_id": "ssh.restart_service",
                "description": "Restart the stuck service via SSH",
                "typical_params": {"service_name": "<service_name>", "host": "<host>"},
            },
            {
                "operator_id": "service.health_check",
                "description": "Verify service recovered and is responding",
                "typical_params": {"url": "<health_endpoint_url>"},
            },
        ],
        "tags": ["service", "restart", "ssh", "linux", "background-job", "cpu", "crash"],
        "rationale": (
            "Restarting a service via SSH is the safest, fastest way to recover from a stuck process, "
            "memory leak, or crash loop. The health check confirms the service is actually responding "
            "before the alert is closed. This avoids situations where the service restarts but fails "
            "to bind its port or encounters a startup error."
        ),
    },
    {
        "pattern_id": "log_cleanup",
        "name": "Log File Cleanup",
        "description": "Delete old log files to free disk space, then verify recovery.",
        "applicable_when": (
            "disk full, disk usage critical, disk space below threshold, log volume growing uncontrolled, "
            "log files consuming large amounts of disk space, /var/log full"
        ),
        "steps": [
            {
                "operator_id": "log.cleanup",
                "description": "Dry-run first, then delete old log files",
                "typical_params": {"host": "<host>", "log_path": "<log_directory>", "older_than_days": 7},
            },
            {
                "operator_id": "service.health_check",
                "description": "Verify application is still healthy after log cleanup",
                "typical_params": {"url": "<health_endpoint_url>"},
            },
        ],
        "tags": ["disk", "logs", "cleanup", "storage", "space"],
        "rationale": (
            "Log file accumulation is one of the most common causes of disk-full incidents. "
            "The log.cleanup operator performs a safe dry-run first to preview what will be removed, "
            "then executes deletion of files older than the configured threshold. "
            "A health check confirms the application is unaffected."
        ),
    },
    {
        "pattern_id": "disk_cleanup",
        "name": "Disk Space Cleanup",
        "description": "Remove old files from a target directory to recover disk space.",
        "applicable_when": (
            "disk full, disk usage above 90%, no space left on device, disk pressure alert, "
            "build artifacts consuming space, cache files consuming space"
        ),
        "steps": [
            {
                "operator_id": "disk.cleanup_disk",
                "description": "Remove old files from the target directory",
                "typical_params": {"host": "<host>", "path": "<directory>", "older_than_days": 7, "dry_run": False},
            },
            {
                "operator_id": "service.health_check",
                "description": "Verify service is healthy after disk cleanup",
                "typical_params": {"url": "<health_endpoint_url>"},
            },
        ],
        "tags": ["disk", "storage", "cleanup", "space", "files", "artifacts"],
        "rationale": (
            "Removing old files from a specific directory is the fastest way to recover disk space "
            "without touching application data. The dry_run=true mode previews what will be deleted "
            "before committing. Works for build artifact directories, cache directories, and temp files."
        ),
    },
    {
        "pattern_id": "redis_cache_flush",
        "name": "Redis Cache Flush",
        "description": "Flush stale or overloaded Redis cache keys by pattern, then verify service recovery.",
        "applicable_when": (
            "Redis memory pressure, cache eviction storm, Redis OOM, high Redis memory usage, "
            "stale cache data causing incorrect responses, Redis connection timeouts, cache corruption"
        ),
        "steps": [
            {
                "operator_id": "cache.flush_redis",
                "description": "Flush Redis keys matching the problematic pattern",
                "typical_params": {"host": "<redis_host>", "key_pattern": "*", "dry_run": False},
            },
            {
                "operator_id": "service.health_check",
                "description": "Verify service recovered after cache flush",
                "typical_params": {"url": "<health_endpoint_url>"},
            },
        ],
        "tags": ["redis", "cache", "memory", "eviction", "flush"],
        "rationale": (
            "Cache flush resolves memory pressure and stale data issues immediately. "
            "Pattern-based deletion (SCAN+DEL) is safer than FLUSHALL as it targets only "
            "problematic key namespaces. Services recover quickly after cache is cleared "
            "because they repopulate from the source of truth."
        ),
    },
    {
        "pattern_id": "k8s_pod_restart",
        "name": "Kubernetes Pod Restart",
        "description": "Delete a crashlooping or stuck pod to force rescheduling by the ReplicaSet.",
        "applicable_when": (
            "pod crashlooping, pod OOMKilled, pod stuck in error state, pod stuck in pending, "
            "container restart loop, pod not responding, pod evicted"
        ),
        "steps": [
            {
                "operator_id": "kubernetes.delete_pod",
                "description": "Delete the failing pod to force a fresh reschedule",
                "typical_params": {"namespace": "<namespace>", "pod_name": "<pod_name>"},
            },
            {
                "operator_id": "service.health_check",
                "description": "Verify the replacement pod is healthy and serving traffic",
                "typical_params": {"url": "<health_endpoint_url>"},
            },
        ],
        "tags": ["kubernetes", "pod", "restart", "crash", "oom", "k8s", "container"],
        "rationale": (
            "Deleting a pod forces Kubernetes to schedule a fresh replacement immediately. "
            "This clears ephemeral state such as corrupted in-memory caches, stuck goroutines, "
            "or leaked file descriptors. The ReplicaSet controller schedules a replacement within seconds. "
            "Safer than killing the process directly as K8s handles the full lifecycle."
        ),
    },
    {
        "pattern_id": "k8s_deployment_restart",
        "name": "Kubernetes Deployment Rolling Restart",
        "description": "Rolling restart of all pods in a deployment with zero downtime.",
        "applicable_when": (
            "deployment degraded, pods stale, config change needs reload, deployment high CPU or memory, "
            "all pods need restart but service must stay up, deployment stuck after config update"
        ),
        "steps": [
            {
                "operator_id": "kubernetes.restart_deployment",
                "description": "Rolling restart of all deployment pods",
                "typical_params": {"namespace": "<namespace>", "deployment_name": "<deployment_name>"},
            },
            {
                "operator_id": "service.health_check",
                "description": "Confirm deployment is fully healthy after rolling restart",
                "typical_params": {"url": "<health_endpoint_url>"},
            },
        ],
        "tags": ["kubernetes", "deployment", "restart", "rolling", "k8s", "zero-downtime"],
        "rationale": (
            "Rolling restart replaces all pods one at a time maintaining availability throughout. "
            "Picks up new ConfigMap values, clears in-memory state, resolves memory leaks, "
            "and reloads certificates — all without dropping traffic. "
            "Preferred over pod deletion when ALL pods need refreshing."
        ),
    },
    {
        "pattern_id": "scale_up",
        "name": "Scale Up Deployment",
        "description": "Increase replica count to absorb higher load and reduce per-pod pressure.",
        "applicable_when": (
            "service overloaded, high request latency, CPU saturation, throughput degraded, "
            "traffic spike, p99 latency elevated, request queue growing, pods at resource limits"
        ),
        "steps": [
            {
                "operator_id": "kubernetes.scale_deployment",
                "description": "Scale up deployment to more replicas",
                "typical_params": {"namespace": "<namespace>", "deployment_name": "<deployment_name>", "replicas": 5},
            },
            {
                "operator_id": "service.health_check",
                "description": "Verify added replicas are healthy and handling traffic",
                "typical_params": {"url": "<health_endpoint_url>"},
            },
        ],
        "tags": ["kubernetes", "scale", "capacity", "load", "latency", "cpu", "traffic"],
        "rationale": (
            "Scaling up adds capacity to distribute load across more pods, reducing per-pod CPU "
            "and request latency. The fastest way to absorb unexpected traffic spikes or sustained load "
            "increases. Does not require a pod restart so existing in-flight requests continue."
        ),
    },
    {
        "pattern_id": "vm_restart",
        "name": "Virtual Machine Restart",
        "description": "Gracefully reboot a VM via the hypervisor API, then verify it comes back healthy.",
        "applicable_when": (
            "VM unresponsive, VM frozen, VM kernel panic, VM OS-level issue, VM high CPU from kernel bug, "
            "VM network connectivity lost, VM failing health checks at OS level"
        ),
        "steps": [
            {
                "operator_id": "vm.restart_vm",
                "description": "Graceful VM reboot via hypervisor API",
                "typical_params": {"vm_id": "<vm_id>", "provider": "aws", "graceful": True},
            },
            {
                "operator_id": "service.health_check",
                "description": "Confirm VM and running services are reachable after reboot",
                "typical_params": {"url": "<health_endpoint_url>"},
            },
        ],
        "tags": ["vm", "restart", "hypervisor", "aws", "gcp", "vsphere", "os"],
        "rationale": (
            "VM-level restart resolves OS kernel issues, driver problems, and frozen processes "
            "that a service restart cannot fix. Graceful shutdown ensures filesystem integrity "
            "before the hard reboot. The hypervisor API is more reliable than SSH for initiating "
            "the restart when the VM may be partially unresponsive."
        ),
    },
    {
        "pattern_id": "silence_and_notify",
        "name": "Silence Alert and Notify Team",
        "description": "Silence a known/expected alert in the monitoring system and post a Slack notification.",
        "applicable_when": (
            "planned maintenance window, expected alert during deployment, known issue being actively investigated, "
            "alert is expected and acknowledged, noisy alert during rollout"
        ),
        "steps": [
            {
                "operator_id": "monitoring.silence_alert",
                "description": "Create a time-bounded silence for the firing alert",
                "typical_params": {
                    "alert_name": "<alert_name>",
                    "platform": "alertmanager",
                    "duration_minutes": 120,
                    "comment": "Silenced during maintenance",
                },
            },
            {
                "operator_id": "notification.send_slack",
                "description": "Post a Slack message so the team knows about the silence",
                "typical_params": {"channel": "#incidents", "message": "Alert silenced for planned maintenance"},
            },
        ],
        "tags": ["alert", "silence", "maintenance", "slack", "notification", "ack"],
        "rationale": (
            "Silencing reduces alert fatigue during known incidents or planned maintenance. "
            "The Slack notification ensures team awareness and prevents the silence from being forgotten. "
            "Time-bounded silences auto-expire so alerts resume after maintenance is complete."
        ),
    },
    {
        "pattern_id": "db_vacuum_check",
        "name": "Database Diagnostic and Vacuum",
        "description": "Run diagnostic queries to assess bloat, then vacuum the affected table.",
        "applicable_when": (
            "database slow, query latency high, PostgreSQL table bloated, dead tuples accumulating, "
            "database performance degraded, autovacuum not keeping up, table size growing abnormally"
        ),
        "steps": [
            {
                "operator_id": "database.run_query",
                "description": "Check table bloat and dead tuple count",
                "typical_params": {
                    "connection_id": "<db_connection_id>",
                    "sql": "SELECT relname, n_dead_tup, n_live_tup FROM pg_stat_user_tables WHERE n_dead_tup > 1000 ORDER BY n_dead_tup DESC LIMIT 10",
                },
            },
            {
                "operator_id": "database.vacuum_table",
                "description": "Vacuum and analyze the bloated table",
                "typical_params": {
                    "connection_id": "<db_connection_id>",
                    "table_name": "<table_name>",
                    "analyze": True,
                },
            },
        ],
        "tags": ["database", "postgresql", "vacuum", "bloat", "performance", "slow", "deadtup"],
        "rationale": (
            "Dead tuple accumulation causes table bloat and query slowdowns in PostgreSQL. "
            "Running a diagnostic query first confirms which tables have the most dead tuples. "
            "VACUUM reclaims space and ANALYZE updates query planner statistics, "
            "improving query performance immediately without requiring downtime."
        ),
    },
]


def _vec_literal(embedding: list[float]) -> str:
    return "[" + ",".join(str(x) for x in embedding) + "]"


def _sql_escape(s: str) -> str:
    """Escape a string for embedding directly in a SQL literal (single-quote safe)."""
    return s.replace("'", "''")


def _steps_literal(steps: list) -> str:
    """Return a SQL-safe JSONB literal for a steps list."""
    return "'" + _sql_escape(json.dumps(steps)) + "'::jsonb"


def _tags_literal(tags: list[str]) -> str:
    """Return a SQL-safe text[] literal for a list of tag strings."""
    escaped = ['"' + t.replace('"', '\\"') + '"' for t in tags]
    return "'{" + ",".join(escaped) + "}'::text[]"


async def _embed(text_input: str) -> list[float] | None:
    """Generate an embedding using OpenAI. Returns None on failure."""
    try:
        from openai import AsyncOpenAI
        client = AsyncOpenAI(api_key=settings.openai_api_key)
        resp = await client.embeddings.create(
            model="text-embedding-3-small",
            input=text_input[:8000],
        )
        return resp.data[0].embedding
    except Exception as exc:
        logger.warning("pattern_embed_failed", error=str(exc))
        return None


class PatternStore:
    """Vector-backed store for resolution workflow patterns."""

    def _embed_text(self, pattern: dict) -> str:
        tags = " ".join(pattern.get("tags", []))
        return (
            f"{pattern['name']}: {pattern['description']}. "
            f"Use when: {pattern['applicable_when']}. "
            f"Tags: {tags}"
        )

    async def seed_builtin_patterns(self, db: AsyncSession) -> None:
        """Insert built-in patterns if they don't already exist."""
        for pat in BUILTIN_PATTERNS:
            existing = await db.execute(
                text("SELECT id FROM resolution_patterns WHERE pattern_id = :pid"),
                {"pid": pat["pattern_id"]},
            )
            if existing.fetchone():
                continue

            emb = await _embed(self._embed_text(pat))
            vec = _vec_literal(emb) if emb else None

            # Embed JSONB and array values directly as SQL literals to avoid asyncpg
            # named-parameter + cast parsing issues (`:param::jsonb` is not supported).
            steps_lit = _steps_literal(pat["steps"])
            tags_lit  = _tags_literal(pat["tags"])
            vec_lit   = f"'{vec}'::vector" if vec else "NULL"

            row_id = str(uuid.uuid4())
            await db.execute(
                text(f"""
                    INSERT INTO resolution_patterns
                        (id, pattern_id, name, description, applicable_when, steps, tags,
                         rationale, source, embedding)
                    VALUES
                        (:id, :pid, :name, :desc, :applicable_when,
                         {steps_lit}, {tags_lit},
                         :rationale, 'builtin', {vec_lit})
                    ON CONFLICT (pattern_id) DO NOTHING
                """),
                {
                    "id":              row_id,
                    "pid":             pat["pattern_id"],
                    "name":            pat["name"],
                    "desc":            pat["description"],
                    "applicable_when": pat["applicable_when"],
                    "rationale":       pat["rationale"],
                },
            )
        await db.commit()
        logger.info("resolution_patterns_seeded", count=len(BUILTIN_PATTERNS))

    async def search_similar(self, db: AsyncSession, query: str, k: int = 3) -> list[dict]:
        """Return the top-k patterns most similar to the query string."""
        emb = await _embed(query)
        if not emb:
            return []

        vec = _vec_literal(emb)
        rows = await db.execute(
            text(f"""
                SELECT pattern_id, name, description, applicable_when, steps, tags, rationale,
                       use_count, success_count,
                       1 - (embedding <=> '{vec}'::vector) AS similarity
                FROM resolution_patterns
                WHERE embedding IS NOT NULL
                ORDER BY embedding <=> '{vec}'::vector
                LIMIT :k
            """),
            {"k": k},
        )
        results = []
        for row in rows.mappings():
            if row["similarity"] < 0.5:
                continue
            results.append(dict(row))
        return results

    async def store_learned_pattern(
        self,
        db: AsyncSession,
        name: str,
        description: str,
        applicable_when: str,
        steps: list[dict],
        rationale: str,
        tags: list[str],
    ) -> str:
        """Store a new pattern learned from a successful resolution."""
        pattern_id = f"learned_{uuid.uuid4().hex[:8]}"
        embed_text = f"{name}: {description}. Use when: {applicable_when}. Tags: {' '.join(tags)}"
        emb = await _embed(embed_text)
        vec = _vec_literal(emb) if emb else None

        steps_lit = _steps_literal(steps)
        tags_lit = _tags_literal(tags)
        vec_lit = f"'{vec}'::vector" if vec else "NULL"

        row_id = str(uuid.uuid4())
        await db.execute(
            text(f"""
                INSERT INTO resolution_patterns
                    (id, pattern_id, name, description, applicable_when, steps, tags,
                     rationale, source, embedding)
                VALUES
                    (:id, :pid, :name, :desc, :applicable_when,
                     {steps_lit}, {tags_lit},
                     :rationale, 'learned', {vec_lit})
                ON CONFLICT (pattern_id) DO NOTHING
            """),
            {
                "id": row_id, "pid": pattern_id, "name": name, "desc": description,
                "applicable_when": applicable_when, "rationale": rationale,
            },
        )
        await db.commit()
        logger.info("learned_pattern_stored", pattern_id=pattern_id, name=name)
        return pattern_id

    async def mark_used(self, db: AsyncSession, pattern_id: str, success: bool) -> None:
        await db.execute(
            text("""
                UPDATE resolution_patterns
                SET use_count = use_count + 1,
                    success_count = success_count + CASE WHEN :success THEN 1 ELSE 0 END,
                    updated_at = NOW()
                WHERE pattern_id = :pid
            """),
            {"pid": pattern_id, "success": success},
        )
        await db.commit()
