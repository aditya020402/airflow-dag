"""
Network Context Agent

Specialises in network-level issues: connectivity failures, DNS resolution,
load balancer health, inter-service latency, packet loss, and BGP/routing.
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
class NetworkAgent(BaseContextAgent):
    @property
    def name(self) -> str:
        return "network"

    @property
    def domain(self) -> str:
        return "network"

    @property
    def description(self) -> str:
        return (
            "Investigates network issues: connectivity failures, DNS resolution problems, "
            "load balancer health, inter-service latency spikes, and packet loss."
        )

    @property
    def keywords(self) -> list[str]:
        return [
            "network", "connectivity", "connection", "dns", "timeout",
            "packet loss", "latency", "bandwidth", "load balancer", "lb",
            "proxy", "nginx", "haproxy", "tls", "ssl", "certificate",
            "vpc", "subnet", "routing", "bgp", "firewall", "port", "socket",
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
            "You are a senior network reliability engineer. "
            "Investigate the alert by:\n"
            "1. Fetching network metrics: latency, packet loss, bandwidth utilisation, "
            "connection count, DNS resolution time\n"
            "2. Checking network logs for connection refused, TLS errors, timeout patterns\n"
            "3. Mapping service topology to identify network dependency bottlenecks\n"
            "4. Searching past network incidents for similar patterns\n"
            "5. Finding runbooks for the specific network issue type\n\n"
            "Focus on: network path analysis, DNS TTL issues, load balancer health, "
            "TLS certificate validity, MTU mismatches, and routing anomalies.\n\n"
            "Return JSON: {relevant: bool, confidence: float 0-1, summary: str, "
            "findings: [{source, category, severity, summary, detail}], "
            "recommended_actions: [str]}"
        )
