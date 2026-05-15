"""
network.block_ip — add an IP/CIDR to a firewall block list via iptables/ufw.
"""
from __future__ import annotations
import ipaddress
import logging
from .base import BaseOperator, OperatorResult

logger = logging.getLogger(__name__)

_FORBIDDEN_CIDRS = [
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
]
_ALLOWED_TOOLS = {"iptables", "ufw", "nftables"}
_ALLOWED_DIRECTIONS = {"inbound", "outbound", "both"}


class BlockIPOperator(BaseOperator):
    operator_id = "network.block_ip"
    required_params = ["host", "ip_address"]
    safe_string_params = ["host"]
    human_required_params = ["ip_address"]
    human_param_prompts = {
        "ip_address": "Enter the IP address or CIDR range to block (e.g. 1.2.3.4 or 10.0.0.0/24):",
    }

    def _extra_validation(self, params: dict) -> list[str]:
        errors = []
        ip_str = params.get("ip_address", "")
        try:
            network = ipaddress.ip_network(ip_str, strict=False)
            for forbidden in _FORBIDDEN_CIDRS:
                if network.overlaps(forbidden):
                    errors.append(f"Cannot block private/loopback range: '{ip_str}'")
                    break
        except ValueError:
            errors.append(f"Invalid IP/CIDR: '{ip_str}'")

        tool = params.get("tool", "iptables")
        if tool not in _ALLOWED_TOOLS:
            errors.append(f"Unsupported tool '{tool}'. Allowed: {sorted(_ALLOWED_TOOLS)}")

        direction = params.get("direction", "inbound")
        if direction not in _ALLOWED_DIRECTIONS:
            errors.append(f"Invalid direction '{direction}'")

        return errors

    def execute(self, params: dict, context: dict | None = None) -> OperatorResult:
        errors = self.validate_params(params)
        if errors:
            return OperatorResult(success=False, error="; ".join(errors))

        host = params["host"]
        ip = params["ip_address"]
        direction = params.get("direction", "inbound")
        tool = params.get("tool", "iptables")
        ttl = params.get("ttl_hours", 24)
        dry_run = params.get("dry_run", True)
        logs = []

        try:
            self._log(f"Block {ip!r} on {host!r} via {tool} ({direction}) ttl={ttl}h dry_run={dry_run}")
            chain = "INPUT" if direction == "inbound" else "OUTPUT"
            if tool == "iptables":
                cmd = f"iptables -I {chain} -s {ip} -j DROP -m comment --comment 'ai-block ttl={ttl}h'"
            elif tool == "ufw":
                cmd = f"ufw deny from {ip} to any"
            else:
                cmd = f"nft add rule inet filter {chain.lower()} ip saddr {ip} drop"

            if dry_run:
                logs.append(f"[dry-run] ssh {host} {cmd}")
            else:
                logs.append(f"[exec] ssh {host} {cmd}")
            logs.append("STUB: would execute via SSHAdapter")

            from datetime import datetime, timezone, timedelta
            expires_at = (datetime.now(timezone.utc) + timedelta(hours=ttl)).isoformat()
            return OperatorResult(
                success=True,
                output={"ip": ip, "direction": direction, "rule_id": f"ai-block-{ip.replace('/', '-')}",
                        "dry_run": dry_run, "expires_at": expires_at},
                logs=logs,
            )
        except Exception as exc:
            logger.error("[network.block_ip] error: %s", exc)
            return OperatorResult(success=False, error=str(exc), logs=logs)
