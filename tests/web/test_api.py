"""The app's API: sign-in on every route, the review gate, owner-only changes and background jobs."""

import json
from unittest.mock import ANY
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
        self.runs, self.outputs, self.envs = [], outputs or {}, []

    def __call__(self, args, cwd, timeout, env=None):
        self.runs.append(list(args))
        self.envs.append(env)
        if env and "OPENAI_API_KEY" in env:
            return 0, "used " + env["OPENAI_API_KEY"]      # a careless command that echoes the key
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


def add_paper(session_factory, owner: str | None = TEST_USER, title: str = "A paper") -> str:
    from quantforge.database.models.paper import PaperRecord

    with session_factory() as db:
        row = PaperRecord(title=title, state="processed", owner=owner, authors=[], keywords=[], sources=[])
        db.add(row)
        db.commit()
        return str(row.id)


def add_spec(session_factory, paper_id: str) -> str:
    from quantforge.database.models.strategy import StrategyRecord

    with session_factory() as db:
        row = StrategyRecord(paper_id=uuid.UUID(paper_id), version=1, variant="base", completeness_class="complete",
                             extracted_by="test")
        db.add(row)
        db.commit()
        return str(row.id)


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
                           backend=backend, root=root, session_factory=session_factory)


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
    home = web.get("/", follow_redirects=False)
    assert home.status_code == 200 and '<script src="/home/home.js"></script>' in home.text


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


def test_app_page_says_what_is_missing_when_the_app_is_missing(auth_service, session_factory, tmp_path):
    app = create_app(ROOT, data_dir=tmp_path / "data", accounts_dir=tmp_path, auth=auth_service,
                     extra_hosts={"testserver"}, app_dir=tmp_path / "missing")
    web = TestClient(app)
    sign_in(web)
    page = web.get("/app/")
    assert page.status_code == 503 and "web/app/index.html" in page.text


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
    paper_id = add_paper(setup.session_factory)
    refused = web.post(f"/api/papers/{paper_id}/extract", json={})
    assert refused.status_code == 400 and "paid" in refused.json()["detail"]
    job = web.post(f"/api/papers/{paper_id}/extract", json={"confirm_paid": True}).json()
    assert job["kind"] == "extract" and job["by"] == TEST_USER and "args" not in job and "env" not in job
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


def test_a_finished_upload_job_knows_its_paper_so_the_jobs_page_can_offer_the_next_step(setup):
    web = setup.client
    sign_in(web)
    paper_id = str(uuid.uuid4())
    setup.runner.outputs["ingest"] = (0, json.dumps({"paper_id": paper_id, "state": "processed"}))
    assert web.post("/api/papers/upload?title=Some+paper", content=b"%PDF-1.7 body").status_code == 200
    assert setup.backend.jobs.wait()
    job = web.get("/api/jobs").json()[-1]
    assert job["state"] == "done" and job["subject"] == paper_id


def test_spec_decisions_name_the_signed_in_reviewer(setup):
    web = setup.client
    sign_in(web)
    spec_id = add_spec(setup.session_factory, add_paper(setup.session_factory))
    assert web.post(f"/api/specs/{spec_id}/approve", json={}).status_code == 400
    assert web.post(f"/api/specs/{spec_id}/approve", json={"formulas_checked": True}).status_code == 200
    assert web.post(f"/api/specs/{spec_id}/reject", json={}).status_code == 400
    assert web.post(f"/api/specs/{spec_id}/reject", json={"notes": "formula 3 is wrong"}).status_code == 200
    assert setup.cli.runs == [
        ["strategy", "review", "approve", spec_id, "--reviewer", TEST_USER, "--yes", "--formulas-checked"],
        ["strategy", "review", "reject", spec_id, "--reviewer", TEST_USER, "--notes", "formula 3 is wrong"]]
    assert web.get(f"/api/specs/{uuid.uuid4()}").status_code == 404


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


# ── each person's own API keys ──────────────────────────────────────────────

OPENAI_KEY = "sk-test-abcdefghijklmnopqrstuvwxyz1234"


