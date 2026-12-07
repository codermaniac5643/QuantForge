# src/quantforge/llm/daily_budget.py
"""
A hard spending limit per day for the paper-bot agent.

Every call is recorded in an append-only file, so the limit holds across runs:
the agent starts as a new process each morning and on each chat. Before a call
the worst case it could cost is added to what was spent today; if that passes
the limit the call is not made. After a call its real token counts are recorded.

The check uses an estimate of the input size, so one call may pass the limit by
the estimate's error. A damaged record stops all calls instead of being ignored.
There is no automatic top-up: reaching the limit is a stop, not an error to retry.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from quantforge.config.loader import AgentsLLMConfig
from quantforge.llm.budget import BudgetExhaustedError, LLMDisabledError
from quantforge.llm.provider import LLMProvider, LLMRequest, LLMResponse


class SpendLogError(Exception):
    """The record of spending cannot be read, so no call is allowed."""


@dataclass(frozen=True)
class DaySpend:
    day: date
    spent_usd: float
    calls: int
    limit_usd: float

    @property
    def remaining_usd(self) -> float:
        return max(0.0, self.limit_usd - self.spent_usd)


class DailySpendGuard:
    def __init__(self, config: AgentsLLMConfig, log_path: Path,
                 now: Callable[[], datetime] | None = None) -> None:
        self._config = config
        self._path = log_path
        zone = ZoneInfo(config.timezone)
        self._now = now or (lambda: datetime.now(zone))
        self._zone = zone

    def _today(self) -> date:
        moment = self._now()
        return (moment.astimezone(self._zone) if moment.tzinfo else moment).date()

    def _entries(self) -> list[dict]:
        if not self._path.is_file():
            return []
        out = []
        for number, line in enumerate(self._path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
                date.fromisoformat(entry["day"])
                float(entry["cost_usd"])
            except (ValueError, KeyError, TypeError) as error:
                raise SpendLogError(f"{self._path} line {number} is damaged; no calls are allowed "
                                    "until it is looked at") from error
            out.append(entry)
        return out

    def spend_on(self, day: date) -> DaySpend:
        rows = [e for e in self._entries() if e["day"] == day.isoformat()]
        return DaySpend(day, round(sum(float(e["cost_usd"]) for e in rows), 8), len(rows),
                        self._config.budget.max_spend_usd_per_day)

    def today(self) -> DaySpend:
        return self.spend_on(self._today())

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        price = self._config.pricing_usd_per_million_tokens
        return (input_tokens * price.input + output_tokens * price.output) / 1_000_000

    def worst_case(self, request: LLMRequest) -> float:
        text = (request.system_prompt or "") + request.prompt
        estimate = int(len(text) / self._config.chars_per_token_estimate) + 1
        return self.cost(estimate, request.max_tokens)

    def check(self, request: LLMRequest) -> DaySpend:
        if not self._config.enabled:
            raise LLMDisabledError("the agents' language model is switched off (llm.json, agents.enabled)")
        if request.max_tokens > self._config.limits.max_output_tokens:
            raise BudgetExhaustedError(
                f"max_tokens {request.max_tokens} is above the agents' limit "
                f"of {self._config.limits.max_output_tokens}")
        spent = self.today()
        worst = self.worst_case(request)
        if spent.spent_usd + worst > spent.limit_usd:
            raise BudgetExhaustedError(
                f"daily limit: ${spent.spent_usd:.4f} spent today of ${spent.limit_usd:.4f}; "
                f"this call could cost up to ${worst:.4f}")
        return spent

    def record(self, task: str, model: str, input_tokens: int, output_tokens: int) -> float:
        cost = round(self.cost(input_tokens, output_tokens), 8)
        entry = {"at": self._now().isoformat(), "day": self._today().isoformat(), "task": task,
                 "model": model, "input_tokens": input_tokens, "output_tokens": output_tokens,
                 "cost_usd": cost}
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with open(self._path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        return cost


class AgentLLM:
    """The only way the agent talks to a model: every call goes through the guard."""

    def __init__(self, provider: LLMProvider, guard: DailySpendGuard) -> None:
        self._provider, self._guard = provider, guard

    @classmethod
    def from_config(cls, config: AgentsLLMConfig, project_root: Path,
                    provider: LLMProvider | None = None) -> "AgentLLM":
        if provider is None:
            from quantforge.llm.providers.openai import OpenAIProvider
            from quantforge.llm.providers.openrouter import OpenRouterProvider

            name = config.provider.name
            if name == "openai":
                provider = OpenAIProvider(model=config.provider.model, max_retries=config.limits.max_retries)
            elif name == "openrouter":
                provider = OpenRouterProvider(model=config.provider.model, max_retries=config.limits.max_retries)
            else:
                raise ValueError(f"unknown provider {name!r} in the agents block; use 'openai' or 'openrouter'")
        return cls(provider, DailySpendGuard(config, project_root / config.spend_log))

    @property
    def guard(self) -> DailySpendGuard:
        return self._guard

    async def call(self, request: LLMRequest, task: str) -> LLMResponse:
        self._guard.check(request)
        response = await self._provider.complete(request)
        self._guard.record(task, response.model, response.input_tokens, response.output_tokens)
        return response
