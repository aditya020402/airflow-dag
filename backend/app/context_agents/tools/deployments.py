"""
FetchDeploymentsTool — retrieves recent deployments and config changes.

Production: integrate with your CI/CD system (GitLab, Jenkins, Argo CD, Spinnaker).
Until real sources are wired up, returns dummy deployment data.
"""
from __future__ import annotations

import json
from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field


class FetchDeploymentsInput(BaseModel):
    service: str = Field(description="Service name to check deployment history for")
    window_hours: int = Field(default=24, description="How many hours back to search")


class FetchDeploymentsTool(BaseTool):
    name: str = "fetch_deployments"
    description: str = (
        "Fetch recent deployments, config changes, and feature flag toggles for a service. "
        "Essential for correlating alerts with change events. "
        "Returns deployment timestamps, versions, authors, and change descriptions."
    )
    args_schema: type[BaseModel] = FetchDeploymentsInput

    async def _arun(self, service: str, window_hours: int = 24) -> str:
        real = await _fetch_real_deployments(service, window_hours)
        if real:
            return json.dumps(real)

        # LLM synthesis (commented out — enable when no real source is available and LLM cost is acceptable)
        # return await _synthesise_deployments(service, window_hours)

        return json.dumps(_dummy_deployments(service, window_hours))

    def _run(self, **kwargs) -> str:
        raise NotImplementedError("Use async version")


async def _fetch_real_deployments(service: str, window_hours: int) -> list | None:
    """
    Replace with your deployment system.
    GitLab:   GET /projects/{id}/deployments?updated_after=...
    Argo CD:  GET /api/v1/applications/{app}/resource-tree
    Spinnaker: GET /applications/{app}/pipelines
    """
    return None


# async def _synthesise_deployments(service: str, window_hours: int) -> str:
#     llm = ChatOpenAI(model=settings.llm_model, api_key=settings.openai_api_key, temperature=0.3, max_tokens=500)
#     from langchain_core.messages import SystemMessage, HumanMessage
#     prompt = (
#         f"Generate realistic recent deployment history for service '{service}' in the last {window_hours} hours. "
#         f"Return JSON array, each item: {{id, service, version, deployed_at, deployed_by, "
#         f"environment, status, change_summary, rollback_available: bool}}. "
#         f"Include 1-3 deployments, one close to the alert time. Return only JSON."
#     )
#     resp = await llm.ainvoke([SystemMessage(content="You generate realistic CI/CD deployment data for SRE analysis."), HumanMessage(content=prompt)])
#     return resp.content.strip()


def _dummy_deployments(service: str, window_hours: int) -> list:
    return [
        {
            "id": "deploy-20260504-001",
            "service": service,
            "version": "v2.4.1",
            "deployed_at": "2026-05-04T15:10:00Z",
            "deployed_by": "ci-bot",
            "environment": "production",
            "status": "succeeded",
            "change_summary": "Increased connection pool size from 50 to 200; updated retry logic",
            "rollback_available": True,
            "pipeline_url": "https://gitlab.example.com/pipelines/9901",
        },
        {
            "id": "deploy-20260504-000",
            "service": service,
            "version": "v2.4.0",
            "deployed_at": "2026-05-04T08:30:00Z",
            "deployed_by": "jane.doe",
            "environment": "production",
            "status": "succeeded",
            "change_summary": "Feature flag enabled for new rate-limiting middleware",
            "rollback_available": True,
            "pipeline_url": "https://gitlab.example.com/pipelines/9889",
        },
    ]
