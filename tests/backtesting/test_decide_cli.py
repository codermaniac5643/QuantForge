"""The user answers open tie questions; nothing is preselected."""

import json

from click.testing import CliRunner

from quantforge.backtesting.contract import load_contract
from quantforge.cli.commands.backtest import contract_group
from tests.backtesting.test_contract_checker import make_contract


def open_contract(tmp_path):
    data = make_contract()
    data["ties"], data["decisions"] = [], []
    path = tmp_path / "demo.json"
    path.write_text(json.dumps(data))
    return path


def test_choice_is_recorded_with_its_decider(tmp_path):
    path = open_contract(tmp_path)
    result = CliRunner().invoke(contract_group, ["decide", str(path), "--by", "me"], input="3\n")
    assert result.exit_code == 0, result.output
    contract = load_contract(path)
    assert contract.ties[0].rule == "exit" and contract.decisions[0].decided_by == "me"
    assert contract.contract_version == 2


def test_enter_alone_chooses_nothing(tmp_path):
    path = open_contract(tmp_path)
    before = path.read_text()
    result = CliRunner().invoke(contract_group, ["decide", str(path), "--by", "me"], input="\n")
    assert result.exit_code != 0 and path.read_text() == before


def test_open_conventions_are_asked_too(tmp_path):
    path = open_contract(tmp_path)
    data = json.loads(path.read_text())
    data["indicators"]["sma10"]["kind"] = "ema"
    path.write_text(json.dumps(data))
    result = CliRunner().invoke(contract_group, ["decide", str(path), "--by", "me"], input="1\n2\n")
    assert result.exit_code == 0, result.output
    contract = load_contract(path)
    assert [(c.case, c.rule) for c in contract.conventions] == [("ema_start", "first_value")]
