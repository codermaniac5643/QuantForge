"""Metrics, paper comparison and a whole run (Milestone 24)."""

import json

import numpy as np
import pandas as pd
import pytest
from click.testing import CliRunner

from quantforge.backtesting.assemble import per_bar_rate
from quantforge.backtesting.checker import check_contract, spec_hash
from quantforge.backtesting.contract import StrategyContract
from quantforge.backtesting.costs import CostModel
from quantforge.backtesting.data.store import (
    Dataset, DatasetError, DatasetInfo, Manifest, write_dataset,
)
from quantforge.backtesting.engine import Market, Order, simulate
from quantforge.backtesting.experiment import BacktestPaths, ExperimentConfig
from quantforge.backtesting.metrics import Convention, performance, round_trips, sampled
from quantforge.backtesting.report import compare
from quantforge.backtesting.runner import RunError, run_backtest
from tests.backtesting.test_strategy import contract

DAILY = Convention(sampling="daily", periods_per_year=3, sharpe="mean_over_volatility",
                   source="a hand-made convention", tolerance={"annual_return": 1.0})


def series(values, freq="D", start="2020-01-01"):
    return pd.Series(values, dtype=float, index=pd.date_range(start, periods=len(values), freq=freq, name="date"))


def test_figures_match_hand_calculation():
    result = performance(series([1000, 1100, 990, 1089]), 1000, DAILY, None)
    # returns +10%, -10%, +10% and three periods make a year
    assert result["annual_return"] == pytest.approx(0.089)
    assert result["volatility"] == pytest.approx(0.2)
    assert result["sharpe_ratio"] == pytest.approx(0.5)
    assert result["max_drawdown"] == pytest.approx(0.1)


def test_a_cost_on_the_first_bar_counts_and_excess_sharpe_subtracts_cash():
    equity = series([990, 1100, 990, 1089])
    cash = series([0.0, 0.01, 0.01, 0.01])
    convention = DAILY.model_copy(update={"sharpe": "excess_return_over_volatility"})
    result = performance(equity, 1000, convention, cash)
    assert result["annual_return"] == pytest.approx(0.089)      # measured from the 1000 put in
    cash_return = 1.01 ** 3 - 1
    assert result["sharpe_ratio"] == pytest.approx((0.089 - cash_return) / result["volatility"])
    assert performance(equity, 1000, convention, None)["sharpe_ratio"] is None


def test_monthly_sampling_takes_finished_month_ends():
    daily = pd.Series(range(1, 76), index=pd.date_range("2020-01-01", periods=75), dtype=float)
    assert list(sampled(daily, 100.0, "monthly")) == [100, 31, 60]     # 15 March is unfinished


def test_one_line_per_position_with_resizing_inside_it():
    close = pd.DataFrame({"a": [100.0, 200, 150, 150, 150]}, index=pd.date_range("2020-01-01", periods=5))
    wanted = {0: 0.5, 1: 0.5, 2: 0.0, 3: 0.2}
    result = simulate(Market(close), lambda v: Order(np.array([wanted[v.bar]])) if v.bar in wanted else None,
                      fill_mode="signal_close", costs=CostModel(model="none"), starting_capital=1000,
                      held_without_price="hold")
    trips = round_trips(result)
    assert list(trips.open) == [False, True]
    done = trips.iloc[0]
    # bought 5 at 100, sold 1.25 at 200, sold the remaining 3.75 at 150
    assert done.profit == pytest.approx(1.25 * 200 + 3.75 * 150 - 500)
    assert done.price_move == pytest.approx(0.5) and done.bars_held == 2
    assert trips.iloc[1].exit_reason == "still open"


def rate_set(**changes):
    info = dict(source="s", url="u", description="d", frequency="1mo", kind="rate", rate_basis="annual",
                survivorship="not_applicable", dataset_id="r", downloaded_at="x", raw_sha256="x",
                data_sha256="x", columns=["bill"], rows=2, start="x", end="x")
    frame = pd.DataFrame({"bill": [0.0365, 0.073]},
                         index=pd.DatetimeIndex(["2020-01-01", "2020-02-01"], name="date"))
    return Dataset(Manifest(**{**info, **changes}), frame)


def test_annual_cash_rate_needs_the_users_conversion():
    dates = pd.DatetimeIndex(["2020-01-30", "2020-01-31", "2020-02-10", "2020-03-02"])
    with pytest.raises(DatasetError, match="rate_conversion"):
        per_bar_rate(rate_set(), "bill", dates, "1d", None)
    simple = per_bar_rate(rate_set(), "bill", dates, "1d", "simple")
    assert simple.tolist()[:3] == pytest.approx([0.0, 0.0001, 0.002])
    assert np.isnan(simple.iloc[3])                       # no rate for March: not invented
    compound = per_bar_rate(rate_set(), "bill", dates, "1d", "compound")
    assert compound.iloc[2] == pytest.approx(1.073 ** (10 / 365) - 1)


