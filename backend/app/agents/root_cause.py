"""
Root cause analysis agent.
"""
from app.agents.base import run_structured_agent
from app.schemas.triage import RootCauseAnalysis

SYSTEM_PROMPT = """You are a senior SRE performing root cause analysis.
Analyze alerts with all available context to identify:
1. The primary root cause (not symptoms)
2. Contributing factors
3. Affected systems and blast radius
4. Impact assessment

Be precise. Distinguish between symptoms and root causes.
Reference specific evidence from the context.

Confidence scoring — base this strictly on evidence quality:
- 0.90–1.00: Multiple independent signals confirm a single unambiguous cause (logs, metrics, and error traces all agree)
- 0.75–0.89: Strong evidence from 1–2 sources, minor uncertainty in scope or timing
- 0.55–0.74: Plausible cause supported by partial evidence; other explanations possible
- 0.35–0.54: Limited evidence; root cause is speculative, multiple equally likely candidates
- 0.10–0.34: Almost no direct evidence; classification is based on pattern-matching only
Never default to 0.7. Score based on the actual evidence in the context."""

async def analyze_root_cause(
    raw_alert: dict,
    context: dict,
    classification: dict,
    similar_incidents: list,
) -> RootCauseAnalysis:
    user_feedback = context.get("user_feedback") or context.get("user_notes", "")
    feedback_block = (
        f"\n\n⚠️ REVIEWER FEEDBACK (incorporate this into your analysis):\n{user_feedback}"
        if user_feedback
        else ""
    )

    user_prompt = f"""Perform root cause analysis.

Alert Classification: {classification}
Similar Past Incidents: {similar_incidents[:3]}

Full Context:
{context}{feedback_block}

Identify the root cause with supporting evidence."""

    return await run_structured_agent(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
        output_schema=RootCauseAnalysis,
        context={"raw_alert": raw_alert},
        temperature=0.1,
    )
