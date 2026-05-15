"""
Guardrails: enforces safety rules before any execution.
Kill switch, operator whitelist, environment restrictions, approval gates.
"""
from app.config import get_settings
from app.core.logging import logger

settings = get_settings()

FORBIDDEN_ACTIONS = [
    "drop_database",
    "delete_all",
    "truncate_table",
    "rm -rf",
    "format_disk",
    "shutdown_cluster",
]

SAFE_ENVIRONMENTS = ["dev", "staging", "production"]

def check_kill_switch():
    if settings.kill_switch:
        raise RuntimeError("Kill switch is active. All executions halted.")

def check_forbidden_actions(action: str) -> None:
    """Raise if the action matches any forbidden pattern."""
    action_lower = action.lower()
    for forbidden in FORBIDDEN_ACTIONS:
        if forbidden in action_lower:
            raise ValueError(f"Forbidden action detected: '{forbidden}' in '{action}'")

def check_environment(environment: str, allowed_environments: list[str]) -> None:
    if environment not in SAFE_ENVIRONMENTS:
        raise ValueError(f"Unknown environment: {environment}")
    if allowed_environments and environment not in allowed_environments:
        raise ValueError(f"Operator not allowed in environment: {environment}")

def check_retry_limit(retry_count: int, max_retries: int = None) -> None:
    limit = max_retries or settings.max_retries
    if retry_count >= limit:
        raise ValueError(f"Max retries ({limit}) exceeded")

def validate_dag_config_safety(dag_config: dict) -> list[str]:
    """Return list of safety violations found in DAG config."""
    violations = []
    for step in dag_config.get("steps", []):
        for _, value in step.get("parameters", {}).items():
            if isinstance(value, str):
                for forbidden in FORBIDDEN_ACTIONS:
                    if forbidden in value.lower():
                        violations.append(f"Step '{step.get('step_id')}': forbidden action '{forbidden}'")
    return violations
