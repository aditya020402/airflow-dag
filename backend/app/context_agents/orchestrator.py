"""
Context Orchestrator

Entry point for the multi-agent context gathering framework.

Flow:
  1. Router agent reads the alert and selects which specialized agents to invoke
  2. Selected agents run concurrently with asyncio.gather
  3. Results merged into AggregatedContext (backward-compatible with the old context dict)

Usage:
    from app.context_agents.orchestrator import ContextOrchestrator

    orchestrator = ContextOrchestrator()
    context_dict = await orchestrator.run(raw_alert, alert_id)
"""
from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage

from app.config import get_settings
from app.context_agents.schemas import AgentResult, AgentSelection, AggregatedContext
from app.core.logging import logger

# Import agents package to trigger all @registry.register decorators
import app.context_agents.agents  # noqa: F401
from app.context_agents.registry import registry

if TYPE_CHECKING:
    from app.context_agents.base import BaseContextAgent

settings = get_settings()

# Maximum agents that can run concurrently for a single alert
_MAX_CONCURRENT_AGENTS = 4
# Timeout for a single agent (seconds)
_AGENT_TIMEOUT = 45.0


class ContextOrchestrator:
    """
    Orchestrates multi-agent context gathering.

    The router agent decides which specialists to invoke based on:
    - Alert content (title, description, service, severity)
    - Agent keyword hints
    - The router's own reasoning

    Then all selected agents run concurrently.
    """

    def __init__(self, max_agents: int = _MAX_CONCURRENT_AGENTS) -> None:
        self._max_agents = max_agents

    async def run(self, raw_alert: dict, alert_id: str = "") -> dict:
        """
        Run the full multi-agent context gathering pipeline.
        Returns a dict compatible with the existing context structure,
        enriched with multi-agent findings.
        """
        logger.info("context_orchestrator_start", alert_id=alert_id, available_agents=registry.names())

        # Step 1: Route — decide which agents to run
        selected_names = await self._route(raw_alert)
        logger.info("context_agents_selected", alert_id=alert_id, agents=selected_names)

        # Step 2: Run selected agents concurrently
        agents = [a for name in selected_names if (a := registry.get(name)) is not None]
        results = await self._run_agents(agents, raw_alert, alert_id)

        # Step 3: Aggregate and return
        context = self._aggregate(results, raw_alert)
        logger.info(
            "context_orchestrator_done",
            alert_id=alert_id,
            agents_run=len(results),
            key_findings=len(context.key_findings),
        )
        return context.to_dict()

    # ── Router ────────────────────────────────────────────────────────────────

    async def _route(self, raw_alert: dict) -> list[str]:
        """
        Use an LLM router to intelligently select agents.
        Falls back to keyword-based selection if LLM fails.
        """
        try:
            return await self._llm_route(raw_alert)
        except Exception as exc:
            logger.warning("context_router_llm_failed", error=str(exc))
            return self._keyword_route(raw_alert)

    async def _llm_route(self, raw_alert: dict) -> list[str]:
        llm = ChatOpenAI(
            model=settings.llm_model,
            api_key=settings.openai_api_key,
            temperature=0.0,
            max_tokens=512,
        )

        catalog = registry.descriptions()
        catalog_str = json.dumps(catalog, indent=2)
        schema = AgentSelection.model_json_schema()

        system = (
            "You are a triage routing agent. Given an alert, select which specialized "
            "context-gathering agents should investigate it. You may select multiple agents "
            "when the alert spans multiple domains. Overlap is fine and encouraged.\n\n"
            f"Available agents:\n{catalog_str}\n\n"
            f"IMPORTANT: Respond with ONLY valid JSON matching this schema:\n{json.dumps(schema, indent=2)}"
        )
        user = (
            f"Alert:\n{json.dumps(raw_alert, indent=2)}\n\n"
            f"Select the most relevant agents (1-{self._max_agents}). "
            f"Always include 'deployment' if the alert could be change-induced. "
            f"Return only the JSON."
        )

        resp = await llm.ainvoke([SystemMessage(content=system), HumanMessage(content=user)])
        content = resp.content.strip()
        if content.startswith("```"):
            content = "\n".join(l for l in content.split("\n") if not l.strip().startswith("```"))

        selection = AgentSelection.model_validate_json(content)
        # Validate all selected names exist
        valid = [n for n in selection.selected_agents if registry.get(n) is not None]
        return valid[: self._max_agents]

    def _keyword_route(self, raw_alert: dict) -> list[str]:
        """Fallback: match alert text against agent keywords."""
        alert_text = " ".join([
            str(raw_alert.get("title", "")),
            str(raw_alert.get("description", "")),
            str(raw_alert.get("service", "")),
            str(raw_alert.get("affected_service", "")),
            str(raw_alert.get("severity", "")),
            str(raw_alert.get("tags", "")),
        ]).lower()

        scores: dict[str, int] = {}
        for agent in registry.all():
            score = sum(1 for kw in agent.keywords if kw in alert_text)
            if score > 0:
                scores[agent.name] = score

        # Always include deployment (change-correlation is universally useful)
        if "deployment" not in scores:
            scores["deployment"] = 0

        ranked = sorted(scores, key=lambda n: scores[n], reverse=True)
        return ranked[: self._max_agents] if ranked else ["application", "deployment"]

    # ── Execution ─────────────────────────────────────────────────────────────

    async def _run_agents(
        self,
        agents: list[BaseContextAgent],
        raw_alert: dict,
        alert_id: str,
    ) -> list[AgentResult]:
        """Run all selected agents concurrently with individual timeouts."""
        sem = asyncio.Semaphore(self._max_agents)

        async def _bounded(agent: BaseContextAgent) -> AgentResult | None:
            async with sem:
                try:
                    logger.info("context_agent_start", agent=agent.name, alert_id=alert_id)
                    result = await asyncio.wait_for(agent.run(raw_alert), timeout=_AGENT_TIMEOUT)
                    logger.info(
                        "context_agent_done",
                        agent=agent.name,
                        relevant=result.relevant,
                        confidence=result.confidence,
                        findings=len(result.findings),
                    )
                    return result
                except asyncio.TimeoutError:
                    logger.warning("context_agent_timeout", agent=agent.name, timeout=_AGENT_TIMEOUT)
                    return AgentResult(
                        agent_name=agent.name,
                        domain=agent.domain,
                        relevant=False,
                        confidence=0.0,
                        summary=f"Agent timed out after {_AGENT_TIMEOUT}s",
                    )
                except Exception as exc:
                    logger.error("context_agent_error", agent=agent.name, error=str(exc))
                    return None

        tasks = [_bounded(a) for a in agents]
        raw_results = await asyncio.gather(*tasks)
        return [r for r in raw_results if r is not None]

    # ── Aggregation ───────────────────────────────────────────────────────────

    def _aggregate(self, results: list[AgentResult], raw_alert: dict) -> AggregatedContext:
        """
        Merge all agent results into a unified AggregatedContext.
        Also back-fills the legacy context keys so downstream nodes
        (classification, root_cause, draft_generation) receive enriched data.
        """
        relevant = [r for r in results if r.relevant]

        # Collect all findings across agents
        all_findings = [f for r in relevant for f in r.findings]

        # Key findings = high/critical severity findings + agent summaries
        key_findings: list[str] = []
        for f in all_findings:
            if f.severity in ("critical", "warning"):
                key_findings.append(f"{f.source}: {f.summary}")
        for r in relevant:
            if r.summary:
                key_findings.append(f"[{r.agent_name}] {r.summary}")

        # Overall confidence = weighted average of relevant agents
        overall_conf = (
            sum(r.confidence for r in relevant) / len(relevant)
            if relevant else 0.0
        )

        # Back-fill legacy keys from agent raw_context
        logs: list[dict] = []
        metrics: dict = {}
        topology: dict = {}
        runbooks: list[dict] = []
        deployments: list[dict] = []

        for r in results:
            rc = r.raw_context
            if "fetch_logs" in rc:
                raw = rc["fetch_logs"]
                logs.extend(raw if isinstance(raw, list) else [{"raw": raw}])
            if "fetch_metrics" in rc:
                raw = rc["fetch_metrics"]
                metrics.update(raw if isinstance(raw, dict) else {"raw": raw})
            if "fetch_topology" in rc:
                raw = rc["fetch_topology"]
                if isinstance(raw, dict):
                    topology.update(raw)
            if "fetch_runbooks" in rc:
                raw = rc["fetch_runbooks"]
                runbooks.extend(raw if isinstance(raw, list) else [])
            if "fetch_deployments" in rc:
                raw = rc["fetch_deployments"]
                deployments.extend(raw if isinstance(raw, list) else [])

        enrichment_summary = self._build_summary(relevant, all_findings)

        return AggregatedContext(
            # Legacy
            logs=logs,
            metrics=metrics,
            topology=topology,
            runbooks=runbooks,
            recent_deployments=deployments,
            on_call_team=None,
            # Multi-agent
            agent_results=results,
            agents_run=[r.agent_name for r in results],
            overall_confidence=round(overall_conf, 3),
            key_findings=key_findings[:15],  # Cap to avoid bloating context
            enrichment_summary=enrichment_summary,
        )

    def _build_summary(self, relevant: list[AgentResult], findings: list) -> str:
        if not relevant:
            return "No relevant context found by any agent."
        domains = ", ".join(r.domain for r in relevant)
        critical = sum(1 for f in findings if f.severity == "critical")
        warnings = sum(1 for f in findings if f.severity == "warning")
        return (
            f"{len(relevant)} context agent(s) ran ({domains}). "
            f"Found {len(findings)} data points: "
            f"{critical} critical, {warnings} warnings. "
            f"Overall confidence: {sum(r.confidence for r in relevant)/len(relevant):.0%}."
        )
