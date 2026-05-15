"""
Abstract base class for all context-gathering agents.

Each agent:
  1. Declares which alert domains it specialises in
  2. Exposes a set of LangChain tools it can invoke
  3. Runs an agentic tool-calling loop, accumulates findings
  4. Returns a structured AgentResult

To add a new agent: subclass BaseContextAgent, implement the abstract
properties/methods, and register it with @registry.register.
"""
from __future__ import annotations

import json
import asyncio
from abc import ABC, abstractmethod

from langchain_core.messages import SystemMessage, HumanMessage, ToolMessage, AIMessage
from langchain_core.tools import BaseTool
from langchain_openai import ChatOpenAI

from app.config import get_settings
from app.context_agents.schemas import AgentResult, Finding
from app.core.logging import logger

settings = get_settings()

_MAX_TOOL_ROUNDS = 6        # max agentic loop iterations per agent
_TOOL_TIMEOUT    = 15.0     # seconds per individual tool call


class BaseContextAgent(ABC):
    """
    All context agents must inherit from this class.
    The agentic loop is implemented here; subclasses only need to
    define their identity and tools.
    """

    # ── Identity ───────────────────────────────────────────────────────────────

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique identifier used in the registry and router."""
        ...

    @property
    @abstractmethod
    def domain(self) -> str:
        """Human-readable domain label (e.g. 'infrastructure', 'database')."""
        ...

    @property
    @abstractmethod
    def description(self) -> str:
        """One-sentence description shown to the router agent."""
        ...

    @property
    @abstractmethod
    def keywords(self) -> list[str]:
        """
        Alert keywords/categories that suggest this agent is relevant.
        The router uses these as hints but the AI makes the final call.
        """
        ...

    @property
    @abstractmethod
    def tools(self) -> list[BaseTool]:
        """LangChain tools this agent may call during its loop."""
        ...

    @property
    def system_prompt(self) -> str:
        """Override to customise the agent's system instructions."""
        return (
            f"You are a senior SRE specialising in {self.domain} incidents. "
            f"Your task is to gather as much relevant context as possible about an alert "
            f"by calling the tools available to you. "
            f"Call tools strategically — gather logs, metrics, topology, deployment history "
            f"or any other data that could help diagnose the root cause. "
            f"After gathering data, summarise your findings concisely.\n\n"
            f"Return your final answer as a JSON object with keys: "
            f"relevant (bool), confidence (0-1), summary (str), "
            f"findings (list of {{source, category, severity, summary, detail}}), "
            f"recommended_actions (list of str)."
        )

    # ── LLM ───────────────────────────────────────────────────────────────────

    def _get_llm(self) -> ChatOpenAI:
        return ChatOpenAI(
            model=settings.llm_model,
            api_key=settings.openai_api_key,
            temperature=0.1,
            max_tokens=2048,
        )

    # ── Agentic loop ──────────────────────────────────────────────────────────

    async def run(self, alert: dict) -> AgentResult:
        """
        Run the agentic tool-calling loop for this alert.
        Returns a fully populated AgentResult.
        """
        llm = self._get_llm()
        tool_map: dict[str, BaseTool] = {t.name: t for t in self.tools}

        if not tool_map:
            # No tools — just produce a text analysis
            llm_with_tools = llm
        else:
            llm_with_tools = llm.bind_tools(list(tool_map.values()))

        task_prompt = (
            f"Alert details:\n{json.dumps(alert, indent=2)}\n\n"
            f"Use your tools to gather all relevant context. "
            f"After calling tools, return your findings as the JSON schema specified."
        )
        messages: list = [
            SystemMessage(content=self.system_prompt),
            HumanMessage(content=task_prompt),
        ]

        raw_context: dict = {}

        for _round in range(_MAX_TOOL_ROUNDS):
            try:
                response: AIMessage = await llm_with_tools.ainvoke(messages)
            except Exception as exc:
                logger.warning("context_agent_llm_error", agent=self.name, error=str(exc))
                break

            messages.append(response)

            if not getattr(response, "tool_calls", None):
                # No more tool calls — final answer is in response.content
                break

            # Execute all tool calls concurrently
            tool_tasks = []
            for tc in response.tool_calls:
                tool_name = tc["name"]
                tool_args = tc["args"]
                tool = tool_map.get(tool_name)
                if tool:
                    tool_tasks.append(
                        self._call_tool(tool, tool_name, tc["id"], tool_args)
                    )

            tool_messages = await asyncio.gather(*tool_tasks, return_exceptions=True)
            for tm in tool_messages:
                if isinstance(tm, Exception):
                    logger.warning("tool_call_error", agent=self.name, error=str(tm))
                else:
                    result_data, tool_msg = tm
                    raw_context.update(result_data)
                    messages.append(tool_msg)

        return self._parse_result(messages[-1], raw_context)

    async def _call_tool(
        self, tool: BaseTool, name: str, call_id: str, args: dict
    ) -> tuple[dict, ToolMessage]:
        try:
            result = await asyncio.wait_for(
                tool.arun(args), timeout=_TOOL_TIMEOUT
            )
        except asyncio.TimeoutError:
            result = f"Tool {name} timed out after {_TOOL_TIMEOUT}s"
        except Exception as exc:
            result = f"Tool {name} failed: {exc}"

        result_str = result if isinstance(result, str) else json.dumps(result)
        # Store raw data keyed by tool name
        raw_data = {}
        try:
            raw_data[name] = json.loads(result_str)
        except Exception:
            raw_data[name] = result_str

        return raw_data, ToolMessage(content=result_str, tool_call_id=call_id)

    def _parse_result(self, last_message: AIMessage, raw_context: dict) -> AgentResult:
        """Parse the agent's final text output into an AgentResult."""
        content = getattr(last_message, "content", "") or ""

        # Strip markdown fences
        if "```" in content:
            lines = content.split("\n")
            content = "\n".join(
                l for l in lines
                if not l.strip().startswith("```")
            )

        try:
            data = json.loads(content.strip())
            findings = [
                Finding(
                    source=f.get("source", self.name),
                    category=f.get("category", self.domain),
                    severity=f.get("severity", "info"),
                    summary=f.get("summary", ""),
                    detail=f.get("detail", {}),
                )
                for f in data.get("findings", [])
            ]
            return AgentResult(
                agent_name=self.name,
                domain=self.domain,
                relevant=bool(data.get("relevant", True)),
                confidence=float(data.get("confidence", 0.5)),
                findings=findings,
                summary=data.get("summary", ""),
                recommended_actions=data.get("recommended_actions", []),
                raw_context=raw_context,
            )
        except Exception as exc:
            logger.warning("context_agent_parse_error", agent=self.name, error=str(exc))
            # Fallback: treat the text as a summary
            return AgentResult(
                agent_name=self.name,
                domain=self.domain,
                relevant=True,
                confidence=0.3,
                summary=content[:500],
                raw_context=raw_context,
            )