def world(tmp_path, results="results", **config_changes):
    """A repository in miniature: contract, spec, data and settings."""
    c = contract(indicators={"floor": {"kind": "sma", "inputs": ["close"], "params": {"period": 3}}}, ties={})
    ids = {"strategy_id": "11111111-1111-1111-1111-111111111111",
           "paper_id": "22222222-2222-2222-2222-222222222222"}
    spec = {**ids, "version": 1, "variant": "base",
            "pillars": {"entry_signal": {"rules": [
                {"rule_id": "r", "description": "3-bar average; 20% of capital."}]}},
            "reported_results": [{"metric": "cagr", "value": "7.5%", "subject": "timing", "source_ref": "p.1"}]}
    data = c.model_dump(mode="json", exclude_none=True) | ids
    data["spec_sha256"] = spec_hash(spec)
    data["ties"] = [{"case": "entry_exit_equality", "rule": "keep_current_state", "sources": ["spec:r"]}]
    data["paper_results"] = [{"metric": "annual_return", "value": {"percent": 7.5}, "subject": "timing",
                              "source_ref": "p.1", "period_start": "2020-01", "period_end": "2020-12"}]
    c = StrategyContract.model_validate(data)

    store = tmp_path / "data"
    if not (store / "px").exists():
        rng = np.random.default_rng(5)
        prices = pd.DataFrame({"a": 100 * np.cumprod(1 + rng.normal(0.001, 0.02, 366))},
                              index=pd.date_range("2020-01-01", periods=366, name="date"))
        write_dataset(store, "px", DatasetInfo(source="s", url="u", description="d", frequency="1d",
                      kind="levels", adjustment="total_return", survivorship="biased"), prices, b"r", "x")
    app = tmp_path / "backtest.json"
    app.write_text(json.dumps({
        "paths": {"contracts_dir": str(tmp_path), "results_dir": str(tmp_path / results),
                  "data_dir": str(store)},
        "checks": {"stale_run_bars": 10, "large_move": 0.5, "max_calendar_gap_days": 10},
        "metric_conventions": {"m": {"sampling": "daily", "periods_per_year": 365,
                                     "sharpe": "mean_over_volatility", "source": "test convention",
                                     "tolerance": {"annual_return": 1000.0}}},
        "cost_profiles": {"mine": {"model": "percent", "params": {"rate": 0.002},
                                   "source": "made up for a test"}}}))
    settings = dict(experiment_id="e", contract_id=c.contract_id, datasets={"a": "px"}, start="2020-01-01",
                    end="2020-12-31", starting_capital=10000, currency="USD", cost_profile="mine",
                    metric_convention="m", missing_bars="skip", held_without_price="hold",
                    data_fidelity="paper_source")
    config = ExperimentConfig(**{**settings, **config_changes})
    paths = BacktestPaths(tmp_path, tmp_path / results, store)
    return c, config, dict(spec=spec, spec_status="approved", repo_root=tmp_path, paths=paths, app_config=app)


def test_a_run_writes_both_cost_cases_both_timings_and_a_report(tmp_path):
    c, config, world_ = world(tmp_path)
    outcome = run_backtest(c, config, **world_)
    cases = outcome.metrics["cases"]
    assert set(cases) == {f"{m}/{k}" for m in ("signal_close", "next_close") for k in ("paper", "chosen")}
    assert cases["signal_close/paper"]["costs_paid"] == 0 < cases["signal_close/chosen"]["costs_paid"]
    assert cases["signal_close/chosen"]["final_equity"] < cases["signal_close/paper"]["final_equity"]
    assert outcome.metrics["comparison"][0]["verdict"] == "PASS"
    assert outcome.metrics["comparison"][0]["backtest"] == cases["signal_close/paper"]["annual_return"]
    report = (outcome.folder / "report.md").read_text()
    for text in ("SURVIVORSHIP_BIASED", "OPTIMISTIC TIMING", "made up for a test", "Fingerprint"):
        assert text in report
    assert {p.name for p in outcome.folder.iterdir()} == {
        "contract.json", "config.json", "equity.parquet", "trades.parquet", "round_trips.parquet",
        "positions.parquet", "diagnostics.parquet", "exposure.parquet", "metrics.json", "report.md"}
    with pytest.raises(RunError, match="already exists"):
        run_backtest(c, config, **world_)


