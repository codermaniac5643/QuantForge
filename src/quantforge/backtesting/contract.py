# src/quantforge/backtesting/contract.py
"""
The strategy contract: the machine-readable rules of one approved spec.

It states WHAT the strategy does. Where and when it runs belongs to the
experiment config. Every element cites its source, so nothing is invented:

    spec:<rule_id>      a rule of the approved base spec
    decision:<id>       a backtest decision listed in the contract
    quantforge_added    variants only
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Annotated, Literal, Union
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

_SOURCE = re.compile(r"^(?:spec:[A-Za-z0-9_.]+|decision:[A-Za-z0-9_#.-]+|quantforge_added)$")


def _valid_sources(values: list[str]) -> list[str]:
    bad = [v for v in values if not _SOURCE.match(v)]
    if bad:
        raise ValueError(f"not a source tag: {bad}")
    return values


Sources = Annotated[list[str], Field(min_length=1), AfterValidator(_valid_sources)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Percent(_Strict):
    """A number the paper states as a percentage ("20%" is {"percent": 20})."""

    percent: float


Param = Union[float, Percent]


def param_value(param: Param) -> float:
    return param.percent / 100 if isinstance(param, Percent) else float(param)


class Indicator(_Strict):
    kind: str
    inputs: list[str] = Field(default_factory=list)
    params: dict[str, Param] = Field(default_factory=dict)
    sources: Sources


class Ref(_Strict):
    """A series, optionally its value `lag` bars ago."""

    ref: str
    lag: int = Field(default=0, ge=0)  # negative would look into the future


COMPARISONS = ("gt", "ge", "lt", "le", "cross_above", "cross_below")


class Condition(_Strict):
    """Numbers are not allowed here: a constant is an indicator, so it is traced."""

    op: Literal["gt", "ge", "lt", "le", "cross_above", "cross_below", "and", "or", "not"]
    args: list[Union[str, Ref, "Condition"]]

    @model_validator(mode="after")
    def arguments_fit_operator(self) -> "Condition":
        nested = [isinstance(a, Condition) for a in self.args]
        if self.op in COMPARISONS:
            ok = len(self.args) == 2 and not any(nested)
        elif self.op == "not":
            ok = len(self.args) == 1 and all(nested)
        else:
            ok = len(self.args) >= 2 and all(nested)
        if not ok:
            raise ValueError(f"wrong arguments for operator {self.op!r}")
        return self

    def refs(self) -> list[Ref]:
        found: list[Ref] = []
        for arg in self.args:
            if isinstance(arg, Condition):
                found += arg.refs()
            else:
                found.append(arg if isinstance(arg, Ref) else Ref(ref=arg))
        return found


class SignalRule(_Strict):
    when: Condition
    sources: Sources


class Side(_Strict):
    entry: SignalRule
    exit: SignalRule | None = None  # None: the position leaves only through a stop


class TrailingStop(_Strict):
    kind: Literal["trailing"]
    side: Literal["long", "short"] = "long"
    level: str                                    # series the stop follows
    ratchet: Literal["favourable_only"]
    initial: Literal["level_on_entry_bar"]
    check_against: Literal["previous_bar_stop"]   # never a stop made from today's data
    sources: Sources


class RiskStop(_Strict):
    """
    A fixed stop below the buy price, set so that the position can lose at most
    `risk` of total capital: stop = buy price x (1 - risk / weight when bought).

    `risk` sells on a close below that level. `touch_risk`, if given, is a
    second, lower level that sells during the day as soon as the price touches
    it, or at the open when the price opens below it.
    """

    kind: Literal["capital_at_risk"]
    side: Literal["long", "short"] = "long"   # short: mirrored above the sale price
    risk: Param
    touch_risk: Param | None = None
    sources: Sources

    @model_validator(mode="after")
    def risk_is_a_share_of_capital(self) -> "RiskStop":
        if not 0 < param_value(self.risk) <= 1:
            raise ValueError("risk must be above 0% and at most 100%")
        if self.touch_risk is not None and not param_value(self.risk) < param_value(self.touch_risk) <= 1:
            raise ValueError("touch_risk must be above risk and at most 100%")
        return self


Stop = Annotated[Union[TrailingStop, RiskStop], Field(discriminator="kind")]


class Universe(_Strict):
    assets: list[str] | None = None   # fixed list of asset names
    group: str | None = None          # or a named data group
    count: Param | None = None
    weights_use_available_assets: bool = False
    sources: Sources

    @model_validator(mode="after")
    def one_definition(self) -> "Universe":
        if bool(self.assets) == bool(self.group):
            raise ValueError("give exactly one of 'assets' or 'group'")
        return self


class DataNeed(_Strict):
    fields: list[str] = Field(min_length=1)
    adjustment: Literal["total_return", "price", "excess_return"]
    sources: Sources


class Fill(_Strict):
    mode: Literal["signal_close", "next_open", "next_close"]
    sources: Sources


class Schedule(_Strict):
    evaluate: Literal["every_bar", "month_end", "intraday"]
    rebalance: Literal["every_bar", "month_end", "never"]
    sources: Sources


class Sizing(_Strict):
    kind: str
    volatility: str | None = None   # series used by volatility-based sizing
    params: dict[str, Param] = Field(default_factory=dict)
    sources: Sources


class Limit(_Strict):
    kind: Literal["max_gross_exposure"]
    method: Literal["scale_all"]
    params: dict[str, Param]
    sources: Sources


class Cash(_Strict):
    idle_earns: str | None = None    # rate series name
    borrow_pays: str | None = None
    sources: Sources


class Costs(_Strict):
    model: Literal["none", "percent", "per_share"]
    params: dict[str, Param] = Field(default_factory=dict)
    sources: Sources


# Every answer to an exact tie. None is a default: a case without a tie entry
# stays open until the user chooses.
TIE_CHOICES: dict[str, dict[str, str]] = {
    "entry_exit_equality": {
        "keep_current_state": "Keep what you have: stay in the position, or stay in cash.",
        "enter": "Treat an exact tie as an entry signal.",
        "exit": "Treat an exact tie as an exit signal.",
    },
    "stop_equality": {
        "stay_in_position": "Stay in the trade; exit only when the close goes beyond the stop.",
        "exit": "Exit when the close touches the stop.",
    },
    "risk_stop_equality": {
        "stay_in_position": "Capital-at-risk stop: stay in the trade; exit only when the close goes below it.",
        "exit": "Capital-at-risk stop: exit when the close touches it.",
    },
}


class Tie(_Strict):
    case: Literal["entry_exit_equality", "stop_equality", "risk_stop_equality"]
    rule: str
    sources: Sources

    @model_validator(mode="after")
    def rule_answers_case(self) -> "Tie":
        if self.rule not in TIE_CHOICES[self.case]:
            raise ValueError(f"{self.case} must be one of {sorted(TIE_CHOICES[self.case])}")
        return self


# Calculation conventions a paper may leave open. Like ties, none is a default.
CONVENTION_CHOICES: dict[str, dict[str, str]] = {
    "ema_start": {
        "average_of_first_period": "Start the exponential average from the simple average of its first n bars.",
        "first_value": "Start the exponential average from the very first price.",
    },
    "volatility_divisor": {
        "sample": "Volatility as the sample standard deviation (divide by n-1).",
        "population": "Volatility as the population standard deviation (divide by n).",
    },
}
# the indicator kind that raises each convention
CONVENTION_OF_KIND = {"ema": "ema_start", "stdev": "volatility_divisor"}


class Convention(_Strict):
    case: Literal["ema_start", "volatility_divisor"]
    rule: str
    sources: Sources

    @model_validator(mode="after")
    def rule_answers_case(self) -> "Convention":
        if self.rule not in CONVENTION_CHOICES[self.case]:
            raise ValueError(f"{self.case} must be one of {sorted(CONVENTION_CHOICES[self.case])}")
        return self


class Decision(_Strict):
    id: str
    text: str
    status: Literal["accepted", "proposed"]
    recorded_in: str   # review or contract file, relative to the repository root
    decided_by: str | None = None   # who accepted it; empty while proposed

    @model_validator(mode="after")
    def accepted_has_a_decider(self) -> "Decision":
        if (self.status == "accepted") != bool(self.decided_by):
            raise ValueError(f"decision {self.id}: 'decided_by' is for accepted decisions, and required there")
        return self


class PaperResult(_Strict):
    """A figure the paper reports for this strategy, to compare a run against."""

    metric: Literal["annual_return", "volatility", "sharpe_ratio", "max_drawdown"]
    value: Param                  # a drawdown is given as a positive size
    subject: str                  # exactly as the spec's reported result names it
    source_ref: str
    period_start: str = Field(pattern=r"^\d{4}-\d{2}$")
    period_end: str = Field(pattern=r"^\d{4}-\d{2}$")


class NotUsed(_Strict):
    rule_id: str
    reason: str = Field(min_length=10)


_CLOCK = r"^([01]\d|2[0-3]):[0-5]\d$"


class Session(_Strict):
    """A trading day for an intraday strategy, in 
