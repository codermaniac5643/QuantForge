"""The review-day gate: the waiting list, decisions, and `paper update` refusing to move past it."""

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from click.testing import CliRunner

from quantforge.backtesting import paper, paper_review

ROOT = Path(__file__).resolve().parents[2]


def account(folder: Path, account_id: str = "a") -> Path:
    made = paper.PaperAccount(account_id=account_id, kind="ranking", definition="d", experiment="e",
                              cost_profile="c", start=date(2021, 1, 1), starting_capital=1000,
                              rules_hash="h", opened_at="t")
    return paper.open_account(folder, made)


def with_waiting(folder: Path, decided: str = "2021-12-31") -> dict:
    ledger = paper.load_ledger(folder)
    ledger.update({
        "through": decided,
        "values": [{"date": decided, "equity": 1000.0, "cash": 400.0, "costs": 0.0}],
        "holdings": [{"asset": "KEEP", "units": 2.0, "price": 100.0, "value": 200.0},
                     {"asset": "OUT", "units": 4.0, "price": 50.0, "value": 200.0},
                     {"asset": "BIG", "units": 2.0, "price": 100.0, "value": 200.0}],
        "waiting": {"decided": decided, "orders": [
            {"asset": "BIG", "target_value": 300.0}, {"asset": "KEEP", "target_value": 200.5},
            {"asset": "NEW", "target_value": 250.0}, {"asset": "OUT", "target_value": 0.0}]},
    })
    (folder / "ledger.json").write_text(json.dumps(ledger))
    return ledger


def test_orders_say_what_changes_against_holdings(tmp_path):
    ledger = with_waiting(account(tmp_path))
    rows = {o["asset"]: o for o in paper_review.orders(ledger)}
    assert {k: v["action"] for k, v in rows.items()} == {"OUT": "sell", "NEW": "buy", "BIG": "add", "KEEP": "keep"}
    assert rows["OUT"]["change"] == -200 and rows["NEW"]["held_value"] == 0 and rows["BIG"]["last_price"] == 100
    assert [o["action"] for o in paper_review.orders(ledger)] == ["sell", "buy", "add", "keep"]


def test_a_decision_is_recorded_once_and_clears_the_list(tmp_path):
    folder = account(tmp_path)
    ledger = with_waiting(folder)
    assert paper_review.pending(folder, ledger)["decided"] == "2021-12-31"
    early = datetime(2022, 1, 2, 12, tzinfo=timezone.utc)
    entry = paper_review.decide(folder, ledger, "2021-12-31", "approved", "kushal", now=early)
    assert entry["fill_day"] == "2022-01-03" and entry["late"] is False and entry["orders"] == 4
    assert paper_review.pending(folder, ledger) is None
    with pytest.raises(paper_review.ReviewError, match="already decided"):
        paper_review.decide(folder, ledger, "2021-12-31", "rejected", "kushal", "no", now=early)
    assert len(paper_review.decisions(folder)) == 1


def test_late_and_refused_decisions(tmp_path):
    folder = account(tmp_path)
    ledger = with_waiting(folder)
    for by in ("agent", "Agent ", ""):
        with pytest.raises(paper_review.ReviewError, match="only a person"):
            paper_review.decide(folder, ledger, "2021-12-31", "approved", by)
    with pytest.raises(paper_review.ReviewError, match="say why"):
        paper_review.decide(folder, ledger, "2021-12-31", "rejected", "kushal", " ")
    with pytest.raises(paper_review.ReviewError, match="no waiting review list"):
        paper_review.decide(folder, ledger, "2021-06-30", "approved", "kushal")
    at_open = datetime(2022, 1, 3, 3, 45, tzinfo=timezone.utc)        # 09:15 IST on the fill day
    assert paper_review.decide(folder, ledger, "2021-12-31", "approved", "kushal", now=at_open)["late"] is True


def test_update_does_not_advance_an_account_whose_list_waits(tmp_path, monkeypatch):
    from quantforge.cli.commands import paper as paper_cli

    folder = account(tmp_path)
    with_waiting(folder)
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(paper_cli, "_accounts_dir", lambda: tmp_path)
    monkeypatch.setattr(paper_cli, "_accounts", lambda: [paper.load_account(tmp_path, "a")])

    def must_not_run(*_):
        raise AssertionError("advanced past an undecided list")
    monkeypatch.setattr(paper_cli, "_source", must_not_run)
    lines = []
    monkeypatch.setattr(paper_cli.click, "echo", lambda text="", **_: lines.append(str(text)))
    paper_cli._advance_accounts(date(2022, 1, 5))
    assert any("WAITING for your decision" in line for line in lines)


def test_review_commands(tmp_path, monkeypatch):
    from quantforge.cli.commands import paper as paper_cli

    folder = account(tmp_path)
    with_waiting(folder)
    monkeypatch.setattr(paper_cli, "_accounts_dir", lambda: tmp_path)
    monkeypatch.setattr(paper_cli, "_calendar", lambda: None)
    runner = CliRunner()
    shown = runner.invoke(paper_cli.review_group, ["show", "a"])
    assert shown.exit_code == 0 and "sell  OUT" in shown.output and "2022-01-03" in shown.output
    refused = runner.invoke(paper_cli.review_group, ["approve", "a", "--by", "agent"])
    assert refused.exit_code != 0 and "only a person" in refused.output
    done = runner.invoke(paper_cli.review_group, ["approve", "a", "--by", "kushal"])
    assert done.exit_code == 0 and "approved the review of 2021-12-31" in done.output
    assert "nothing waits" in runner.invoke(paper_cli.review_group, ["show", "a"]).output