def test_the_same_run_twice_writes_identical_files(tmp_path):
    runs = []
    for folder in ("one", "two"):
        c, config, world_ = world(tmp_path, folder)
        runs.append(run_backtest(c, config, **world_))
    first, second = runs
    assert second.run_id == first.run_id
    for path in first.folder.iterdir():
        assert path.read_bytes() == (second.folder / path.name).read_bytes(), path.name


def test_a_changed_cost_rate_is_a_different_run(tmp_path):
    c, config, world_ = world(tmp_path)
    first = run_backtest(c, config, **world_)
    app = world_["app_config"]
    app.write_text(app.read_text().replace("0.002", "0.003"))
    assert run_backtest(c, config, **world_).fingerprint != first.fingerprint


@pytest.mark.parametrize("changes, reason", [
    ({"data_fidelity": "proxy"}, "stand-in data"),
    ({"end": "2020-10-31"}, "paper covers"),
    ({"fill_mode": "next_close"}, "fill timing"),
])
def test_what_is_not_the_papers_test_is_not_judged(tmp_path, changes, reason):
    c, config, world_ = world(tmp_path, **changes)
    outcome = run_backtest(c, config, **world_)
    assert reason in outcome.metrics["comparison"][0]["verdict"]


def test_outside_the_tolerance_fails_and_a_variant_is_never_judged(tmp_path):
    c, config, _ = world(tmp_path)
    strict = DAILY.model_copy(update={"tolerance": {"annual_return": 1.0}})
    judge = lambda contract_, value: compare(contract_, config, strict, {"annual_return": value},
                                             "2020-01", "2020-12")[0]["verdict"]
    assert judge(c, 0.0849) == "PASS" and judge(c, 0.0851) == "FAIL"
    assert "variant" in judge(c.model_copy(update={"variant": "default_risk"}), 0.075)


def test_a_run_needs_a_ready_contract_an_approved_spec_and_known_settings(tmp_path):
    c, config, world_ = world(tmp_path)
    with pytest.raises(RunError, match="INVALID"):
        run_backtest(c, config, **{**world_, "spec_status": "superseded"})
    with pytest.raises(RunError, match="REQUIRES_CLARIFICATION"):
        run_backtest(c.model_copy(update={"ties": []}), config, **world_)
    with pytest.raises(ValueError, match="no cost profile"):
        run_backtest(c, config.model_copy(update={"cost_profile": "other"}), **world_)
    with pytest.raises(RunError, match="metric convention"):
        run_backtest(c, config.model_copy(update={"metric_convention": "x"}), **world_)
    with pytest.raises(DatasetError, match="exactly"):
        run_backtest(c, config.model_copy(update={"datasets": {"a": "px", "typo": "px"}}), **world_)
    assert not (tmp_path / "results").exists()


def test_a_paper_figure_must_be_one_the_spec_reports(tmp_path):
    c, _, world_ = world(tmp_path)
    data = c.model_dump(mode="json", exclude_none=True)
    data["paper_results"][0]["value"] = {"percent": 8.5}
    report = check_contract(StrategyContract.model_validate(data), world_["spec"], "approved", tmp_path)
    assert any("reports no annual_return" in e for e in report.errors)


def test_the_run_command_asks_for_costs_every_time(tmp_path):
    from quantforge.cli.commands.backtest import backtest_group
    result = CliRunner().invoke(backtest_group, ["run", "backtest_contracts/century_industry_trends.json",
                                                 "--config", "config/backtest.json"])
    assert result.exit_code != 0 and "--costs" in result.output


def test_run_report_and_compare_commands(tmp_path, monkeypatch):
    from quantforge.cli.commands import backtest as cli
    c, config, world_ = world(tmp_path)
    contract_file = tmp_path / "t.json"
    contract_file.write_text(c.model_dump_json(exclude_none=True))
    settings = config.model_dump(mode="json", exclude_none=True)
    experiment = tmp_path / "e.json"
    recorded = []
    monkeypatch.setattr(cli, "BACKTEST_CONFIG", world_["app_config"])
    monkeypatch.setattr(cli, "load_spec", lambda _: (world_["spec"], "approved"))
    monkeypatch.setattr(cli, "record_run", lambda contract_, outcome: recorded.append(outcome.run_id))
    monkeypatch.chdir(tmp_path)
    command = ["run", str(contract_file), "--config", str(experiment), "--costs", "mine"]

    experiment.write_text(json.dumps(settings))
    refused = CliRunner().invoke(cli.backtest_group, command)
    assert refused.exit_code != 0 and "each run" in refused.output and not recorded

    del settings["cost_profile"]
    experiment.write_text(json.dumps(settings))
    done = CliRunner().invoke(cli.backtest_group, command)
    assert done.exit_code == 0, done.output
    report = CliRunner().invoke(cli.backtest_group, ["report", recorded[0]])
    assert "Against the paper" in report.output
    assert "PASS" in CliRunner().invoke(cli.backtest_group, ["compare", recorded[0]]).output
    unknown = CliRunner().invoke(cli.backtest_group, ["report", "../x"])
    assert unknown.exit_code != 0 and recorded[0] in unknown.output


