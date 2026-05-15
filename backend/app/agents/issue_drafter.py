"""
Issue drafter agent: generates a well-structured GitLab issue from alert analysis.

The LLM writes all sections EXCEPT Context Intelligence.
Context Intelligence is built deterministically from agent results and injected
into the final description afterward — avoiding token bloat and truncation risk.
"""
import json
from app.agents.base import run_structured_agent
from app.schemas.triage import DraftIssue

SYSTEM_PROMPT = """You are an expert technical writer creating GitLab issues for infrastructure incidents.
Issues must be:
1. Clear and actionable for on-call engineers
2. Well-structured with context, impact, and next steps
3. Properly labeled for tracking and routing
4. Include root cause evidence

Use GitLab markdown. Write the description with these sections IN ORDER:
## Summary
## Impact
## Root Cause
## Evidence
## Immediate Actions
## Resolution Steps

Do NOT include a ## Context Intelligence section — it will be appended automatically."""


def _format_agent_context(context: dict) -> str:
    """
    Build the Context Intelligence markdown block from multi-agent results.
    Includes: which agents ran, which tools each called, the data returned,
    and a final aggregated summary.
    """
    agent_results: list[dict] = context.get("agent_results", [])
    key_findings: list[str] = context.get("key_findings", [])
    enrichment_summary: str = context.get("enrichment_summary", "")
    agents_run: list[str] = context.get("agents_run", [])

    if not agent_results and not agents_run:
        return ""

    lines: list[str] = ["## Context Intelligence\n"]
    lines.append(
        f"*Automatically gathered by {len(agents_run)} specialist agent(s): "
        f"{', '.join(agents_run) or 'none'}*\n"
    )

    # ── Per-agent breakdown ──────────────────────────────────────────────────
    for result in agent_results:
        if not result.get("relevant", False) and not result.get("findings"):
            continue

        agent_name = result.get("agent_name", "unknown")
        domain     = result.get("domain", agent_name)
        confidence = result.get("confidence", 0)
        summary    = result.get("summary", "")
        findings   = result.get("findings", [])
        actions    = result.get("recommended_actions", [])
        raw_ctx    = result.get("raw_context", {})

        lines.append(f"### 🔍 {domain.title()} Agent  ")
        lines.append(f"**Confidence:** {confidence:.0%}\n")

        # Tools called
        tools_called = list(raw_ctx.keys())
        if tools_called:
            lines.append(f"**Tools called:** `{'`, `'.join(tools_called)}`\n")

        # Per-tool data received (capped at 1000 chars each to keep description readable)
        for tool_name, tool_data in raw_ctx.items():
            lines.append(f"<details><summary><code>{tool_name}</code> — data received</summary>\n")
            lines.append("\n```json")
            if isinstance(tool_data, (dict, list)):
                lines.append(json.dumps(tool_data, indent=2)[:1000])
            else:
                lines.append(str(tool_data)[:1000])
            lines.append("```\n</details>\n")

        # Findings
        if findings:
            lines.append("**Findings:**")
            for f in findings:
                sev_icon = {"critical": "🔴", "warning": "🟡", "info": "🔵"}.get(
                    f.get("severity", "info"), "⚪"
                )
                lines.append(
                    f"- {sev_icon} **{f.get('source', agent_name)}** "
                    f"({f.get('category', '')}): {f.get('summary', '')}"
                )
            lines.append("")

        if summary:
            lines.append(f"**Agent summary:** {summary}\n")

        if actions:
            lines.append("**Agent-recommended actions:**")
            for a in actions:
                lines.append(f"- {a}")
            lines.append("")

    # ── Aggregated key findings ──────────────────────────────────────────────
    if key_findings:
        lines.append("### Key Findings Across All Agents\n")
        for kf in key_findings[:12]:
            lines.append(f"- {kf}")
        lines.append("")

    # ── Overall summary ──────────────────────────────────────────────────────
    if enrichment_summary:
        lines.append(f"### Enrichment Summary\n{enrichment_summary}\n")

    return "\n".join(lines)


async def draft_issue(
    alert: dict,
    classification: dict,
    root_cause: dict,
    context: dict,
    similar_incidents: list,
) -> DraftIssue:
    user_feedback = context.get("user_feedback") or context.get("user_notes", "")
    feedback_block = (
        f"\n\n⚠️ REVIEWER FEEDBACK — adjust the issue draft accordingly:\n{user_feedback}"
        if user_feedback
        else ""
    )

    user_prompt = f"""Draft a GitLab issue for this incident.

Classification: {json.dumps(classification, indent=2)}
Root Cause: {json.dumps(root_cause, indent=2)}
Similar Past Incidents: {similar_incidents[:2]}{feedback_block}

Use proper GitLab markdown labels. Priority labels: ~"priority::critical", ~"priority::high", ~"priority::medium", ~"priority::low"
Type labels: ~"type::infrastructure", ~"type::application", ~"type::database", ~"type::network"
Status labels: ~"status::investigating", ~"status::in-progress", ~"status::resolved" """

    draft = await run_structured_agent(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
        output_schema=DraftIssue,
        context={"alert": alert},
        temperature=0.2,
        max_tokens=4096,
    )

    # Inject context intelligence deterministically — never ask the LLM to reproduce it
    context_intelligence = _format_agent_context(context)
    if context_intelligence:
        draft.description = draft.description.rstrip() + "\n\n" + context_intelligence

    return draft