def test_a_saved_key_is_encrypted_and_only_its_last_four_come_back(setup, session_factory):
    from quantforge.database.models.auth import UserApiKeyRecord

    sign_in(setup.client)
    csrf = setup.client.cookies.get("qf_csrf")
    saved = setup.client.put("/api/me/keys/openai", json={"key": OPENAI_KEY}, headers={"x-csrf-token": csrf})
    assert saved.status_code == 200
    row = next(k for k in saved.json()["keys"] if k["provider"] == "openai")
    assert row["saved"] and row["last4"] == "1234" and OPENAI_KEY not in saved.text
    assert OPENAI_KEY not in setup.client.get("/api/me/keys").text
    with session_factory() as db:
        stored = db.query(UserApiKeyRecord).one()
        assert OPENAI_KEY not in stored.ciphertext and stored.username == TEST_USER
    assert setup.client.put("/api/me/keys/openai", json={"key": "short"}, headers={"x-csrf-token": csrf}).status_code == 400
    assert setup.client.put("/api/me/keys/nope", json={"key": OPENAI_KEY}, headers={"x-csrf-token": csrf}).status_code == 404
    gone = setup.client.delete("/api/me/keys/openai", headers={"x-csrf-token": csrf})
    assert not next(k for k in gone.json()["keys"] if k["provider"] == "openai")["saved"]


def test_keys_need_sign_in_and_belong_to_one_person(setup, auth_service):
    assert setup.client.get("/api/me/keys").status_code == 401
    auth_service.add_user("second.person", "another long password")
    sign_in(setup.client)
    csrf = setup.client.cookies.get("qf_csrf")
    setup.client.put("/api/me/keys/openai", json={"key": OPENAI_KEY}, headers={"x-csrf-token": csrf})
    assert setup.backend.vault.environment("second.person") == {}
    assert setup.backend.vault.environment(TEST_USER) == {"OPENAI_API_KEY": OPENAI_KEY}


def test_a_persons_own_key_runs_their_extraction_and_is_not_counted(setup):
    paper = add_paper(setup.session_factory)
    setup.backend.hosted = True
    sign_in(setup.client)
    csrf = {"x-csrf-token": setup.client.cookies.get("qf_csrf")}
    setup.client.put("/api/me/keys/openai", json={"key": OPENAI_KEY}, headers=csrf)
    job = setup.client.post(f"/api/papers/{paper}/extract", json={"confirm_paid": True}, headers=csrf).json()
    setup.backend.jobs.wait()
    assert setup.runner.envs[-1] == {"QUANTFORGE_OWNER": TEST_USER, "OPENAI_API_KEY": OPENAI_KEY}
    assert OPENAI_KEY not in json.dumps(job) and OPENAI_KEY not in json.dumps(setup.client.get("/api/jobs").json())
    assert "[key]" in setup.backend.jobs.get(job["id"]).output     # the echo was blanked


def test_without_a_key_of_their_own_the_platform_key_is_used(setup):
    sign_in(setup.client)
    csrf = {"x-csrf-token": setup.client.cookies.get("qf_csrf")}
    ok = setup.client.post(f"/api/papers/{add_paper(setup.session_factory)}/extract", json={"confirm_paid": True}, headers=csrf)
    assert ok.status_code == 200
    setup.backend.jobs.wait()
    assert setup.runner.envs[-1] == {"QUANTFORGE_OWNER": TEST_USER}      # no key added: the platform's own is used


# ── plans, limits and private data ──────────────────────────────────────────

SECOND = ("second.person", "another long password")


def second_client(setup, auth_service, monkeypatch=None):
    """A second signed-in person on the same server."""
    auth_service.add_user(*SECOND)
    other = TestClient(setup.client.app)
    other.post("/api/auth/login", json={"username": SECOND[0], "password": SECOND[1]},
               headers={"origin": "http://testserver"})
    other.headers["x-csrf-token"] = other.cookies.get("qf_csrf")
    return other


def test_plan_prices_and_the_yearly_discount(setup):
    answer = setup.client.get("/api/plans")                 # public: a pricing page needs it before sign-up
    assert answer.status_code == 200, answer.text
    catalogue = answer.json()
    by = {p["plan"]: p for p in catalogue["plans"]}
    assert (by["free"]["monthly"], by["pro"]["monthly"], by["premium"]["monthly"]) == (0, 299, 599)
    assert (by["pro"]["yearly"], by["premium"]["yearly"]) == (2691, 5391)           # 12 months less 25%
    assert (by["pro"]["yearly_saves"], by["premium"]["yearly_saves"]) == (897, 1797)
    assert by["free"]["extractions"] == {"limit": 2, "per": "day"}
    assert not by["free"]["agent_chat"] and by["pro"]["agent_chat"] and by["premium"]["live_prices"]


