# src/quantforge/backtesting/experiment.py
"""
Experiment config: where and when a contract runs, and the run fingerprint.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from quantforge.backtesting.contract import StrategyContract


class ExperimentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    experiment_id: str = Field(pattern=r"^[a-z0-9_]+$")
    contract_id: str
    datasets: dict[str, str] = Field(min_length=1)   # asset or series name -> data set id
    start: date
    end: date
    starting_capital: float = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    fill_mode: Literal["signal_close", "next_open", "next_close"] | None = None  # None: contract timing
    # The user's choice on every run: no default. Each report shows this beside
    # the paper's own cost assumption, so neither figure appears alone.
    cost_profile: str = Field(pattern=r"^[a-z0-9_]+$")
    metric_convention: str
    # Also the user's choice: see capabilities.py.
    missing_bars: Literal["skip", "restart"]
    # And what happens to a position whose price disappears: see engine.py.
    held_without_price: Literal["hold", "close_at_last_price"]
    # Needed only when a trailing stop meets a delayed fill: see strategy.py.
    stop_start: Literal["signal_bar", "fill_bar"] | None = None
    # Needed only when cash uses an annual rate: how a year's rate becomes one bar's.
    rate_conversion: Literal["simple", "compound"] | None = None
    # Is this the data the paper used, or a stand-in? A stand-in is never
    # judged against the paper's figures.
    data_fidelity: Literal["paper_source", "proxy"]
    # Data sets of daily open and low prices: needed by stops that sell on touch.
    open_data: str | None = None
    low_data: str | None = None

    @field_validator("cost_profile")
    @classmethod
    def a_cost_profile_of_its_own(cls, value: str) -> str:
        if value in ("as_paper", "none"):
            raise ValueError(
                "name a cost profile; the paper's own assumption is always reported beside it")
        return value

    @model_validator(mode="after")
    def dates_in_order(self) -> "ExperimentConfig":
        if self.start >= self.end:
            raise ValueError("start must be before end")
        return self


@dataclass(frozen=True)
class BacktestPaths:
    contracts_dir: Path
    results_dir: Path
    data_dir: Path


def load_backtest_paths(config_path: Path) -> BacktestPaths:
    data = json.loads(config_path.read_text(encoding="utf-8"))["paths"]
    return BacktestPaths(**{k: Path(data[k]) for k in ("contracts_dir", "results_dir", "data_dir")})


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def run_fingerprint(
    contract: StrategyContract, config: ExperimentConfig,
    data_hashes: dict[str, str], engine_version: str, settings: dict | None = None,
) -> str:
    """Same fingerprint must mean identical results."""
    used = set(config.datasets.values()) | {d for d in (config.open_data, config.low_data) if d}
    unhashed = sorted(used - set(data_hashes))
    if unhashed:
        raise ValueError(f"no data hash for: {', '.join(unhashed)}")
    body = {
        "contract": contract.model_dump(mode="json"),
        "config": config.model_dump(mode="json"),
        "data": {d: data_hashes[d] for d in sorted(used)},
        "engine": engine_version,
        "settings": settings or {},   # what the named profiles and conventions held
    }
    return hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()


def create_run_folder(
    results_dir: Path, run_id: str, contract: StrategyContract,
    config: ExperimentConfig, fingerprint: str, settings: dict | None = None,
) -> Path:
    """Create results_dir/<run_id> holding the exact inputs. Never overwrites."""
    folder = results_dir / run_id
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "contract.json").write_text(
        json.dumps(contract.model_dump(mode="json"), indent=2), encoding="utf-8")
    (folder / "config.json").write_text(
        json.dumps({"fingerprint": fingerprint, "config": config.model_dump(mode="json"),
                    "settings": settings or {}}, indent=2),
        encoding="utf-8")
    return folder