exchange-local time."""

    open: str = Field(pattern=_CLOCK)
    close: str = Field(pattern=_CLOCK)
    first_decision: str = Field(pattern=_CLOCK)
    decision_minutes: list[Annotated[int, Field(ge=0, le=59)]] = Field(min_length=1)  # of each hour
    flat_at_close: Literal[True]     # positions held overnight are not built
    sources: Sources

    @model_validator(mode="after")
    def times_in_order(self) -> "Session":
        if not self.open < self.first_decision < self.close:
            raise ValueError("need open < first_decision < close")
        return self


class StrategyContract(_Strict):
    contract_schema: Literal[1]
    contract_id: str = Field(pattern=r"^[a-z0-9_]+$")
    contract_version: int = Field(ge=1)
    title: str
    strategy_id: UUID
    paper_id: UUID
    spec_version: int = Field(ge=1)
    spec_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    variant: str = "base"
    bar: Literal["1d", "1mo", "1min"]
    session: Session | None = None   # needed for, and only for, 1min bars

    universe: Universe
    data: DataNeed
    indicators: dict[str, Indicator] = Field(default_factory=dict)
    long: Side | None = None
    short: Side | None = None
    stops: list[Stop] = Field(default_factory=list)
    fill: Fill
    schedule: Schedule
    sizing: Sizing
    limits: list[Limit] = Field(default_factory=list)
    cash: Cash
    costs: Costs
    ties: list[Tie] = Field(default_factory=list)
    conventions: list[Convention] = Field(default_factory=list)
    decisions: list[Decision] = Field(default_factory=list)
    not_used: list[NotUsed] = Field(default_factory=list)
    paper_results: list[PaperResult] = Field(default_factory=list)

    @model_validator(mode="after")
    def trades_something(self) -> "StrategyContract":
        kinds = [(s.kind, s.side) for s in self.stops]
        if len(set(kinds)) != len(kinds):
            raise ValueError("one stop of each kind per side")
        if (self.bar == "1min") != (self.session is not None):
            raise ValueError("a session is needed for, and only for, 1min bars")
        if self.long is None and self.short is None:
            raise ValueError("a contract needs a long side, a short side, or both")
        return self


def load_contract(path: Path) -> StrategyContract:
    return StrategyContract.model_validate(json.loads(path.read_text(encoding="utf-8")))
