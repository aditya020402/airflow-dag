"""
FetchMetricsTool — retrieves time-series metrics for a service/host.

Production: replace _fetch_real_metrics() with Prometheus, Datadog, Grafana,
CloudWatch Metrics, New Relic, etc.
Until real sources are wired up, returns dummy metric data.
"""
from __future__ import annotations

import json
from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field


class FetchMetricsInput(BaseModel):
    service: str = Field(description="Service name")
    metrics: list[str] = Field(
        default_factory=lambda: ["cpu_usage", "memory_usage", "error_rate", "latency_p99"],
        description="List of metric names to fetch",
    )
    window_minutes: int = Field(default=60, description="Lookback window in minutes")


class FetchMetricsTool(BaseTool):
    name: str = "fetch_metrics"
    description: str = (
        "Fetch time-series metrics (CPU, memory, latency, error rate, throughput) "
        "for a service over a time window. Use this to find anomalies, spikes, "
        "saturation points, and correlate timing with the alert."
    )
    args_schema: type[BaseModel] = FetchMetricsInput

    async def _arun(self, service: str, metrics: list[str] | None = None, window_minutes: int = 60) -> str:
        if metrics is None:
            metrics = ["cpu_usage", "memory_usage", "error_rate", "latency_p99"]

        real = await _fetch_real_metrics(service, metrics, window_minutes)
        if real:
            return json.dumps(real)

        # LLM synthesis (commented out — enable when no real source is available and LLM cost is acceptable)
        # return await _synthesise_metrics(service, metrics, window_minutes)

        return json.dumps(_dummy_metrics(service, metrics, window_minutes))

    def _run(self, **kwargs) -> str:
        raise NotImplementedError("Use async version")


async def _fetch_real_metrics(service: str, metrics: list[str], window_minutes: int) -> dict | None:
    """
    Replace with your metrics backend.
    Prometheus: GET /api/v1/query_range with PromQL
    Datadog:    GET /api/v1/query with metric selectors
    CloudWatch: boto3 cloudwatch.get_metric_statistics(...)
    """
    return None


# async def _synthesise_metrics(service: str, metrics: list[str], window: int) -> str:
#     llm = ChatOpenAI(model=settings.llm_model, api_key=settings.openai_api_key, temperature=0.3, max_tokens=600)
#     from langchain_core.messages import SystemMessage, HumanMessage
#     prompt = (
#         f"Generate realistic metric data for service '{service}' over the last {window} minutes "
#         f"for these metrics: {metrics}. "
#         f"Show an anomaly pattern that would cause an alert. "
#         f"Return JSON: {{metric_name: {{current, avg_1h, max_1h, unit, anomaly_detected: bool}}}}. "
#         f"Return only JSON."
#     )
#     resp = await llm.ainvoke([SystemMessage(content="You generate realistic infrastructure metrics for SRE analysis."), HumanMessage(content=prompt)])
#     return resp.content.strip()


def _dummy_metrics(service: str, metrics: list[str], window_minutes: int) -> dict:
    base = {
        "cpu_usage":       {"current": 87.4, "avg_1h": 45.2, "max_1h": 91.0, "unit": "%",  "anomaly_detected": True},
        "memory_usage":    {"current": 78.1, "avg_1h": 62.3, "max_1h": 80.5, "unit": "%",  "anomaly_detected": False},
        "error_rate":      {"current": 42.3, "avg_1h":  1.1, "max_1h": 45.0, "unit": "%",  "anomaly_detected": True},
        "latency_p99":     {"current": 4820, "avg_1h":  310, "max_1h": 5100, "unit": "ms", "anomaly_detected": True},
        "latency_p50":     {"current":  890, "avg_1h":   85, "max_1h":  920, "unit": "ms", "anomaly_detected": True},
        "throughput":      {"current":  210, "avg_1h":  980, "max_1h": 1050, "unit": "rps","anomaly_detected": True},
        "connection_count":{"current":  498, "avg_1h":  120, "max_1h":  500, "unit": "conn","anomaly_detected": True},
        "gc_pause_ms":     {"current":  340, "avg_1h":   45, "max_1h":  380, "unit": "ms", "anomaly_detected": True},
    }
    result = {"service": service, "window_minutes": window_minutes}
    for m in metrics:
        result[m] = base.get(m, {"current": 0, "avg_1h": 0, "max_1h": 0, "unit": "unknown", "anomaly_detected": False})
    return result
