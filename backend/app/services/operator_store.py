"""
Operator Store: pgvector-backed semantic search over the operator library.

Each operator's description, usage context, and parameter hints are embedded
and stored so the config generator can find the most relevant operators for
any given task via cosine similarity — rather than relying on the LLM to guess
from a long list.

The LLM is still restricted to registered operators (enforced by the validator),
but semantic pre-selection reduces hallucination risk and token usage.
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import logger
from app.config import get_settings

settings = get_settings()

# Operator rationale: describes WHEN and WHY to use each operator.
# This is more useful for semantic matching than the raw description alone.
OPERATOR_RATIONALE: dict[str, str] = {
    "ssh.restart_service": (
        "Use when a Linux systemd service is stuck, consuming high CPU, or has crashed. "
        "Requires: host (IP/hostname of the target server), service_name (systemd service name). "
        "Human must supply: host. "
        "Best for: background job hangs, service crashes, memory leak restarts."
    ),
    "airflow.trigger_dag": (
        "Use when you need to trigger an existing Airflow DAG as part of the resolution. "
        "Requires: dag_id. "
        "Best for: orchestrating multi-step resolutions that already have Airflow DAGs, "
        "triggering remediation pipelines, scheduled job recovery."
    ),
    "log.cleanup": (
        "Use when disk space is consumed by old log files. "
        "Requires: host (server IP/hostname), log_path (directory to clean), older_than_days. "
        "Human must supply: host, log_path. "
        "Best for: disk-full incidents caused by log accumulation, /var/log cleanup."
    ),
    "kubernetes.restart_deployment": (
        "Use when ALL pods in a Kubernetes deployment need to be restarted with zero downtime. "
        "Requires: namespace, deployment_name. "
        "Best for: config reload after ConfigMap change, memory leak recovery across all pods, "
        "certificate rotation, deployment in degraded state."
    ),
    "database.run_query": (
        "Use to run a read-only diagnostic SQL query against a database. SELECT only, no mutations. "
        "Requires: connection_id (Airflow connection name), sql (SELECT query). "
        "Best for: diagnosing slow queries, checking bloat, inspecting connection counts, "
        "gathering information before taking action."
    ),
    "disk.cleanup_disk": (
        "Use when a directory is consuming too much disk space and old files can be removed. "
        "Requires: host (server hostname/IP), path (directory to clean), older_than_days. "
        "Human must supply: host, path. "
        "Best for: disk-full from build artifacts, cache files, temp directories."
    ),
    "vm.restart_vm": (
        "Use when a virtual machine is unresponsive, frozen, or experiencing OS-level issues. "
        "Requires: vm_id (instance ID), provider (aws/gcp/vsphere). "
        "Human must supply: vm_id. "
        "Best for: VM kernel panics, VM networking issues, VM frozen at OS level."
    ),
    "kubernetes.restart_deployment": (
        "Use for zero-downtime rolling restart of a Kubernetes deployment. "
        "Requires: namespace, deployment_name. "
        "Best for: stale pods, config reload, memory leak recovery."
    ),
    "kubernetes.scale_deployment": (
        "Use when a Kubernetes deployment is overloaded and needs more replicas to handle load. "
        "Requires: namespace, deployment_name, replicas (target count). "
        "Best for: traffic spikes, CPU saturation, request latency spikes, throughput degradation."
    ),
    "http.call_endpoint": (
        "Use to make an HTTP call to an internal service endpoint as part of a resolution. "
        "Requires: url (internal endpoint URL), method (GET/POST/PUT/DELETE). "
        "Human must supply: url. "
        "Best for: triggering internal APIs, posting webhooks, invoking management endpoints."
    ),
    "notification.send_slack": (
        "Use to send a Slack notification to a channel during or after resolution. "
        "Requires: channel (#channel-name), message (notification text). "
        "Best for: notifying on-call teams, posting status updates, escalation notifications."
    ),
    "service.health_check": (
        "Use to poll an HTTP health endpoint after a remediation step to verify recovery. "
        "Requires: url (health check URL). "
        "Best for: post-restart verification, confirming service is responding after any fix. "
        "Should be the LAST step in almost every resolution pattern."
    ),
    "cache.flush_redis": (
        "Use when Redis is experiencing memory pressure, eviction storms, or cache corruption. "
        "Requires: host (Redis hostname/IP). "
        "Human must supply: host. "
        "Best for: Redis OOM, eviction storms, stale cache keys, cache poisoning."
    ),
    "container.restart_container": (
        "Use when a specific Docker or Kubernetes container needs to be restarted. "
        "Requires: container_name (container or pod name), runtime (docker or kubernetes). "
        "Human must supply: container_name. "
        "Best for: individual container restarts without affecting the whole deployment."
    ),
    "kubernetes.delete_pod": (
        "Use when a specific Kubernetes pod is stuck, crashlooping, or OOMKilled and needs forced rescheduling. "
        "Requires: namespace. Optionally: pod_name or label_selector. "
        "Best for: crashloop recovery, OOMKilled pods, stuck terminating pods."
    ),
    "database.vacuum_table": (
        "Use to reclaim dead tuple space and update query planner statistics in PostgreSQL. "
        "Requires: connection_id, table_name. "
        "Best for: bloated PostgreSQL tables, slow queries due to dead tuples, autovacuum lag."
    ),
    "queue.purge_queue": (
        "Use when a message queue is overloaded or contains poison messages that block processing. "
        "Requires: queue_name, broker (sqs or rabbitmq). "
        "Best for: stuck queues, poison pill messages, queue backlog that can't be processed."
    ),
    "monitoring.silence_alert": (
        "Use to suppress a known/expected alert in Alertmanager or PagerDuty for a set duration. "
        "Requires: alert_name, platform (alertmanager or pagerduty). "
        "Best for: planned maintenance, expected alerts during deployments, known issues."
    ),
    "config.update_configmap": (
        "Use to patch a key-value in a Kubernetes ConfigMap or Secret. "
        "Requires: namespace, name (ConfigMap name), key, value. "
        "Best for: runtime config changes, feature flag updates, connection string updates."
    ),
    "network.block_ip": (
        "Use to add an IP or CIDR to a firewall block list via iptables/ufw. "
        "Requires: host (firewall host), ip_address (IP or CIDR to block). "
        "Human must supply: host, ip_address. "
        "Best for: blocking malicious traffic, DDoS mitigation, rate abuse."
    ),
    "storage.resize_pvc": (
        "Use to expand a Kubernetes PersistentVolumeClaim that is running out of space. "
        "Requires: namespace, pvc_name, new_size (e.g. '50Gi'). "
        "Best for: PVC full alerts, persistent storage growth beyond initial allocation."
    ),
    "cron.toggle_cronjob": (
        "Use to suspend or resume a Kubernetes CronJob during an incident. "
        "Requires: namespace, cronjob_name, action (suspend or resume). "
        "Best for: temporarily halting a CronJob that is causing issues."
    ),
    "dns.flush_cache": (
        "Use to flush the DNS resolver cache on a remote host. "
        "Requires: host (hostname/IP). "
        "Human must supply: host. "
        "Best for: stale DNS resolution, DNS propagation issues, nameserver changes."
    ),
    "process.kill_process": (
        "Use to terminate a specific runaway process on a remote host. "
        "Requires: host. Optionally: process_name or pid. "
        "Human must supply: host. "
        "Best for: runaway processes consuming CPU/memory that cannot be stopped via service restart."
    ),
    "file.copy_file": (
        "Use to securely copy a file from one location to another via SSH/SCP. "
        "Requires: source_host, source_path, dest_path. "
        "Best for: configuration file distribution, certificate rotation, backup restoration."
    ),
}


def _vec_literal(embedding: list[float]) -> str:
    return "[" + ",".join(str(x) for x in embedding) + "]"


async def _embed(text_input: str) -> list[float] | None:
    try:
        from openai import AsyncOpenAI
        client = AsyncOpenAI(api_key=settings.openai_api_key)
        resp = await client.embeddings.create(
            model="text-embedding-3-small",
            input=text_input[:8000],
        )
        return resp.data[0].embedding
    except Exception as exc:
        logger.warning("operator_embed_failed", error=str(exc))
        return None


class OperatorStore:
    """Semantic search over the operator library using pgvector."""

    async def seed_embeddings(self, db: AsyncSession, operators: list[dict]) -> None:
        """Embed all operators and store in operator_embeddings table."""
        seeded = 0
        for op in operators:
            op_id = op["operator_id"]

            # Check if already embedded
            existing = await db.execute(
                text("SELECT id FROM operator_embeddings WHERE operator_id = :oid"),
                {"oid": op_id},
            )
            if existing.fetchone():
                continue

            rationale = OPERATOR_RATIONALE.get(op_id, op.get("description", op_id))
            embed_text = (
                f"{op_id} {op.get('name', '')} {op.get('description', '')} {rationale}"
            )
            emb = await _embed(embed_text)
            vec = _vec_literal(emb) if emb else None

            if vec:
                await db.execute(
                    text(f"""
                        INSERT INTO operator_embeddings (operator_id, rationale, embedding)
                        VALUES (:oid, :rationale, '{vec}'::vector)
                        ON CONFLICT (operator_id) DO UPDATE SET
                            rationale = EXCLUDED.rationale,
                            embedding = EXCLUDED.embedding
                    """),
                    {"oid": op_id, "rationale": rationale},
                )
            else:
                await db.execute(
                    text("""
                        INSERT INTO operator_embeddings (operator_id, rationale)
                        VALUES (:oid, :rationale)
                        ON CONFLICT (operator_id) DO UPDATE SET rationale = EXCLUDED.rationale
                    """),
                    {"oid": op_id, "rationale": rationale},
                )
            seeded += 1

        await db.commit()
        logger.info("operator_embeddings_seeded", count=seeded)

    async def search_relevant(
        self, db: AsyncSession, task_description: str, k: int = 6
    ) -> list[dict]:
        """
        Return the top-k operators most semantically relevant to the task.
        Each result includes operator_id and usage rationale.
        """
        emb = await _embed(task_description)
        if not emb:
            return []

        vec = _vec_literal(emb)
        rows = await db.execute(
            text(f"""
                SELECT oe.operator_id, oe.rationale,
                       1 - (oe.embedding <=> '{vec}'::vector) AS similarity
                FROM operator_embeddings oe
                WHERE oe.embedding IS NOT NULL
                ORDER BY oe.embedding <=> '{vec}'::vector
                LIMIT :k
            """),
            {"k": k},
        )
        results = []
        for row in rows.mappings():
            if row["similarity"] < 0.4:
                continue
            results.append({"operator_id": row["operator_id"], "rationale": row["rationale"]})
        return results
