import asyncio
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from quantforge.config.loader import AgentsLLMConfig
from quantforge.llm.budget import BudgetExhaustedError, LLMDisabledError
from quantforge.llm.daily_budget import AgentLLM, DailySpendGuard, SpendLogError
from quantforge.llm.provider import LLMProvider, LLMRequest, LLMResponse

IST = ZoneInfo("Asia/Kolkata")


def config(**changes):
    raw = {"enabled": True, "provider": {"name": "openai", "model": "m", "base_url": "https://x"},
           "pricing_usd_per_million_tokens": {"input": 1.0, "output": 10.0},
           "budget": {"max_spend_usd_per_day": 0.01, "warn_at_usd_per_day": 0.005},
           "limits": {"max_input_tokens": 8000, "max_output_tokens": 500, "max_retries": 0},
           "timezone": "Asia/Kolkata", "spend_log": "spend.jsonl", "chars_per_token_estimate": 4,
           "chat": {"max_tool_rounds": 3, "max_calls_per_round": 4, "history_turns": 6, "transcript_dir": "c"},
           "daily_note": {"folder": "n", "model_text": True, "max_words": 120}}
    return AgentsLLMConfig.model_validate({**raw, **changes})


class FakeProvider(LLMProvider):
    def __init__(self, input_tokens=1000, output_tokens=100):
        self.calls, self.input_tokens, self.output_tokens = 0, input_tokens, output_tokens

    @property
    def model(self):
        return "fake"

    async def complete(self, request):
        self.calls += 1
        return LLMResponse("ok", "fake", self.input_tokens, self.output_tokens,
                           self.input_tokens + self.output_tokens)

    async def close(self):
        return None


def clock(text):
    return lambda: datetime.fromisoformat(text).replace(tzinfo=IST)


def make(tmp_path, provider=None, now="2026-12-08T09:00:00", **changes):
    guard = DailySpendGuard(config(**changes), tmp_path / "spend.jsonl", clock(now))
    return AgentLLM(provider or FakeProvider(), guard), guard


def run(coro):
    return asyncio.run(coro)


def test_a_call_is_priced_from_its_real_tokens_and_remembered(tmp_path):
    llm, guard = make(tmp_path)
    run(llm.call(LLMRequest(prompt="hello", max_tokens=100), "daily_note"))
    assert guard.today().spent_usd == pytest.approx(1000 * 1e-6 + 100 * 10e-6)
    assert guard.today().calls == 1
    # a second process the next minute sees the same total
    again = DailySpendGuard(config(), tmp_path / "spend.jsonl", clock("2026-12-08T09:01:00"))
    assert again.today().spent_usd == pytest.approx(0.002)


def test_a_call_that_could_pass_the_limit_is_not_made(tmp_path):
    provider = FakeProvider()
    llm, guard = make(tmp_path, provider)
    for _ in range(3):
        run(llm.call(LLMRequest(prompt="x" * 400, max_tokens=500), "chat"))   # worst case about $0.0051
        # each real call cost $0.002 here
    with pytest.raises(BudgetExhaustedError, match="daily limit"):
        run(llm.call(LLMRequest(prompt="x" * 400, max_tokens=500), "chat"))
    assert provider.calls == 3


def test_the_limit_starts_again_each_day_in_the_configured_zone(tmp_path):
    llm, _ = make(tmp_path, now="2026-12-08T23:59:00")
    for _ in range(3):
        run(llm.call(LLMRequest(prompt="x" * 400, max_tokens=500), "chat"))
    with pytest.raises(BudgetExhaustedError):
        run(llm.call(LLMRequest(prompt="x", max_tokens=500), "chat"))
    next_day = DailySpendGuard(config(), tmp_path / "spend.jsonl", clock("2026-12-09T00:01:00"))
    assert next_day.today().spent_usd == 0
    next_day.check(LLMRequest(prompt="x", max_tokens=500))


def test_a_damaged_record_stops_every_call(tmp_path):
    (tmp_path / "spend.jsonl").write_text('{"day": "2026-12-08", "cost_usd": 0.001}\nnot json\n')
    llm, _ = make(tmp_path)
    with pytest.raises(SpendLogError):
        run(llm.call(LLMRequest(prompt="x", max_tokens=10), "chat"))


def test_switched_off_and_too_long_an_answer_are_refused(tmp_path):
    llm, _ = make(tmp_path, enabled=False)
    with pytest.raises(LLMDisabledError):
        run(llm.call(LLMRequest(prompt="x", max_tokens=10), "chat"))
    llm, _ = make(tmp_path)
    with pytest.raises(BudgetExhaustedError, match="max_tokens"):
        run(llm.call(LLMRequest(prompt="x", max_tokens=5000), "chat"))


def test_the_real_config_loads_and_stays_off():
    from pathlib import Path

    from quantforge.config.loader import load_agents_llm_config

    loaded = load_agents_llm_config(Path(__file__).resolve().parents[2] / "config")
    assert loaded.enabled is False and loaded.provider.model == "gpt-5.4-nano"
    assert loaded.budget.max_spend_usd_per_day == pytest.approx(0.17)
