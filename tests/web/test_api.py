"""The app's API: sign-in on every route, the review gate, owner-only changes and background jobs."""

import json
import uuid
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from quantforge.backtesting import paper, paper_review
from quantforge.web.api import Backend
from quantforge.web.jobs import JobQueue
from quantforge.web.server import create_app
from tests.conftest import TEST_PASSWORD, TEST_USER, sign_in

ROOT = Path(__file__).resolve().parents[2]


class FakeRuntime:
    def __init__(self) -> None:
        self.calls, self.decisions, self.outcome = [], [], "executed"
        self.waiting = []
        self.sink = SimpleNamespace(pending=lambda: self.waiting)

    def call(self, role, actor, tool, arguments=None, reason=""):
        self.calls.append((role, actor, tool, arguments))
        return SimpleNamespace(outcome=self.outcome, reason="policy says no" if self.outcome != "executed" else "",
                               result={}, call_id=uuid.uuid4())

    def approve(self, approval_id, by, note="", role="owner"):
        self.decisions.append(("approve", approval_id, by, role))
        return SimpleNamespace(outcome="approved_executed", reason="")

    def reject(self, approval_id, by, note="", role="owner"):
        self.decisions.append(("reject", approval_id, by, role))


class FakeRunner:
    def __init__(self, outputs=None) -> None:
        self.runs, self.outputs = [], outputs or {}

    def __call__(self, args, cwd, timeout):
        self.runs.append(list(args))
        return self.outputs.get(args[1], (0, "{}"))


def open_account(accounts: Path, account_id: str = "paper_test") -> Path:
    made = paper.PaperAccount(account_id=account_id, kind="ranking", definition="d", experiment="e",
                              cost_profile="c", start=date(2021, 12, 1), starting_capital=1000,
                              rules_hash="h", opened_at="t")
    folder = paper.open_account(accounts, made)
    ledger = paper.load_ledger(folder)
    ledger.update({"through": "2021-12-31",
                   "values": [{"date": "2021-12-30", "equity": 1000.0, "cash": 1000.0, "costs": 0.0},
                              {"date": "2021-12-31", "equity": 1000.0, "cash": 600.0, "costs": 0.0}],
                   "holdings": [{"asset": "OLD", "units": 4.0, "price": 100.0, "value": 400.0}],
                   "fills": [{"date": "2021-12-30", "asset": "OLD", "units": 4.0, "price": 100.0, "cost": 0.0,
                              "reason": "rebalance"}],
                   "waiting": {"decided": "2021-12-31", "orders": [{"asset": "NEW", "target_value": 500.0},
                                                                   {"asset": "OLD", "target_value": 0.0}]}})
    (folder / "ledger.json").write_text(json.dumps(ledger))
    return folder


@pytest.fixture
def setup(auth_service, session_factory, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "config").symlink_to(ROOT / "config")
    accounts = tmp_path / "accounts"
    accounts.mkdir()
    folder = open_account(accounts)
    built = tmp_path / "ui"
    built.mkdir()
    (built / "index.html").write_text('<div id="root"></div><script type="module" src="/app/assets/x.js"></script>')
    runtime, runner, cli = FakeRuntime(), FakeRunner(), FakeRunner()
    backend = Backend(root=root, accounts_dir=accounts, data_dir=tmp_path / "data", sessions=session_factory,
                      runtime=lambda: runtime, calendar=lambda: None, jobs=JobQueue(root, runner=runner), cli=cli,
                      today=lambda: date(2022, 1, 1))
    app = create_app(ROOT, data_dir=tmp_path / "data", accounts_dir=accounts, auth=auth_service,
                     extra_hosts={"testserver"}, backend=backend, app_dir=built)
    client = TestClient(app)
    return SimpleNamespace(client=client, runtime=runtime, runner=runner, cli=cli, folder=folder,
                           backend=backend, root=root)


