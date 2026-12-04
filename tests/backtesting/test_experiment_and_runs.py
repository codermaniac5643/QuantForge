"""Experiment config, fingerprint, results folder, run records (Milestone 19)."""

import uuid
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from quantforge.backtesting.contract import StrategyContract, load_contract
from quantforge.backtesting.experiment import (
    ExperimentConfig, create_run_folder, load_backtest_paths, run_fingerprint,
)
from quantforge.database.base import Base
from quantforge.database.models.backtest import BacktestRunRecord
from quantforge.database.models.paper import PaperRecord
from quantforge.database.models.strategy import StrategyRecord
from quantforge.database.repositories.backtest import BacktestRunRepository
from quantforge.models.states import PaperState
from tests.backtesting.test_contract_checker import make_contract

REPO = Path(__file__).resolve().parents[2]
TEST_DB_URL = "postgresql://postgres:postgres@localhost:5432/quantforge_test"


def config(**changes):
    data = dict(experiment_id="e1", contract_id="demo", datasets={"a": "d1", "b": "d2"},
                start="1973-01-01", end="2012-12-31", starting_capital=100000, currency="USD",
                metric_convention="monthly_excess", cost_profile="test_costs", missing_bars="skip",
                held_without_price="hold", data_fidelity="proxy")
    return ExperimentConfig(**{**data, **changes})


def contract():
    return StrategyContract.model_validate(make_contract())


@pytest.mark.parametrize("bad", [{"end": "1970-01-01"}, {"starting_capital": 0}, {"datasets": {}},
                                 {"cost_profile": "as_paper"}, {"cost_profile": "none"}])
def test_config_refuses(bad):
    with pytest.raises(ValidationError):
        config(**bad)


def test_costs_must_be_chosen_on_every_run():
    chosen = config().model_dump()
    del chosen["cost_profile"]
    with pytest.raises(ValidationError, match="cost_profile"):
        ExperimentConfig(**chosen)


def test_fingerprint_is_stable_and_follows_every_input():
    c, hashes = contract(), {"d1": "x", "d2": "y"}
    first = run_fingerprint(c, config(), hashes, "1")
    assert first == run_fingerprint(c, config(), dict(reversed(hashes.items())), "1")
    others = [run_fingerprint(c, config(starting_capital=5), hashes, "1"),
              run_fingerprint(c, config(), {**hashes, "d2": "z"}, "1"),
              run_fingerprint(c, config(), hashes, "2")]
    assert len({first, *others}) == 4
    with pytest.raises(ValueError, match="d2"):
        run_fingerprint(c, config(), {"d1": "x"}, "1")


def test_run_folder_is_never_overwritten(tmp_path):
    create_run_folder(tmp_path, "r1", contract(), config(), "f")
    with pytest.raises(FileExistsError):
        create_run_folder(tmp_path, "r1", contract(), config(), "f")


def test_repository_contracts_parse_and_paths_load():
    files = sorted((REPO / "backtest_contracts").glob("*.json"))
    assert files
    for path in files:
        c = load_contract(path)
        assert c.contract_id == path.stem
        assert all((REPO / d.recorded_in).is_file() for d in c.decisions)
    assert load_backtest_paths(REPO / "config" / "backtest.json").data_dir == Path("market_data")


@pytest.fixture(scope="module")
def engine():
    engine = create_engine(TEST_DB_URL)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine):
    connection = engine.connect()
    transaction = connection.begin()
    s = sessionmaker(bind=connection)()
    yield s
    s.close()
    transaction.rollback()
    connection.close()


def test_run_record_finishes_once(session):
    paper = PaperRecord(id=uuid.uuid4(), title="t", authors=[], keywords=[], sources=[],
                        state=PaperState.PROCESSED.value)
    session.add(paper)
    session.flush()
    spec = StrategyRecord(id=uuid.uuid4(), paper_id=paper.id, completeness_class="complete_strategy",
                          extracted_by="human", status="approved")
    session.add(spec)
    session.flush()
    repo = BacktestRunRepository(session)
    run = repo.create(BacktestRunRecord(strategy_id=spec.id, contract_id="demo", contract_version=1,
                                        fingerprint="f" * 64, status="RUNNING", results_path="x"))
    assert repo.finish(run.id, "BACKTESTED", {"cagr": 0.1}).metrics == {"cagr": 0.1}
    with pytest.raises(ValueError, match="already"):
        repo.finish(run.id, "FAILED")
    with pytest.raises(ValueError, match="unknown"):
        repo.finish(run.id, "GREAT")
    assert [r.id for r in repo.list_for_strategy(spec.id)] == [run.id]
