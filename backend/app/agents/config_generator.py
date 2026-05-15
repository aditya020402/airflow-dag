"""
Config generator agent: converts a resolution plan into a structured DAG config.

Before calling the LLM, this agent:
  1. Searches the operator store semantically for the most relevant operators.
  2. Searches the pattern library for previously successful resolutions.
  3. Presents those top-matches first so the LLM focuses on the right tools.

Key principle: the LLM must extract ALL context from the alert/plan before
leaving anything null. Only `host` (the target VM/server address) is ever
left null for SSH-based operators when the alert genuinely doesn't specify
which server is affected.
"""
from app.agents.base import run_structured_agent
from app.schemas.resolution import DAGConfig
from app.database import AsyncSessionLocal
import json
import uuid

SYSTEM_PROMPT = """You are a site reliability engineer generating a declarative resolution plan.
Your output is a structured JSON configuration that a backend system compiles into a YAML resolution plan.
You do NOT write Python code, YAML, or shell commands — only structured JSON configs.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
CONTEXT EXTRACTION (do this before generating any steps)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Read the alert title and description carefully. Extract:
- Service name (nginx, filebeat, postgresql, redis, etc.) → use as service_name / process_name
- Namespace / environment (production, staging, default) → use as K8s namespace
- Deployment / pod name → use as deployment_name / pod_name
- Error type (CrashLoopBackOff, OOMKilled, disk full, connection timeout) → determines remediation sequence
- URLs or ports mentioned → construct health check URLs (http://<host>:<port>/health)
- Connection IDs (postgres_prod, mysql_analytics) → use in database operators
- Log paths implied by service name → /var/log/<service>
- Alert severity → determines silence duration

DO NOT leave parameters null unless you genuinely cannot determine them from the alert.
The ONLY parameter you should leave null is `host` for SSH-based operators when the alert
does not mention which specific server/VM/IP is affected.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
RESOLUTION SEQUENCE (always follow this pattern)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
1. SILENCE — (optional) silence the firing alert to prevent pager storm during fix
2. DIAGNOSE — check current state before acting (service status, health check, log query)
3. REMEDIATE — apply the fix (restart service, delete pod, clean disk, flush cache)
4. VERIFY — confirm the fix worked (health check, service status check)
5. NOTIFY — (optional) send Slack message with outcome summary

Example for "nginx service not restarting on web-01":
  step 1: service.health_check { url: "http://web-01/health" } — is it already down?
  step 2: ssh.restart_service { host: null, service_name: "nginx" } — restart it
  step 3: service.health_check { url: "http://web-01/health" } — verify recovery

Example for "nginx deployment CrashLoopBackOff in production":
  step 1: kubernetes.delete_pod { namespace: "production", label_selector: "app=nginx" }
  step 2: service.health_check { url: "http://nginx.production.svc.cluster.local/health" }

Example for "disk full on app server /var/log":
  step 1: disk.cleanup_disk { host: null, path: "/var/log", older_than_days: 7, dry_run: true }
  step 2: disk.cleanup_disk { host: null, path: "/var/log", older_than_days: 7, dry_run: false }
  step 3: service.health_check { url: "http://localhost/health" }

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
HUMAN-REQUIRED PARAMETERS (strict rules)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Only set a parameter to null when the operator's human_required_params list includes it
AND you cannot determine the value from the alert.

The ONLY parameter you should ever need to null is:
  - `host` for ssh.restart_service, log.cleanup, disk.cleanup_disk, cache.flush_redis
    (only when the alert doesn't specify which server/VM to SSH into)

Everything else — service names, URLs, namespaces, deployment names, key patterns,
SQL queries, Slack channels, alert names — MUST be filled in from alert context.

NEVER null: service_name, log_path, path, key_pattern, namespace, deployment_name,
pod_name, label_selector, url, method, sql, connection_id, channel, message,
alert_name, platform, replicas.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
FORMAT RULES
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
- dag_id: snake_case, unique, descriptive
- step_id: snake_case, unique, describes the action
- depends_on: list of step_ids that must complete before this step
- operator_whitelist: list every operator_id used in steps
- description: 1-2 sentences summarising the plan
- rationale: explain your operator choices and what you extracted from the alert

ALLOWED OPERATORS (only these — strictly enforced):
  diagnostic:   service.health_check, http.call_endpoint, database.run_query
  remediation:  ssh.restart_service, log.cleanup, disk.cleanup_disk, cache.flush_redis
  kubernetes:   kubernetes.restart_deployment, kubernetes.scale_deployment, kubernetes.delete_pod
  notification: notification.send_slack, monitoring.silence_alert"""