def test_every_app_route_needs_sign_in_and_changes_need_csrf(setup):
    web = setup.client
    for path in ("/api/overview", "/api/accounts", "/api/reviews", "/api/papers", "/api/audit", "/api/jobs",
                 "/api/system", "/api/backtests", "/api/agent/approvals"):
        assert web.get(path).status_code == 401, path
    assert web.post("/api/reviews/paper_test/approve", json={"decided": "2021-12-31"}).status_code == 401
    page = web.get("/app/", follow_redirects=False)
    assert page.status_code == 303 and page.headers["location"].startswith("/signin/")
    sign_in(web)
    token = web.headers.pop("X-CSRF-Token")
    assert web.post("/api/accounts/paper_test/freeze", json={"reason": "x"}).status_code == 403
    web.headers["X-CSRF-Token"] = token
    assert web.get("/app/").status_code == 200 and "/app/assets/x.js" in web.get("/app/").text
    assert web.get("/", follow_redirects=False).headers["location"] == "/app/"


def test_replays_are_labelled_and_kept_apart_from_live_accounts(setup):
    web = setup.client
    sign_in(web)
    open_account(setup.folder.parent / "_replays", "replay_test")   # a stepped-through past period
    assert [a["account"] for a in web.get("/api/accounts").json()] == ["paper_test"]
    overview = web.get("/api/overview").json()
    assert [a["account"] for a in overview["accounts"]] == ["paper_test"]
    listed = web.get("/api/replays").json()
    assert [a["account"] for a in listed] == ["replay_test"]
    assert listed[0]["replay"] is True and listed[0]["replay_from"] == "2021-12-30"
    detail = web.get("/api/replays/replay_test").json()
    assert detail["facts"]["replay"] is True and detail["review"] is None and detail["decisions"] == []
    assert all(h["live"] is None for h in detail["holdings"])
    # A replay is not a live account: nothing in the live routes reaches it, and nothing changes it.
    assert web.get("/api/accounts/replay_test").status_code == 404
    assert web.post("/api/accounts/replay_test/freeze", json={"reason": "x"}).status_code == 404
    assert web.get("/api/replays/paper_test").status_code == 404
    assert [r["orders"] for r in web.get("/api/reviews").json()["accounts"] if r["account"] == "replay_test"] == []


def test_a_hosted_copy_answers_only_its_own_name_and_sets_secure_cookies(setup, auth_service, tmp_path):
    from quantforge.web.production import Production

    hosted = create_app(ROOT, data_dir=tmp_path / "data", accounts_dir=setup.folder.parent, auth=auth_service,
                        backend=setup.backend, app_dir=tmp_path / "ui",
                        production=Production("qf.example.com", 10000, None, None))
    web = TestClient(hosted, base_url="https://qf.example.com")
    done = web.post("/api/auth/login", json={"username": TEST_USER, "password": TEST_PASSWORD},
                    headers={"origin": "https://qf.example.com"})
    assert done.status_code == 200
    cookies = done.headers.get_list("set-cookie")
    assert len(cookies) == 2 and all("Secure" in c for c in cookies)
    assert any("HttpOnly" in c and "qf_session" in c for c in cookies)
    other = TestClient(hosted, base_url="https://evil.example.org")
    assert other.get("/api/overview").status_code == 400            # unknown host
    # the local copy still sets no Secure flag, which would stop a browser sending it over plain http
    local = setup.client.post("/api/auth/login", json={"username": TEST_USER, "password": TEST_PASSWORD})
    assert all("Secure" not in c for c in local.headers.get_list("set-cookie"))


def test_only_the_chart_page_may_be_framed_and_only_by_this_server(setup):
    sign_in(setup.client)
    charts = setup.client.get("/charts/")
    assert charts.headers["x-frame-options"] == "SAMEORIGIN"
    assert "frame-ancestors 'self'" in charts.headers["content-security-policy"]
    for path in ("/app/", "/api/accounts"):
        page = setup.client.get(path)
        assert page.headers["x-frame-options"] == "DENY", path
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"], path


def test_app_page_says_how_to_build_when_the_build_is_missing(auth_service, session_factory, tmp_path):
    app = create_app(ROOT, data_dir=tmp_path / "data", accounts_dir=tmp_path, auth=auth_service,
                     extra_hosts={"testserver"}, app_dir=tmp_path / "missing")
    web = TestClient(app)
    sign_in(web)
    page = web.get("/app/")
    assert page.status_code == 503 and "npm run ui:build" in page.text