def test_the_owner_is_not_limited_but_a_free_person_is(setup, auth_service):
    sign_in(setup.client)
    assert setup.client.get("/api/me/plan").json()["is_owner"] is True
    other = second_client(setup, auth_service)
    me = other.get("/api/me/plan").json()
    assert me["plan"] == "free" and me["extractions"] == {"limit": 2, "per": "day", "used": 0, "left": 2, "resets_at": ANY}
    assert me["agent_chat"] is False and me["live_prices"] is False


def test_a_free_person_gets_two_extractions_then_a_clear_refusal(setup, auth_service):
    other = second_client(setup, auth_service)
    for n in range(2):
        paper = add_paper(setup.session_factory, owner=SECOND[0], title=f"Paper {n}")
        assert other.post(f"/api/papers/{paper}/extract", json={"confirm_paid": True}).status_code == 200
        setup.backend.jobs.wait()
    third = add_paper(setup.session_factory, owner=SECOND[0], title="Paper 3")
    refused = other.post(f"/api/papers/{third}/extract", json={"confirm_paid": True})
    assert refused.status_code == 402
    assert refused.json()["detail"] == {"code": "limit_reached", "feature": "extractions", "limit": 2, "used": 2,
                                        "per": "day", "resets_at": ANY, "needed_plan": "pro",
                                        "message": "the free plan includes 2 extractions a day; you have used them"}
    assert len(setup.runner.runs) == 2
    setup.backend.plans.activate(SECOND[0], "pro", "monthly")
    assert other.post(f"/api/papers/{third}/extract", json={"confirm_paid": True}).status_code == 200


def test_a_failed_extraction_does_not_use_up_the_allowance(setup, auth_service):
    other = second_client(setup, auth_service)
    setup.runner.outputs["extract"] = (1, "model error")
    paper = add_paper(setup.session_factory, owner=SECOND[0])
    assert other.post(f"/api/papers/{paper}/extract", json={"confirm_paid": True}).status_code == 200
    setup.backend.jobs.wait()
    assert other.get("/api/me/plan").json()["extractions"]["used"] == 0


def test_a_persons_own_key_is_not_counted_against_the_allowance(setup, auth_service):
    other = second_client(setup, auth_service)
    other.put("/api/me/keys/openai", json={"key": OPENAI_KEY})
    for n in range(3):
        paper = add_paper(setup.session_factory, owner=SECOND[0], title=f"Paper {n}")
        assert other.post(f"/api/papers/{paper}/extract", json={"confirm_paid": True}).status_code == 200
        setup.backend.jobs.wait()
    assert other.get("/api/me/plan").json()["extractions"]["used"] == 0


def test_agent_chat_and_live_prices_need_pro(setup, auth_service):
    other = second_client(setup, auth_service)
    for path in ("/api/agent/note", "/api/agent/spend", "/api/agent/approvals"):
        refused = other.get(path)
        assert refused.status_code == 403 and refused.json()["detail"]["code"] == "upgrade_required"
        assert refused.json()["detail"]["needed_plan"] == "pro"
    assert other.post("/api/agent/chat", json={"message": "hi"}).status_code == 403
    system = other.get("/api/system").json()
    assert system["live_prices_included"] is False and system["live_prices"] == 0 and system["scheduler"] is None
    setup.backend.plans.activate(SECOND[0], "pro", "yearly")
    assert other.get("/api/agent/note").status_code == 200
    assert other.get("/api/system").json()["live_prices_included"] is True


def test_an_expired_plan_is_free_again(setup, auth_service):
    from datetime import timedelta

    other = second_client(setup, auth_service)
    setup.backend.plans.activate(SECOND[0], "pro", "monthly")
    assert other.get("/api/me/plan").json()["plan"] == "pro"
    later = setup.backend.plans._clock() + timedelta(days=40)
    setup.backend.plans._clock = lambda: later
    assert other.get("/api/me/plan").json()["plan"] == "free"


