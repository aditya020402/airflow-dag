"""
Fix agent: suggests deterministic fixes for validation errors in DAG configs.
"""
from app.agents.base import run_structured_agent
from pydantic import BaseModel
import json

class FixSuggestions(BaseModel):
    fixed_config: dict
    changes_made: list[str]
    confidence: float
    unable_to_fix: list[str] = []

SYSTEM_PROMPT = """You are a DAG config repair specialist.
Given a DAG config with validation errors, fix them.
RULES:
1. Only fix what's broken. Don't change unrelated parts.
2. Never introduce new operators not in the whitelist.
3. If an error cannot be safely fixed, add it to unable_to_fix.
4. Return the complete fixed config in fixed_config.
5. CRITICAL: null parameter values are INTENTIONAL — they are human-input placeholders that
   the system will collect from the operator before execution. NEVER replace null with a
   placeholder string like "unknown", "<hostname>", or "TODO". Leave them as null.
   A "None is not of type string" error means the validator has a bug — mark it unable_to_fix."""

async def suggest_fixes(
    dag_config: dict,
    validation_errors: list[str],
    available_operators: list[dict],
) -> FixSuggestions:
    user_prompt = f"""Fix this DAG config.

Current Config: {json.dumps(dag_config, indent=2)}

Validation Errors: {json.dumps(validation_errors, indent=2)}

Available Operators: {json.dumps([o['operator_id'] for o in available_operators])}

Fix the errors and return the corrected config."""

    return await run_structured_agent(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
        output_schema=FixSuggestions,
        temperature=0.05,
    )
