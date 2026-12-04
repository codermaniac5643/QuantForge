# src/quantforge/backtesting/costs.py
"""
Trading cost models: none, a percentage of traded value (with or without a flat
fee on each sale), or per share.

Rates are never built in. The paper's own assumption comes from the contract;
every other rate comes from a named profile that states where it came from.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from quantforge.backtesting.contract import Costs, param_value

# model -> the parameters it needs, all of them
COST_PARAMS: dict[str, tuple[str, ...]] = {
    "none": (),
    "percent": ("rate",),                                      # of traded value
    "per_share": ("per_share", "minimum", "sell_multiplier"),  # per order
    "percent_plus_sell_fee": ("rate", "sell_fee"),             # fee per sell order, in money
}


class CostModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    model: Literal["none", "percent", "per_share", "percent_plus_sell_fee"]
    params: dict[str, float] = Field(default_factory=dict)

    @model_validator(mode="after")
    def parameters_match_model(self) -> "CostModel":
        needed = COST_PARAMS[self.model]
        if set(self.params) != set(needed):
            raise ValueError(f"cost model {self.model!r} takes exactly {list(needed)}")
        if any(v < 0 for v in self.params.values()):
            raise ValueError("cost parameters cannot be negative")
        return self

    def charge(self, units: np.ndarray, price: np.ndarray) -> np.ndarray:
        """Cost of each order. `units` is signed (negative sells); 0 means no order."""
        traded = units != 0
        if self.model == "none" or not traded.any():
            return np.zeros(len(units))
        size = np.abs(units)
        if self.model in ("percent", "percent_plus_sell_fee"):
            cost = np.where(traded, size * np.where(traded, price, 0.0) * self.params["rate"], 0.0)
            if self.model == "percent_plus_sell_fee":
                cost = cost + np.where(units < 0, self.params["sell_fee"], 0.0)
            return cost
        commission = np.maximum(size * self.params["per_share"], self.params["minimum"])
        commission = np.where(units < 0, commission * self.params["sell_multiplier"], commission)
        return np.where(traded, commission, 0.0)


class CostProfile(CostModel):
    source: str = Field(min_length=10)   # where the rates came from


def cost_model_from_contract(costs: Costs) -> CostModel:
    """The paper's own assumption."""
    return CostModel(model=costs.model, params={k: param_value(v) for k, v in costs.params.items()})


def load_cost_profile(config_path: Path, name: str) -> CostProfile:
    profiles = json.loads(config_path.read_text(encoding="utf-8")).get("cost_profiles", {})
    if name not in profiles:
        known = ", ".join(sorted(profiles)) or "none yet"
        raise ValueError(f"no cost profile named {name!r} in {config_path} (defined: {known})")
    return CostProfile.model_validate(profiles[name])
