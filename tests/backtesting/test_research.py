"""Testing protocol: locked final period, trial log, trust figures. No network, no LLM."""

import json
import math
from datetime import date
from statistics import NormalDist

import numpy as np
import pandas as pd
import pytest

from quantforge.backtesting import research
from quantforge.backtesting.costs import CostModel
from quantforge.backtesting.data.store import DatasetInfo, write_dataset

BLOCK = {
    "ledger": "log/trials.jsonl", "freezes": "log/freezes.jsonl",
    "protocols": {"p": {
        "currencies": ["INR"], "design": ["2010-01-01", "2018-12-31"],
        "validation": ["2019-01-01", "2022-12-31"], "final": ["2023-01-01", "2026-12-31"],
        "benchmark": {"dataset": "bench_x", "series": "idx", "note": "price index"},
        "max_drawdown_limit": 35, "bootstrap": {"samples": 200, "block_days": 5, "seed": 1}}},
}
CONTRACT = {"contract_id": "c", "strategy_id": "s", "variant": "base", "title": "T"}
COSTS = {"model": "none", "params": {}}


@pytest.fixture
def app(tmp_path):
    path = tmp_path / "app.json"
    path.write_text(json.dumps({"research": BLOCK}))
    return path


def config(**changes):
    return {"experiment_id": "e", "start": "2012-01-01", "end": "2022-12-31", "currency": "INR",
            "cost_profile": "x", "starting_capital": 100, **changes}


def metrics(sharpe=1.0):
    return {"main": "m", "cases": {"m": {"annual_return": 0.1, "max_drawdown": 0.2, "sharpe_ratio": sharpe}}}


def trial(tmp_path, app, cfg, run_id="r1", fingerprint="f1"):
    research.record_trial(tmp_path, app, contract=CONTRACT, config=cfg, costs=COSTS, run_id=run_id,
                          fingerprint=fingerprint, metrics=metrics(), periods_per_year=252)


def test_design_and_validation_run_freely(tmp_path, app):
    research.guard(tmp_path, app, CONTRACT, config(), COSTS)


@pytest.mark.parametrize("end", ["2023-01-01", "2030-06-30"])
def test_the_final_period_is_locked_until_frozen_and_runs_once(tmp_path, app, end):
    late = config(end=end)
    with pytest.raises(research.ResearchError, match="final test period"):
        research.guard(tmp_path, app, CONTRACT, late, COSTS)
    research.freeze(tmp_path, app, CONTRACT, config(experiment_id="other"), COSTS, "me")
    research.guard(tmp_path, app, CONTRACT, late, COSTS)          # dates and name may differ
    for changed in ((CONTRACT | {"title": "U"}, late, COSTS),
                    (CONTRACT, late | {"starting_capital": 5}, COSTS),
                    (CONTRACT, late, {"model": "percent", "params": {"rate": 0.1}})):
        with pytest.raises(research.ResearchError, match="freeze"):
            research.guard(tmp_path, app, *changed)
    trial(tmp_path, app, late)
    with pytest.raises(research.ResearchError, match="already run"):
        research.guard(tmp_path, app, CONTRACT, late, COSTS)


def test_a_strategy_that_has_seen_the_final_period_cannot_be_frozen(tmp_path, app):
    trial(tmp_path, app, config(end="2024-01-01"))
    with pytest.raises(research.ResearchError, match="already seen"):
        research.freeze(tmp_path, app, CONTRACT, config(), COSTS, "me")


def test_other_currencies_are_not_locked(tmp_path, app):
    research.guard(tmp_path, app, CONTRACT, config(end="2026-01-01", currency="USD"), COSTS)


def test_each_run_is_logged_once_with_its_periods(tmp_path, app):
    trial(tmp_path, app, config())
    trial(tmp_path, app, config())
    trial(tmp_path, app, config(end="2018-06-30"), "r2", "f2")
    lines = research.read_lines(tmp_path / "log/trials.jsonl")
    assert [t["periods"] for t in lines] == [["design", "validation"], ["design"]]
    assert lines[0]["sharpe_per_period"] == pytest.approx(1 / math.sqrt(252))
    (tmp_path / "log/trials.jsonl").write_text("{broken\n")
    with pytest.raises(research.ResearchError, match="damaged"):
        research.read_lines(tmp_path / "log/trials.jsonl")


