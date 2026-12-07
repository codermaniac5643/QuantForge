# src/quantforge/cli/commands/paper.py
"""
quantforge backtest paper open|advance|replay|status   Simulated accounts

Simulated money only: nothing here talks to a broker.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import click

from quantforge.backtesting import paper, ranking
from quantforge.backtesting.contract import load_contract
from quantforge.backtesting.costs import load_cost_profile
from quantforge.backtesting.experiment import load_backtest_paths
from quantforge.backtesting.paper_sources import ContractSource, RankingSource

_DATE = click.DateTime(["%Y-%m-%d"])


def _config_path() -> Path:
    return Path("config") / "backtest.json"


def _accounts_dir() -> Path:
    return Path(json.loads(_config_path().read_text(encoding="utf-8"))["paper"]["accounts_dir"])


def _read(definition: str, experiment: str) -> tuple[str, object, dict]:
    raw = json.loads(Path(definition).read_text(encoding="utf-8"))
    settings = json.loads(Path(experiment).read_text(encoding="utf-8"))
    if "components" in raw:
        return "ranking", ranking.MixRules.load(definition), settings
    if "score" in raw:
        return "ranking", ranking.RankingRules.model_validate(raw), settings
    return "contract", load_contract(Path(definition)), settings


def _hash(parsed, settings: dict, costs: str) -> str:
    return paper.rules_hash(parsed.model_dump(mode="json"), settings,
                            load_cost_profile(_config_path(), costs).model_dump())


def _source(account: paper.PaperAccount, through: date):
    kind, parsed, settings = _read(account.definition, account.experiment)
    if _hash(parsed, settings, account.cost_profile) != account.rules_hash:
        raise paper.PaperError("the rules, settings or costs changed since the account was opened")
    paths = load_backtest_paths(_config_path())
    if kind == "ranking":
        return RankingSource(account, parsed, settings, paths=paths, app_config=_config_path(),
                             through=through, progress=click.echo)
    from quantforge.cli.commands.backtest import load_spec

    spec, status = load_spec(parsed.strategy_id)
    return ContractSource(account, parsed, settings, spec=spec, spec_status=status,
                          repo_root=Path.cwd(), paths=paths, app_config=_config_path())


def _show(account: paper.PaperAccount, ledger: dict) -> None:
    click.echo(f"\n{account.account_id} (SIMULATED), opened for {account.starting_capital:,.0f} "
               f"from {account.start}, costs {account.cost_profile}")
    if not ledger["values"]:
        click.echo("nothing recorded yet")
        return
    last = ledger["values"][-1]
    click.echo(f"through {ledger['through']}: value {last['equity']:,.0f} "
               f"({last['equity'] / account.starting_capital - 1:+.2%}), cash {last['cash']:,.0f}")
    click.echo(f"fills {len(ledger['fills'])}, holdings {len(ledger['holdings'])}")
    for h in sorted(ledger["holdings"], key=lambda h: -h["value"])[:40]:
        click.echo(f"  {h['asset']}: {h['units']:,.2f} at {h['price']:,.2f} = {h['value']:,.0f}")
    for note in ledger["notes"]:
        click.echo(f"  note: {note}")


@click.group("paper")
def paper_group() -> None:
    """Paper trading accounts: simulated money only."""


@paper_group.command("open")
@click.argument("account_id")
@click.argument("definition", type=click.Path(exists=True, dir_okay=False))
@click.option("--config", "experiment", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--costs", required=True, help="Cost profile from config/backtest.json.")
@click.option("--capital", required=True, type=float)
@click.option("--start", required=True, type=_DATE)
def open_cmd(account_id: str, definition: str, experiment: str, costs: str,
             capital: float, start: datetime) -> None:
    """Open a simulated account for a contract or a ranking strategy."""
    try:
        kind, parsed, settings = _read(definition, experiment)
        account = paper.PaperAccount(
            account_id=account_id, kind=kind, definition=definition, experiment=experiment,
            cost_profile=costs, start=start.date(), starting_capital=capital,
            rules_hash=_hash(parsed, settings, costs),
            opened_at=datetime.now(timezone.utc).isoformat())
        folder = paper.open_account(_accounts_dir(), account)
    except ValueError as e:
        raise click.ClickException(str(e)) from e
    click.echo(f"opened {folder}")


@paper_group.command("advance")
@click.argument("account_id")
@click.option("--through", required=True, type=_DATE)
def advance_cmd(account_id: str, through: datetime) -> None:
    """Record what happened up to a day."""
    try:
        folder, account = paper.load_account(_accounts_dir(), account_id)
        added = paper.advance(folder, _source(account, through.date()), through.date())
    except ValueError as e:
        raise click.ClickException(str(e)) from e
    click.echo(f"added {len(added['values'])} days, {len(added['fills'])} fills")
    _show(account, paper.load_ledger(folder))


@paper_group.command("replay")
@click.argument("account_id")
@click.option("--through", required=True, type=_DATE)
def replay_cmd(account_id: str, through: datetime) -> None:
    """Step through past days one at a time, then compare with a backtest of them."""
    try:
        folder, account = paper.load_account(_accounts_dir(), account_id)
        source = _source(account, through.date())
        days = source.days(through.date())
        count = paper.replay(folder, source, days, progress=click.echo)
        differences = paper.compare(folder, source.backtest(days[-1]))
    except ValueError as e:
        raise click.ClickException(str(e)) from e
    _show(account, paper.load_ledger(folder))
    click.echo(f"\nstepped {count} days")
    if differences:
        raise click.ClickException("differs from the backtest:\n  " + "\n  ".join(differences))
    click.echo("matches the backtest of the same days: fills, daily values and holdings")


@paper_group.command("status")
@click.argument("account_id")
def status_cmd(account_id: str) -> None:
    """The account's record."""
    try:
        folder, account = paper.load_account(_accounts_dir(), account_id)
        _show(account, paper.load_ledger(folder))
    except ValueError as e:
        raise click.ClickException(str(e)) from e
