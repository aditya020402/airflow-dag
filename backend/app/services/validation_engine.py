"""
Multi-layer validation engine.

Layer 1: JSON Schema — required fields, correct types
Layer 2: Operator whitelist — every step operator_id must be in OPERATOR_REGISTRY
Layer 3: Parameter validation — params match the operator's JSON schema
Layer 4: Policy / guardrail — no forbidden actions or safety violations
Layer 5: Dependency graph — no cycles, all depends_on references are valid

The engine validates the DAGConfig dict (internal representation).
YAML validation (after compile) is handled by YAMLValidator below.
"""
from __future__ import annotations

import yaml
import jsonschema

from app.schemas.resolution import DAGConfig, ValidationResult, ResolutionStep
from app.schemas.yaml_dsl import YAMLPlan, YAMLValidationResult
from app.core.guardrails import validate_dag_config_safety, check_forbidden_actions
from app.core.logging import logger
from app.registry.operator_registry import get_operator, SEED_OPERATORS
from sqlalchemy.ext.asyncio import AsyncSession

# Canonical operator whitelist — derived from the seed registry so it stays in sync.
_SEED_OPERATOR_IDS: frozenset[str] = frozenset(
    op["operator_id"] for op in SEED_OPERATORS
)


class ValidationEngine:

    async def validate(
        self, dag_config: dict, db: AsyncSession
    ) -> ValidationResult:
        errors = []
        warnings = []
        fixed_issues = []

        # Layer 1: Schema
        errors.extend(self._validate_schema(dag_config))

        # Layer 2: Operator whitelist
        op_errors = await self._validate_operators(dag_config, db)
        errors.extend(op_errors)

        # Layer 3: Parameters (skip if operators unknown — avoids cascading errors)
        if not op_errors:
            errors.extend(await self._validate_parameters(dag_config, db))

        # Layer 4: Policy / guardrails
        errors.extend(validate_dag_config_safety(dag_config))

        # Layer 5: Dependency graph
        errors.extend(self._validate_dependencies(dag_config))

        # Deterministic auto-fixes
        if errors:
            fixed_issues.extend(self._attempt_deterministic_fixes(dag_config, errors))

        return ValidationResult(
            passed=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            fixed_issues=fixed_issues,
        )

    # ── Layer 1 ──────────────────────────────────────────────────────────────

    def _validate_schema(self, dag_config: dict) -> list[str]:
        errors = []
        for field in ("dag_id", "steps", "description"):
            if field not in dag_config:
                errors.append(f"Missing required field: '{field}'")
        if "steps" in dag_config:
            if not isinstance(dag_config["steps"], list):
                errors.append("'steps' must be a list")
            elif len(dag_config["steps"]) == 0:
                errors.append("DAG must have at least one step")
        return errors

    # ── Layer 2 ──────────────────────────────────────────────────────────────

    async def _validate_operators(self, dag_config: dict, db: AsyncSession) -> list[str]:
        errors = []
        for step in dag_config.get("steps", []):
            op_id = step.get("operator_id")
            version = step.get("operator_version", "1.0.0")
            step_id = step.get("step_id", "?")

            if not op_id:
                errors.append(f"Step '{step_id}' missing operator_id")
                continue

            # Must be in the seed whitelist (YAML plan only allows seed operators)
            if op_id not in _SEED_OPERATOR_IDS:
                errors.append(
                    f"Operator '{op_id}' is not in the allowed operator whitelist. "
                    f"Allowed: {sorted(_SEED_OPERATOR_IDS)}"
                )
                continue

            # Must exist in the database registry
            if not await get_operator(db, op_id, version):
                errors.append(f"Unknown operator: '{op_id}' v{version}")

        return errors

    # ── Layer 3 ──────────────────────────────────────────────────────────────

    async def _validate_parameters(self, dag_config: dict, db: AsyncSession) -> list[str]:
        errors = []
        for step in dag_config.get("steps", []):
            op_id = step.get("operator_id")
            version = step.get("operator_version", "1.0.0")
            params = step.get("parameters", {})
            step_id = step.get("step_id", "?")

            op = await get_operator(db, op_id, version)
            if not op:
                continue

            # Any param with value None is a human-input placeholder — the system
            # will pause and collect these before execution. Strip them from both
            # the params dict and the schema's required list so jsonschema doesn't
            # reject them as wrong type or missing required field.
            null_keys = {k for k, v in params.items() if v is None}
            params_to_validate = {k: v for k, v in params.items() if v is not None}
            schema_for_validation = op.parameters_schema
            if null_keys:
                import json as _json
                # JSON round-trip forces SQLAlchemy JSON proxy → plain dict so mutation is safe
                schema_for_validation = _json.loads(_json.dumps(dict(op.parameters_schema)))
                schema_required = schema_for_validation.get("required", [])
                schema_for_validation["required"] = [r for r in schema_required if r not in null_keys]

            try:
                jsonschema.validate(instance=params_to_validate, schema=schema_for_validation)
            except jsonschema.ValidationError as e:
                errors.append(f"Step '{step_id}' param error: {e.message}")

            safety = op.safety_rules or {}
            for key, value in params.items():
                if isinstance(value, str):
                    for forbidden in safety.get("forbidden_keywords", []):
                        if forbidden.upper() in value.upper():
                            errors.append(
                                f"Step '{step_id}' uses forbidden keyword '{forbidden}'"
                            )

        return errors

    # ── Layer 5 ──────────────────────────────────────────────────────────────

    def _validate_dependencies(self, dag_config: dict) -> list[str]:
        errors = []
        step_ids = {s.get("step_id") for s in dag_config.get("steps", [])}
        graph: dict[str, list[str]] = {}

        for step in dag_config.get("steps", []):
            sid = step.get("step_id")
            deps = step.get("depends_on", [])
            graph[sid] = deps
            for dep in deps:
                if dep not in step_ids:
                    errors.append(f"Step '{sid}' depends on unknown step '{dep}'")

        if self._has_cycle(graph):
            errors.append("Dependency graph contains a cycle")
        return errors

    def _has_cycle(self, graph: dict) -> bool:
        visited, in_stack = set(), set()

        def dfs(node):
            visited.add(node)
            in_stack.add(node)
            for neighbor in graph.get(node, []):
                if neighbor not in visited:
                    if dfs(neighbor):
                        return True
                elif neighbor in in_stack:
                    return True
            in_stack.remove(node)
            return False

        return any(dfs(n) for n in graph if n not in visited)

    # ── Auto-fix ─────────────────────────────────────────────────────────────

    def _attempt_deterministic_fixes(self, dag_config: dict, errors: list[str]) -> list[str]:
        fixed = []
        if any("not in operator_whitelist" in e for e in errors):
            used_ops = [s.get("operator_id") for s in dag_config.get("steps", []) if s.get("operator_id")]
            dag_config["operator_whitelist"] = list(set(used_ops))
            fixed.append("Auto-populated operator_whitelist from step operators")

        for i, step in enumerate(dag_config.get("steps", [])):
            if not step.get("step_id"):
                step["step_id"] = f"step_{i + 1}"
                fixed.append(f"Auto-generated step_id for step {i + 1}")

        return fixed


