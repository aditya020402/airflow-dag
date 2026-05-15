"""
SearchKnowledgeBaseTool — queries an internal knowledge base for relevant articles.

Production: replace with Confluence, Notion, Elasticsearch full-text search, etc.
Until real sources are wired up, returns dummy knowledge base articles.
"""
from __future__ import annotations

import json
from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field


class SearchKnowledgeBaseInput(BaseModel):
    query: str = Field(description="Search query — describe what you're looking for")
    max_results: int = Field(default=3, description="Maximum articles to return")


class SearchKnowledgeBaseTool(BaseTool):
    name: str = "search_knowledge_base"
    description: str = (
        "Search the internal knowledge base for documentation, known issues, "
        "architecture decisions, and troubleshooting guides relevant to this alert. "
        "Use for background context on service architecture and known failure modes."
    )
    args_schema: type[BaseModel] = SearchKnowledgeBaseInput

    async def _arun(self, query: str, max_results: int = 3) -> str:
        real = await _search_real_kb(query, max_results)
        if real:
            return json.dumps(real)

        # LLM synthesis (commented out — enable when no real source is available and LLM cost is acceptable)
        # return await _synthesise_kb_results(query, max_results)

        return json.dumps(_dummy_kb_results(query, max_results))

    def _run(self, **kwargs) -> str:
        raise NotImplementedError("Use async version")


async def _search_real_kb(query: str, max_results: int) -> list | None:
    """
    Replace with your knowledge base.
    Confluence: GET /wiki/rest/api/content/search?cql=text~"{query}"
    Elasticsearch: POST /{index}/_search with query DSL
    """
    return None


# async def _synthesise_kb_results(query: str, max_results: int) -> str:
#     llm = ChatOpenAI(model=settings.llm_model, api_key=settings.openai_api_key, temperature=0.2, max_tokens=600)
#     from langchain_core.messages import SystemMessage, HumanMessage
#     prompt = (
#         f"Generate {max_results} realistic knowledge base article summaries relevant to: '{query}'. "
#         f"Return JSON array, each item: {{title, url, excerpt, tags: [str], last_updated}}. "
#         f"Include architectural context and known failure patterns. Return only JSON."
#     )
#     resp = await llm.ainvoke([SystemMessage(content="You generate realistic internal knowledge base articles for SRE teams."), HumanMessage(content=prompt)])
#     return resp.content.strip()


def _dummy_kb_results(query: str, max_results: int) -> list:
    articles = [
        {
            "title": "Service Architecture Overview",
            "url": "https://wiki.internal/arch/overview",
            "excerpt": (
                "Our platform uses a microservices architecture deployed on Kubernetes. "
                "Services communicate via gRPC internally and REST externally. "
                "Redis is used for caching and session state. PostgreSQL is the primary datastore."
            ),
            "tags": ["architecture", "microservices", "kubernetes"],
            "last_updated": "2026-04-10",
        },
        {
            "title": "Known Issue: Redis Cache Pressure Under High Load",
            "url": "https://wiki.internal/known-issues/redis-memory",
            "excerpt": (
                "Under sustained high traffic (>800 rps), Redis memory usage can spike "
                "causing evictions and cache miss storms. Mitigation: increase maxmemory "
                "or enable key expiry policies. Long-term fix tracked in INFRA-4421."
            ),
            "tags": ["redis", "cache", "known-issue", "performance"],
            "last_updated": "2026-03-28",
        },
        {
            "title": "Incident Post-mortem: Connection Pool Exhaustion (2026-02-14)",
            "url": "https://wiki.internal/postmortems/2026-02-14-connection-pool",
            "excerpt": (
                "A connection pool exhaustion incident was caused by a deployment that "
                "increased the number of service replicas without proportionally increasing "
                "the database max_connections setting. Resolution: coordinated pool and "
                "DB config changes, plus per-replica connection limits."
            ),
            "tags": ["postmortem", "database", "connection-pool", "deployment"],
            "last_updated": "2026-02-20",
        },
    ]
    return articles[:max_results]
