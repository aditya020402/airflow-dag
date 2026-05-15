"""
vm.restart_vm — graceful VM reboot via hypervisor API.
"""
from __future__ import annotations

import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_ALLOWED_PROVIDERS = {"vsphere", "aws", "gcp"}
_FORBIDDEN_VM_PATTERNS = {"prod-db", "primary", "master"}


class RestartVMOperator(BaseOperator):
    operator_id = "vm.restart_vm"
    required_params = ["vm_id", "provider"]
    safe_string_params = ["vm_id"]
    human_required_params = ["vm_id"]
    human_param_prompts = {
        "vm_id": "Enter the VM identifier to restart (e.g. i-0abc12345 for AWS, or the VM name):",
    }

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        provider = params.get("provider", "")
        if provider not in _ALLOWED_PROVIDERS:
            errors.append(f"Unsupported provider '{provider}'. Allowed: {sorted(_ALLOWED_PROVIDERS)}")
        vm_id = params.get("vm_id", "").lower()
        for pattern in _FORBIDDEN_VM_PATTERNS:
            if pattern in vm_id:
                errors.append(f"VM ID '{vm_id}' matches forbidden pattern '{pattern}'")
        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        vm_id = params["vm_id"]
        provider = params["provider"]
        graceful = params.get("graceful", True)
        logs = []

        try:
            self._log(f"Restarting VM {vm_id!r} via {provider!r} (graceful={graceful})")
            logs.append(f"STUB: {provider} API — stop {vm_id}")
            logs.append(f"STUB: {provider} API — start {vm_id}")
            logs.append("STUB: waiting for VM to become reachable…")

            return OperatorResult(
                success=True,
                output={
                    "vm_id": vm_id,
                    "provider": provider,
                    "previous_state": "running",
                    "current_state": "running",
                    "reachable_after_seconds": 45,
                },
                logs=logs,
            )
        except Exception as exc:
            logger.error("[vm.restart_vm] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
