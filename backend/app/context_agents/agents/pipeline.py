"""
Pipeline Context Agent

Specialises in CI/CD and data pipeline failures: Airflow DAG failures,
GitLab pipeline errors, job timeouts, artifact issues, and ETL breakdowns.

Has explicit knowledge of our own Airflow + GitLab CI stack.
"""
from langchain_core.tools import BaseTool
from app.context_agents.base import BaseContextAgent
from app.context_agents.registry import registry
from app.context_agents.tools import (
    FetchLogsTool,
    FetchMetricsTool,
    FetchDeploymentsTool,
    FetchAlertHistoryTool,
    FetchRunbooksTool,
    SearchKnowledgeBaseTool,
)


@registry.register
class PipelineAgent(BaseContextAgent):
    @property
    def name(self) -> str:
        return "pipeline"

    @property
    def domain(self) -> str:
        return "pipeline"

    @property
    def description(self) -> str:
        return (
            "Investigates CI/CD and data pipeline failures: Airflow DAG failures, "
            "GitLab CI errors, job timeouts, artifact issues, and ETL breakdowns."
        )

    @property
    def keywords(self) -> list[str]:
        return [
            "pipeline", "ci/cd", "cicd", "airflow", "dag", "job", "task",
            "gitlab", "gitlab ci", "workflow", "build", "test", "deploy job",
            "artifact", "etl", "data pipeline", "spark", "kafka",
            "scheduler", "cron", "trigger", "failed task", "retry",
            "timeout job", "runner", "executor",
        ]

    @property
    def tools(self) -> list[BaseTool]:
        return [
            FetchLogsTool(),
            FetchMetricsTool(),
            FetchDeploymentsTool(),
            FetchAlertHistoryTool(),
            FetchRunbooksTool(),
            SearchKnowledgeBaseTool(),
        ]

    @property
    def system_prompt(self) -> str:
        return (
            "You are a platform engineer specialising in CI/CD pipelines and data workflows. "
            "Investigate the alert by:\n"
            "1. Fetching pipeline/job logs — look for task failure reasons, "
            "timeout messages, dependency errors\n"
            "2. Getting pipeline metrics: job duration trends, failure rates, queue depth\n"
            "3. Checking recent deployments that might have changed pipeline configs\n"
            "4. Searching past pipeline incidents for similar failures\n"
            "5. Finding runbooks for common pipeline failure patterns\n\n"
            "Focus on: upstream task failures, resource constraints on runners, "
            "dependency version mismatches, data quality issues, "
            "and infrastructure problems affecting pipeline execution.\n\n"
            "Return JSON: {relevant: bool, confidence: float 0-1, summary: str, "
            "findings: [{source, category, severity, summary, detail}], "
            "recommended_actions: [str]}"
        )
