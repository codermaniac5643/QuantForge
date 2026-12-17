# src/quantforge/cli/commands/paper.py
"""
quantforge backtest paper open|advance|replay|status   Simulated accounts

Simulated money only: nothing here talks to a broker.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import click

from quantforge.backtesting import paper, paper_review, ranking
from quantforge.backtesting.contract import load_contract
from quantforge.backtesting.costs import load_cost_profile
from quantforge.backtesting.experiment import load_backtest_paths
from quantforge.backtesting.paper_sources import ContractSource, RankingSource

_DATE = click.DateTime(["%Y-%m-%d"])


def _config_path() -> Path:
    return Path("config") / "backtest.json"


def _accounts_dir() -> Path:
    chosen = click.get_current_context().meta.get("accounts_dir")
    if chosen:
        return Path(chosen)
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


def _calendar():
    from quantforge.backtesting.data import calendar

    return calendar.Calendar.load(load_backtest_paths(_config_path()).data_dir,
                                  calendar.CalendarSettings(**json.loads(
                                      _config_path().read_text(encoding="utf-8"))["calendar"]))


def _source(account: paper.PaperAccount, through: date):
    kind, parsed, settings = _read(account.definition, account.experiment)
    if _hash(parsed, settings, account.cost_profile) != account.rules_hash:
        raise paper.PaperError("the rules, settings or costs changed since the account was opened")
    paths = load_backtest_paths(_config_path())
    if kind == "ranking":
        known = _calendar()
        return RankingSource(account, parsed, settings, paths=paths, app_config=_config_path(),
                             through=through, progress=click.echo,
                             last_day_of=known.last_day_of if known else None)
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
@click.option("--accounts-dir", type=click.Path(file_okay=False),
              help="Use another folder of accounts, e.g. paper_accounts/_replays for rehearsal ledgers.")
@click.pass_context
def paper_group(ctx: click.Context, accounts_dir: str | None) -> None:
    """Paper trading accounts: simulated money only."""
    ctx.meta["accounts_dir"] = accounts_dir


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


def _accounts() -> list[tuple[Path, paper.PaperAccount]]:
    base = _accounts_dir()
    if not base.is_dir():
        return []
    return [paper.load_account(base, p.name) for p in sorted(base.iterdir()) if (p / "account.json").is_file()]


def _review_months(account: paper.PaperAccount) -> list[int]:
    _, parsed, _ = _read(account.definition, account.experiment)
    parts = [c.rules for c in parsed.components] if hasattr(parsed, "components") else [parsed]
    return sorted({m for p in parts if hasattr(p.schedule, "trade_months") for m in p.schedule.trade_months})


@paper_group.command("update")
@click.option("--skip-accounts", is_flag=True, help="Update the data only.")
def update_cmd(skip_accounts: bool) -> None:
    """
    Bring the data up to the last finished trading day, then every open account.
    Run it in the morning: a day's NSE files appear after the close. It stops at
    the first step that fails and advances no account on partial data.
    """
    import pandas as pd

    from quantforge.backtesting.data import adjust, calendar, fno, members, nse
    from quantforge.backtesting.data.store import DatasetError
    from quantforge.cli.commands import backtest as b

    config, paths = json.loads(_config_path().read_text(encoding="utf-8")), load_backtest_paths(_config_path())
    data_dir, today = paths.data_dir, date.today()
    limits = nse.NseSettings(**config["nse_bhavcopy"])

    def step(name: str, action):
        click.echo(f"\n== {name}")
        try:
            return action()
        except (DatasetError, ValueError, OSError) as error:
            raise click.ClickException(f"stopped at '{name}': {error}\nNo account was advanced.") from error

    settings = calendar.CalendarSettings(**config["calendar"])
    getter = nse.http_getter(nse.NseSettings(**{**config["nse_bhavcopy"], "timeout_seconds": 30,
                                                "max_bytes": 2_000_000}))
    step("trading calendar", lambda: calendar.fetch(data_dir, settings, getter))
    known = calendar.Calendar.load(data_dir, settings)
    saved = nse.load_checkpoint(data_dir)["files"]
    start = date.fromisoformat(max(saved)) - timedelta(days=14) if saved else date(2010, 1, 1)

    def download():
        report = nse.download_until_done(data_dir, start, today - timedelta(days=1), limits,
                                         nse.http_getter(limits), today, progress=click.echo)
        if report.stopped or (report.failed and not report.retryable):
            raise DatasetError(report.stopped or f"{len(report.failed)} days failed")
        click.echo(f"downloaded {report.downloaded}, already had {report.already_had}")

    step("NSE daily files", download)
    step("read the files", lambda: nse.build(data_dir, limits.max_bytes, progress=click.echo))
    step("index members", lambda: members.build_members(data_dir, config["nifty50_members"]["series"],
                                                        config["nifty50_members"]["expected_counts"]))
    step("symbol changes and face values", lambda: click.echo(
        f"changed: {adjust.refresh_reference(data_dir, adjust.AdjustSettings(**config['nse_adjust']), getter) or 'none'}"))
    report = step("F&O lists", lambda: fno.fetch(
        data_dir, fno.FnoSettings(**config["nse_fno"]), limits, nse.http_getter(limits),
        progress=click.echo, last_day_of=known.last_day_of if known else None))
    if report["missing"]:
        raise click.ClickException(f"F&O lists missing for {', '.join(report['missing'])}; "
                                   "run again later. No account was advanced.")
    newest = max(pd.read_parquet(f, columns=["date"]).date.max()
                 for f in sorted((nse.root(data_dir) / "daily").glob("*.parquet")))
    through = newest.date()
    click.echo(f"\ndata runs through {through}")
    try:
        if not skip_accounts:
            _advance_accounts(through)
    finally:
        _chart_data()


def _chart_data() -> None:
    """Last and never fatal: the chart page's data. A failure here leaves the accounts as they are."""
    from quantforge.cli.commands.charts import build_charts

    click.echo("\n== chart page data")
    try:
        build_charts(Path.cwd())
    except Exception as error:      # noqa: BLE001 - charts are display only
        click.echo(f"chart data NOT refreshed ({error}); run `quantforge charts build` later")


