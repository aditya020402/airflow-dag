"""
Agent registry — central catalogue of all available context agents.

Usage:
    from app.context_agents.registry import registry

    # Register (done automatically by each agent module via decorator)
    @registry.register
    class MyAgent(BaseContextAgent): ...

    # Discover
    all_agents  = registry.all()
    infra_agent = registry.get("infrastructure")
"""
from __future__ import annotations
from typing import Type
from app.context_agents.base import BaseContextAgent
from app.core.logging import logger


class AgentRegistry:
    def __init__(self) -> None:
        self._agents: dict[str, BaseContextAgent] = {}

    def register(self, cls: Type[BaseContextAgent]) -> Type[BaseContextAgent]:
        """Class decorator — instantiates and registers the agent."""
        instance = cls()
        if instance.name in self._agents:
            logger.warning("agent_registry_duplicate", name=instance.name)
        self._agents[instance.name] = instance
        logger.debug("agent_registered", name=instance.name, domain=instance.domain)
        return cls

    def get(self, name: str) -> BaseContextAgent | None:
        return self._agents.get(name)

    def all(self) -> list[BaseContextAgent]:
        return list(self._agents.values())

    def names(self) -> list[str]:
        return list(self._agents.keys())

    def descriptions(self) -> list[dict]:
        """Return agent catalog for the router agent prompt."""
        return [
            {
                "name": a.name,
                "domain": a.domain,
                "description": a.description,
                "keywords": a.keywords,
            }
            for a in self._agents.values()
        ]


registry = AgentRegistry()