def test_nobody_sees_anyone_elses_papers_jobs_specs_or_accounts(setup, auth_service):
    mine = add_paper(setup.session_factory, owner=TEST_USER, title="Owner paper")
    spec = add_spec(setup.session_factory, mine)
    (setup.root / "market_data").mkdir()
    sign_in(setup.client)
    other = second_client(setup, auth_service)
    # papers and specs
    assert [p["title"] for p in setup.client.get("/api/papers").json()] == ["Owner paper"]
    assert other.get("/api/papers").json() == []
    assert other.get(f"/api/papers/{mine}").status_code == 404
    assert other.get(f"/api/specs/{spec}").status_code == 404
    assert other.post(f"/api/specs/{spec}/approve", json={"formulas_checked": True}).status_code == 404
    assert other.post(f"/api/papers/{mine}/process").status_code == 404
    assert other.post(f"/api/papers/{mine}/extract", json={"confirm_paid": True}).status_code == 404
    # jobs
    setup.client.post(f"/api/papers/{mine}/process")
    setup.backend.jobs.wait()
    assert len(setup.client.get("/api/jobs").json()) == 1 and other.get("/api/jobs").json() == []
    job_id = setup.client.get("/api/jobs").json()[0]["id"]
    assert other.get(f"/api/jobs/{job_id}").status_code == 404
    # accounts: the owner has one; the other person starts with none and cannot open it by name
    assert [a["account"] for a in setup.client.get("/api/accounts").json()] == ["paper_test"]
    assert other.get("/api/accounts").json() == []
    assert other.get("/api/accounts/paper_test").status_code == 404
    assert other.get("/api/overview").json()["accounts"] == []
    # their own folder exists and is separate
    assert (setup.root / "workspaces" / SECOND[0] / "paper_accounts").is_dir()
    assert (setup.root / "workspaces" / SECOND[0] / "market_data").is_symlink()
    # sign-in history is each person's own
    assert all(row["username"] == SECOND[0] for row in other.get("/api/audit").json()["sign_in"])


def test_jobs_run_in_the_persons_own_folder_with_their_name(setup, auth_service):
    other = second_client(setup, auth_service)
    other.post("/api/papers/arxiv", json={"arxiv_id": "2412.14361"})
    setup.backend.jobs.wait()
    job = setup.backend.jobs.all()[-1]
    assert job.cwd == setup.root / "workspaces" / SECOND[0] and job.env["QUANTFORGE_OWNER"] == SECOND[0]


def test_two_people_may_hold_the_same_paper_and_keep_separate_copies(setup, auth_service, session_factory):
    from quantforge.database.models.paper import PaperRecord
    from quantforge.database.repositories.paper import DuplicatePaperError, PaperRepository

    with session_factory() as db:
        a = PaperRepository(db, owner="alice")
        a.create(PaperRecord(title="T", arxiv_id="2412.99999", state="discovered", authors=[], keywords=[], sources=[]))
        b = PaperRepository(db, owner="bob")
        assert b.get_by_arxiv_id("2412.99999") is None
        b.create(PaperRecord(title="T", arxiv_id="2412.99999", state="discovered", authors=[], keywords=[], sources=[]))
        with pytest.raises(DuplicatePaperError):
            a.create(PaperRecord(title="T", arxiv_id="2412.99999", state="discovered", authors=[], keywords=[], sources=[]))
        mine = a.get_by_arxiv_id("2412.99999")
        assert mine.owner == "alice" and b.get_by_id(mine.id) is None


def test_connecting_upstox_is_for_pro_and_saves_the_token_in_that_persons_folder(setup, auth_service):
    from quantforge.prices.auth import AppCredentials, TokenStore
    from quantforge.web import upstox_login

    kept = {}
    upstox_login.install(setup.client.app, setup.backend,
                         credentials=lambda: AppCredentials("k", "s", "https://qf.example.com/prices/callback"),
                         exchange=lambda code: "the-token")
    other = second_client(setup, auth_service)
    refused = other.post("/api/prices/login")
    assert refused.status_code == 403 and refused.json()["detail"]["needed_plan"] == "pro"
    setup.backend.plans.activate(SECOND[0], "pro", "monthly")
    state = other.post("/api/prices/login").json()["url"].split("state=")[1].split("&")[0]
    public = TestClient(setup.client.app)                  # the browser coming back from Upstox carries no cookie
    assert public.get("/prices/callback", params={"code": "c", "state": state}).status_code == 200
    from quantforge.prices.config import load_prices_config

    token_file = load_prices_config(setup.backend.config_dir).path("token", setup.root / "workspaces" / SECOND[0])
    assert TokenStore(token_file).load() == "the-token"
    assert TokenStore(load_prices_config(setup.backend.config_dir).path("token", setup.root)).load() is None


