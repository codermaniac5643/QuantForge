# src/quantforge/charts/settings.py
"""config/charts.json, validated."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _Block(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Universe(_Block):
    top_traded: int = Field(gt=0)          # the N most traded shares at each review month-end
    window_months: int = Field(gt=0)
    review_months: list[int]
    include_fno: bool

    @field_validator("review_months")
    @classmethod
    def _months(cls, value: list[int]) -> list[int]:
        if not value or any(m < 1 or m > 12 for m in value):
            raise ValueError("months must be 1 to 12")
        return value


class Benchmark(_Block):
    name: str
    instrument_key: str
    start: str
    years_per_request: int = Field(gt=0)
    overlap_days: int = Field(ge=1)
    overlap_tolerance: float = Field(gt=0)
    url_template: str
    timeout_seconds: float = Field(gt=0)
    max_bytes: int = Field(gt=0)

    @field_validator("url_template")
    @classmethod
    def _https(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("must be an https address")
        return value


class ChartSettings(_Block):
    folder: str
    universe: Universe
    row_group_rows: int = Field(gt=0)
    benchmark: Benchmark
    default_symbol: str


def load_chart_settings(config_dir: Path) -> ChartSettings:
    return ChartSettings.model_validate(json.loads((config_dir / "charts.json").read_text(encoding="utf-8")))