# ─────────────────────────────────────────────────────────────────────────────
# YAML plan validator — used by the CI validate.py and the COMPILER_NODE
# to validate the compiled YAML before it is pushed to GitLab / uploaded to S3.
# ─────────────────────────────────────────────────────────────────────────────

class YAMLValidator:
    """
    Validates a YAML plan string against:
      1. YAML parse validity
      2. Pydantic schema (strict — additionalProperties forbidden)
      3. Operator whitelist (only SEED_OPERATOR_IDS allowed)
      4. Per-operator parameter schemas
    """

    # JSON Schema for each allowed operator's params — kept in sync with SEED_OPERATORS.
    _PARAM_SCHEMAS: dict[str, dict] = {
        op["operator_id"]: op["parameters_schema"]
        for op in SEED_OPERATORS
    }
    # Human-required params per operator — null values for these are intentional.
    _HUMAN_REQUIRED: dict[str, set] = {
        op["operator_id"]: set(op.get("human_required_params") or [])
        for op in SEED_OPERATORS
    }

    def validate(self, yaml_content: str) -> YAMLValidationResult:
        from app.schemas.yaml_dsl import YAMLValidationResult, YAMLPlan
        errors: list[str] = []
        warnings: list[str] = []

        # 1. Parse YAML
        try:
            raw = yaml.safe_load(yaml_content)
        except yaml.YAMLError as exc:
            return YAMLValidationResult(passed=False, errors=[f"YAML parse error: {exc}"])

        if not isinstance(raw, dict):
            return YAMLValidationResult(passed=False, errors=["YAML root must be a mapping"])

        # 2. Pydantic schema + structural validation (strict mode via model_config extra=forbid)
        try:
            plan = YAMLPlan.model_validate(raw)
        except Exception as exc:
            return YAMLValidationResult(passed=False, errors=[f"Schema validation error: {exc}"])

        # 3. Operator whitelist
        for step in plan.steps:
            if step.operator not in _SEED_OPERATOR_IDS:
                errors.append(
                    f"Step '{step.id}' uses unknown operator '{step.operator}'. "
                    f"Allowed: {sorted(_SEED_OPERATOR_IDS)}"
                )

        # 4. Parameter validation per operator
        for step in plan.steps:
            schema = self._PARAM_SCHEMAS.get(step.operator)
            if schema:
                raw_params = step.params or {}
                null_keys = {k for k, v in raw_params.items() if v is None}
                params_to_validate = {k: v for k, v in raw_params.items() if v is not None}
                if null_keys:
                    import copy
                    schema = copy.deepcopy(schema)
                    schema["required"] = [r for r in schema.get("required", []) if r not in null_keys]
                try:
                    jsonschema.validate(instance=params_to_validate, schema=schema)
                except jsonschema.ValidationError as exc:
                    errors.append(f"Step '{step.id}' param error: {exc.message}")

        if errors:
            return YAMLValidationResult(passed=False, errors=errors, warnings=warnings)
        return YAMLValidationResult(passed=True, warnings=warnings, plan=plan)
