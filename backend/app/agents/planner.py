"""
Planner agent: creates a resolution plan using ONLY registered operators.

Before calling the LLM, this agent:
  1. Searches the pattern store for similar past workflows (vector similarity).
  2. Passes the top-matching patterns as "suggested approaches" so the LLM
     can reuse proven sequences rather than inventing from scratch.
  3. Asks the LLM to record its rationale (why this plan, which pattern it follows).
"""
from app.agents.base import run_structured_agent
from app.schemas.resolution import ResolutionPlan
from app.database import AsyncSessionLocal
import json

SYSTEM_PROMPT = """You are an expert automation engineer creating resolution plans.
CRITICAL RULES:
1. You may ONLY use operators from the provided operator registry
2. Each step must reference a valid operator_id and version
3. Parameters must match the operator's parameter schema exactly
4. Never suggest destructive operations without explicit safety justification
5. Always include rollback considerations
6. Order steps by dependency (steps that must run first go first)
7. ALWAYS end with a service.health_check step to verify the fix worked

OPERATOR PREFERENCE (strictly enforced):
- Operators marked "preferred": true are pre-built, tested, and approved — ALWAYS use these when they cover the needed action
- Only use operators marked "preferred": false if NO preferred operator can accomplish the task
- If you use a non-preferred operator, you MUST justify why no preferred operator works

HUMAN-REQUIRED PARAMETERS:
- Some operators require a human to supply certain parameter values (e.g. host IP, service name)
- These are listed in the operator's "human_required_params" field
- Set those parameters to null in your plan — the system will pause and ask the human before execution
- NEVER guess or fabricate values for human-required parameters

RATIONALE:
- Always fill in the "rationale" field explaining WHY this plan was chosen
- If you are following a suggested pattern, mention which one and why it fits
- Document which operators were chosen and why they are the right tools for this alert"""


async def create_resolution_plan(
    issue_data: dict,
    root_cause: dict,
    available_operators: list[dict],
    environment: str,
) -> ResolutionPlan:
    # ── Step 1: Search pattern store for similar past workflows ──────────────
    similar_patterns: list[dict] = []
    try:
        from app.services.pattern_store import PatternStore
        store = PatternStore()
        query = f"{issue_data.get('title', '')} {issue_data.get('description', '')}"
        async with AsyncSessionLocal() as db:
            similar_patterns = await store.search_similar(db, query, k=3)
    except Exception as exc:
        from app.core.logging import logger
        logger.warning("pattern_search_failed", error=str(exc))

    # ── Step 2: Build operator list with preferred/custom split ──────────────
    preferred = [op for op in available_operators if op.get("preferred")]
    other = [op for op in available_operators if not op.get("preferred")]

    operator_sections = []
    if preferred:
        operator_sections.append("=== PREFERRED (pre-built, use these first) ===")
        operator_sections.append(json.dumps(preferred, indent=2))
    if other:
        operator_sections.append("=== CUSTOM (only if no preferred operator fits) ===")
        operator_sections.append(json.dumps(other, indent=2))
    operators_str = "\n".join(operator_sections)

    # ── Step 3: Format suggested patterns block ──────────────────────────────
    patterns_block = ""
    if similar_patterns:
        patterns_block = "\n\nSUGGESTED PATTERNS FROM PAST RESOLUTIONS (reuse these if applicable):\n"
        for i, p in enumerate(similar_patterns, 1):
            sim = p.get("similarity", 0)
            patterns_block += (
                f"\n--- Pattern {i}: {p['name']} (similarity: {sim:.0%}) ---\n"
                f"Applicable when: {p['applicable_when']}\n"
                f"Rationale: {p['rationale']}\n"
                f"Steps: {json.dumps(p.get('steps', []), indent=2)}\n"
                f"Use count: {p.get('use_count', 0)}, Success count: {p.get('success_count', 0)}\n"
            )
        patterns_block += (
            "\nAdapt the most relevant pattern to this specific alert. "
            "Mention which pattern you used in the 'rationale' field of your plan."
        )

    user_prompt = f"""Create a resolution plan for this issue.

Issue: {json.dumps(issue_data, indent=2)}
Root Cause: {json.dumps(root_cause, indent=2)}
Target Environment: {environment}
{patterns_block}

Available Operators (prefer the PREFERRED section first):
{operators_str}

Create a step-by-step resolution plan using preferred operators wherever possible.
Record your reasoning in the 'rationale' field."""

    return await run_structured_agent(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
        output_schema=ResolutionPlan,
        temperature=0.1,
        max_tokens=4096,
    )
