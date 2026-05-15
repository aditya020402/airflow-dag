"""
GitLab integration: issue management, branch push, pipeline/MR creation.
"""
import asyncio
import base64
import json
import re
import urllib.parse
import httpx
from app.config import get_settings
from app.core.logging import logger
from app.schemas.triage import DraftIssue

settings = get_settings()


class GitLabClient:
    def __init__(self):
        self.base_url = f"{settings.gitlab_url}/api/v4"
        self.headers = {
            "PRIVATE-TOKEN": settings.gitlab_token,
            "Content-Type": "application/json",
        }
        self.project_id = settings.gitlab_project_id

    # ─────────────────────────────────────────────────────────────────────
    # Issue operations
    # ─────────────────────────────────────────────────────────────────────

    async def create_issue(
        self,
        draft: DraftIssue,
        alert_id: str,
        extra_labels: list[str] | None = None,
    ) -> dict:
        labels = draft.labels + (extra_labels or []) + ["ai-triage", f"alert-id::{alert_id}"]
        payload = {
            "title": draft.title,
            "description": draft.description,
            "labels": ",".join(labels),
            "assignee_ids": [],
        }
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self.base_url}/projects/{self.project_id}/issues",
                headers=self.headers,
                json=payload,
                timeout=30,
            )
            response.raise_for_status()
            issue = response.json()
            logger.info("gitlab_issue_created", issue_id=issue["iid"], title=draft.title)
            return issue

    async def update_issue(self, issue_iid: int, updates: dict) -> dict:
        async with httpx.AsyncClient() as client:
            response = await client.put(
                f"{self.base_url}/projects/{self.project_id}/issues/{issue_iid}",
                headers=self.headers,
                json=updates,
                timeout=30,
            )
            response.raise_for_status()
            return response.json()

    async def add_issue_comment(self, issue_iid: int, body: str) -> dict:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self.base_url}/projects/{self.project_id}/issues/{issue_iid}/notes",
                headers=self.headers,
                json={"body": body},
                timeout=30,
            )
            response.raise_for_status()
            return response.json()

    async def get_issue(self, issue_iid: int) -> dict:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.base_url}/projects/{self.project_id}/issues/{issue_iid}",
                headers=self.headers,
                timeout=30,
            )
            response.raise_for_status()
            return response.json()

    # ─────────────────────────────────────────────────────────────────────
    # Branch + file operations
    # ─────────────────────────────────────────────────────────────────────

    async def get_default_branch(self) -> str:
        """Return the project's default branch name (usually 'main' or 'master')."""
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.base_url}/projects/{self.project_id}",
                headers=self.headers,
                timeout=30,
            )
            response.raise_for_status()
            return response.json().get("default_branch", "main")

    async def _file_exists(self, branch: str, file_path: str) -> bool:
        """Return True if file_path exists on branch (HEAD)."""
        encoded = urllib.parse.quote(file_path, safe="")
        async with httpx.AsyncClient() as client:
            response = await client.head(
                f"{self.base_url}/projects/{self.project_id}/repository/files/{encoded}",
                headers=self.headers,
                params={"ref": branch},
                timeout=10,
            )
            return response.status_code == 200

    async def _list_dag_files(self, ref: str) -> list[str]:
        """Return file paths of all *.py files in the dags/ directory on ref."""
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.base_url}/projects/{self.project_id}/repository/tree",
                headers=self.headers,
                params={"path": "dags", "ref": ref, "per_page": 100},
                timeout=15,
            )
        if response.status_code == 404:
            return []
        if not response.is_success:
            logger.warning("gitlab_list_dag_files_error", ref=ref, status=response.status_code)
            return []
        return [
            f"dags/{item['name']}"
            for item in response.json()
            if item["type"] == "blob" and item["name"].endswith(".py")
        ]

    async def create_branch(self, branch_name: str, ref: str | None = None) -> dict:
        """Create a new branch from ref; silently succeeds if it already exists."""
        if ref is None:
            ref = await self.get_default_branch()
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self.base_url}/projects/{self.project_id}/repository/branches",
                headers=self.headers,
                json={"branch": branch_name, "ref": ref},
                timeout=30,
            )
            if response.status_code == 400:
                body = response.json()
                msg = str(body.get("message", ""))
                if "already exists" in msg or "Branch already exists" in msg:
                    logger.info("gitlab_branch_already_exists", branch=branch_name)
                    return {"name": branch_name}
                logger.error("gitlab_create_branch_error", status=400, body=body)
            response.raise_for_status()
            logger.info("gitlab_branch_created", branch=branch_name, ref=ref)
            return response.json()

    async def push_files(
        self,
        branch: str,
        files: list[dict],   # [{"file_path": str, "content": str}]
        commit_message: str,
        start_branch: str | None = None,
    ) -> dict:
        """Commit multiple files to a branch.

        When start_branch is provided the branch is created atomically from that
        ref in the same API call, avoiding the two-push race that produces a
        duplicate GitLab CI pipeline (one from branch creation, one from the
        actual commit).
        """
        actions = []

        # When forking from start_branch, delete any existing dags/*.py files
        # that are NOT part of this push. Without this, every new resolution
        # branch inherits all previous resolutions' DAG files from main.
        if start_branch:
            stale_dags = await self._list_dag_files(start_branch)
            new_paths = {f["file_path"] for f in files}
            for stale_path in stale_dags:
                if stale_path not in new_paths:
                    actions.append({"action": "delete", "file_path": stale_path})
                    logger.info("gitlab_push_deleting_stale_dag", path=stale_path, start_branch=start_branch)

        for f in files:
            # When start_branch is set the target branch doesn't exist yet, but it
            # will be forked from start_branch, inheriting all its files. Check
            # existence against start_branch so we use "update" for files that are
            # already there (e.g. .gitlab-ci.yml on main) and "create" for new ones.
            ref_to_check = start_branch if start_branch else branch
            exists = await self._file_exists(ref_to_check, f["file_path"])
            actions.append({
                "action": "update" if exists else "create",
                "file_path": f["file_path"],
                "content": f["content"],
            })
        payload: dict = {
            "branch": branch,
            "commit_message": commit_message,
            "actions": actions,
        }
        if start_branch:
            payload["start_branch"] = start_branch
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self.base_url}/projects/{self.project_id}/repository/commits",
                headers=self.headers,
                json=payload,
                timeout=60,
            )
            if not response.is_success:
                logger.error(
                    "gitlab_push_files_error",
                    branch=branch,
                    status=response.status_code,
                    body=response.text[:500],
                )
            response.raise_for_status()
            logger.info("gitlab_files_pushed", branch=branch, files=[f["file_path"] for f in files])
            return response.json()

    async def create_merge_request(
        self,
        source_branch: str,
        title: str,
        description: str,
        issue_iid: int | None = None,
        target_branch: str | None = None,
    ) -> dict:
        """Create an MR from source_branch → target_branch (default branch)."""
        if target_branch is None:
            target_branch = await self.get_default_branch()
        body = description
        if issue_iid:
            body += f"\n\nCloses #{issue_iid}"
        payload = {
            "source_branch": source_branch,
            "target_branch": target_branch,
            "title": title,
            "description": body,
            "remove_source_branch": False,
        }
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self.base_url}/projects/{self.project_id}/merge_requests",
                headers=self.headers,
                json=payload,
                timeout=30,
            )
            if response.status_code in (400, 409, 422):
                body = response.json()
                msg = str(body.get("message", body))
                if "already exists" in msg or "Another open merge request" in msg:
                    # Fetch existing MR for this branch
                    existing = await self._get_open_mr(source_branch)
                    if existing:
                        logger.info("gitlab_mr_already_exists", mr_iid=existing.get("iid"), source=source_branch)
                        return existing
                logger.error("gitlab_create_mr_error", status=response.status_code, body=body)
            response.raise_for_status()
            mr = response.json()
            logger.info("gitlab_mr_created", mr_iid=mr.get("iid"), source=source_branch)
            return mr

    async def merge_merge_request(self, mr_iid: int) -> dict:
        """Merge an open MR. Safe to call even if already merged (405 → return {})."""
        async with httpx.AsyncClient() as client:
            response = await client.put(
                f"{self.base_url}/projects/{self.project_id}/merge_requests/{mr_iid}/merge",
                headers=self.headers,
                json={"should_remove_source_branch": False},
                timeout=30,
            )
            if response.status_code in (405, 406):
                logger.info("gitlab_mr_already_merged_or_not_mergeable", mr_iid=mr_iid, status=response.status_code)
                return {}
            response.raise_for_status()
            logger.info("gitlab_mr_merged", mr_iid=mr_iid)
            return response.json()

    async def _get_open_mr(self, source_branch: str) -> dict | None:
        """Return the first open MR from source_branch, or None."""
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.base_url}/projects/{self.project_id}/merge_requests",
                headers=self.headers,
                params={"source_branch": source_branch, "state": "opened"},
                timeout=15,
            )
            if response.is_success:
                items = response.json()
                return items[0] if items else None
            return None

    async def get_branch_pipelines(self, branch: str, max_results: int = 5) -> list[dict]:
        """Return the most recent pipelines for a branch (newest first)."""
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.base_url}/projects/{self.project_id}/pipelines",
                headers=self.headers,
                params={"ref": branch, "per_page": max_results, "order_by": "id", "sort": "desc"},
                timeout=30,
            )
            response.raise_for_status()
            return response.json()

    # ─────────────────────────────────────────────────────────────────────
    # Pipeline operations
    # ─────────────────────────────────────────────────────────────────────

    async def get_pipeline_status(self, pipeline_id: int) -> dict:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.base_url}/projects/{self.project_id}/pipelines/{pipeline_id}",
                headers=self.headers,
                timeout=30,
            )
            response.raise_for_status()
            return response.json()

    async def get_pipeline_jobs(self, pipeline_id: int) -> list[dict]:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.base_url}/projects/{self.project_id}/pipelines/{pipeline_id}/jobs",
                headers=self.headers,
                timeout=30,
            )
            response.raise_for_status()
            return response.json()

    async def get_job_logs(self, job_id: int) -> str:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.base_url}/projects/{self.project_id}/jobs/{job_id}/trace",
                headers=self.headers,
                timeout=60,
            )
            response.raise_for_status()
            return response.text

    async def wait_for_branch_pipeline(  # noqa: E303
        self,
        branch: str,
        max_attempts: int = 10,
        poll_seconds: float = 5.0,
        min_pipeline_id: int = 0,
    ) -> int | None:
        """Poll until a new pipeline (id > min_pipeline_id) appears on the branch."""
        for _ in range(max_attempts):
            await asyncio.sleep(poll_seconds)
            pipelines = await self.get_branch_pipelines(branch, max_results=1)
            if pipelines and pipelines[0]["id"] > min_pipeline_id:
                return pipelines[0]["id"]
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Operator Library — separate GitLab project for community operator requests
# ─────────────────────────────────────────────────────────────────────────────

