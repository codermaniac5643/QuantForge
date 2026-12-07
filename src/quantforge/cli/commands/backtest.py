# src/quantforge/cli/commands/backtest.py
"""
quantforge backtest contract check <file>   deterministic checks
quantforge backtest contract show <file>    contract beside the rules it cites
quantforge backtest contract decide <file>  you answer the open tie questions
quantforge backtest data fetch|import|list|check   market data snapshots
quantforge backtest data nse download|status|build NSE daily files, resumable
quantforge backtest data nse fno                   Stocks with futures on review dates
quantforge backtest data indices <group>            index history from Upstox
quantforge backtest data minutes <instrument>       one-minute bars from Upstox
quantforge backtest run <contract> --config <file> --costs <profile>
quantforge backtest report|compare <run_id>
quantforge backtest research freeze|trials|backfill|evaluate   testing protocol
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import click
import httpx
from sqlalchemy.exc import SQLAlchemyError

from quantforge.backtesting import research
from quantforge.backtesting.costs import load_cost_profile
from quantforge.backtesting import ranking, ranking_run
from quantforge.backtesting.data import adjust, calendar, fno, members, minutes, niftyindices, nse, upstox
from quantforge.backtesting.data.checks import Thresholds, check_against_contract, check_data
from quantforge.backtesting.data.sources import fetch
from quantforge.backtesting.data.store import DatasetError, DatasetInfo, list_datasets, load_dataset
from quantforge.backtesting.engine import EngineError
from quantforge.backtesting.experiment import ExperimentConfig, load_backtest_paths
from quantforge.backtesting.intraday_runner import IntradayExperiment, run_intraday
from quantforge.backtesting.report import comparison_table, shown
from quantforge.backtesting.runner import RunOutcome, run_backtest
from quantforge.backtesting.checker import (
    DEFAULT_RISK_CONFIG,
    ContractState, check_contract, cited, open_conventions, open_ties,
)
from quantforge.backtesting.contract import (
    CONVENTION_CHOICES, TIE_CHOICES, StrategyContract, load_contract,
)
from quantforge.backtesting.data.importer import import_prices
from quantforge.backtesting.variants import default_risk_variant
from quantforge.strategy.defaults import load_default_risk_pct, load_default_touch_risk_pct
from quantforge.database.connection import get_session
from quantforge.database.models.backtest import BacktestRunRecord
from quantforge.database.models.paper import PaperRecord  # noqa: F401 — FK
from quantforge.database.repositories.backtest import BacktestRunRepository
from quantforge.database.repositories.strategy import StrategyRepository
from quantforge.cli.commands.paper import paper_group


BACKTEST_CONFIG = Path("config") / "backtest.json"


def load_spec(strategy_id) -> tuple[dict, str]:
    """The spec file's content and its status in the database (the authority)."""
    with get_session() as session:
        record = StrategyRepository(session).get_by_id(strategy_id)
        if record is None:
            raise click.ClickException(f"strategy {strategy_id} is not in the database")
        status, file_path = str(getattr(record.status, "value", record.status)), record.file_path
    if not file_path or not Path(file_path).is_file():
        raise click.ClickException(f"spec file is missing: {file_path}")
    return json.loads(Path(file_path).read_text(encoding="utf-8")), status


def _open(path: Path) -> tuple[StrategyContract, dict, str]:
    try:
        contract = load_contract(path)
    except ValueError as e:  # bad JSON or schema
        raise click.ClickException(f"{path}: {e}") from e
    spec, status = load_spec(contract.strategy_id)
    return contract, spec, status


@click.group("contract")
def contract_group() -> None:
    """Strategy contracts."""


