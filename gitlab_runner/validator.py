"""
Standalone config validator — runs as the 'validate' CI job before execution.
No database dependency.  Mirrors the server-side ValidationEngine logic.

Usage:
  python validator.py [config.json]
  Reads $DAG_CONFIG env var if no file path is given.
"""
import json
import os
import sys
from typing import List

KNOWN_OPERATORS = {
    "ssh.restart_service",
    "log.cleanup",
    "airflow.trigger_dag",
    "kubernetes.restart_deployment",
    "database.run_query",
    "http.call_endpoint",
}

FORBIDDEN_ACTIONS = [
    "drop_database",
    "delete_all",
    "truncate_table",
    "rm -rf",
    "format_disk",
    "shutdown_cluster",
]

SAFE_ENVIRONMENTS = {"dev", "staging", "production"}


def validate_config(config: dict) -> List[str]:
    errors: List[str] = []

    # ── Schema layer ──
    for field in ("dag_id", "steps"):
        if field not in config:
            errors.append(f"Missing required field: {field!r}")

    steps = config.get("steps", [])
    if not isinstance(steps, list):
        errors.append("'steps' must be a list")
        return errors

    if not steps:
        errors.append("DAG must have at least one step")

    env = config.get("environment")
    if env and env not in SAFE_ENVIRONMENTS:
        errors.append(f"Unknown environment: {env!r} (allowed: {SAFE_ENVIRONMENTS})")

    # ── Per-step checks ──
    seen_ids: set = set()
    for step in steps:
        sid = step.get("step_id")
        if not sid:
            errors.append("Step missing 'step_id'")
            continue

        if sid in seen_ids:
            errors.append(f"Duplicate step_id: {sid!r}")
        seen_ids.add(sid)

        op_id = step.get("operator_id")
        if not op_id:
            errors.append(f"Step {sid!r}: missing 'operator_id'")
        elif op_id not in KNOWN_OPERATORS:
            errors.append(f"Step {sid!r}: unknown operator {op_id!r}")

        # Operator whitelist check
        whitelist = config.get("operator_whitelist", [])
        if whitelist and op_id and op_id not in whitelist:
            errors.append(f"Step {sid!r}: operator {op_id!r} not in operator_whitelist")

        # Safety: forbidden keywords in parameter values
        for key, value in step.get("parameters", {}).items():
            if isinstance(value, str):
                for forbidden in FORBIDDEN_ACTIONS:
                    if forbidden in value.lower():
                        errors.append(
                            f"Step {sid!r}: forbidden action {forbidden!r} in param {key!r}"
                        )

        # Timeout sanity
        timeout = step.get("timeout_seconds", 300)
        if not isinstance(timeout, int) or timeout < 1 or timeout > 3600:
            errors.append(f"Step {sid!r}: timeout_seconds must be 1–3600, got {timeout!r}")

        # Retry sanity
        retries = step.get("retry_count", 0)
        if not isinstance(retries, int) or retries < 0 or retries > 5:
            errors.append(f"Step {sid!r}: retry_count must be 0–5, got {retries!r}")

    # ── Dependency graph ──
    for step in steps:
        for dep in step.get("depends_on", []):
            if dep not in seen_ids:
                errors.append(f"Step {step['step_id']!r}: depends on unknown step {dep!r}")

    # Cycle detection via DFS
    graph = {s["step_id"]: s.get("depends_on", []) for s in steps if s.get("step_id")}
    if _has_cycle(graph):
        errors.append("Dependency graph contains a cycle")

    return errors


def _has_cycle(graph: dict) -> bool:
    visited: set = set()
    in_stack: set = set()

    def dfs(node: str) -> bool:
        visited.add(node)
        in_stack.add(node)
        for neighbor in graph.get(node, []):
            if neighbor not in visited:
                if dfs(neighbor):
                    return True
            elif neighbor in in_stack:
                return True
        in_stack.discard(node)
        return False

    return any(dfs(n) for n in graph if n not in visited)


if __name__ == "__main__":
    # Read config from file arg or $DAG_CONFIG env var
    if len(sys.argv) > 1:
        path = sys.argv[1]
        with open(path) as f:
            config = json.load(f)
    else:
        raw = os.environ.get("DAG_CONFIG")
        if not raw:
            print("ERROR: No config.json path given and $DAG_CONFIG is not set")
            sys.exit(1)
        config = json.loads(raw)

    errors = validate_config(config)
    if errors:
        print("VALIDATION FAILED:")
        for e in errors:
            print(f"  - {e}")
        sys.exit(1)

    print(f"VALIDATION PASSED — {len(config.get('steps', []))} steps, dag_id={config.get('dag_id')!r}")
