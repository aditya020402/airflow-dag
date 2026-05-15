"""
FetchRunbooksTool — retrieves relevant runbooks and SOPs for an alert type.

Production: integrate with Confluence, Notion, PagerDuty runbooks, internal wiki.
Until real sources are wired up, returns dummy runbook entries.
"""
from __future__ import annotations

import json
from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field


class FetchRunbooksInput(BaseModel):
    alert_type: str = Field(description="Alert type or category (e.g. 'high_cpu', 'db_connection_exhaustion')")
    service: str = Field(default="", description="Service name for service-specific runbooks")


class FetchRunbooksTool(BaseTool):
    name: str = "fetch_runbooks"
    description: str = (
        "Search for relevant runbooks, playbooks, and standard operating procedures "
        "for this type of alert. Returns step-by-step remediation guides and "
        "known-issue workarounds."
    )
    args_schema: type[BaseModel] = FetchRunbooksInput

    async def _arun(self, alert_type: str, service: str = "") -> str:
        real = await _fetch_real_runbooks(alert_type, service)
        if real:
            return json.dumps(real)

        # LLM synthesis (commented out — enable when no real source is available and LLM cost is acceptable)
        # return await _synthesise_runbooks(alert_type, service)

        return json.dumps(_dummy_runbooks(alert_type, service))

    def _run(self, **kwargs) -> str:
        raise NotImplementedError("Use async version")


async def _fetch_real_runbooks(alert_type: str, service: str) -> list | None:
    """
    Replace with your runbook store.
    Confluence: GET /wiki/rest/api/content/search?cql=type=page+AND+text~"{alert_type}"
    PagerDuty:  GET /response_plays
    Notion:     POST /search with query
    """
    return None


# async def _synthesise_runbooks(alert_type: str, service: str) -> str:
#     llm = ChatOpenAI(model=settings.llm_model, api_key=settings.openai_api_key, temperature=0.2, max_tokens=700)
#     from langchain_core.messages import SystemMessage, HumanMessage
#     ctx = f" for service '{service}'" if service else ""
#     prompt = (
#         f"Generate 1-2 realistic runbook entries for alert type '{alert_type}'{ctx}. "
#         f"Return JSON array, each item: {{title, url, steps: [str], "
#         f"escalation_path, estimated_resolution_minutes, severity_threshold}}. "
#         f"Make the steps actionable and specific. Return only JSON."
#     )
#     resp = await llm.ainvoke([SystemMessage(content="You generate realistic SRE runbook data."), HumanMessage(content=prompt)])
#     return resp.content.strip()


def _dummy_runbooks(alert_type: str, service: str) -> list:
    label = service or "the affected service"
    return [
        {
            "title": f"Runbook: {alert_type.replace('_', ' ').title()} for {label}",
            "url": "https://wiki.internal/runbooks/general-incident-response",
            "steps": [
                f"1. Confirm the alert is genuine — check {label} dashboards",
                "2. Assess blast radius — identify downstream services affected",
                "3. Check recent deployments (last 2 hours) for correlated changes",
                "4. Review error logs for root cause signals",
                "5. If deployment-induced: initiate rollback procedure",
                "6. If resource saturation: scale the affected component",
                "7. Notify on-call lead if P1; update status page",
                "8. Document timeline and actions in the incident channel",
            ],
            "escalation_path": "On-call SRE → Engineering Lead → VP Engineering",
            "estimated_resolution_minutes": 30,
            "severity_threshold": "high",
        },
        {
            "title": "General Service Degradation Response",
            "url": "https://wiki.internal/runbooks/service-degradation",
            "steps": [
                "1. Open incident channel in Slack: #incidents",
                "2. Assign incident commander",
                "3. Begin investigation using monitoring dashboards",
                "4. Check circuit breakers and rate limiters",
                "5. Consider traffic shedding if load is the cause",
                "6. Coordinate with dependent service owners",
                "7. Draft customer communication if user-facing",
            ],
            "escalation_path": "On-call SRE → Product Engineering",
            "estimated_resolution_minutes": 60,
            "severity_threshold": "medium",
        },
    ]
