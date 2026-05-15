"""
Database Context Agent

Specialises in database issues: connection pool exhaustion, slow queries,
lock contention, replication lag, index degradation, and storage growth.

Triggered for alerts involving: postgres, mysql, redis, mongodb, connection
timeouts, slow queries, deadlocks, replica lag.
"""
from langchain_core.tools import BaseTool
from app.context_agents.base import BaseContextAgent
from app.context_agents.registry import registry
from app.context_agents.tools import (
    FetchLogsTool,
    FetchMetricsTool,
    FetchAlertHistoryTool,
    FetchRunbooksTool,
    SearchKnowledgeBaseTool,
)


@registry.register
class DatabaseAgent(BaseContextAgent):
    @property
    def name(self) -> str:
        return "database"

    @property
    def domain(self) -> str:
        return "database"

    @property
    def description(self) -> str:
        return (
            "Investigates database issues: connection pool exhaustion, slow queries, "
            "lock contention, replication lag, index degradation, and storage growth."
        )

    @property
    def keywords(self) -> list[str]:
        return [
            "database", "db", "postgres", "postgresql", "mysql", "redis",
            "mongodb", "connection pool", "slow query", "deadlock", "lock",
            "replication", "replica lag", "index", "query timeout", "max connections",
            "cache hit", "buffer pool", "wal", "checkpoint",
        ]

    @property
    def tools(self) -> list[BaseTool]:
        return [
            FetchLogsTool(),
            FetchMetricsTool(),
            FetchAlertHistoryTool(),
            FetchRunbooksTool(),
            SearchKnowledgeBaseTool(),
        ]

    @property
    def system_prompt(self) -> str:
        return (
            "You are a senior database reliability engineer. "
            "Investigate the alert by:\n"
            "1. Fetching database-specific metrics: connection count, query latency, cache hit rate, "
            "replication lag, active locks\n"
            "2. Checking DB error logs for deadlocks, slow query warnings, connection refused errors\n"
            "3. Searching past incidents for similar database failures and their resolutions\n"
            "4. Looking up runbooks for the specific DB issue type\n"
            "5. Checking knowledge base for schema changes or known query patterns\n\n"
            "Focus on: connection saturation, query plan regressions, "
            "lock wait chains, replica health.\n\n"
            "Return JSON: {relevant: bool, confidence: float 0-1, summary: str, "
            "findings: [{source, category, severity, summary, detail}], "
            "recommended_actions: [str]}"
        )