def test_overview_and_account_detail(setup):
    sign_in(setup.client)
    overview = setup.client.get("/api/overview").json()
    assert overview["reviews_waiting"] == [{"account": "paper_test", "decided": "2021-12-31", "orders": 2}]
    assert overview["accounts"][0]["value"] == 1000 and overview["money"] == 1000
    detail = setup.client.get("/api/accounts/paper_test").json()
    assert detail["holdings"][0]["asset"] == "OLD" and detail["fills_total"] == 1
    assert detail["curve"]["equity"] == [1000.0, 1000.0]
    assert [o["action"] for o in detail["review"]["orders"]] == ["sell", "buy"]
    assert setup.client.get("/api/accounts/nope").status_code == 404
    assert setup.client.get("/api/accounts/..%2Fsecret").status_code == 404


def test_review_list_is_approved_once_by_the_signed_in_user(setup):
    web = setup.client
    sign_in(web)
    listing = web.get("/api/reviews").json()["accounts"][0]
    assert listing["fill_day"] == "2022-01-03" and listing["buys"] == 500 and listing["sells"] == 400
    assert web.post("/api/reviews/paper_test/approve", json={"decided": "2021-06-30"}).status_code == 409
    done = web.post("/api/reviews/paper_test/approve", json={"decided": "2021-12-31", "note": "fine"})
    assert done.status_code == 200 and done.json()["by"] == TEST_USER
    assert web.post("/api/reviews/paper_test/approve", json={"decided": "2021-12-31"}).status_code == 409
    assert setup.runtime.calls == []                            # approving freezes nothing
    assert len(paper_review.decisions(setup.folder)) == 1


def test_rejecting_freezes_through_the_owner_runtime_first(setup):
    web = setup.client
    sign_in(web)
    assert web.post("/api/reviews/paper_test/reject", json={"decided": "2021-12-31"}).status_code == 400
    setup.runtime.outcome = "denied"
    refused = web.post("/api/reviews/paper_test/reject", json={"decided": "2021-12-31", "note": "too many"})
    assert refused.status_code == 409 and paper_review.decisions(setup.folder) == []
    setup.runtime.outcome = "executed"
    done = web.post("/api/reviews/paper_test/reject", json={"decided": "2021-12-31", "note": "too many"})
    assert done.status_code == 200 and done.json()["decision"] == "rejected"
    role, actor, tool, args = setup.runtime.calls[-1]
    assert (role, actor, tool, args["account"]) == ("owner", TEST_USER, "freeze_account", "paper_test")


def test_freeze_needs_a_reason_and_goes_through_the_runtime(setup):
    web = setup.client
    sign_in(web)
    assert web.post("/api/accounts/paper_test/freeze", json={}).status_code == 400
    assert web.post("/api/accounts/paper_test/freeze", json={"reason": "holiday"}).status_code == 200
    assert web.post("/api/accounts/paper_test/unfreeze", json={"reason": "back"}).status_code == 200
    assert [c[2] for c in setup.runtime.calls] == ["freeze_account", "unfreeze_account"]


def test_agent_requests_are_decided_as_owner(setup):
    web = setup.client
    sign_in(web)
    ident = uuid.uuid4()
    setup.runtime.waiting = [SimpleNamespace(id=ident, tool="set_alert", account="paper_test", arguments={"x": 1},
                                             requested_by="agent", reason="drawdown is close",
                                             requested_at=pd.Timestamp("2022-01-01", tz="UTC"),
                                             expires_at=pd.Timestamp("2022-01-02", tz="UTC"))]
    assert web.get("/api/agent/approvals").json()[0]["tool"] == "set_alert"
    assert web.post(f"/api/agent/approvals/{ident}/approve", json={}).json()["outcome"] == "approved_executed"
    assert web.post(f"/api/agent/approvals/{ident}/reject", json={"note": "no"}).json()["outcome"] == "rejected"
    assert [(d[0], d[2], d[3]) for d in setup.runtime.decisions] == [("approve", TEST_USER, "owner"),
                                                                      ("reject", TEST_USER, "owner")]
    assert web.post("/api/agent/approvals/not-an-id/approve", json={}).status_code == 404


