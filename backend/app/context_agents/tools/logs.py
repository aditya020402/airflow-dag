"""
FetchLogsTool — retrieves recent logs for a service/host.

Production integration: replace _fetch_real_logs() with an async call to
Elasticsearch, Loki, Splunk, CloudWatch, Datadog, etc.
Until real sources are wired up, returns dummy log data.
"""
from __future__ import annotations

import json
from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field


class FetchLogsInput(BaseModel):
    service: str = Field(description="Service or application name to fetch logs for")
    host: str = Field(default="", description="Specific host or pod name (optional)")
    severity: str = Field(default="ERROR", description="Minimum log level: ERROR, WARN, INFO")
    window_minutes: int = Field(default=30, description="How many minutes of logs to fetch")


class FetchLogsTool(BaseTool):
    name: str = "fetch_logs"
    description: str = (
        "Fetch recent log entries for a service or host. "
        "Returns error messages, stack traces, and warning patterns. "
        "Use this to find error spikes, exception chains, and service health signals."
    )
    args_schema: type[BaseModel] = FetchLogsInput

    async def _arun(self, service: str, host: str = "", severity: str = "ERROR", window_minutes: int = 30) -> str:
        # Production: replace with real log source query
        real_logs = await _fetch_real_logs(service, host, severity, window_minutes)
        if real_logs:
            return json.dumps(real_logs)

        # LLM synthesis (commented out — enable when no real source is available and LLM cost is acceptable)
        # return await _synthesise_logs(service, host, severity, window_minutes)

        return json.dumps(_dummy_logs(service, host, severity, window_minutes))

    def _run(self, **kwargs) -> str:
        raise NotImplementedError("Use async version")


async def _fetch_real_logs(service: str, host: str, severity: str, window_minutes: int) -> list | None:
    """
    Replace this function body with your actual log source integration.
    Return None to fall through to dummy data.

    Examples:
        Elasticsearch: query /_search with service+severity+@timestamp range
        Loki: POST /loki/api/v1/query_range with logql
        Splunk: POST /services/search/jobs with SPL
        CloudWatch: boto3 logs.filter_log_events(...)
    """
    return None


# async def _synthesise_logs(service: str, host: str, severity: str, window: int) -> str:
#     """Generate plausible log entries via LLM when no real source is configured."""
#     llm = ChatOpenAI(model=settings.llm_model, api_key=settings.openai_api_key, temperature=0.3, max_tokens=800)
#     from langchain_core.messages import SystemMessage, HumanMessage
#     prompt = (
#         f"Generate 5-8 realistic recent log entries (last {window} minutes) for service '{service}'"
#         + (f" on host '{host}'" if host else "")
#         + f" at {severity}+ level. "
#         f"Format as JSON array with fields: timestamp, level, message, logger, trace_id. "
#         f"Make them reflect a plausible incident scenario. Return only JSON."
#     )
#     resp = await llm.ainvoke([SystemMessage(content="You generate realistic log data for SRE analysis."), HumanMessage(content=prompt)])
#     return resp.content.strip()


def _dummy_logs(service: str, host: str, severity: str, window_minutes: int) -> list:
    host_label = host or f"{service}-pod-1"
    return [
        {
            "timestamp": "2026-05-04T15:45:01Z",
            "level": "ERROR",
            "message": f"Connection refused to downstream dependency from {service}",
            "logger": f"{service}.client",
            "trace_id": "abc123def456",
            "host": host_label,
        },
        {
            "timestamp": "2026-05-04T15:45:03Z",
            "level": "ERROR",
            "message": f"Retry attempt 3/3 failed — giving up. service={service}",
            "logger": f"{service}.retry",
            "trace_id": "abc123def456",
            "host": host_label,
        },
        {
            "timestamp": "2026-05-04T15:45:10Z",
            "level": "ERROR",
            "message": "Request timeout after 30s — upstream did not respond",
            "logger": f"{service}.http",
            "trace_id": "bcd234efg567",
            "host": host_label,
        },
        {
            "timestamp": "2026-05-04T15:46:00Z",
            "level": "WARN",
            "message": f"High error rate detected: 42% of requests failing in last {window_minutes}m",
            "logger": f"{service}.metrics",
            "trace_id": None,
            "host": host_label,
        },
        {
            "timestamp": "2026-05-04T15:46:30Z",
            "level": "ERROR",
            "message": "Circuit breaker OPEN — fast-failing all requests",
            "logger": f"{service}.circuit_breaker",
            "trace_id": None,
            "host": host_label,
        },
    ]
