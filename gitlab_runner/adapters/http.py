"""
HTTP operator adapter — calls internal service endpoints.
Blocks calls to cloud metadata endpoints and link-local addresses.
"""
import re
from .base import BaseOperatorAdapter

# Patterns that must not appear in the target URL.
_FORBIDDEN_URL_RE = re.compile(
    r"(169\.254\.|metadata\.google|metadata\.aws|169\.254\.169\.254|::1$|^file://)",
    re.IGNORECASE,
)

ALLOWED_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})


class HTTPCallEndpointAdapter(BaseOperatorAdapter):
    def validate_params(self, params: dict) -> None:
        for required in ("url", "method"):
            if required not in params:
                raise ValueError(f"Missing required param: {required!r}")

        method = params["method"].upper()
        if method not in ALLOWED_METHODS:
            raise ValueError(f"Method {method!r} not allowed. Allowed: {sorted(ALLOWED_METHODS)}")

        url = params["url"]
        if _FORBIDDEN_URL_RE.search(url):
            raise ValueError(f"URL contains a forbidden pattern: {url!r}")

    def execute(self, params: dict, timeout: int = 30) -> str:
        url = params["url"]
        method = params["method"].upper()

        if self.dry_run:
            return f"[DRY RUN] Would {method} {url}"

        try:
            import requests
        except ImportError:
            raise RuntimeError("'requests' package is not installed — cannot execute http operator")

        headers = params.get("headers", {})
        body = params.get("body") or None
        auth_token = params.get("auth_token")
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"

        resp = requests.request(
            method,
            url,
            headers=headers,
            json=body,
            timeout=timeout,
        )
        resp.raise_for_status()

        content = resp.text[:2000]
        return f"{method} {url} → {resp.status_code}\n{content}"
