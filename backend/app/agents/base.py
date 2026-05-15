"""
Base LLM agent with structured output enforcement.
All agents output validated Pydantic models — never raw text.
"""
from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage
from pydantic import BaseModel
from typing import Type, TypeVar
from app.config import get_settings
from app.core.logging import logger
import json

T = TypeVar("T", bound=BaseModel)
settings = get_settings()

def get_llm(temperature: float = 0.1, max_tokens: int = 4096) -> ChatOpenAI:
    return ChatOpenAI(
        model=settings.llm_model,
        api_key=settings.openai_api_key,
        temperature=temperature,
        max_tokens=max_tokens,
    )

async def run_structured_agent(
    system_prompt: str,
    user_prompt: str,
    output_schema: Type[T],
    context: dict | None = None,
    temperature: float = 0.1,
    max_tokens: int = 4096,
) -> T:
    """Run an LLM call and parse output into a structured Pydantic model."""
    llm = get_llm(temperature=temperature, max_tokens=max_tokens)

    schema_str = json.dumps(output_schema.model_json_schema(), indent=2)

    full_system = f"""{system_prompt}

IMPORTANT: You MUST respond with ONLY valid JSON matching this schema. No prose, no markdown, no code blocks.
Schema:
{schema_str}
"""

    messages = [
        SystemMessage(content=full_system),
        HumanMessage(content=user_prompt if not context else f"Context:\n{json.dumps(context, indent=2)}\n\nTask:\n{user_prompt}"),
    ]

    response = await llm.ainvoke(messages)
    raw_text = response.content.strip()

    # Strip markdown code blocks if present
    if raw_text.startswith("```"):
        lines = raw_text.split("\n")
        raw_text = "\n".join(lines[1:-1])

    try:
        data = json.loads(raw_text)
        return output_schema.model_validate(data)
    except Exception as e:
        logger.error("agent_parse_error", error=str(e), raw=raw_text[:500])
        raise ValueError(f"Agent failed to produce valid structured output: {e}")
