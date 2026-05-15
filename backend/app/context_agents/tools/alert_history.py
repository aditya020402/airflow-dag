"""
FetchAlertHistoryTool — retrieves historical alerts for a service from the vector DB.

This tool queries our own pgvector incident memory — no external integration needed.
"""
from __future__ import annotations

import json
from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field
from app.services.memory_service import MemoryService
from app.database import AsyncSessionLocal
from app.core.logging import logger


class FetchAlertHistoryInput(BaseModel):
    query: str = Field(description="Natural-language description of the issue to search for similar past incidents")
    limit: int = Field(default=5, description="Maximum number of similar incidents to return")


class FetchAlertHistoryTool(BaseTool):
    name: str = "fetch_alert_history"
    description: str = (
        "Search the incident database for similar past alerts and their resolutions. "
        "Returns similar incidents ranked by similarity with their root causes and "
        "resolution notes. Critical for understanding recurring patterns."
    )
    args_schema: type[BaseModel] = FetchAlertHistoryInput

    async def _arun(self, query: str, limit: int = 5) -> str:
        try:
            svc = MemoryService()
            embedding = await svc.generate_embedding(query)
            async with AsyncSessionLocal() as db:
                results = await svc.find_similar(db, embedding, limit=limit)
            return json.dumps(results)
        except Exception as exc:
            logger.warning("alert_history_tool_error", error=str(exc))
            return json.dumps([])

    def _run(self, **kwargs) -> str:
        raise NotImplementedError("Use async version")
