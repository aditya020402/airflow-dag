"""
Log analyzer agent: analyzes pipeline execution logs to determine success/failure
and extract actionable information for retry decisions.
"""
from app.agents.base import run_structured_agent
from pydantic import BaseModel

class LogAnalysis(BaseModel):
    status: str  # success | failure | partial
    failure_reason: str | None = None
    failed_step: str | None = None
    is_retryable: bool = False
    retry_suggestion: str | None = None
    resolution_confirmed: bool = False
    summary: str

SYSTEM_PROMPT = """You are an expert at analyzing CI/CD pipeline logs.
Determine:
1. Did the pipeline succeed or fail?
2. If failed, what exactly failed and why?
3. Is the failure transient (retryable) or permanent?
4. Was the issue actually resolved?

Be precise about failure modes. Distinguish transient failures (network timeout, rate limit)
from permanent failures (wrong credentials, missing operator)."""

async def analyze_logs(logs: str, expected_outcome: str) -> LogAnalysis:
    user_prompt = f"""Analyze these pipeline logs.

Expected Outcome: {expected_outcome}

Logs:
{logs[:8000]}

Determine status and actionability."""

    return await run_structured_agent(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
        output_schema=LogAnalysis,
        temperature=0.0,
    )
