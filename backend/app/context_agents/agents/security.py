"""
Security Context Agent

Specialises in security-related alerts: authentication failures, anomalous
access patterns, privilege escalation, data exfiltration indicators, and
compliance violations.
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
class SecurityAgent(BaseContextAgent):
    @property
    def name(self) -> str:
        return "security"

    @property
    def domain(self) -> str:
        return "security"

    @property
    def description(self) -> str:
        return (
            "Investigates security incidents: auth failures, anomalous access, "
            "privilege escalation, data exfiltration indicators, and compliance alerts."
        )

    @property
    def keywords(self) -> list[str]:
        return [
            "auth", "authentication", "authorization", "login", "access denied",
            "permission", "privilege", "credential", "token", "brute force",
            "intrusion", "anomaly", "suspicious", "attack", "exploit",
            "vulnerability", "cve", "breach", "exfiltration", "compliance",
            "firewall", "waf", "ddos", "rate limit", "ip block",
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
            "You are a senior security engineer and incident responder. "
            "Investigate the security alert by:\n"
            "1. Fetching security and access logs — look for auth failures, "
            "unusual access patterns, IP anomalies\n"
            "2. Checking rate/volume metrics — are request rates abnormal?\n"
            "3. Searching past security incidents for similar attack patterns\n"
            "4. Finding incident response runbooks for this alert type\n"
            "5. Checking the knowledge base for known vulnerabilities in affected services\n\n"
            "Focus on: attack vectors, affected accounts/IPs, blast radius, "
            "data sensitivity, regulatory implications.\n\n"
            "Always classify security findings with HIGH or CRITICAL severity if "
            "data exposure or system compromise is possible.\n\n"
            "Return JSON: {relevant: bool, confidence: float 0-1, summary: str, "
            "findings: [{source, category, severity, summary, detail}], "
            "recommended_actions: [str]}"
        )