# ── the admin role ──────────────────────────────────────────────────────────

def test_only_admins_reach_the_people_and_plan_screens(setup, auth_service):
    other = second_client(setup, auth_service)
    for call in (other.get("/api/admin/users"), other.put(f"/api/admin/users/{TEST_USER}/plan", json={"plan": "pro"}),
                 other.post(f"/api/admin/users/{TEST_USER}/disable")):
        assert call.status_code == 403 and call.json()["detail"]["code"] == "admin_required"
    assert other.get("/api/auth/me").json()["is_admin"] is False


def test_an_admin_sees_every_person_and_sets_their_plan_and_nothing_private(setup, auth_service):
    auth_service.set_admin(TEST_USER, True)
    sign_in(setup.client)
    other = second_client(setup, auth_service)
    assert setup.client.get("/api/auth/me").json()["is_admin"] is True
    people = {u["username"]: u for u in setup.client.get("/api/admin/users").json()}
    assert set(people) == {TEST_USER, SECOND[0]} and people[TEST_USER]["is_admin"] is True
    assert people[SECOND[0]]["plan"]["plan"] == "free" and "papers" not in people[SECOND[0]]
    done = setup.client.put(f"/api/admin/users/{SECOND[0]}/plan", json={"plan": "pro", "period": "yearly"})
    assert done.status_code == 200 and done.json()["plan"] == "pro" and done.json()["period"] == "yearly"
    assert other.get("/api/me/plan").json()["agent_chat"] is True
    assert setup.client.put(f"/api/admin/users/{SECOND[0]}/plan", json={"plan": "free"}).status_code == 400
    assert setup.client.put("/api/admin/users/nobody.here/plan", json={"plan": "pro"}).status_code == 404
    assert setup.client.delete(f"/api/admin/users/{SECOND[0]}/plan").json()["plan"] == "free"
    # their own library stays their own; the admin looks through the read-only admin routes instead
    theirs = add_paper(setup.session_factory, owner=SECOND[0], title="Theirs")
    assert setup.client.get("/api/papers").json() == []
    assert setup.client.post(f"/api/papers/{theirs}/extract", json={"confirm_paid": True}).status_code == 404
    seen = setup.client.get(f"/api/admin/users/{SECOND[0]}/papers").json()
    assert seen["username"] == SECOND[0] and seen["plan"]["plan"] == "free"
    assert [p["title"] for p in seen["papers"]] == ["Theirs"]
    detail = setup.client.get(f"/api/admin/papers/{theirs}").json()
    assert detail["title"] == "Theirs" and detail["owner"] == SECOND[0]
    assert setup.client.get("/api/admin/papers/00000000-0000-0000-0000-000000000000").status_code == 404
    assert setup.client.get("/api/admin/users/nobody.here/papers").status_code == 404
    # an ordinary person cannot use them
    assert other.get(f"/api/admin/users/{TEST_USER}/papers").status_code == 403
    assert other.get(f"/api/admin/papers/{theirs}").status_code == 403
    assert other.get("/api/admin/specs/00000000-0000-0000-0000-000000000000").status_code == 403


def test_an_admin_can_disable_others_but_not_themselves(setup, auth_service):
    auth_service.set_admin(TEST_USER, True)
    sign_in(setup.client)
    other = second_client(setup, auth_service)
    assert setup.client.post(f"/api/admin/users/{TEST_USER}/disable").status_code == 400
    assert setup.client.post(f"/api/admin/users/{SECOND[0]}/disable").status_code == 200
    assert other.get("/api/auth/me").status_code == 401                       # their sessions ended
    assert setup.client.post(f"/api/admin/users/{SECOND[0]}/enable").json()["disabled"] is False