def test_deflated_sharpe_falls_as_more_things_are_tried():
    returns = np.random.default_rng(0).normal(0.001, 0.01, 500)
    alone = research.deflated_sharpe(returns, [0.1])
    sharpe = returns.mean() / returns.std(ddof=1)
    centred = (returns - returns.mean()) / returns.std()
    variance = 1 - (centred ** 3).mean() * sharpe + ((centred ** 4).mean() - 1) / 4 * sharpe ** 2
    assert alone["probability"] == pytest.approx(NormalDist().cdf(sharpe * math.sqrt(499) / math.sqrt(variance)))
    few = research.deflated_sharpe(returns, [0.0, 0.1])
    many = research.deflated_sharpe(returns, [0.0, 0.1] * 20)
    assert alone["probability"] > few["probability"] > many["probability"]
    assert research.deflated_sharpe(np.zeros(10), [])["probability"] is None


def test_bootstrap_is_repeatable_and_ordered():
    returns = np.random.default_rng(2).normal(0.0005, 0.01, 300)
    settings = research.Bootstrap(samples=200, block_days=10, seed=3)
    first = research.bootstrap(returns, settings, 252)
    assert first == research.bootstrap(returns, settings, 252)
    for values in first.values():
        assert values == sorted(values)
    steady = research.bootstrap(np.full(252, 0.001), settings, 252)
    assert steady["annual_return"] == pytest.approx([1.001 ** 252 - 1] * 3)
    assert steady["max_drawdown"] == [0, 0, 0]


def test_a_flat_fee_is_charged_on_sales_only():
    model = CostModel(model="percent_plus_sell_fee", params={"rate": 0.001, "sell_fee": 15.0})
    charged = model.charge(np.array([10.0, -10.0, 0.0]), np.array([100.0, 100.0, np.nan]))
    assert list(charged) == pytest.approx([1.0, 16.0, 0.0])


def test_evaluation_compares_with_the_benchmark_and_applies_the_pass_marks(tmp_path, app):
    dates = pd.bdate_range("2018-06-01", "2019-06-28")
    index = pd.DatetimeIndex(dates, name="date")
    write_dataset(tmp_path / "data", "bench_x",
                  DatasetInfo(source="test data", url="none", description="test", frequency="1d",
                              kind="levels", adjustment="price", survivorship="not_applicable"),
                  pd.DataFrame({"idx": np.linspace(100, 110, len(index))}, index=index), b"x", "2026-01-01")
    folder = tmp_path / "run1"
    folder.mkdir()
    curve = 100 * np.cumprod(1 + np.random.default_rng(4).normal(0.002, 0.005, len(index)))
    pd.DataFrame({"date": index, "equity": curve, "case": "m"}).to_parquet(folder / "equity.parquet")
    convention = {"sampling": "daily", "periods_per_year": 252, "sharpe": "mean_over_volatility",
                  "source": "test convention"}
    (folder / "config.json").write_text(json.dumps(
        {"config": config(start="2018-06-01", end="2019-06-28"), "settings": {"metric_convention": convention}}))
    (folder / "metrics.json").write_text(json.dumps(metrics()))
    (folder / "contract.json").write_text(json.dumps(CONTRACT))
    text = research.evaluate(tmp_path, app, folder, tmp_path / "data")
    assert "Yearly return above the benchmark: PASS" in text
    assert "Worst drawdown within 35%: PASS" in text
    assert "design (2018-06-01" in text and "validation (2019-01-01" in text and "| final" not in text
    assert (folder / "evaluation.md").read_text() == text
    scored = research.score(app, folder, tmp_path / "data", curve_points=50)
    assert scored["passed"] >= 2 and scored["out_of"] == 4 and scored["case"] == "m"
    assert [m["mark"] for m in scored["marks"]][:2] == ["Worst drawdown within 35%", "Yearly return above the benchmark"]
    shown = {None: "not computed", True: "PASS", False: "FAIL"}
    assert all(f"{m['mark']}: {shown[m['passed']]}" in text for m in scored["marks"])
    assert scored["final_capital"] == pytest.approx(curve[-1])
    assert scored["curve"]["strategy"][-1] == pytest.approx(curve[-1], abs=0.01)
    assert len(scored["curve"]["dates"]) == len(scored["curve"]["benchmark"]) < 2 * 50 + 2


def test_periods_may_not_overlap():
    bad = json.loads(json.dumps(BLOCK))
    bad["protocols"]["p"]["validation"] = ["2018-01-01", "2022-12-31"]
    with pytest.raises(ValueError, match="overlap"):
        research.Research.model_validate(bad)