def test_extraction_is_paid_and_must_be_confirmed(setup):
    web = setup.client
    sign_in(web)
    paper_id = str(uuid.uuid4())
    refused = web.post(f"/api/papers/{paper_id}/extract", json={})
    assert refused.status_code == 400 and "paid" in refused.json()["detail"]
    job = web.post(f"/api/papers/{paper_id}/extract", json={"confirm_paid": True}).json()
    assert job["kind"] == "extract" and job["by"] == TEST_USER and "args" not in job
    assert setup.backend.jobs.wait()
    assert setup.runner.runs == [["strategy", "extract", "single", paper_id, "--json"]]


def test_arxiv_import_checks_the_id_then_downloads(setup):
    web = setup.client
    sign_in(web)
    paper_id = str(uuid.uuid4())
    setup.runner.outputs["add"] = (0, json.dumps({"paper_id": paper_id, "state": "discovered"}))
    assert web.post("/api/papers/arxiv", json={"arxiv_id": "rm -rf /"}).status_code == 400
    assert web.post("/api/papers/arxiv", json={"arxiv_id": "https://arxiv.org/abs/2412.14361"}).status_code == 200
    assert setup.backend.jobs.wait()
    assert setup.backend.jobs.wait()
    assert setup.runner.runs == [["research", "add", "--source", "arxiv", "--id", "2412.14361", "--json"],
                                 ["research", "acquire", "--paper-id", paper_id, "--json"]]


def test_pdf_upload_is_checked_and_its_temp_file_removed(setup):
    web = setup.client
    sign_in(web)
    assert web.post("/api/papers/upload?title=Some+paper", content=b"<html>").status_code == 400
    assert web.post("/api/papers/upload?title=Some+paper&source=Bad Name", content=b"%PDF-1.7").status_code == 400
    ok = web.post("/api/papers/upload?title=Some+paper&abstract=About+it", content=b"%PDF-1.7 body")
    assert ok.status_code == 200
    assert setup.backend.jobs.wait()
    args = setup.runner.runs[0]
    assert args[:2] == ["research", "ingest"] and "--process" in args and args[args.index("--title") + 1] == "Some paper"
    stored = Path(args[args.index("--file") + 1])
    assert stored.parent == setup.root / "research_library" / "_uploads" and not stored.exists()


def test_spec_decisions_name_the_signed_in_reviewer(setup):
    web = setup.client
    sign_in(web)
    spec_id = str(uuid.uuid4())
    assert web.post(f"/api/specs/{spec_id}/approve", json={}).status_code == 400
    assert web.post(f"/api/specs/{spec_id}/approve", json={"formulas_checked": True}).status_code == 200
    assert web.post(f"/api/specs/{spec_id}/reject", json={}).status_code == 400
    assert web.post(f"/api/specs/{spec_id}/reject", json={"notes": "formula 3 is wrong"}).status_code == 200
    assert setup.cli.runs == [
        ["strategy", "review", "approve", spec_id, "--reviewer", TEST_USER, "--yes", "--formulas-checked"],
        ["strategy", "review", "reject", spec_id, "--reviewer", TEST_USER, "--notes", "formula 3 is wrong"]]
    assert web.get(f"/api/specs/{spec_id}").status_code == 404