def _advance_accounts(through: date) -> None:
    from quantforge.agent.policy import load_policy
    from quantforge.backtesting.data.store import DatasetError
    from quantforge.agent.settings import load_settings

    defaults = load_policy(Path("config") / "agent_policy.json")[0].alert_defaults
    failed = 0
    for folder, account in _accounts():
        held = load_settings(_accounts_dir(), account.account_id, defaults)
        if held.frozen:
            click.echo(f"{account.account_id}: FROZEN, not advanced ({held.frozen_reason or 'no reason given'})")
            continue
        ledger = paper.load_ledger(folder)
        done = ledger["through"]
        waiting = paper_review.pending(folder, ledger)
        if waiting:
            click.echo(f"{account.account_id}: WAITING for your decision on the review list of {waiting['decided']} "
                       f"({len(waiting['orders'])} orders): open the Review page or run "
                       f"`quantforge backtest paper review show {account.account_id}`. Not advanced.")
            continue
        if done and date.fromisoformat(done) >= through:
            click.echo(f"{account.account_id}: already through {done}")
            continue
        try:
            added = paper.advance(folder, _source(account, through), through)
        except (ValueError, DatasetError) as error:
            failed += 1
            click.echo(f"{account.account_id}: NOT advanced: {error}")
            continue
        click.echo(f"{account.account_id}: +{len(added['values'])} days, +{len(added['fills'])} fills")
    if failed:
        raise click.ClickException(f"{failed} account(s) were not advanced")


