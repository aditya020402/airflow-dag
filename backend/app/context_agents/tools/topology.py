"""
FetchTopologyTool — retrieves service dependency graph and health of upstreams/downstreams.

Production: replace with your CMDB, service mesh (Istio, Linkerd), or APM (Jaeger, Zipkin).
Until real sources are wired up, returns dummy topology data.
"""
from __future__ import annotations

import json
from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field


class FetchTopologyInput(BaseModel):
    service: str = Field(description="Service to map dependencies for")
    depth: int = Field(default=2, description="How many hops of dependencies to traverse (1-3)")


class FetchTopologyTool(BaseTool):
    name: str = "fetch_topology"
    description: str = (
        "Fetch the service dependency map: which services this service calls "
        "and which services depend on it. Includes current health status of each "
        "dependency. Use this to identify blast radius and dependency failures."
    )
    args_schema: type[BaseModel] = FetchTopologyInput

    async def _arun(self, service: str, depth: int = 2) -> str:
        real = await _fetch_real_topology(service, depth)
        if real:
            return json.dumps(real)

        # LLM synthesis (commented out — enable when no real source is available and LLM cost is acceptable)
        # return await _synthesise_topology(service, depth)

        return json.dumps(_dummy_topology(service, depth))

    def _run(self, **kwargs) -> str:
        raise NotImplementedError("Use async version")


async def _fetch_real_topology(service: str, depth: int) -> dict | None:
    """
    Replace with real service graph source.
    Istio:  Kiali API  GET /api/namespaces/{ns}/graph
    AWS:    X-Ray GetServiceGraph
    Consul: catalog + health endpoints
    """
    return None


# async def _synthesise_topology(service: str, depth: int) -> str:
#     llm = ChatOpenAI(model=settings.llm_model, api_key=settings.openai_api_key, temperature=0.2, max_tokens=600)
#     from langchain_core.messages import SystemMessage, HumanMessage
#     prompt = (
#         f"Generate a realistic service dependency topology for '{service}' with depth {depth}. "
#         f"Return JSON: {{service, upstream_dependencies: [{{name, status, latency_ms}}], "
#         f"downstream_dependents: [{{name, status}}], "
#         f"health: {{status, error_rate, latency_p99}}}}. "
#         f"Include at least one dependency showing degraded health. Return only JSON."
#     )
#     resp = await llm.ainvoke([SystemMessage(content="You generate realistic service topology data for SRE analysis."), HumanMessage(content=prompt)])
#     return resp.content.strip()


def _dummy_topology(service: str, depth: int) -> dict:
    return {
        "service": service,
        "health": {
            "status": "degraded",
            "error_rate": 42.3,
            "latency_p99": 4820,
        },
        "upstream_dependencies": [
            {"name": "postgres",       "status": "healthy",  "latency_ms": 12},
            {"name": "redis-cache",    "status": "degraded", "latency_ms": 890, "note": "High memory pressure"},
            {"name": "auth-service",   "status": "healthy",  "latency_ms": 45},
            {"name": "message-queue",  "status": "healthy",  "latency_ms": 8},
        ],
        "downstream_dependents": [
            {"name": "api-gateway",    "status": "degraded", "note": "Elevated 5xx rate due to upstream failure"},
            {"name": "mobile-backend", "status": "degraded"},
            {"name": "analytics-svc",  "status": "healthy"},
        ],
        "depth_fetched": depth,
    }