@contract_group.command("check")
@click.argument("contract_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
def contract_check_cmd(contract_file: Path) -> None:
    """Check a contract against its approved spec."""
    contract, spec, status = _open(contract_file)
    report = check_contract(contract, spec, status, Path.cwd())
    click.echo(f"{contract.title}: {report.state.value}")
    for heading, items in (("Errors", report.errors),
                           ("To decide", report.clarifications),
                           ("Not built yet", report.missing_capabilities)):
        if items:
            click.echo(f"\n{heading}:")
            for item in items:
                click.echo(f"  - {item}")
    if report.warmup_bars is not None:
        click.echo(f"\nWarmup: {report.warmup_bars} {'sessions' if contract.bar == '1min' else 'bars of ' + contract.bar}")
    if report.state is ContractState.INVALID:
        sys.exit(1)


@contract_group.command("add-default-risk")
@click.argument("contract_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
def contract_add_default_risk_cmd(contract_file: Path) -> None:
    """Write the variant of a contract with QuantForge's default risk stop."""
    contract, spec, status = _open(contract_file)
    try:
        variant = default_risk_variant(contract, load_default_risk_pct(DEFAULT_RISK_CONFIG),
                                       load_default_touch_risk_pct(DEFAULT_RISK_CONFIG))
    except (OSError, ValueError) as e:
        raise click.ClickException(str(e)) from e
    report = check_contract(variant, spec, status, Path.cwd())
    if report.errors:
        raise click.ClickException("; ".join(report.errors))
    target = contract_file.with_name(f"{variant.contract_id}.json")
    if target.exists():
        raise click.ClickException(f"{target} already exists; it is not overwritten")
    body = variant.model_dump(mode="json", exclude_none=True)
    target.write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    click.echo(f"{target}: {report.state.value}")
    for item in report.clarifications:
        click.echo(f"  to decide: {item}")


@contract_group.command("show")
@click.argument("contract_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
def contract_show_cmd(contract_file: Path) -> None:
    """Print each part of a contract beside the rules and decisions it cites."""
    contract, spec, _ = _open(contract_file)
    texts = {f"spec:{r['rule_id']}": r["description"]
             for data in spec["pillars"].values() for r in data.get("rules") or []}
    texts |= {f"decision:{d.id}": f"[{d.status}] {d.text}" for d in contract.decisions}
    body = contract.model_dump(mode="json", exclude_none=True)
    click.echo(f"{contract.title}\n")
    for where, sources, numbers in cited(contract):
        part: object = body
        for key in where.replace("]", "").replace("[", ".").split("."):
            part = part[int(key)] if isinstance(part, list) else part[key]
        part = {k: v for k, v in part.items() if k != "sources"} if isinstance(part, dict) else part
        click.echo(f"{where}: {json.dumps(part)}")
        for source in sources:
            click.echo(f"    {source}  {texts.get(source, '(not found)')}")
    if contract.not_used:
        click.echo("\nSpec rules not used:")
        for item in contract.not_used:
            click.echo(f"  {item.rule_id}: {item.reason}")


@contract_group.command("decide")
@click.argument("contract_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--by", "decided_by", required=True, help="Your name or ID, recorded with each choice.")
def contract_decide_cmd(contract_file: Path, decided_by: str) -> None:
    """Answer the open questions yourself. Nothing is preselected."""
    contract = load_contract(contract_file)
    pending = [("ties", c, TIE_CHOICES[c]) for c in open_ties(contract)]
    pending += [("conventions", c, CONVENTION_CHOICES[c]) for c in open_conventions(contract)]
    if not pending:
        click.echo("No open questions.")
        return
    data = json.loads(contract_file.read_text(encoding="utf-8"))
    for section, case, choices in pending:
        rules = list(choices)
        click.echo(f"\n{contract.title}: {case}")
        for number, rule in enumerate(rules, 1):
            click.echo(f"  {number}. {choices[rule]}")
        answer = click.prompt("Your choice", type=click.IntRange(1, len(rules)))
        rule = rules[answer - 1]
        decision_id = f"{contract.contract_id}#{case}"
        data.setdefault("decisions", []).append({
            "id": decision_id, "text": choices[rule], "status": "accepted",
            "decided_by": decided_by, "recorded_in": contract_file.as_posix(),
        })
        data.setdefault(section, []).append(
            {"case": case, "rule": rule, "sources": [f"decision:{decision_id}"]})
    StrategyContract.model_validate(data)
    data["contract_version"] += 1
    temporary = contract_file.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(contract_file)
    click.echo(f"\nSaved as contract version {data['contract_version']}.")


def _config() -> dict:
    return json.loads(BACKTEST_CONFIG.read_text(encoding="utf-8"))


@click.group("data")
def data_group() -> None:
    """Market data."""


@data_group.command("fetch")
@click.argument("source")
def data_fetch_cmd(source: str) -> None:
    """Download a configured source into a new dated snapshot."""
    paths = load_backtest_paths(BACKTEST_CONFIG)
    try:
        manifest = fetch(source, _config()["sources"], paths.data_dir)
    except (DatasetError, httpx.HTTPError) as e:
        raise click.ClickException(str(e)) from e
    click.echo(f"{manifest.dataset_id}: {len(manifest.columns)} series, {manifest.rows} rows, "
               f"{manifest.start} to {manifest.end}")


@data_group.command("import")
@click.argument("name")
@click.option("--asset", "assets", multiple=True, required=True, help="asset_name=path/to/file.csv")
@click.option("--date-column", required=True)
@click.option("--price-column", required=True, help="Use the column adjusted for dividends and splits.")
@click.option("--date-format", default="%Y-%m-%d", show_default=True)
@click.option("--adjustment", required=True, type=click.Choice(["total_return", "price"]),
              help="What the price column includes. You state it; it is not guessed.")
@click.option("--source", required=True, help="Where you downloaded the files from.")
@click.option("--open-column", help="Needed with --low-column for stops that sell on touch.")
@click.option("--low-column")
@click.option("--unadjusted-close-column",
              help="Raw close: open and low are then adjusted by price / raw close.")
@click.option("--open-low-adjusted", is_flag=True, help="Open and low are already adjusted like the price.")
def data_import_cmd(name: str, assets: tuple[str, ...], date_column: str, price_column: str,
                    date_format: str, adjustment: str, source: str, open_column: str | None,
                    low_column: str | None, unadjusted_close_column: str | None,
                    open_low_adjusted: bool) -> None:
    """Import daily price CSVs you downloaded, one per asset."""
    files: dict[str, Path] = {}
    for item in assets:
        asset, _, path = item.partition("=")
        if not asset or not Path(path).is_file() or asset in files:
            raise click.ClickException(f"--asset needs a new asset_name=existing_file: {item!r}")
        files[asset] = Path(path)
    paths = load_backtest_paths(BACKTEST_CONFIG)
    info = DatasetInfo(source=source, url="imported by the user", description=f"User price files: {name}",
                       frequency="1d", kind="levels", adjustment=adjustment, survivorship="not_applicable")
    if bool(open_column) != bool(low_column):
        raise click.ClickException("give --open-column and --low-column together")
    if open_column and bool(unadjusted_close_column) == open_low_adjusted:
        raise click.ClickException(
            "say how open and low are adjusted: --unadjusted-close-column or --open-low-adjusted")
    stamp = f"{datetime.now(timezone.utc):%Y%m%d}"
    dataset_id = f"{name}_{stamp}"
    try:
        if open_column:
            for kind, column in (("open", open_column), ("low", low_column)):
                extra = import_prices(f"{name}_{kind}_{stamp}", files, info, paths.data_dir, date_column,
                                      column, date_format, adjust=(price_column, unadjusted_close_column)
                                      if unadjusted_close_column else None)
                click.echo(f"{extra.dataset_id}: {kind} prices")
        m = import_prices(dataset_id, files, info, paths.data_dir, date_column, price_column, date_format)
    except (DatasetError, ValueError) as e:
        raise click.ClickException(str(e)) from e
    click.echo(f"{m.dataset_id}: {len(m.columns)} assets, {m.rows} dates, {m.start} to {m.end}")


@data_group.command("list")
def data_list_cmd() -> None:
    """List stored snapshots."""
    for m in list_datasets(load_backtest_paths(BACKTEST_CONFIG).data_dir):
        click.echo(f"{m.dataset_id}  {m.kind} {m.frequency}  {len(m.columns)} series  "
                   f"{m.start} to {m.end}")


@data_group.command("check")
@click.argument("dataset_id")
@click.option("--contract", "contract_file", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="Also check the data can serve this contract's universe.")
def data_check_cmd(dataset_id: str, contract_file: Path | None) -> None:
    """Check a stored snapshot."""
    paths = load_backtest_paths(BACKTEST_CONFIG)
    try:
        dataset = load_dataset(paths.data_dir, dataset_id)
    except DatasetError as e:
        raise click.ClickException(str(e)) from e
    report = check_data(dataset.frame, dataset.manifest, Thresholds(**_config()["checks"]))
    if contract_file:
        report.errors += check_against_contract(load_contract(contract_file), dataset.manifest)
    click.echo(f"{dataset_id}: {'REFUSED' if report.errors else 'accepted'}")
    for heading, items in (("Errors", report.errors), ("Worth knowing", report.warnings)):
        if items:
            click.echo(f"\n{heading}:")
            for item in items:
                click.echo(f"  - {item}")
    if report.errors:
        sys.exit(1)


@data_group.group("calendar")
def calendar_group() -> None:
    """NSE trading calendar."""


def _calendar_settings() -> calendar.CalendarSettings:
    return calendar.CalendarSettings(**_config()["calendar"])


@calendar_group.command("fetch")
def calendar_fetch_cmd() -> None:
    """Fetch NSE's holiday list. Safe to run again; earlier years are kept."""
    data_dir = load_backtest_paths(BACKTEST_CONFIG).data_dir
    settings = _calendar_settings()
    getter = nse.http_getter(nse.NseSettings(**{**_config()["nse_bhavcopy"], "timeout_seconds": 30,
                                                "max_bytes": 2_000_000}))
    try:
        calendar.fetch(data_dir, settings, getter)
        known = sorted(calendar.Calendar.load(data_dir, settings).known_years)
    except DatasetError as e:
        raise click.ClickException(str(e)) from e
    click.echo(f"holidays known for: {', '.join(map(str, known))}")


@calendar_group.command("check")
@click.option("--year", required=True, type=int)
def calendar_check_cmd(year: int) -> None:
    """Compare the calendar with the daily price files already saved."""
    import pandas as pd

    data_dir = load_backtest_paths(BACKTEST_CONFIG).data_dir
    loaded = calendar.Calendar.load(data_dir, _calendar_settings())
    if loaded is None:
        raise click.ClickException("no calendar: run `data calendar fetch` first")
    table = nse.root(data_dir) / "daily" / f"{year}.parquet"
    if not table.is_file():
        raise click.ClickException(f"no daily table for {year}")
    days = {d.date() for d in pd.to_datetime(pd.read_parquet(table, columns=["date"]).date.unique())}
    found = loaded.disagreements(days, year, max(days))
    click.echo(f"{year}: {len(days)} trading days in the files; {len(found)} differences")
    for line in found:
        click.echo(f"  {line}")
    if found:
        sys.exit(1)


@data_group.command("indices")
@click.argument("group")
@click.option("--to", "end", type=click.DateTime(["%Y-%m-%d"]), help="Defaults to yesterday.")
def data_indices_cmd(group: str, end: datetime | None) -> None:
    """Fetch a configured group of NSE indices into close, open and low snapshots."""
    paths, settings = load_backtest_paths(BACKTEST_CONFIG), _config()["upstox_indices"]
    get = nse.http_getter(nse.NseSettings(**{
        **_config()["nse_bhavcopy"],
        "timeout_seconds": settings["timeout_seconds"], "max_bytes": settings["max_bytes"]}))
    try:
        manifests, problems = upstox.fetch_indices(
            group, settings, paths.data_dir,
            end.date() if end else date.today() - timedelta(days=1), get, progress=click.echo)
    except DatasetError as e:
        raise click.ClickException(str(e)) from e
    for m in manifests:
        click.echo(f"{m.dataset_id}: {len(m.columns)} series, {m.rows} rows, {m.start} to {m.end}")
    for name, counts in problems.items():
        click.echo(f"  {name}: " + ", ".join(f"{k} {v}" for k, v in counts.items() if v))
    report = paths.data_dir / "upstox" / f"{manifests[0].dataset_id}_quality.json"
    report.write_text(json.dumps(problems, indent=1), encoding="utf-8")
    click.echo(f"counts saved to {report}")


@data_group.command("total-return")
@click.argument("index")
@click.option("--to", "end", type=click.DateTime(["%Y-%m-%d"]), help="Defaults to yesterday.")
def data_total_return_cmd(index: str, end: datetime | None) -> None:
    """Fetch a configured total-return index from NSE Indices. Safe to run again."""
    paths, settings = load_backtest_paths(BACKTEST_CONFIG), _config()["niftyindices_tri"]
    try:
        manifest = niftyindices.fetch_total_return(
            index, settings, paths.data_dir, end.date() if end else date.today() - timedelta(days=1),
            niftyindices.http_poster(settings["timeout_seconds"], settings["max_bytes"]),
            progress=click.echo)
    except DatasetError as e:
        raise click.ClickException(str(e)) from e
    click.echo(f"{manifest.dataset_id}: {manifest.rows} days, {manifest.start} to {manifest.end}")


@data_group.command("minutes")
@click.argument("instrument")
@click.option("--to", "end", type=click.DateTime(["%Y-%m-%d"]), help="Defaults to yesterday.")
def data_minutes_cmd(instrument: str, end: datetime | None) -> None:
    """Fetch one-minute bars for a configured instrument. Safe to stop and run again."""
    paths, settings = load_backtest_paths(BACKTEST_CONFIG), _config()["upstox_minutes"]
    get = nse.http_getter(nse.NseSettings(**{
        **_config()["nse_bhavcopy"],
        "timeout_seconds": settings["timeout_seconds"], "max_bytes": settings["max_bytes"]}))
    last = end.date() if end else date.today() - timedelta(days=1)
    if last >= date.today():
        raise click.ClickException("end must be before today: today's bars may be unfinished")
    try:
        folder, report = minutes.fetch_minutes(
            instrument, settings, paths.data_dir, last, get, progress=click.echo)
    except DatasetError as e:
        raise click.ClickException(str(e)) from e
    click.echo(f"\nsaved {folder}")
    click.echo(f"days {report['days']}, full day {report['full_day_bars']} bars, "
               f"days with fewer {len(report['days_with_fewer_bars'])}, "
               f"months without bars {len(report['months_without_bars'])}, "
               f"bars without volume {report['bars_without_volume']}, "
               f"inconsistent high/low {report['low_or_high_inconsistent']}")
    click.echo(f"details: {folder / 'quality.json'}")


@data_group.group("nse")
def nse_group() -> None:
    """NSE daily files: every stock traded each day, prices as traded."""


def _nse_settings() -> nse.NseSettings:
    return nse.NseSettings(**_config()["nse_bhavcopy"])


@nse_group.command("download")
@click.option("--from", "start", required=True, type=click.DateTime(["%Y-%m-%d"]))
@click.option("--to", "end", type=click.DateTime(["%Y-%m-%d"]), help="Defaults to yesterday.")
def nse_download_cmd(start: datetime, end: datetime | None) -> None:
    """Download daily files. Safe to stop (Ctrl-C) and run again: it carries on."""
    data_dir = load_backtest_paths(BACKTEST_CONFIG).data_dir
    settings, today = _nse_settings(), date.today()
    try:
        report = nse.download_until_done(
            data_dir, start.date(), end.date() if end else today - timedelta(days=1),
            settings, nse.http_getter(settings), today, progress=click.echo)
    except DatasetError as e:
        raise click.ClickException(str(e)) from e
    click.echo(f"\nsaved {report.downloaded}, already had {report.already_had}, "
               f"no file {report.absent}, failed {len(report.failed)}; reached {report.last_date}")
    if report.stopped:
        click.echo(f"Stopped early: {report.stopped}")
    if not report.complete:
        click.echo("Run the same command again to carry on.")
        sys.exit(1)


@nse_group.command("status")
def nse_status_cmd() -> None:
    """What has been downloaded so far."""
    checkpoint = nse.load_checkpoint(load_backtest_paths(BACKTEST_CONFIG).data_dir)
    files = sorted(checkpoint["files"])
    span = f"{files[0]} to {files[-1]}" if files else "none"
    click.echo(f"files saved: {len(files)} ({span})")
    click.echo(f"dates with no file: {len(checkpoint['absent'])}")
    click.echo(f"dates to try again: {len(checkpoint['failed'])}")
    for day, problem in sorted(checkpoint["failed"].items())[:20]:
        click.echo(f"  {day}: {problem}")


@nse_group.command("build")
def nse_build_cmd() -> None:
    """Read the saved files into yearly price and corporate-action tables."""
    data_dir = load_backtest_paths(BACKTEST_CONFIG).data_dir
    try:
        summary = nse.build(data_dir, _nse_settings().max_bytes, progress=click.echo)
    except DatasetError as e:
        raise click.ClickException(str(e)) from e
    if not summary:
        raise click.ClickException("nothing downloaded yet")
    unreadable = 0
    for year, result in summary.items():
        problems = ", ".join(f"{k} {v}" for k, v in result["problems"].items() if v) or "none"
        click.echo(f"{year}: {result['days']} days, {result['rows']} rows"
                   f"{' (unchanged)' if result.get('skipped') else ''}; problems: {problems}")
        for day, reason in result["unreadable"].items():
            unreadable += 1
            click.echo(f"  unreadable {day}: {reason}")
    if unreadable:
        sys.exit(1)


@nse_group.command("members")
def nse_members_cmd() -> None:
    """Index members on each date, from the flag in the built daily files."""
    data_dir = load_backtest_paths(BACKTEST_CONFIG).data_dir
    try:
        target, report = members.build_members(data_dir, **{
            "series": _config()["nifty50_members"]["series"],
            "expected": _config()["nifty50_members"]["expected_counts"]})
    except DatasetError as e:
        raise click.ClickException(str(e)) from e
    odd = report["dates_with_unexpected_count"]
    click.echo(f"saved {target}")
    click.echo(f"dates {report['dates']}, shares ever members {len(report['symbols_ever_members'])}, "
               f"changes {len(report['changes'])}, dates with an unexpected count {len(odd)}")


@nse_group.command("fno")
def nse_fno_cmd() -> None:
    """Which stocks had futures on each review date. Safe to stop and run again."""
    data_dir = load_backtest_paths(BACKTEST_CONFIG).data_dir
    limits = _nse_settings()
    try:
        report = fno.fetch(data_dir, fno.FnoSettings(**_config()["nse_fno"]), limits,
                           nse.http_getter(limits), progress=click.echo)
    except DatasetError as e:
        raise click.ClickException(str(e)) from e
    click.echo(f"\nreview dates {report['review_dates']}, saved {report['saved']}, "
               f"missing {len(report['missing'])}")
    if report["stopped"]:
        click.echo(f"stopped: {report['stopped']}")
    if report["missing"]:
        click.echo(f"run again to retry: {', '.join(report['missing'])}")
        sys.exit(1)


@nse_group.command("adjust")
def nse_adjust_cmd() -> None:
    """Adjusted prices for every share that was ever an index member."""
    data_dir = load_backtest_paths(BACKTEST_CONFIG).data_dir
    try:
        settings = adjust.AdjustSettings(**_config()["nse_adjust"])
        files = {}
        for name, url, parse in (("symbolchange.csv", settings.symbol_change_url, adjust.parse_symbol_changes),
                                 ("securities.csv", settings.securities_url, adjust.parse_face_values)):
            saved = nse.root(data_dir) / name
            if saved.is_file():
                files[name] = saved.read_bytes()
                continue
            status, body = nse.http_getter(_nse_settings())(url)
            if status != 200:
                raise DatasetError(f"{name}: HTTP {status}")
            parse(body)
            saved.write_bytes(body)
            files[name] = body
        target, report = adjust.build_adjusted(
            data_dir, settings, files["symbolchange.csv"], files["securities.csv"])
    except (DatasetError, httpx.HTTPError) as e:
        raise click.ClickException(str(e)) from e
    click.echo(f"saved {target}")
    click.echo(f"shares {len(report['members'])}")
    for key in ("applied", "applied_unconfirmable", "overrides", "breaks", "not_confirmed",
                "conflicting_notices", "unread", "unexplained_moves"):
        click.echo(f"  {key.replace('_', ' ')}: {len(report[key])}")
    click.echo(f"details: {target.with_name('report.json')}")


@click.group("backtest")
def backtest_group() -> None:
    """Backtest commands."""


def _ranking(rules_file: Path, config_file: Path, costs: str):
    try:
        raw = json.loads(rules_file.read_text(encoding="utf-8"))
        rules = (ranking.MixRules.load(rules_file) if "components" in raw
                 else ranking.RankingRules.model_validate(raw))
        settings = json.loads(config_file.read_text(encoding="utf-8"))
        return rules, ranking_run.RankingExperiment.model_validate({**settings, "cost_profile": costs})
    except ValueError as e:
        raise click.ClickException(str(e)) from e


@backtest_group.group("rank")
def rank_group() -> None:
    """Ranking strategies over a changing stock list."""


@rank_group.command("check")
@click.argument("rules_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--config", "config_file", required=True,
              type=click.Path(exists=True, dir_okay=False, path_type=Path))
def rank_check_cmd(rules_file: Path, config_file: Path) -> None:
    """Show what each review would pick. No performance is computed."""
    rules, config = _ranking(rules_file, config_file, "not_used")
    data_dir = load_backtest_paths(BACKTEST_CONFIG).data_dir
    try:
        prepared = ranking_run.prepare_any(
            rules, config, data_dir, adjust.AdjustSettings(**_config()["nse_adjust"]), click.echo)
    except (DatasetError, ValueError) as e:
        raise click.ClickException(str(e)) from e
    target = nse.root(data_dir) / "adjusted" / f"{rules.contract_id}_picks.json"
    target.write_text(json.dumps(prepared.picks, indent=1), encoding="utf-8")
    click.echo(f"\npicks saved to {target}")
    for key in ("applied", "applied_unconfirmable", "breaks", "not_confirmed", "unread", "unexplained_moves"):
        click.echo(f"  {key.replace('_', ' ')}: {len(prepared.adjustments[key])}")


@rank_group.command("run")
@click.argument("rules_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--config", "config_file", required=True,
              type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--costs", required=True, help="Cost profile from config/backtest.json. Asked every run.")
def rank_run_cmd(rules_file: Path, config_file: Path, costs: str) -> None:
    """Simulate a ranking strategy with your costs and with none."""
    rules, config = _ranking(rules_file, config_file, costs)
    try:
        run_id, folder, metrics = ranking_run.run(
            rules, config, repo_root=Path.cwd(), paths=load_backtest_paths(BACKTEST_CONFIG),
            app_config=BACKTEST_CONFIG, progress=click.echo)
    except (DatasetError, ValueError) as e:
        raise click.ClickException(str(e)) from e
    click.echo(f"\n{(folder / 'report.md').read_text(encoding='utf-8')}\nsaved {folder}")


@rank_group.command("freeze")
@click.argument("rules_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--config", "config_file", required=True,
              type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--costs", required=True, help="Cost profile from config/backtest.json.")
@click.option("--by", "frozen_by", required=True, help="Who is freezing the strategy.")
def rank_freeze_cmd(rules_file: Path, config_file: Path, costs: str, frozen_by: str) -> None:
    """Freeze a ranking strategy so its final test may be run, once."""
    rules, config = _ranking(rules_file, config_file, costs)
    try:
        profile = load_cost_profile(BACKTEST_CONFIG, costs)
        click.echo("After freezing, the final test period can be run once with exactly these "
                   "rules, settings and costs.")
        click.confirm(f"Freeze {rules.contract_id}?", abort=True)
        record = research.freeze(Path.cwd(), BACKTEST_CONFIG, rules.model_dump(mode="json"),
                                 config.model_dump(mode="json"), profile.model_dump(), frozen_by)
    except ValueError as e:
        raise click.ClickException(str(e)) from e
    click.echo(f"frozen {record['contract_id']} ({record['freeze_key'][:12]}) by {record['frozen_by']}")


@backtest_group.command("run")
@click.argument("contract_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--config", "config_file", required=True,
              type=click.Path(exists=True, dir_okay=False, path_type=Path), help="Experiment file.")
@click.option("--costs", required=True, help="Cost profile from config/backtest.json. Asked every run.")
def backtest_run_cmd(contract_file: Path, config_file: Path, costs: str) -> None:
    """Run a contract on an experiment's data, with your costs and the paper's."""
    contract, spec, status = _open(contract_file)
    try:
        settings = json.loads(config_file.read_text(encoding="utf-8"))
        if "cost_profile" in settings:
            raise click.ClickException("leave cost_profile out of the experiment file; give --costs each run")
        intraday = contract.bar == "1min"
        config = (IntradayExperiment if intraday else ExperimentConfig)(**settings, cost_profile=costs)
        paths = load_backtest_paths(BACKTEST_CONFIG)
        outcome = (run_intraday if intraday else run_backtest)(
            contract, config, spec=spec, spec_status=status, repo_root=Path.cwd(),
            paths=paths, app_config=BACKTEST_CONFIG)
    except (ValueError, EngineError, OSError) as e:
        raise click.ClickException(str(e)) from e
    try:
        record_run(contract, outcome)
    except SQLAlchemyError as e:
        click.echo(f"Results are saved, but the run was not recorded in the database: {e}", err=True)
    main = outcome.metrics["cases"][outcome.metrics["main"]]
    click.echo(f"{outcome.run_id}: {outcome.status}")
    for metric in ("annual_return", "volatility", "sharpe_ratio", "max_drawdown"):
        click.echo(f"  {metric.replace('_', ' ')}: {shown(main[metric], metric)}")
    click.echo(f"Report: {outcome.folder / 'report.md'}")


def record_run(contract: StrategyContract, outcome: RunOutcome) -> None:
    main = outcome.metrics["cases"][outcome.metrics["main"]]
    summary = {k: main[k] for k in ("annual_return", "volatility", "sharpe_ratio", "max_drawdown",
                                    "positions_closed", "final_equity")}
    with get_session() as session:
        repo = BacktestRunRepository(session)
        record = repo.create(BacktestRunRecord(
            strategy_id=contract.strategy_id, variant=contract.variant, contract_id=contract.contract_id,
            contract_version=contract.contract_version, fingerprint=outcome.fingerprint,
            status="RUNNING", results_path=str(outcome.folder)))
        repo.finish(record.id, outcome.status, summary)
        session.commit()


def _run_folder(run_id: str) -> Path:
    results = load_backtest_paths(BACKTEST_CONFIG).results_dir
    folder = results / run_id
    if Path(run_id).name != run_id or not (folder / "report.md").is_file():
        known = sorted(p.name for p in results.glob("*") if (p / "report.md").is_file())
        raise click.ClickException(f"no run {run_id!r} (saved: {', '.join(known) or 'none'})")
    return folder


@backtest_group.command("report")
@click.argument("run_id")
def backtest_report_cmd(run_id: str) -> None:
    """Print a saved run's report."""
    click.echo((_run_folder(run_id) / "report.md").read_text(encoding="utf-8"))


@backtest_group.command("compare")
@click.argument("run_id")
def backtest_compare_cmd(run_id: str) -> None:
    """Print a saved run beside the paper's figures."""
    metrics = json.loads((_run_folder(run_id) / "metrics.json").read_text(encoding="utf-8"))
    click.echo(comparison_table(metrics["comparison"]))


backtest_group.add_command(contract_group)
backtest_group.add_command(data_group)


@backtest_group.group("research")
def research_group() -> None:
    """Testing protocol: locked final period, trial log, how far to trust a result."""


@research_group.command("freeze")
@click.argument("contract_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--config", "config_file", required=True,
              type=click.Path(exists=True, dir_okay=False, path_type=Path), help="Experiment file.")
@click.option("--costs", required=True, help="Cost profile from config/backtest.json.")
@click.option("--by", "frozen_by", required=True, help="Who is freezing the strategy.")
def research_freeze_cmd(contract_file: Path, config_file: Path, costs: str, frozen_by: str) -> None:
    """Freeze rules, settings and costs so the final test may be run, once."""
    contract, spec, status = _open(contract_file)
    report = check_contract(contract, spec, status, Path.cwd())
    if report.state is not ContractState.READY:
        raise click.ClickException(f"contract is {report.state.value}; only a READY contract can be frozen")
    try:
        settings = json.loads(config_file.read_text(encoding="utf-8"))
        kind = IntradayExperiment if contract.bar == "1min" else ExperimentConfig
        config = kind(**settings, cost_profile=costs)
        profile = load_cost_profile(BACKTEST_CONFIG, costs)
        click.echo("After freezing, the final test period can be run once with exactly these "
                   "rules, settings and costs.")
        click.confirm(f"Freeze {contract.contract_id}?", abort=True)
        record = research.freeze(Path.cwd(), BACKTEST_CONFIG, contract.model_dump(mode="json"),
                                 config.model_dump(mode="json"), profile.model_dump(), frozen_by)
    except ValueError as e:
        raise click.ClickException(str(e)) from e
    click.echo(f"frozen {record['contract_id']} ({record['freeze_key'][:12]}) by {record['frozen_by']}")


@research_group.command("trials")
def research_trials_cmd() -> None:
    """Every run logged."""
    try:
        block = research.load_research(BACKTEST_CONFIG)
        trials = research.read_lines(Path(block.ledger)) if block else []
    except ValueError as e:
        raise click.ClickException(str(e)) from e
    for t in trials:
        click.echo(f"{t['run_id']}  {t['start']}..{t['end']}  {t['cost_profile']}  "
                   f"return {shown(t['annual_return'], 'annual_return')}  "
                   f"drawdown {shown(t['max_drawdown'], 'max_drawdown')}  "
                   f"[{', '.join(t['periods']) or 'no protocol'}]")
    click.echo(f"{len(trials)} runs")


@research_group.command("backfill")
def research_backfill_cmd() -> None:
    """Log saved runs made before the log existed."""
    paths = load_backtest_paths(BACKTEST_CONFIG)
    try:
        added = research.backfill(Path.cwd(), BACKTEST_CONFIG, paths.results_dir)
    except ValueError as e:
        raise click.ClickException(str(e)) from e
    click.echo(f"{added} runs added")


@research_group.command("evaluate")
@click.argument("run_id")
def research_evaluate_cmd(run_id: str) -> None:
    """Benchmark, pass marks, trial count, deflated Sharpe and re-sampling for a run."""
    paths = load_backtest_paths(BACKTEST_CONFIG)
    try:
        click.echo(research.evaluate(Path.cwd(), BACKTEST_CONFIG, _run_folder(run_id), paths.data_dir))
    except ValueError as e:
        raise click.ClickException(str(e)) from e


backtest_group.add_command(paper_group)
