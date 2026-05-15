"""
Application Context Agent

Specialises in application-layer issues: exception spikes, memory leaks,
thread pool exhaustion, response time degradation, and API error rates.

Triggered for: 5xx errors, exception rates, latency, throughput drops,
application crashes, JVM/GC issues.
"""
from langchain_core.tools import BaseTool
from app.context_agents.base import BaseContextAgent
from app.context_agents.registry import registry
from app.context_agents.tools import (
    FetchLogsTool,
    FetchMetricsTool,
    FetchTopologyTool,
    FetchAlertHistoryTool,
    FetchRunbooksTool,
    SearchKnowledgeBaseTool,
)


@registry.register
class ApplicationAgent(BaseContextAgent):
    @property
    def name(self) -> str:
        return "application"

    @property
    def domain(self) -> str:
        return "application"

    @property
    def description(self) -> str:
        return (
            "Investigates application-layer issues: exception spikes, memory leaks, "
            "thread pool exhaustion, response time degradation, and API error rates."
        )

    @property
    def keywords(self) -> list[str]:
        return [
            "exception", "error rate", "5xx", "500", "latency", "response time",
            "timeout", "crash", "out of memory", "heap", "thread", "queue",
            "api", "endpoint", "throughput", "request", "connection refused",
            "gc", "garbage collection", "jvm", "memory leak", "stacktrace",
        ]

    @property
    def tools(self) -> list[BaseTool]:
        return [
            FetchLogsTool(),
            FetchMetricsTool(),
            FetchTopologyTool(),
            FetchAlertHistoryTool(),
            FetchRunbooksTool(),
            SearchKnowledgeBaseTool(),
        ]

    @property
    def system_prompt(self) -> str:
        return (
            "You are a senior application SRE specialising in service reliability and performance. "
            "Investigate the alert by:\n"
            "1. Fetching application error logs — look for exception chains, stack traces, "
            "error rate spikes\n"
            "2. Getting latency, throughput, error rate, and JVM/GC metrics\n"
            "3. Checking service topology — identify if upstream/downstream services are degraded\n"
            "4. Searching past incidents for similar application failures\n"
            "5. Looking up runbooks and known failure patterns in the knowledge base\n\n"
            "Focus on: error rate trends, p99 latency changes, dependency health, "
            "memory growth curves, thread pool saturation.\n\n"
            "Return JSON: {relevant: bool, confidence: float 0-1, summary: str, "
            "findings: [{source, category, severity, summary, detail}], "
            "recommended_actions: [str]}"
        )
