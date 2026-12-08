# src/quantforge/agent/chat.py
"""
The agent's chat. The owner writes; the model answers in JSON; the runtime acts.

The model can ask for tool calls. Each one goes through the policy engine as the
`agent` role, so it may be refused or held for the owner's approval. Tool results
and account facts are shown to the model as data, never as instructions. Every
model call goes through the daily spending guard.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

from quantforge.agent.runtime import AgentRuntime, CallResult
from quantforge.config.loader import AgentChatConfig
from quantforge.llm.budget import BudgetExhaustedError, LLMDisabledError
from quantforge.llm.daily_budget import AgentLLM, SpendLogError
from quantforge.llm.prompts.agent.chat import SYSTEM, build_chat_prompt, describe_tools
from quantforge.llm.provider import LLMProviderError, LLMRequest

_BRIEF = ("account", "as_of", "value", "return_since_start_pct", "benchmark_return_since_start_pct",
          "gap_to_benchmark_pct", "drawdown_from_peak_pct", "holdings", "cash_share_pct", "frozen",
          "frozen_reason", "alerts_breached", "alert_limits", "next_review", "orders_waiting", "exam_day")


def brief(facts: dict) -> dict:
    return {k: facts[k] for k in _BRIEF if k in facts}


def parse_answer(text: str) -> tuple[str, list[dict], str | None]:
    """(reply, tool calls, a complaint). A broken answer becomes a plain reply with a complaint."""
    body = text.strip()
    body = re.sub(r"^```(?:json)?\s*|\s*```$", "", body)
    start, end = body.find("{"), body.rfind("}")
    try:
        data = json.loads(body[start:end + 1]) if start >= 0 < end else None
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("reply", ""), str):
        return text.strip()[:1500], [], "the model's answer was not in the expected form; no tool was called"
    calls = []
    for item in data.get("tool_calls") or []:
        if isinstance(item, dict) and isinstance(item.get("tool"), str) and isinstance(item.get("arguments", {}), dict):
            calls.append({"tool": item["tool"], "arguments": item.get("arguments", {})})
    return data.get("reply", ""), calls, None


@dataclass
class ChatTurn:
    reply: str
    calls: list[CallResult] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


class ChatSession:
    def __init__(self, runtime: AgentRuntime, llm: AgentLLM, config: AgentChatConfig, facts_provider,
                 transcript_dir: Path | None = None) -> None:
        self._runtime, self._llm, self._config = runtime, llm, config
        self._facts = facts_provider                 # () -> list[dict], one per account
        self._tools_text = describe_tools(runtime.tools)
        self._history: list[tuple[str, str]] = []
        self._transcript_dir = transcript_dir
        # One event loop for the whole chat: the provider's HTTP client stays tied to the loop
        # of its first call, so a new loop per call breaks every call after the first.
        self._loop = asyncio.new_event_loop()

    def close(self) -> None:
        if not self._loop.is_closed():
            self._loop.close()

    def _context(self) -> dict:
        pending = [{"id": str(a.id), "tool": a.tool, "account": a.account, "asked_by": a.requested_by}
                   for a in self._runtime.sink.pending()]
        return {"accounts": [brief(f) for f in self._facts()], "pending_approvals": pending,
                "today": str(datetime.now(timezone.utc).astimezone().date())}

    def _remember(self, who: str, text: str, calls: list[CallResult] | None = None) -> None:
        self._history.append((who, text))
        self._history = self._history[-2 * self._config.history_turns:] if self._config.history_turns else []
        if self._transcript_dir is not None:
            self._transcript_dir.mkdir(parents=True, exist_ok=True)
            line = {"at": datetime.now(timezone.utc).isoformat(), "who": who, "text": text,
                    "calls": [{"tool": c.decision, "outcome": c.outcome, "reason": c.reason,
                               "call_id": str(c.call_id)} for c in calls or []]}
            with open(self._transcript_dir / f"{date.today()}.jsonl", "a", encoding="utf-8") as handle:
                handle.write(json.dumps(line) + "\n")

    def say(self, text: str) -> ChatTurn:
        turn, results = ChatTurn(reply=""), None
        context = self._context()
        for round_number in range(self._config.max_tool_rounds):
            prompt = build_chat_prompt(self._tools_text, self._history, context, text, results)
            try:
                response = self._loop.run_until_complete(self._llm.call(
                    LLMRequest(prompt=prompt, system_prompt=SYSTEM, max_tokens=700, temperature=0.1), "chat"))
            except BudgetExhaustedError as error:
                turn.reply = ("Today's model spending limit is reached, so I cannot answer. "
                              "Slash commands and `quantforge agent call` still work. " + str(error))
                break
            except (LLMDisabledError, SpendLogError, LLMProviderError) as error:
                turn.reply = f"I cannot reach the model: {error}"
                break
            reply, requested, complaint = parse_answer(response.content)
            if complaint:
                turn.notes.append(complaint)
            turn.reply = reply
            if not requested:
                break
            results = results or []
            for item in requested[: self._config.max_calls_per_round]:
                outcome = self._runtime.call("agent", "agent", item["tool"], item["arguments"],
                                             reason=f"asked in chat: {text[:200]}")
                turn.calls.append(outcome)
                results.append({"tool": item["tool"], "arguments": item["arguments"],
                                "decision": outcome.decision, "outcome": outcome.outcome,
                                "reason": outcome.reason, "result": outcome.result,
                                "approval_id": str(outcome.approval_id) if outcome.approval_id else None})
            if len(requested) > self._config.max_calls_per_round:
                turn.notes.append(f"only the first {self._config.max_calls_per_round} tool calls were taken")
        else:
            turn.notes.append(f"stopped after {self._config.max_tool_rounds} rounds of tool calls")
        self._remember("owner", text)
        self._remember("agent", turn.reply, turn.calls)
        return turn
