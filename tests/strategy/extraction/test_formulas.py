# tests/strategy/extraction/test_formulas.py

import json
from unittest.mock import AsyncMock, MagicMock

import fitz
import pytest

from quantforge.llm.budget import BudgetExhaustedError
from quantforge.llm.provider import LLMRequest, LLMResponse
from quantforge.llm.providers.openai import OpenAIProvider
from quantforge.strategy.extraction.formulas import (
    attach_formulas,
    check_against_page_readings,
    transcribe_formulas,
)

FORMULA = {"page": 2, "label": "1", "formula": "σ_t^2 = 261 Σ r_{t−1−i}^2",
           "defines": "ex ante variance", "context": "variance is calculated as follows",
           "parameters": [{"name": "center of mass", "value": "60 days"}]}


@pytest.fixture
def pdf(tmp_path):
    doc = fitz.open()
    for _ in range(4):
        doc.new_page()
    path = tmp_path / "p.pdf"
    doc.save(path)
    return path


def manager(*replies):
    m = MagicMock()
    m.call = AsyncMock(side_effect=[
        r if isinstance(r, Exception) else LLMResponse(json.dumps(r), "m", 10, 5, 15)
        for r in replies])
    return m


def run(pdf, bm, pages, **kw):
    options = dict(model="vision", max_pages=12, pages_per_call=2, dpi=40, max_tokens=100)
    return transcribe_formulas(pdf, pages, bm, **{**options, **kw})


async def test_pages_are_sent_as_images_in_batches(pdf):
    bm = manager({"formulas": [FORMULA]}, {"formulas": []})
    result = await run(pdf, bm, {1, 2, 3})
    first = bm.call.await_args_list[0].kwargs["request"]
    assert len(first.images) == 2 and first.images[0].startswith(b"\x89PNG")
    assert first.model == "vision"
    assert result.pages_read == [1, 2, 3] and result.formulas == [FORMULA]
    assert result.input_tokens == 20


async def test_failed_and_capped_pages_are_reported(pdf):
    bm = manager(ValueError("boom"))
    result = await run(pdf, bm, {1, 2, 3}, max_pages=2)
    assert result.pages_skipped == [1, 2, 3] and result.error == "boom"


async def test_budget_exhaustion_stops(pdf):
    bm = manager(BudgetExhaustedError("no money"))
    result = await run(pdf, bm, {1, 2, 3, 4})
    assert bm.call.await_count == 1 and result.pages_skipped == [1, 2, 3, 4]


async def test_formulas_for_pages_not_sent_are_ignored(pdf):
    result = await run(pdf, manager({"formulas": [{**FORMULA, "page": 9}]}), {2})
    assert result.formulas == []


def test_attached_to_the_matching_section_on_that_page():
    sections = [
        {"heading": "A", "content": "[page 2]\nunrelated prose about data"},
        {"heading": "B", "content": "[page 2]\nthe variance is calculated as follows"},
    ]
    out = attach_formulas(sections, [FORMULA])
    assert "60 days" in out[1]["content"] and "Formula read" not in out[0]["content"]
    assert "Formula read" not in sections[1]["content"]


def test_rules_are_checked_against_transcriptions():
    other = {**FORMULA, "formula": "x = y + z", "page": 3}
    matched, unused = check_against_page_readings(
        [{"rule_id": "v", "formula": FORMULA["formula"]}], [FORMULA, other])
    assert matched == ["v"]
    assert unused == ["p.3: x = y + z"]


async def test_openai_payload_carries_images_and_model_override():
    provider = OpenAIProvider(model="default")
    reply = MagicMock()
    reply.json.return_value = {"choices": [{"message": {"content": "ok"}}], "usage": {}}
    client = MagicMock(is_closed=False)
    client.post = AsyncMock(return_value=reply)
    provider._client = client
    await provider.complete(LLMRequest(prompt="p", images=[b"abc"], model="vision"))
    payload = client.post.await_args.kwargs["json"]
    assert payload["model"] == "vision"
    assert payload["messages"][0]["content"][1]["image_url"]["url"].endswith("YWJj")


def test_formula_without_a_page_tagged_section_is_kept():
    out = attach_formulas([{"heading": "A", "content": "no page tags"}], [FORMULA])
    assert out[-1]["heading"] == "Formulas on page 2" and "60 days" in out[-1]["content"]


def test_scattered_formula_takes_the_matching_page_reading_only():
    from quantforge.strategy.extraction.formulas import apply_page_readings

    readings = [{"page": 6, "formula": "Stop_t = ATH_t × (1 − ATR_t / Close_t)^10"}]
    scattered = {"rule_id": "a", "source_ref": "p.6",
                 "formula": "Stopt = ATHt ×\n1 −ATRt\nCloset\n10"}
    longer = {"rule_id": "b", "source_ref": "p.6",
              "formula": "Stop Losst = max\nStop Losst−1 , ATHt ×\n1 −ATRt\nCloset\n10"}
    elsewhere = {**scattered, "rule_id": "c", "source_ref": "p.30",
                 "formula": "Stopt = ATHt ×\n1 −ATRt\nCloset\n10"}
    assert apply_page_readings([scattered, longer, elsewhere], readings) == ["a"]
    assert scattered["formula"] == readings[0]["formula"] and "text layer" in scattered["notes"]