def test_an_admin_who_is_not_the_owner_is_not_limited_by_a_plan(setup, auth_service):
    auth_service.add_user(SECOND[0], SECOND[1], admin=True)
    other = TestClient(setup.client.app)
    other.post("/api/auth/login", json={"username": SECOND[0], "password": SECOND[1]}, headers={"origin": "http://testserver"})
    other.headers["x-csrf-token"] = other.cookies.get("qf_csrf")
    me = other.get("/api/me/plan").json()
    assert me["is_admin"] is True and me["label"] == "Admin" and me["extractions"]["limit"] is None
    assert other.get("/api/agent/note").status_code == 200
    for n in range(3):
        paper = add_paper(setup.session_factory, owner=SECOND[0], title=f"P{n}")
        assert other.post(f"/api/papers/{paper}/extract", json={"confirm_paid": True}).status_code == 200
        setup.backend.jobs.wait()


def test_a_spec_says_what_was_found_in_the_paper_and_what_was_not(setup, tmp_path):
    from quantforge.database.models.strategy import StrategyRecord
    from tests.strategy.test_review import _make_good_spec

    paper = add_paper(setup.session_factory, owner=TEST_USER, title="Mine")
    spec_id = add_spec(setup.session_factory, paper)
    path = tmp_path / "spec.json"
    path.write_text(_make_good_spec().model_dump_json(), encoding="utf-8")
    with setup.session_factory() as db:
        db.get(StrategyRecord, uuid.UUID(spec_id)).file_path = str(path)
        db.commit()
    sign_in(setup.client)
    cover = setup.client.get(f"/api/specs/{spec_id}").json()["coverage"]
    assert cover["found"] == 1 and cover["not_found"] == 8 and len(cover["parts"]) == 9
    assert cover["headline"].startswith("The paper gives 1 of 9 parts")
    exit_ = next(p for p in cover["parts"] if p["pillar"] == "exit")
    assert exit_["state"] == "not_found" and exit_["for_a_backtest"]


def test_a_spec_whose_file_cannot_be_read_has_no_coverage_but_still_answers(setup):
    paper = add_paper(setup.session_factory, owner=TEST_USER, title="Mine")
    spec_id = add_spec(setup.session_factory, paper)
    sign_in(setup.client)
    body = setup.client.get(f"/api/specs/{spec_id}").json()
    assert body["coverage"] is None and body["load_error"]


def _filled_spec(setup, tmp_path, approved=True):
    from quantforge.database.models.strategy import StrategyRecord
    from tests.strategy.test_review import _make_good_spec

    paper = add_paper(setup.session_factory, owner=TEST_USER, title="Gappy paper")
    spec_id = add_spec(setup.session_factory, paper)
    path = tmp_path / "spec.json"
    path.write_text(_make_good_spec().model_dump_json(), encoding="utf-8")
    with setup.session_factory() as db:
        row = db.get(StrategyRecord, uuid.UUID(spec_id))
        row.file_path = str(path)
        if approved:
            row.status = "approved"
        db.commit()
    return spec_id


def _part(cover, pillar):
    return next(p for p in cover["parts"] if p["pillar"] == pillar)


def test_a_person_can_supply_skip_or_reuse_for_a_part_the_paper_did_not_give(setup, tmp_path):
    spec_id = _filled_spec(setup, tmp_path)
    sign_in(setup.client)
    rule = {"description": "Sell when the close is 2% below the buy price", "notes": "my choice"}
    done = setup.client.post(f"/api/specs/{spec_id}/gaps/exit", json={"choice": "supply", "rules": [rule]})
    assert done.status_code == 200
    exit_ = _part(done.json(), "exit")
    assert exit_["choice"]["choice"] == "supply" and exit_["choice"]["variant_name"] == "my_exit v1"
    assert "exit" in done.json()["decided"] and "exit" not in done.json()["open"]
    # the same variant is now offered for that part, and can be reused after taking the choice back
    assert [o["name"] for o in exit_["variants"]] == ["my_exit v1"]
    assert setup.client.delete(f"/api/specs/{spec_id}/gaps/exit").json()["open"].count("exit") == 1
    again = setup.client.post(f"/api/specs/{spec_id}/gaps/exit", json={"choice": "variant", "variant_id": exit_["variants"][0]["id"]})
    assert _part(again.json(), "exit")["choice"]["choice"] == "variant"
    # skipping, with a note
    skipped = setup.client.post(f"/api/specs/{spec_id}/gaps/portfolio", json={"choice": "skip", "note": "single stock"})
    assert _part(skipped.json(), "portfolio")["choice"]["note"] == "single stock"
    # the paper's own spec stays as extracted
    assert _part(skipped.json(), "entry_signal")["rules"] == 1 and _part(skipped.json(), "entry_signal")["choice"] is None


