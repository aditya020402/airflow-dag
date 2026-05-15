"""
Classifier agent: categorizes alerts by type, severity, affected components.
"""
from app.agents.base import run_structured_agent
from app.schemas.triage import Classification

SYSTEM_PROMPT = """You are an expert SRE/DevOps alert classifier with 10+ years of experience.
Your job is to classify infrastructure and application alerts accurately.
Categories: infrastructure, application, database, network, security, pipeline, other
Always assess severity based on business impact and blast radius."""

async def classify_alert(raw_alert: dict, context: dict) -> Classification:
    user_prompt = f"""Classify this alert:

Raw Alert:
{raw_alert}

Additional Context:
{context}

Classify the alert and return structured classification."""

    return await run_structured_agent(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=user_prompt,
        output_schema=Classification,
        temperature=0.1,
    )
