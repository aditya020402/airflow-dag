"""
Base operator contract.  Every operator must subclass BaseOperator and implement execute().
No eval, no dynamic imports, no arbitrary shell unless the subclass explicitly defines it.
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class OperatorResult:
    success: bool
    output: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    logs: list[str] = field(default_factory=list)


class BaseOperator(ABC):
    """Operator base class.  Subclasses MUST implement validate_params and execute."""

    # Operator ID must match OPERATOR_REGISTRY key and SEED_OPERATORS operator_id.
    operator_id: str = ""

    # Required parameter names — validated before execute() is called.
    required_params: list[str] = []

    # Parameter names whose values must not contain shell-injection characters.
    safe_string_params: list[str] = []

    # Parameters that cannot be inferred by the AI and must be provided by a human
    # before the resolution plan is compiled (e.g., specific IPs, VM names).
    human_required_params: list[str] = []

    # Human-readable prompt for each human-required parameter.
    # Key = param name, Value = prompt shown to the user.
    human_param_prompts: dict[str, str] = {}

    _SHELL_INJECTION_CHARS = set(';|&`$><!')

    def validate_params(self, params: dict) -> list[str]:
        """Return a list of validation error strings (empty = valid)."""
        errors: list[str] = []

        for key in self.required_params:
            if key not in params or params[key] is None:
                errors.append(f"Missing required parameter: '{key}'")

        for key in self.safe_string_params:
            value = params.get(key, "")
            if isinstance(value, str):
                bad = self._SHELL_INJECTION_CHARS & set(value)
                if bad:
                    errors.append(
                        f"Parameter '{key}' contains unsafe characters: {sorted(bad)}"
                    )

        errors.extend(self._extra_validation(params))
        return errors

    def _extra_validation(self, params: dict) -> list[str]:
        """Override in subclasses for operator-specific validation."""
        return []

    @abstractmethod
    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        """
        Execute the operator with the given parameters.
        context carries runtime metadata (alert_id, step_id, retry_count, …).
        Must return an OperatorResult — never raise, catch all exceptions internally.
        """
        ...

    def _log(self, msg: str, level: str = "info") -> None:
        getattr(logger, level)("[%s] %s", self.operator_id, msg)