def test_gap_choices_refuse_what_cannot_be_done(setup, tmp_path):
    spec_id = _filled_spec(setup, tmp_path)
    sign_in(setup.client)
    post = lambda pillar, body: setup.client.post(f"/api/specs/{spec_id}/gaps/{pillar}", json=body)  # noqa: E731
    assert post("entry_signal", {"choice": "skip"}).status_code == 400          # the paper gives it
    assert post("nonsense", {"choice": "skip"}).status_code == 400
    assert post("exit", {"choice": "maybe"}).status_code == 400
    assert post("exit", {"choice": "supply", "rules": []}).status_code == 400
    assert post("exit", {"choice": "supply", "rules": [{"formula": "x"}]}).status_code == 400
    assert post("exit", {"choice": "supply", "rules": [{"description": "x" * 2001}]}).status_code == 400
    assert post("exit", {"choice": "variant", "variant_id": str(uuid.uuid4())}).status_code == 400
    assert post("exit", {"choice": "variant"}).status_code == 400


def test_supplying_a_rule_needs_an_approved_spec_but_skipping_does_not(setup, tmp_path):
    spec_id = _filled_spec(setup, tmp_path, approved=False)
    sign_in(setup.client)
    rule = [{"description": "Sell at 2% loss"}]
    assert setup.client.post(f"/api/specs/{spec_id}/gaps/exit", json={"choice": "supply", "rules": rule}).status_code == 409
    assert setup.client.post(f"/api/specs/{spec_id}/gaps/exit", json={"choice": "skip"}).status_code == 200


def test_the_spec_can_be_copied_for_the_persons_own_ai_and_the_answer_read_back(setup, tmp_path):
    spec_id = _filled_spec(setup, tmp_path)
    sign_in(setup.client)
    prompt = setup.client.get(f"/api/specs/{spec_id}/export").json()
    assert prompt["filename"] == "prompt.md" and "Gappy paper" in prompt["text"] and "exit (Exit" in prompt["text"]
    assert "ONLY for the missing parts" in prompt["text"] and "```json" in prompt["text"] and prompt["characters"] == len(prompt["text"])
    assert setup.client.get(f"/api/specs/{spec_id}/export?format=json").json()["text"].lstrip().startswith("{")
    assert "Completeness" in setup.client.get(f"/api/specs/{spec_id}/export?format=markdown").json()["text"]
    assert setup.client.get(f"/api/specs/{spec_id}/export?format=pdf").status_code == 400
    reply = ('Here you go:\n```json\n{"supplied":[{"pillar":"exit","rules":[{"description":"Sell after 20 days"}]},'
             '{"pillar":"entry_signal","rules":[{"description":"changed"}]},{"pillar":"bogus","rules":[]}],"skipped":["portfolio","entry_signal"]}\n```')
    read = setup.client.post(f"/api/specs/{spec_id}/import", json={"text": reply}).json()
    assert [s["pillar"] for s in read["supplied"]] == ["exit"] and read["skipped"] == ["portfolio"]
    assert len(read["problems"]) == 3                                           # nothing was written
    assert setup.client.get(f"/api/specs/{spec_id}").json()["coverage"]["decided"] == []
    assert setup.client.post(f"/api/specs/{spec_id}/import", json={"text": "no json here"}).status_code == 400
    assert setup.client.post(f"/api/specs/{spec_id}/import", json={"text": ""}).status_code == 400


def test_nobody_else_can_copy_or_fill_a_spec_that_is_not_theirs(setup, auth_service, tmp_path):
    spec_id = _filled_spec(setup, tmp_path)
    sign_in(setup.client)
    other = second_client(setup, auth_service)
    assert other.get(f"/api/specs/{spec_id}/export").status_code == 404
    assert other.post(f"/api/specs/{spec_id}/import", json={"text": "{}"}).status_code == 404
    assert other.post(f"/api/specs/{spec_id}/gaps/exit", json={"choice": "skip"}).status_code == 404
    assert other.delete(f"/api/specs/{spec_id}/gaps/exit").status_code == 404