def test_backtest_runs_show_final_capital(setup):
    sign_in(setup.client)
    run = setup.root / "backtest_results" / "run_one"
    run.mkdir(parents=True)
    days = pd.bdate_range("2020-01-01", "2021-12-31")
    pd.DataFrame({"equity": [100_000 * (1.1 ** (i / 252)) for i in range(len(days))]}, index=days).to_parquet(
        run / "equity.parquet")
    (run / "report.md").write_text("# Report")
    listing = setup.client.get("/api/backtests").json()
    assert listing[0]["id"] == "run_one" and listing[0]["starting_capital"] == 100_000
    assert listing[0]["final_capital"] > 100_000 and listing[0]["max_drawdown_pct"] == 0
    detail = setup.client.get("/api/backtests/run_one").json()
    assert detail["report"] == "# Report" and detail["curve"]["series"][0]["equity"][-1] == listing[0]["final_capital"]
    stacked = setup.root / "backtest_results" / "run_two"
    stacked.mkdir()
    two = pd.DataFrame({"date": list(days[:3]) * 2, "equity": [100, 110, 121, 100, 90, 81],
                        "case": ["a/chosen"] * 3 + ["a/no_costs"] * 3})
    two.to_parquet(stacked / "equity.parquet")
    cases = {c["case"]: c for c in setup.client.get("/api/backtests/run_two").json()["cases"]}
    assert cases["a/chosen"]["final_capital"] == 121 and cases["a/chosen"]["max_drawdown_pct"] == 0
    assert cases["a/no_costs"]["final_capital"] == 81 and cases["a/no_costs"]["max_drawdown_pct"] == 19
    assert setup.client.get("/api/backtests/..").status_code == 404


def test_audit_and_papers_read_the_database(setup):
    sign_in(setup.client)
    audit = setup.client.get("/api/audit").json()
    assert any(row["event"] == "login_ok" and row["username"] == TEST_USER for row in audit["sign_in"])
    assert isinstance(setup.client.get("/api/papers").json(), list)


def test_jobs_run_one_at_a_time_and_always_call_the_follow_up(tmp_path):
    seen = []
    queue = JobQueue(tmp_path, runner=lambda args, cwd, timeout: (1, "boom") if args == ["bad"] else (0, "ok"))
    queue.submit("x", "bad one", "me", ["bad"], then=lambda job: seen.append(job.state))
    queue.submit("x", "good one", "me", ["good"], subject="p1", then=lambda job: seen.append(job.state))
    assert queue.wait()
    assert sorted(seen) == ["done", "failed"]
    assert {j.label: j.exit_code for j in queue.all()} == {"bad one": 1, "good one": 0}
    assert queue.busy_with("p1") is None


def test_strategies_link_rules_runs_and_paper_accounts(setup):
    web = setup.client
    sign_in(web)
    (setup.root / "backtest_rankings").mkdir()
    (setup.root / "backtest_rankings" / "mine.json").write_text(json.dumps(
        {"contract_id": "mine", "title": "My ranking", "spec_id": "none: written by hand", "sources": ["a note"]}))
    account = json.loads((setup.folder / "account.json").read_text())
    account["definition"] = "backtest_rankings/mine.json"
    (setup.folder / "account.json").write_text(json.dumps(account))
    run = setup.root / "backtest_results" / "mine_run"
    run.mkdir(parents=True)
    (run / "config.json").write_text(json.dumps({"config": {"contract_id": "mine", "experiment_id": "mine_x",
        "start": "2020-01-01", "end": "2021-12-31", "starting_capital": 100000, "currency": "INR"}}))
    (run / "metrics.json").write_text(json.dumps({"main": "m/chosen", "cases": {"m/chosen": {
        "annual_return": 0.12, "max_drawdown": 0.2, "sharpe_ratio": 0.8, "final_equity": 125000}}}))
    listing = {x["id"]: x for x in web.get("/api/strategies").json()}
    mine = listing["mine"]
    assert mine["kind"] == "ranking" and mine["spec_note"] == "none: written by hand" and mine["accounts"] == ["paper_test"]
    assert mine["runs"][0]["final_capital"] == 125000 and mine["runs"][0]["cagr_pct"] == 12.0
    detail = web.get("/api/strategies/mine").json()
    assert detail["run"] == "mine_run" and '"title": "My ranking"' in detail["rules"]
    assert "error" in detail["score"]                     # no protocol data in the test folder: said, not hidden
    assert detail["account_facts"][0]["account"] == "paper_test"
    assert web.get("/api/strategies/mine?run=other").status_code == 404
    assert web.get("/api/strategies/nope").status_code == 404
    assert web.get("/api/strategies/compare?runs=mine_run,../x").status_code == 404
    assert web.get("/api/strategies/compare?runs=mine_run").json()[0]["run"] == "mine_run"