def test_a_touch_stop_run_needs_and_uses_open_and_low_data(tmp_path):
    c, config, world_ = world(tmp_path)
    data = c.model_dump(mode="json", exclude_none=True)
    data["stops"] = [{"kind": "capital_at_risk", "risk": {"percent": 0.2}, "touch_risk": {"percent": 0.3},
                      "sources": ["spec:r"]}]
    data["ties"].append({"case": "risk_stop_equality", "rule": "stay_in_position", "sources": ["spec:r"]})
    world_["spec"]["pillars"]["entry_signal"]["rules"][0]["description"] += " Risk 0.2%, 0.3%."
    data["spec_sha256"] = spec_hash(world_["spec"])
    c = StrategyContract.model_validate(data)
    with pytest.raises(DatasetError, match="open_data"):
        run_backtest(c, config, **world_)
    store = world_["paths"].data_dir
    close = pd.read_parquet(store / "px" / "data.parquet")
    for name, prices in (("px_open", close), ("px_low", close * 0.97), ("px_bad", close * 1.5)):
        write_dataset(store, name, DatasetInfo(source="s", url="u", description="d", frequency="1d",
                      kind="levels", adjustment="total_return", survivorship="biased"), prices, b"r", "x")
    with pytest.raises(DatasetError, match="adjusted the same way"):
        run_backtest(c, config.model_copy(update={"open_data": "px_open", "low_data": "px_bad"}), **world_)
    outcome = run_backtest(c, config.model_copy(update={"open_data": "px_open", "low_data": "px_low"}),
                           **world_)
    trades = pd.read_parquet(outcome.folder / "trades.parquet")
    assert "emergency_stop" in set(trades.reason)


def test_a_third_breakout_strategy_needs_only_a_contract(tmp_path):
    """Phase gate (plan, M26): a new strategy runs with no engine code change."""
    _, config, world_ = world(tmp_path)
    ids = {k: world_["spec"][k] for k in ("strategy_id", "paper_id")}
    rules = [{"rule_id": "buy", "description": "Buy a close above the prior 20-day high."},
             {"rule_id": "stop", "description": "Trail a stop at the 10-day low."},
             {"rule_id": "size", "description": "Put 50% of capital in each position."}]
    world_["spec"]["pillars"] = {"entry_signal": {"rules": rules}}
    world_["spec"]["reported_results"] = []
    ind = lambda kind, period, rule: {"kind": kind, "inputs": ["close"], "params": {"period": period},
                                      "sources": [rule]}
    c = StrategyContract.model_validate({
        "contract_schema": 1, "contract_id": "t", "contract_version": 1, "title": "20-day breakout",
        **ids, "spec_version": 1, "spec_sha256": spec_hash(world_["spec"]), "bar": "1d",
        "universe": {"assets": ["a"], "sources": ["spec:buy"]},
        "data": {"fields": ["close"], "adjustment": "total_return", "sources": ["spec:buy"]},
        "indicators": {"top": ind("highest", 20, "spec:buy"), "floor": ind("lowest", 10, "spec:stop")},
        "long": {"entry": {"when": {"op": "gt", "args": ["close", {"ref": "top", "lag": 1}]},
                           "sources": ["spec:buy"]}},
        "stops": [{"kind": "trailing", "level": "floor", "ratchet": "favourable_only",
                   "initial": "level_on_entry_bar", "check_against": "previous_bar_stop",
                   "sources": ["spec:stop"]}],
        "fill": {"mode": "signal_close", "sources": ["spec:buy"]},
        "schedule": {"evaluate": "every_bar", "rebalance": "never", "sources": ["spec:buy"]},
        "sizing": {"kind": "fixed_weight", "params": {"weight": {"percent": 50}}, "sources": ["spec:size"]},
        "cash": {"sources": ["spec:size"]}, "costs": {"model": "none", "sources": ["spec:size"]},
        "ties": [{"case": "stop_equality", "rule": "stay_in_position", "sources": ["spec:stop"]}],
    })
    outcome = run_backtest(c, config.model_copy(update={"stop_start": "fill_bar"}), **world_)
    main = outcome.metrics["cases"]["signal_close/paper"]
    assert main["positions_closed"] >= 3 and set(main["exits_by_reason"]) == {"trailing_stop"}