def test_the_free_allowance_comes_back_the_next_day_in_india(setup, auth_service):
    from datetime import datetime, timedelta, timezone

    other = second_client(setup, auth_service)
    plans = setup.backend.plans
    start = datetime(2026, 12, 14, 20, 0, tzinfo=timezone.utc)                  # 01:30 on the 15th in India
    plans._clock = lambda: start
    for n in range(2):
        paper = add_paper(setup.session_factory, owner=SECOND[0], title=f"Day {n}")
        assert other.post(f"/api/papers/{paper}/extract", json={"confirm_paid": True}).status_code == 200
        setup.backend.jobs.wait()
    me = other.get("/api/me/plan").json()["extractions"]
    assert me["left"] == 0 and me["resets_at"].startswith("2026-12-16T00:00:00+05:30")
    late = start + timedelta(hours=21)                                          # 22:30 the same day in India
    plans._clock = lambda: late
    assert other.get("/api/me/plan").json()["extractions"]["left"] == 0
    plans._clock = lambda: start + timedelta(hours=23)                          # past midnight in India
    assert other.get("/api/me/plan").json()["extractions"]["left"] == 2


def test_a_person_can_delete_their_spec_and_paper_with_their_files(setup, tmp_path):
    from quantforge.database.models.strategy import StrategyRecord

    paper = add_paper(setup.session_factory, owner=TEST_USER, title="To delete")
    spec_id = add_spec(setup.session_factory, paper)
    folder = setup.root / "research_library" / paper
    (folder / "strategy").mkdir(parents=True)
    spec_file = folder / "strategy" / "spec_v1.json"
    spec_file.write_text("{}")
    with setup.session_factory() as db:
        db.get(StrategyRecord, uuid.UUID(spec_id)).file_path = str(spec_file)
        db.commit()
    sign_in(setup.client)
    assert setup.client.delete(f"/api/specs/{spec_id}").status_code == 400            # asks to confirm first
    gone = setup.client.delete(f"/api/specs/{spec_id}?confirm=true")
    assert gone.status_code == 200 and gone.json()["deleted"] == [spec_id] and not spec_file.exists()
    assert setup.client.get(f"/api/specs/{spec_id}").status_code == 404
    again = add_spec(setup.session_factory, paper)
    assert setup.client.delete(f"/api/papers/{paper}").status_code == 400
    done = setup.client.delete(f"/api/papers/{paper}?confirm=true").json()
    assert done["title"] == "To delete" and done["specs_deleted"] == 1 and not folder.exists()
    assert setup.client.get(f"/api/papers/{paper}").status_code == 404
    assert setup.client.get(f"/api/specs/{again}").status_code == 404


def test_a_spec_in_use_or_a_paper_being_worked_on_cannot_be_deleted(setup):
    paper = add_paper(setup.session_factory, owner=TEST_USER, title="In use")
    spec_id = add_spec(setup.session_factory, paper)
    contracts = setup.root / "backtest_contracts"
    contracts.mkdir()
    (contracts / "mine.json").write_text(json.dumps({"strategy_id": spec_id}))
    sign_in(setup.client)
    blocked = setup.client.delete(f"/api/specs/{spec_id}?confirm=true")
    assert blocked.status_code == 409 and "contract mine" in blocked.json()["detail"]
    assert setup.client.delete(f"/api/papers/{paper}?confirm=true").status_code == 409
    (contracts / "mine.json").unlink()
    setup.runner.outputs["x"] = (0, "")
    job = setup.backend.jobs.submit("process", "reading", TEST_USER, ["x"], subject=paper)
    setup.backend.jobs.wait()
    assert setup.client.delete(f"/api/specs/{spec_id}?confirm=true").status_code == 200


def test_nobody_can_delete_someone_elses_paper_or_spec(setup, auth_service):
    paper = add_paper(setup.session_factory, owner=TEST_USER, title="Not yours")
    spec_id = add_spec(setup.session_factory, paper)
    sign_in(setup.client)
    other = second_client(setup, auth_service)
    assert other.delete(f"/api/specs/{spec_id}?confirm=true").status_code == 404
    assert other.delete(f"/api/papers/{paper}?confirm=true").status_code == 404
    assert [p["title"] for p in setup.client.get("/api/papers").json()] == ["Not yours"]