@paper_group.command("signals")
def signals_cmd() -> None:
    """For each account: where it stands and when its next review is."""
    known = _calendar()
    if known is None:
        raise click.ClickException("no calendar: run `quantforge backtest data calendar fetch` first")
    today = date.today()
    for folder, account in _accounts():
        ledger = paper.load_ledger(folder)
        click.echo(f"\n{account.account_id} (SIMULATED), recorded through {ledger['through'] or 'nothing yet'}"
                   + (" - FROZEN" if (folder / "settings.json").is_file()
                      and json.loads((folder / "settings.json").read_text()).get("frozen") else ""))
        months = _review_months(account)
        if not months:
            click.echo("  trades on its own daily signals; no fixed review day")
        for ahead in range(0, 130):
            month_start = date(today.year + (today.month - 1 + ahead // 30) // 12,
                               (today.month - 1 + ahead // 30) % 12 + 1, 1)
            if month_start.month in months:
                day, certain = known.last_trading_day(month_start.year, month_start.month)
                if day >= today:
                    click.echo(f"  next review: close of {day}"
                               + ("" if certain else " (holidays for that year not published: a guess)")
                               + "; the new list is computed from that day's files, available the next morning")
                    break
        if ledger["notes"]:
            for note in ledger["notes"]:
                click.echo(f"  note: {note}")


@paper_group.command("llm-spend")
@click.option("--days", default=7, show_default=True, help="How many days back to list.")
def llm_spend_cmd(days: int) -> None:
    """What the agent's language model has cost, against the daily limit."""
    from quantforge.config.loader import load_agents_llm_config
    from quantforge.llm.daily_budget import DailySpendGuard, SpendLogError

    try:
        config = load_agents_llm_config(Path("config"))
        guard = DailySpendGuard(config, Path.cwd() / config.spend_log)
        today = guard.today()
        click.echo(f"model {config.provider.model} ({'on' if config.enabled else 'OFF'}); "
                   f"limit ${today.limit_usd:.4f} a day, resets at midnight {config.timezone}")
        for back in range(days):
            day = today.day - timedelta(days=back)
            spent = guard.spend_on(day)
            marker = "" if spent.spent_usd < config.budget.warn_at_usd_per_day else "  (past the warning level)"
            click.echo(f"  {day}: ${spent.spent_usd:.4f} in {spent.calls} calls{marker}")
        click.echo(f"left today: ${today.remaining_usd:.4f}")
    except (ValueError, SpendLogError, OSError) as error:
        raise click.ClickException(str(error)) from error


@paper_group.command("status")
@click.argument("account_id")
def status_cmd(account_id: str) -> None:
    """The account's record."""
    try:
        folder, account = paper.load_account(_accounts_dir(), account_id)
        _show(account, paper.load_ledger(folder))
    except ValueError as e:
        raise click.ClickException(str(e)) from e


# ── Review-day gate ──────────────────────────────────────────────────────────

@paper_group.group("review")
def review_group() -> None:
    """The review-day list each account waits on: show it, approve it or reject it."""


@review_group.command("show")
@click.argument("account_id")
def review_show_cmd(account_id: str) -> None:
    """The waiting list of one account: sell, trim, buy, add or keep, with values."""
    folder, _ = paper.load_account(_accounts_dir(), account_id)
    ledger = paper.load_ledger(folder)
    waiting = paper_review.pending(folder, ledger)
    if not waiting:
        last = paper_review.decisions(folder)
        click.echo("nothing waits for a decision" + (f"; last: {last[-1]['decided']} {last[-1]['decision']}"
                                                     if last else ""))
        return
    known = _calendar()
    click.echo(f"{account_id} (SIMULATED): review of {waiting['decided']}, fills at the open of "
               f"{paper_review.fill_day(waiting['decided'], known)}; decide before "
               f"{paper_review.deadline(waiting['decided'], known):%Y-%m-%d %H:%M} IST")
    for o in waiting["orders"]:
        click.echo(f"  {o['action']:<5} {o['asset']:<14} now ₹{o['held_value']:>12,.0f} -> ₹{o['target_value']:>12,.0f}")


def _decide(account_id: str, decision: str, by: str, note: str) -> dict:
    folder, _ = paper.load_account(_accounts_dir(), account_id)
    ledger = paper.load_ledger(folder)
    waiting = paper_review.pending(folder, ledger)
    if not waiting:
        raise click.ClickException("nothing waits for a decision")
    if decision == "rejected":
        from quantforge.cli.commands.agent import _runtime

        result = _runtime().call("owner", by, "freeze_account",
                                 {"account": account_id, "reason": f"review of {waiting['decided']} rejected: {note}"[:300]})
        if result.outcome != "executed":
            raise click.ClickException(f"the account could not be frozen ({result.outcome}: {result.reason}); "
                                       "nothing was recorded")
    try:
        return paper_review.decide(folder, ledger, waiting["decided"], decision, by, note, _calendar())
    except paper_review.ReviewError as error:
        raise click.ClickException(str(error)) from error


@review_group.command("approve")
@click.argument("account_id")
@click.option("--by", required=True, help="Your name (recorded with the decision).")
@click.option("--note", default="", help="Optional note.")
def review_approve_cmd(account_id: str, by: str, note: str) -> None:
    """Approve the waiting list: the next `paper update` records its fills."""
    entry = _decide(account_id, "approved", by, note)
    click.echo(f"approved the review of {entry['decided']}" + (" (LATE: after the fill day's open)" if entry["late"] else ""))


@review_group.command("reject")
@click.argument("account_id")
@click.option("--by", required=True, help="Your name (recorded with the decision).")
@click.option("--note", required=True, help="Why the list is rejected.")
def review_reject_cmd(account_id: str, by: str, note: str) -> None:
    """Reject the waiting list: the account is frozen and not advanced."""
    entry = _decide(account_id, "rejected", by, note)
    click.echo(f"rejected the review of {entry['decided']}; {account_id} is frozen")
