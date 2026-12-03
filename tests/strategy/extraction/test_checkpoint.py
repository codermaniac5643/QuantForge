# tests/strategy/extraction/test_checkpoint.py

import json
import os
from dataclasses import dataclass
from pathlib import Path

import pytest

from quantforge.strategy.extraction.checkpoint import (
    CHECKPOINT_SCHEMA_VERSION,
    ExtractionCheckpoint,
)


@dataclass
class FakeRouterResult:
    routing_map: dict
    not_found: list


@dataclass
class FakeExtractionResult:
    all_pillars: dict
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cost_usd: float = 0.0


@pytest.fixture
def ckpt(tmp_path, monkeypatch):
    monkeypatch.setenv("QUANTFORGE_CHECKPOINT_DIR", str(tmp_path))
    return ExtractionCheckpoint("paper-abc")


def test_roundtrip(ckpt):
    routing = FakeRouterResult(routing_map={"entry_signal": [3]}, not_found=[])
    extraction = FakeExtractionResult(
        all_pillars={"entry_signal": {"present": True, "rules": []}},
        total_input_tokens=100,
        total_output_tokens=200,
        total_cost_usd=0.01,
    )
    ckpt.save_stage1(routing, sections_used=[3, 4], filtered_indices=[5, 6],
                     model_name="gpt-4o-mini", prompt_version="v9")
    ckpt.save_stage2(extraction, input_tokens=100, output_tokens=200, cost_usd=0.01)

    assert ckpt.load_stage1()["routing_map"] == {"entry_signal": [3]}
    assert ckpt.load_stage2()["total_input_tokens"] == 100

    manifest = ckpt.load_manifest()
    assert manifest.schema_version == CHECKPOINT_SCHEMA_VERSION
    assert manifest.stage1_complete and manifest.stage2_complete
    assert manifest.total_cost_usd == 0.01


def test_can_resume_true(ckpt):
    routing = FakeRouterResult(routing_map={}, not_found=[])
    extraction = FakeExtractionResult(all_pillars={})
    ckpt.save_stage1(routing, [3], [5], "gpt-4o-mini", "v9")
    ckpt.save_stage2(extraction)
    assert ckpt.can_resume([3], [5], "gpt-4o-mini", "v9")


def test_can_resume_false_when_prompt_version_changes(ckpt):
    routing = FakeRouterResult(routing_map={}, not_found=[])
    extraction = FakeExtractionResult(all_pillars={})
    ckpt.save_stage1(routing, [3], [5], "gpt-4o-mini", "v9")
    ckpt.save_stage2(extraction)
    assert not ckpt.can_resume([3], [5], "gpt-4o-mini", "v10")


def test_can_resume_false_when_sections_change(ckpt):
    routing = FakeRouterResult(routing_map={}, not_found=[])
    extraction = FakeExtractionResult(all_pillars={})
    ckpt.save_stage1(routing, [3], [5], "gpt-4o-mini", "v9")
    ckpt.save_stage2(extraction)
    assert not ckpt.can_resume([3, 4], [5], "gpt-4o-mini", "v9")


def test_clear(ckpt):
    routing = FakeRouterResult(routing_map={}, not_found=[])
    extraction = FakeExtractionResult(all_pillars={})
    ckpt.save_stage1(routing, [3], [5], "m", "v9")
    ckpt.save_stage2(extraction)
    ckpt.clear()
    assert not ckpt.exists()
    assert not ckpt.stage1_path.exists()
    assert not ckpt.stage2_path.exists()


def test_to_jsonable_handles_sets_and_enums(ckpt):
    from enum import Enum
    from uuid import UUID

    class E(Enum):
        A = "a"

    @dataclass
    class Weird:
        s: set
        e: E
        u: UUID

    import uuid
    w = Weird(s={1, 2}, e=E.A, u=uuid.UUID(int=1))
    # Should not raise
    ckpt.save_stage1(w, [], [], None, None)
    loaded = ckpt.load_stage1()
    assert loaded["s"] == [1, 2]
    assert loaded["e"] == "a"