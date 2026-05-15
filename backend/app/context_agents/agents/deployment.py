"""
Deployment Context Agent

Specialises in change-correlation: links alerts to recent deployments,
config changes, feature flag toggles, and schema migrations.

Always runs alongside other agents because deployments are the leading
cause of production incidents. Two agents may both invoke this agent's
domain knowledge (overlap is intentional).
"""
from langchain_core.tools import BaseTool
from app.context_agents.base import BaseContextAgent
from app.context_agents.registry import registry
from app.context_agents.tools import (
    FetchDeploymentsTool,
    FetchLogsTool,
    FetchAlertHistoryTool,
    SearchKnowledgeBaseTool,
)


@registry.register
class DeploymentAgent(BaseContextAgent):
    @property
    def name(self) -> str:
        return "deployment"

    @property
    def domain(self) -> str:
        return "deployment"

    @property
    def description(self) -> str:
        return (
            "Correlates the alert with recent deployments, config changes, "
            "feature flag toggles, and schema migrations. Critical for "
            "change-induced incidents."
        )

    @property
    def keywords(self) -> list[str]:
        return [
            "deploy", "deployment", "release", "rollout", "config change",
            "feature flag", "migration", "schema", "version", "rollback",
            "upgrade", "patch", "canary", "blue-green", "hotfix",
        ]

    @property
    def tools(self) -> list[BaseTool]:
        return [
            FetchDeploymentsTool(),
            FetchLogsTool(),
            FetchAlertHistoryTool(),
            SearchKnowledgeBaseTool(),
        ]

    @property
    def system_prompt(self) -> str:
        return (
            "You are a release engineering specialist who correlates production incidents "
            "with change events. Investigate the alert by:\n"
            "1. Fetching all deployments for the affected service in the last 24 hours\n"
            "2. Checking deployment logs for errors or warnings at deploy time\n"
            "3. Searching past incidents caused by similar deployments\n"
            "4. Checking if there are known risky change patterns for this service\n\n"
            "Focus on: temporal correlation (did a deploy happen just before the alert?), "
            "rollback availability, deployment frequency, and change risk scoring.\n\n"
            "If you find a recent deployment correlating with the alert timing, "
            "that is a HIGH severity finding.\n\n"
            "Return JSON: {relevant: bool, confidence: float 0-1, summary: str, "
            "findings: [{source, category, severity, summary, detail}], "
            "recommended_actions: [str]}"
        )
