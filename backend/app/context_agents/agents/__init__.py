# Import all agents to trigger @registry.register decorators
from . import (
    infrastructure,
    database,
    application,
    deployment,
    security,
    network,
    kubernetes,
    pipeline,
)

__all__ = [
    "infrastructure",
    "database",
    "application",
    "deployment",
    "security",
    "network",
    "kubernetes",
    "pipeline",
]