_OPERATOR_DATA_RE = re.compile(r"<!-- OPERATOR_DATA: ([A-Za-z0-9+/=]+) -->")


class OperatorLibraryClient:
    """GitLab client scoped to the operator library project."""

    def __init__(self) -> None:
        self.base_url = f"{settings.gitlab_url}/api/v4"
        self.headers = {
            "PRIVATE-TOKEN": settings.gitlab_token,
            "Content-Type": "application/json",
        }
        self.project_id = settings.gitlab_operator_library_project_id

    # ── Issue helpers ────────────────────────────────────────────────────────

    def _format_issue_body(self, operator_data: dict, requester: str, justification: str) -> str:
        """Render the markdown issue body with an embedded base64 payload."""
        name = operator_data["name"]
        op_id = operator_data["operator_id"]
        adapter = operator_data["adapter_type"]
        airflow_class = operator_data.get("airflow_operator_class") or "—"
        envs = ", ".join(operator_data.get("allowed_environments", []))
        needs_approval = "Yes" if operator_data.get("requires_approval") else "No"
        code = operator_data.get("code_template") or "# No code template provided"
        params_json = json.dumps(operator_data.get("parameters_schema", {}), indent=2)
        output_json = json.dumps(operator_data.get("output_schema", {}), indent=2)
        safety_json = json.dumps(operator_data.get("safety_rules", {}), indent=2)
        constraints_json = json.dumps(operator_data.get("constraints", {}), indent=2)
        encoded = base64.b64encode(json.dumps(operator_data).encode()).decode()

        return f"""## Operator Request: {name}

**Requested by:** {requester}
**Operator ID:** `{op_id}`
**Adapter Type:** `{adapter}`
**Airflow Operator Class:** `{airflow_class}`
**Requires Approval:** {needs_approval}
**Environments:** {envs}

### Justification
{justification}

### Description
{operator_data.get("description", "")}

### Airflow Task Code Template
```python
{code}
```

### Parameters Schema
```json
{params_json}
```

### Output Schema
```json
{output_json}
```

### Safety Rules
```json
{safety_json}
```

### Constraints
```json
{constraints_json}
```

---
**Review instructions for maintainers:**
- ✅ **Approve** — add the `approved` label then close this issue
- ❌ **Reject** — add the `rejected` label then close this issue

<!-- OPERATOR_DATA: {encoded} -->
"""

    async def create_request_issue(
        self,
        operator_data: dict,
        requester: str,
        justification: str,
    ) -> dict:
        """Create a formatted GitLab issue for an operator contribution request."""
        body = self._format_issue_body(operator_data, requester, justification)
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self.base_url}/projects/{self.project_id}/issues",
                headers=self.headers,
                json={
                    "title": f"[Operator Request] {operator_data['name']}",
                    "description": body,
                    "labels": "operator-request,pending-review",
                },
                timeout=30,
            )
            response.raise_for_status()
            issue = response.json()
            logger.info("operator_request_issue_created", iid=issue["iid"], name=operator_data["name"])
            return issue

    async def update_request_issue(
        self,
        iid: int,
        operator_data: dict,
        requester: str,
        justification: str,
    ) -> dict:
        """Update a rejected issue in-place: new description, reopen, reset labels, add comment."""
        body = self._format_issue_body(operator_data, requester, justification)
        async with httpx.AsyncClient() as client:
            response = await client.put(
                f"{self.base_url}/projects/{self.project_id}/issues/{iid}",
                headers=self.headers,
                json={
                    "description": body,
                    "state_event": "reopen",
                    "labels": "operator-request,pending-review",
                },
                timeout=30,
            )
            response.raise_for_status()
            issue = response.json()

            # Add a comment so the history is clear
            await client.post(
                f"{self.base_url}/projects/{self.project_id}/issues/{iid}/notes",
                headers=self.headers,
                json={"body": f"♻️ **Resubmitted** by {requester} — operator data updated, review reset to pending."},
                timeout=30,
            )

        logger.info("operator_request_issue_updated", iid=iid, name=operator_data["name"])
        return issue

    async def list_requests(self) -> list[dict]:
        """Return all issues tagged operator-request (open + closed), newest first."""
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.base_url}/projects/{self.project_id}/issues",
                headers=self.headers,
                params={
                    "labels": "operator-request",
                    "state": "all",
                    "per_page": 100,
                    "order_by": "created_at",
                    "sort": "desc",
                },
                timeout=30,
            )
            response.raise_for_status()
            return response.json()

    async def get_request(self, iid: int) -> dict:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.base_url}/projects/{self.project_id}/issues/{iid}",
                headers=self.headers,
                timeout=30,
            )
            response.raise_for_status()
            return response.json()

    def parse_operator_data(self, issue_body: str) -> dict:
        """Extract and decode the base64 operator payload embedded in the issue body."""
        match = _OPERATOR_DATA_RE.search(issue_body or "")
        if not match:
            raise ValueError("No operator data found in issue body")
        return json.loads(base64.b64decode(match.group(1)).decode())
