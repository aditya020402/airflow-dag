"""
Airflow REST API client.

Wraps the Airflow 3.x stable REST API (/api/v2) used by the resolution
workflow to deploy, trigger, and monitor DAG runs on the Kind cluster.
"""
import asyncio
from datetime import datetime, timezone

import httpx

from app.config import get_settings
from app.core.logging import logger

settings = get_settings()

_TERMINAL_STATES = {"success", "failed", "upstream_failed"}
_RUNNING_STATES  = {"queued", "running", "scheduled", "deferred", "up_for_retry"}


class AirflowClient:
    def __init__(self) -> None:
        base = settings.airflow_url.rstrip("/")
        self._base = base + "/api/v2"
        self._token_url = base + "/auth/token"
        self._username = settings.airflow_username
        self._password = settings.airflow_password
        self._token: str | None = None

    async def _get_token(self) -> str:
        """Exchange username/password for a JWT bearer token (Airflow 3 API auth)."""
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.post(
                self._token_url,
                json={"username": self._username, "password": self._password},
            )
            r.raise_for_status()
        self._token = r.json()["access_token"]
        return self._token

    def _client(self, token: str) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            headers={"Authorization": f"Bearer {token}"},
            timeout=15,
        )

    async def _authed_client(self) -> tuple[httpx.AsyncClient, str]:
        """Return an authenticated client, fetching a token if needed."""
        token = self._token or await self._get_token()
        return self._client(token), token

    # ── DAG availability ──────────────────────────────────────────────────────

    async def wait_for_dag(
        self,
        dag_id: str,
        timeout_seconds: int = 120,
        after: datetime | None = None,
    ) -> bool:
        """
        Poll until Airflow has parsed the DAG (git-sync may take up to 30 s).

        Just checks that the DAG exists (HTTP 200) and, when `after` is given,
        that last_parsed_time > after.  Does NOT require is_paused=False —
        new DAGs are paused by default; unpausing is done by the caller.
        """
        token = await self._get_token()
        deadline = asyncio.get_event_loop().time() + timeout_seconds
        while asyncio.get_event_loop().time() < deadline:
            try:
                async with self._client(token) as c:
                    r = await c.get(f"{self._base}/dags/{dag_id}")
                if r.status_code == 200:
                    if after is None:
                        return True
                    dag = r.json()
                    lpt_str = dag.get("last_parsed_time")
                    if lpt_str:
                        lpt = datetime.fromisoformat(lpt_str.replace("Z", "+00:00"))
                        if lpt.tzinfo is None:
                            lpt = lpt.replace(tzinfo=timezone.utc)
                        if lpt > after:
                            return True
            except Exception as exc:
                logger.debug("airflow_wait_for_dag_poll_error", error=str(exc))
            await asyncio.sleep(5)
        return False

    async def unpause_dag(self, dag_id: str) -> None:
        """Ensure the DAG is not paused (new DAGs default to paused)."""
        token = self._token or await self._get_token()
        async with self._client(token) as c:
            await c.patch(
                f"{self._base}/dags/{dag_id}",
                json={"is_paused": False},
            )

    # ── DAG run lifecycle ────────────────────────────────────────────────────

    async def trigger_dag_run(self, dag_id: str, conf: dict | None = None) -> str:
        """Trigger a manual DAG run and return its dag_run_id."""
        token = self._token or await self._get_token()
        # Airflow 3 POST /dagRuns requires logical_date (ISO-8601 UTC).
        logical_date = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        async with self._client(token) as c:
            r = await c.post(
                f"{self._base}/dags/{dag_id}/dagRuns",
                json={"logical_date": logical_date, "conf": conf or {}},
            )
            r.raise_for_status()
        body = r.json()
        # Airflow 3 response uses dag_run_id; fall back to run_id if renamed
        return body.get("dag_run_id") or body.get("run_id") or body["dag_run_id"]

    async def get_dag_run_state(self, dag_id: str, dag_run_id: str) -> str:
        """Return the current state of a DAG run."""
        token = self._token or await self._get_token()
        async with self._client(token) as c:
            r = await c.get(
                f"{self._base}/dags/{dag_id}/dagRuns/{dag_run_id}"
            )
            r.raise_for_status()
        return r.json()["state"]

    async def poll_dag_run(
        self,
        dag_id: str,
        dag_run_id: str,
        poll_interval: int = 15,
        timeout_minutes: int = 30,
    ) -> str:
        """
        Block until the DAG run reaches a terminal state.
        Returns the final state string ('success' | 'failed' | …).
        """
        deadline = asyncio.get_event_loop().time() + timeout_minutes * 60
        while asyncio.get_event_loop().time() < deadline:
            state = await self.get_dag_run_state(dag_id, dag_run_id)
            if state in _TERMINAL_STATES:
                return state
            await asyncio.sleep(poll_interval)
        return "failed"  # treat timeout as failure

    # ── Log collection ───────────────────────────────────────────────────────

    async def get_failed_task_logs(self, dag_id: str, dag_run_id: str) -> str:
        """
        Collect stdout logs from every failed task instance in the run.
        Returns a concatenated string (capped at 4 000 chars per task).
        """
        sections: list[str] = []
        try:
            token = self._token or await self._get_token()
            async with self._client(token) as c:
                r = await c.get(
                    f"{self._base}/dags/{dag_id}/dagRuns/{dag_run_id}/taskInstances"
                )
                r.raise_for_status()
                tasks = r.json().get("task_instances", [])

            for task in tasks:
                if task.get("state") not in ("failed", "upstream_failed"):
                    continue
                task_id = task["task_id"]
                try_number = task.get("try_number", 1)
                try:
                    async with self._client(token) as c:
                        log_r = await c.get(
                            f"{self._base}/dags/{dag_id}/dagRuns/{dag_run_id}"
                            f"/taskInstances/{task_id}/logs/{try_number}",
                            headers={"Accept": "application/json"},
                            timeout=30,
                        )
                    # Airflow 3 returns {"content": [...], "continuation_token": ...}
                    # where content is a list of {"event": str, ...} objects.
                    log_text = ""
                    if log_r.status_code == 200:
                        body = log_r.json()
                        if isinstance(body, dict):
                            events = body.get("content") or body.get("messages") or []
                            log_text = "\n".join(
                                e.get("event", "") if isinstance(e, dict) else str(e)
                                for e in events
                            )
                        else:
                            log_text = str(body)
                    else:
                        log_text = f"(HTTP {log_r.status_code}: {log_r.text[:200]})"
                    sections.append(
                        f"=== Task: {task_id} (try {try_number}) ===\n"
                        + log_text[:4000]
                    )
                except Exception as exc:
                    sections.append(
                        f"=== Task: {task_id} === (logs unavailable: {exc})"
                    )
        except Exception as exc:
            logger.warning("airflow_get_task_logs_error", error=str(exc))

        return "\n\n".join(sections)