async def generate_dag_config(
    plan: dict,
    available_operators: list[dict],
    issue_id: str,
) -> DAGConfig:
    # ── Step 1: Semantic operator search ─────────────────────────────────────
    semantic_matches: list[dict] = []
    try:
        from app.services.operator_store import OperatorStore
        store = OperatorStore()
        task_desc = f"{plan.get('description', '')} {' '.join(s.get('description', '') for s in plan.get('steps', []))}"
        async with AsyncSessionLocal() as db:
            semantic_matches = await store.search_relevant(db, task_desc, k=6)
    except Exception as exc:
        from app.core.logging import logger
        logger.warning("operator_semantic_search_failed", error=str(exc))

    # ── Step 2: Pattern library search ───────────────────────────────────────
    similar_patterns: list[dict] = []
    try:
        from app.services.pattern_store import PatternStore
        pstore = PatternStore()
        async with AsyncSessionLocal() as db:
            similar_patterns = await pstore.find_similar(db, task_desc, k=3)
    except Exception as exc:
        from app.core.logging import logger
        logger.warning("pattern_search_failed", error=str(exc))

    # ── Step 3: Build operator list — semantic matches first ─────────────────
    matched_ids = {m["operator_id"] for m in semantic_matches}
    preferred = [op for op in available_operators if op.get("preferred")]
    other = [op for op in available_operators if not op.get("preferred")]

    operator_sections: list[str] = []
    if semantic_matches:
        operator_sections.append(
            "=== BEST SEMANTIC MATCHES (highest relevance for this alert — use these first) ==="
        )
        for match in semantic_matches:
            full_op = next(
                (op for op in available_operators if op["operator_id"] == match["operator_id"]),
                None,
            )
            if full_op:
                annotated = dict(full_op)
                annotated["_why_relevant"] = match.get("rationale", "")
                operator_sections.append(json.dumps(annotated, indent=2))

    non_matched = [op for op in preferred if op["operator_id"] not in matched_ids]
    if non_matched:
        operator_sections.append("\n=== OTHER AVAILABLE OPERATORS ===")
        operator_sections.append(json.dumps(non_matched, indent=2))

    if other:
        operator_sections.append("\n=== CUSTOM OPERATORS (last resort) ===")
        operator_sections.append(json.dumps(other, indent=2))

    operators_str = "\n".join(operator_sections)

    # ── Step 4: Build pattern context ─────────────────────────────────────────
    pattern_context = ""
    if similar_patterns:
        pattern_context = "\n\nPREVIOUSLY SUCCESSFUL PATTERNS (use as inspiration — adapt to current alert):\n"
        for p in similar_patterns:
            pattern_context += f"\nPattern: {p.get('name', '')}\n"
            pattern_context += f"Used for: {p.get('applicable_when', '')}\n"
            pattern_context += f"Steps: {json.dumps(p.get('steps', []), indent=2)}\n"
            pattern_context += f"Why it worked: {p.get('rationale', '')}\n"

    # ── Step 5: Extract alert context from plan ───────────────────────────────
    alert_title = plan.get("alert_title") or plan.get("title") or ""
    alert_description = plan.get("alert_description") or plan.get("description") or ""
    steps_desc = " | ".join(s.get("description", "") for s in plan.get("steps", []))

    user_prompt = f"""Generate a resolution DAG config for this alert.

ALERT TITLE: {alert_title}
ALERT DESCRIPTION: {alert_description}
PLAN STEPS: {steps_desc}
ISSUE ID: {issue_id}
{pattern_context}
AVAILABLE OPERATORS (start with BEST SEMANTIC MATCHES):
{operators_str}

Instructions:
1. First extract service name, namespace, URLs, etc. from the alert title/description above
2. Fill in ALL operator params you can determine from the alert context
3. Only leave `host` as null for SSH operators when the alert doesn't specify the server
4. Follow the DIAGNOSE → REMEDIATE → VERIFY sequence
5. dag_id: resolution_{issue_id.replace('-', '_')}_{str(uuid.uuid4())[:8]}
6. Explain what you extracted from the alert in the rationale field"""

    return await run_structured_agent(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
        output_schema=DAGConfig,
        temperature=0.05,
        max_tokens=4096,
    )
