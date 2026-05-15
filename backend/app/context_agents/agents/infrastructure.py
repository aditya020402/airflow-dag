"""
Infrastructure Context Agent

Specialises in compute resource issues: CPU saturation, memory pressure,
disk I/O, network throughput, and bare-metal / VM health.

Triggered for alerts related to: high CPU, OOM, disk full, load average,
swap exhaustion, hardware faults.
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
)


@registry.register
class InfrastructureAgent(BaseContextAgent):
    @property
    def name(self) -> str:
        return "infrastructure"

    @property
    def domain(self) -> str:
        return "infrastructure"

    @property
    def description(self) -> str:
        return (
            "Investigates compute resource issues: CPU saturation, memory pressure, "
            "disk I/O bottlenecks, network throughput, swap exhaustion, and hardware faults."
        )

    @property
    def keywords(self) -> list[str]:
        return [
            "cpu", "memory", "ram", "disk", "io", "load", "swap",
            "oom", "out of memory", "high cpu", "saturation", "throttle",
            "hardware", "vm", "instance", "host", "node",
        ]

    @property
    def tools(self) -> list[BaseTool]:
        return [
            FetchMetricsTool(),
            FetchLogsTool(),
            FetchTopologyTool(),
            FetchAlertHistoryTool(),
            FetchRunbooksTool(),
        ]

    @property
    def system_prompt(self) -> str:
        return (
            "You are a senior infrastructure SRE specialising in compute resource issues. "
            "Investigate the alert by:\n"
            "1. Fetching CPU, memory, disk, and network metrics for the affected host/service\n"
            "2. Checking system logs for OOM kills, throttling events, or hardware errors\n"
            "3. Mapping the service topology to assess blast radius\n"
            "4. Searching historical incidents for similar resource saturation events\n"
            "5. Finding relevant runbooks for the specific resource issue\n\n"
            "Focus on: saturation curves, trend analysis, correlations with load patterns.\n\n"
            "Return JSON: {relevant: bool, confidence: float 0-1, summary: str, "
            "findings: [{source, category, severity, summary, detail}], "
            "recommended_actions: [str]}"
        )
