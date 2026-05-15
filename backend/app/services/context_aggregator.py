"""
Context aggregator: pulls enrichment data from multiple sources
(logs, metrics, topology, runbooks) to give agents rich context.
"""
import httpx
from app.config import get_settings
from app.core.logging import logger

settings = get_settings()


async def aggregate_context(raw_alert: dict) -> dict:
    """
    Aggregate context from all available sources.
    Each fetcher is independent; failures degrade gracefully.
    """
    context = {
        "logs": [],
        "metrics": {},
        "topology": {},
        "runbooks": [],
        "recent_deployments": [],
        "on_call_team": None,
    }

    host = raw_alert.get("host") or raw_alert.get("affected_service")
    service = raw_alert.get("service") or raw_alert.get("affected_service")

    # Run all fetchers, tolerate individual failures
    fetchers = [
        _fetch_recent_logs(host, service, context),
        _fetch_topology(host, service, context),
        _fetch_recent_deployments(service, context),
    ]

    for fetcher in fetchers:
        try:
            await fetcher
        except Exception as e:
            logger.warning("context_fetch_failed", error=str(e))

    return context


async def _fetch_recent_logs(host: str | None, service: str | None, context: dict) -> None:
    """Fetch recent error logs for the affected host/service."""
    # In production: query Elasticsearch, Splunk, Loki, etc.
    context["logs"] = [
        {"timestamp": "mock", "level": "ERROR", "message": "Mock log entry — integrate your log source here"}
    ]


async def _fetch_topology(host: str | None, service: str | None, context: dict) -> None:
    """Fetch service topology/dependencies."""
    # In production: query your CMDB or service mesh
    context["topology"] = {
        "service": service,
        "dependencies": [],
        "dependents": [],
        "note": "Integrate with your CMDB or service mesh",
    }


async def _fetch_recent_deployments(service: str | None, context: dict) -> None:
    """Fetch recent deployments that might have caused this alert."""
    # In production: query your deployment system
    context["recent_deployments"] = []
