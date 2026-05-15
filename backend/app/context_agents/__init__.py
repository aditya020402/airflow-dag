"""
Multi-agent context gathering framework.

Entry point: ContextOrchestrator.run(raw_alert, alert_id)

Architecture:
  orchestrator.py  — router + parallel execution + aggregation
  registry.py      — agent catalogue (@registry.register decorator)
  base.py          — BaseContextAgent ABC (agentic tool-calling loop)
  schemas.py       — AgentResult, AggregatedContext, Finding
  tools/           — LangChain tools (logs, metrics, topology, …)
  agents/          — Specialized agents (infra, db, app, security, …)

To add a new agent:
  1. Create agents/my_domain.py
  2. Subclass BaseContextAgent, implement abstract properties
  3. Decorate the class with @registry.register
  4. Import the module in agents/__init__.py

The orchestrator automatically discovers all registered agents.
"""
from app.context_agents.orchestrator import ContextOrchestrator
from app.context_agents.registry import registry
from app.context_agents.schemas import AgentResult, AggregatedContext, Finding

__all__ = ["ContextOrchestrator", "registry", "AgentResult", "AggregatedContext", "Finding"]
