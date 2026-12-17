# src/quantforge/web/api.py
"""
The app's API (everything under /api/ except charts and sign-in). Every route needs a
signed-in user (web/auth.py); every change also needs the CSRF token.

What the page can change, and how:
  - freeze / unfreeze an account       -> the agent runtime as role "owner" (policy-checked, audited)
  - approve / reject an agent request  -> the runtime's owner approval (audited)
  - approve / reject a review list     -> backtesting/paper_review.py (rejecting also freezes)
  - import / process / extract papers  -> the same `quantforge` commands, as background jobs
  - approve / reject a strategy spec   -> `quantforge strategy review approve|reject`
Nothing here edits strategy rules, the agent policy, a ledger's history, or places an order.
"""

from __future__ import annotations

import dataclasses
import json
import re
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from quantforge.backtesting import paper, paper_review
from quantforge.database.repositories.agent import Scope
from quantforge.plans.service import PlanError, PlanService
from quantforge.strategy.coverage import coverage_report
from quantforge.strategy.export import build_prompt, parse_reply
from quantforge.strategy.gaps import GapError, GapService
from quantforge.strategy.review import ReviewService
from quantforge.web.user_keys import PROVIDERS, KeyError_, KeyVault
from quantforge.web.workspace import CURRENT_USER, Workspaces, oldest_user
from quantforge.web.jobs import JobQueue, Runner, run_cli

ACCOUNT_ID = re.compile(r"^[a-z0-9_]{1,64}$")
RUN_ID = re.compile(r"^[A-Za-z0-9_.-]{1,120}$")
ARXIV_ID = re.compile(r"^(\d{4}\.\d{4,5}(v\d+)?|[a-z\-]+(\.[A-Z]{2})?/\d{7}(v\d+)?)$")
MAX_PDF_BYTES = 50 * 1024 * 1024
PAST_EXTRACTION_COST = "past runs cost $0.02-$0.05 per paper"


@dataclass
class Backend:
    """Everything the API reaches. Tests replace the parts that touch the outside world."""
    root: Path
    accounts_dir: Path
    data_dir: Path
    sessions: Callable[[], Session]
    runtime: Callable[[], object]                 # () -> AgentRuntime, used as role "owner"
    calendar: Callable[[], object | None]
    jobs: JobQueue
    cli: Runner = run_cli                         # quick commands that answer at once
    today: Callable[[], date] = date.today
    chat_factory: Callable[[], object] | None = None
    scheduler: object | None = None               # web/scheduler.py, only on a host
    upstox_web_login: bool = False                # the Connect Upstox button works (a hosted https redirect)
    hosted: bool = False                          # a shared host: paid work needs the person's own key
    vault: object | None = None                   # web/user_keys.KeyVault
    plans: PlanService | None = None
    auth: object | None = None                    # auth/service.AuthService, for the admin screens
    workspaces: Workspaces | None = None          # one private folder per person
    runtime_for: Callable[..., object] | None = None   # (folder, Scope) -> AgentRuntime for that person
    chat_maker: Callable[..., object] | None = None    # (scoped Backend) -> ChatSession
    _scopes: dict = field(default_factory=dict, repr=False)
    _chat: object | None = field(default=None, repr=False)
    _chat_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def config_dir(self) -> Path:
        return self.root / "config"

    def owner_name(self) -> str | None:
        return self.workspaces.owner() if self.workspaces else None

    def scoped(self, username: str | None) -> "Backend":
        """This backend as one person sees it: their own folder, accounts, agent and chat. The owner account
        (and a request with nobody signed in, as in the scheduler) works in the project folder itself."""
        if not username or self.workspaces is None or self.workspaces.path(username) == self.root:
            return self
        if username not in self._scopes:
            folder = self.workspaces.path(username)
            try:
                relative = self.accounts_dir.relative_to(self.root)
            except ValueError:
                relative = Path("paper_accounts")
            mine = dataclasses.replace(self, root=folder, accounts_dir=folder / relative, _chat=None,
                                       _chat_lock=threading.Lock(), _scopes={})
            if self.runtime_for is not None:
                mine.runtime = lambda: self.runtime_for(folder, Scope(username))
            if self.chat_maker is not None:
                mine.chat_factory = lambda: self.chat_maker(mine)
            self._scopes[username] = mine
        return self._scopes[username]


def default_backend(root: Path, accounts_dir: Path) -> Backend:
    from quantforge.backtesting.data.calendar import Calendar, CalendarSettings
    from quantforge.database.connection import SessionLocal

    app = json.loads((root / "config" / "backtest.json").read_text(encoding="utf-8"))
    data_dir = root / app["paths"]["data_dir"]

    def runtime():
        from quantforge.cli.commands.agent import _runtime

        # The owner account works in the project folder and also holds the records that pre-date sign-up.
        return _runtime(owner=Scope(workspaces.owner(), legacy=True) if workspaces.owner() else None)

    def runtime_for(folder: Path, scope: Scope):
        from quantforge.cli.commands.agent import _runtime

        return _runtime(root=folder, owner=scope)

    def chat_for(mine: "Backend"):
        from quantforge.agent.chat import ChatSession
        from quantforge.cli.commands.agent import _agents_config, _model_problem, _runtime

        config = _agents_config()
        problem = _model_problem(config)
        if problem:
            raise HTTPException(503, f"the agent's model is not available: {problem}")
        rt = _runtime(with_model=True, root=mine.root if mine.root != root else None, owner=_scope_of(mine))
        backend_facts = lambda: [f for f in _all_facts(mine) if "error" not in f]  # noqa: E731
        return ChatSession(rt, rt.context.llm, config.chat, backend_facts, mine.root / config.chat.transcript_dir)

    def _scope_of(mine: "Backend"):
        if mine.root == root:
            return Scope(workspaces.owner(), legacy=True) if workspaces.owner() else None
        return Scope(mine.root.name)

    workspaces = Workspaces(root, lookup=oldest_user(SessionLocal))
    backend = Backend(root=root, accounts_dir=accounts_dir, data_dir=data_dir, sessions=SessionLocal,
                      runtime=runtime, calendar=lambda: Calendar.load(data_dir, CalendarSettings(**app["calendar"])),
                      jobs=JobQueue(root, timeout=7200), workspaces=workspaces, runtime_for=runtime_for,
                      chat_maker=chat_for)
    backend.chat_factory = lambda: chat_for(backend)
    return backend


# ── helpers ─────────────────────────────────────────────────────────────────

def _user(request: Request) -> str:
    return request.state.user.username


def _account_ids(b: Backend) -> list[str]:
    if not b.accounts_dir.is_dir():
        return []
    return sorted(p.name for p in b.accounts_dir.iterdir()
                  if p.is_dir() and not p.name.startswith("_") and (p / "account.json").is_file())


def _folder(b: Backend, account: str) -> Path:
    if not ACCOUNT_ID.match(account) or account not in _account_ids(b):
        raise HTTPException(404, f"no account {account}")
    return b.accounts_dir / account


def _policy_defaults(b: Backend) -> dict:
    return json.loads((b.config_dir / "agent_policy.json").read_text(encoding="utf-8"))["alert_defaults"]


def _facts(b: Backend, account: str) -> dict:
    from quantforge.agent.facts import ExamConfig, account_facts

    try:
        return account_facts(b.accounts_dir, account, _policy_defaults(b), today=b.today(), data_dir=b.data_dir,
                             exam=ExamConfig.load(b.config_dir), calendar=b.calendar(), root=b.root)
    except (OSError, ValueError, KeyError) as error:
        return {"account": account, "error": str(error)}


def _all_facts(b: Backend) -> list[dict]:
    return [_facts(b, a) for a in _account_ids(b)]


def _body(raw: bytes, limit: int = 100_000) -> dict:
    if len(raw) > limit:
        raise HTTPException(413, "too large")
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        raise HTTPException(400, "send JSON") from None
    if not isinstance(data, dict):
        raise HTTPException(400, "send a JSON object")
    return data


def _owner_call(b: Backend, user: str, tool: str, arguments: dict) -> dict:
    result = b.runtime().call("owner", user, tool, arguments, reason="from the web page")
    if result.outcome != "executed":
        raise HTTPException(409, f"{tool}: {result.outcome}: {result.reason}")
    return {"outcome": result.outcome, "result": result.result, "call_id": str(result.call_id)}


def _equity_frame(ledger: dict) -> pd.DataFrame:
    values = pd.DataFrame(ledger.get("values") or [])
    return values if values.empty else values.assign(date=pd.to_datetime(values["date"])).set_index("date")


def _benchmark_close(b: Backend) -> pd.Series | None:
    from quantforge.charts import benchmark
    from quantforge.charts.settings import load_chart_settings

    try:
        frame = benchmark.load(b.data_dir, load_chart_settings(b.config_dir))
    except (OSError, ValueError):
        return None
    return frame["close"] if frame is not None else None


def _live_prices(b: Backend) -> dict[str, dict]:
    from quantforge.database.repositories.prices import LivePriceRepository

    try:
        with b.sessions() as db:
            rows = LivePriceRepository(db).all()
            return {r.symbol: {"ltp": r.ltp, "prev_close": r.prev_close,
                               "updated_at": r.updated_at.isoformat() if r.updated_at else None} for r in rows}
    except Exception:          # noqa: BLE001 - live prices are display only
        return {}


def _equity_curve(b: Backend, account: str) -> dict:
    """Daily value and the benchmark scaled to the same start, for the account chart."""
    folder, acct = paper.load_account(b.accounts_dir, account)
    values = _equity_frame(paper.load_ledger(folder))
    out = {"dates": [], "equity": [], "benchmark": [], "benchmark_name": "Nifty 200"}
    if values.empty:
        return out
    equity = values["equity"].astype(float)
    out["dates"] = [d.strftime("%Y-%m-%d") for d in equity.index]
    out["equity"] = [round(v, 2) for v in equity]
    bench = _benchmark_close(b)
    if bench is not None:
        aligned = bench.sort_index().reindex(equity.index, method="ffill")
        if aligned.notna().any():
            first = aligned.dropna().iloc[0]
            out["benchmark"] = [None if pd.isna(v) else round(float(v) / first * acct.starting_capital, 2)
                                for v in aligned]
    return out


def _replay_backend(b: Backend) -> Backend:
    real = b.current() if isinstance(b, _Scoped) else b
    return dataclasses.replace(real, accounts_dir=real.accounts_dir / "_replays")


def _replay_window(b: Backend, account: str) -> dict:
    """The first and last day a replay covers, from its ledger."""
    ledger = paper.load_ledger(b.accounts_dir / account)
    return {"replay_from": ledger["values"][0]["date"] if ledger["values"] else None,
            "replay_through": ledger.get("through")}


def _account_detail(b: Backend, account: str, fills: int, live_ok: bool = True) -> dict:
    folder = _folder(b, account)
    ledger = paper.load_ledger(folder)
    live = _live_prices(b) if live_ok else {}
    holdings = []
    for h in sorted(ledger.get("holdings", []), key=lambda h: -h["value"]):
        price = live.get(h["asset"])
        holdings.append({**h, "live": price,
                         "live_value": round(price["ltp"] * h["units"], 2) if price else None})
    settings_file = folder / "settings.json"
    return {
        "facts": _facts(b, account),
        "account": json.loads((folder / "account.json").read_text(encoding="utf-8")),
        "holdings": holdings,
        "fills": list(reversed(ledger.get("fills", [])))[:fills],
        "fills_total": len(ledger.get("fills", [])),
        "notes": ledger.get("notes", []),
        "settings": json.loads(settings_file.read_text(encoding="utf-8")) if settings_file.is_file() else None,
        "review": paper_review.pending(folder, ledger),
        "decisions": list(reversed(paper_review.decisions(folder))),
        "curve": _equity_curve(b, account),
    }


class _Scoped:
    """Stands in for the Backend inside the routes. Each attribute is read from the backend of whoever is
    signed in on this request (set by the sign-in check), so no route can reach another person's folder."""

    def __init__(self, base: Backend) -> None:
        object.__setattr__(self, "_base", base)

    def current(self) -> Backend:
        user = CURRENT_USER.get()
        if user is None:         # a route that ran without the sign-in check: never fall back to anyone's data
            raise HTTPException(401, "not signed in")
        return self._base.scoped(user)

    def __getattr__(self, name):
        return getattr(self.current(), name)

    def __setattr__(self, name, value) -> None:        # settings made once at start-up apply to every scope
        setattr(self._base, name, value)


# ── routes ────────────────────────────────────────────────────────────────────

def install(app: FastAPI, base: Backend) -> None:
    if base.workspaces is None:
        base.workspaces = Workspaces(base.root, lookup=oldest_user(base.sessions))
    if base.plans is None:
        from quantforge.plans.service import build as build_plans

        base.plans = build_plans(base.root, base.sessions, owner=base.workspaces.owner)
    b = _Scoped(base)
    install_strategies(app, b)

    # Overview and accounts ────────────────────────────────────────────────

    @app.get("/api/overview")
    def overview() -> dict:
        facts = _all_facts(b)
        reviews = []
        for account in _account_ids(b):
            folder = b.accounts_dir / account
            waiting = paper_review.pending(folder, paper.load_ledger(folder))
            if waiting:
                reviews.append({"account": account, "decided": waiting["decided"], "orders": len(waiting["orders"])})
        try:
            approvals = len(b.runtime().sink.pending())
        except Exception:      # noqa: BLE001
            approvals = None
        throughs = [f.get("as_of") for f in facts if f.get("as_of")]
        stale = [f.get("stale_days") for f in facts if f.get("stale_days") is not None]
        return {
            "accounts": facts,
            "money": sum(float(f.get("value") or 0) for f in facts),
            "reviews_waiting": reviews,
            "approvals_waiting": approvals,
            "alerts": sum(len(f.get("alerts_breached") or []) for f in facts),
            "frozen": [f["account"] for f in facts if f.get("frozen")],
            "data_through": max(throughs) if throughs else None,
            "data_age_days": max(stale) if stale else None,
            "next_review": min((f["next_review"] for f in facts if f.get("next_review")), default=None),
        }

    @app.get("/api/accounts")
    def accounts() -> list[dict]:
        return _all_facts(b)

    @app.get("/api/accounts/{account}")
    def account_detail(request: Request, account: str, fills: int = Query(300, ge=1, le=5000)) -> dict:
        return _account_detail(b, account, fills, live_ok=base.plans.allows(_user(request), "live_prices"))

    # Replays: past days stepped through one at a time on past prices. Not live trading: never in the totals,
    # the review list, the agent's facts or the forward exam, and nothing about them can be changed here.
    @app.get("/api/replays")
    def replays() -> list[dict]:
        rb = _replay_backend(b)
        return [{**_facts(rb, a), "replay": True, **_replay_window(rb, a)} for a in _account_ids(rb)]

    @app.get("/api/replays/{account}")
    def replay_detail(account: str, fills: int = Query(300, ge=1, le=5000)) -> dict:
        rb = _replay_backend(b)
        detail = _account_detail(rb, account, fills)
        detail["facts"] = {**detail["facts"], "replay": True, **_replay_window(rb, account)}
        detail["review"], detail["decisions"] = None, []
        detail["holdings"] = [{**h, "live": None, "live_value": None} for h in detail["holdings"]]
        return detail

    @app.post("/api/accounts/{account}/freeze")
    async def freeze(account: str, request: Request) -> dict:
        _folder(b, account)
        reason = str(_body(await request.body()).get("reason", "")).strip()
        if not reason:
            raise HTTPException(400, "say why the account is frozen")
        return _owner_call(b, _user(request), "freeze_account", {"account": account, "reason": reason[:300]})

    @app.post("/api/accounts/{account}/unfreeze")
    async def unfreeze(account: str, request: Request) -> dict:
        _folder(b, account)
        reason = str(_body(await request.body()).get("reason", "")).strip()
        if not reason:
            raise HTTPException(400, "say why the account is unfrozen")
        return _owner_call(b, _user(request), "unfreeze_account", {"account": account, "reason": reason[:300]})

    # Review-day gate ──────────────────────────────────────────────────────

    @app.get("/api/reviews")
    def reviews() -> dict:
        calendar = b.calendar()
        out = []
        for account in _account_ids(b):
            folder = b.accounts_dir / account
            ledger = paper.load_ledger(folder)
            waiting = paper_review.pending(folder, ledger)
            entry = {"account": account, "waiting": waiting,
                     "decisions": list(reversed(paper_review.decisions(folder)))[:10]}
            if waiting:
                values = _equity_frame(ledger)
                cash = float(values["cash"].iloc[-1]) if not values.empty else None
                equity = float(values["equity"].iloc[-1]) if not values.empty else None
                entry.update({
                    "fill_day": str(paper_review.fill_day(waiting["decided"], calendar)),
                    "deadline": paper_review.deadline(waiting["decided"], calendar).isoformat(),
                    "cash": cash, "equity": equity,
                    "buys": round(sum(o["change"] for o in waiting["orders"] if o["change"] > 0), 2),
                    "sells": round(-sum(o["change"] for o in waiting["orders"] if o["change"] < 0), 2),
                })
            out.append(entry)
        return {"accounts": out, "now": datetime.now(timezone.utc).isoformat()}

    async def _decide(account: str, request: Request, decision: str) -> dict:
        folder = _folder(b, account)
        data = _body(await request.body())
        decided, note = str(data.get("decided", "")), str(data.get("note", "")).strip()
        ledger = paper.load_ledger(folder)
        waiting = paper_review.pending(folder, ledger)
        if not waiting or waiting["decided"] != decided:
            raise HTTPException(409, "this review list is no longer waiting: reload the page")
        if decision == "rejected":
            if not note:
                raise HTTPException(400, "say why the list is rejected")
            _owner_call(b, _user(request), "freeze_account",
                        {"account": account, "reason": f"review of {decided} rejected: {note}"[:300]})
        try:
            return paper_review.decide(folder, ledger, decided, decision, _user(request), note, b.calendar())
        except paper_review.ReviewError as error:
            raise HTTPException(409, str(error)) from None

    @app.post("/api/reviews/{account}/approve")
    async def approve_review(account: str, request: Request) -> dict:
        return await _decide(account, request, "approved")

    @app.post("/api/reviews/{account}/reject")
    async def reject_review(account: str, request: Request) -> dict:
        return await _decide(account, request, "rejected")

    # Agent: requests, note, chat, spend, audit ─────────────────────────────

    # Plans ────────────────────────────────────────────────────────────────

    def _need(request: Request, feature: str) -> None:
        """403 with {code: upgrade_required, needed_plan} unless this person's plan includes the feature."""
        try:
            base.plans.require(_user(request), feature)
        except PlanError as error:
            raise HTTPException(error.status, error.detail) from None

    @app.get("/api/plans")
    def plans_catalogue() -> dict:
        cfg = base.plans.config
        return {"currency": cfg.currency, "yearly_discount_percent": cfg.yearly_discount_percent,
                "plans": cfg.catalogue()}

    @app.get("/api/me/plan")
    def my_plan(request: Request) -> dict:
        return base.plans.summary(_user(request))

    # Admin: people and plans, and a read-only look at their papers and specs (never accounts, keys or chats) ─────────

    def _admin(request: Request) -> str:
        user = _user(request)
        if base.auth is None or not base.auth.is_admin(user):
            raise HTTPException(403, {"code": "admin_required", "message": "this is for admins"})
        return user

    @app.get("/api/admin/users")
    def admin_users(request: Request) -> list[dict]:
        _admin(request)
        out = []
        for u in base.auth.users():
            s = base.plans.summary(u["username"])
            out.append({"username": u["username"], "email": u["email"], "is_admin": u["is_admin"],
                        "disabled": u["disabled"], "created_at": u["created_at"].isoformat() if u["created_at"] else None,
                        "last_login_at": u["last_login_at"].isoformat() if u["last_login_at"] else None,
                        "open_sessions": u["open_sessions"],
                        "plan": {"plan": s["plan"], "label": s["label"], "period": s["period"],
                                 "expires_at": s["expires_at"], "extractions": s["extractions"]}})
        return out

    def _known_user(name: str) -> str:
        found = base.auth.check_username(name)
        if found not in {u["username"] for u in base.auth.users()}:
            raise HTTPException(404, "no such user")
        return found

    # Read-only look at one person's library, so an admin can see what real papers need from the backtest.
    # Nothing here changes anything; extraction, approval and keys stay with the person.

    @app.get("/api/admin/users/{username}/papers")
    def admin_user_papers(username: str, request: Request) -> dict:
        _admin(request)
        target = _known_user(username)
        rows = _paper_rows(target)
        for row in rows:
            row["job"] = None
        return {"username": target, "plan": base.plans.summary(target), "papers": rows}

    @app.get("/api/admin/papers/{paper_id}")
    def admin_paper(paper_id: str, request: Request) -> dict:
        from quantforge.database.models.paper import PaperRecord

        _admin(request)
        with b.sessions() as db:
            p = db.get(PaperRecord, _uuid(paper_id))
            if p is None:
                raise HTTPException(404, "no such paper")
            specs = _specs_by_paper(db).get(p.id, [])
            state = getattr(p.state, "value", p.state)
            return {"id": str(p.id), "owner": p.owner or base.owner_name(), "title": p.title, "abstract": p.abstract,
                    "arxiv_id": p.arxiv_id, "doi": p.doi, "authors": p.authors, "state": state, "sources": p.sources,
                    "has_pdf": bool(p.file_path), "specs": specs, "step": _paper_step(state, specs)}

    @app.get("/api/admin/specs/{spec_id}")
    def admin_spec(spec_id: str, request: Request) -> dict:
        _admin(request)
        return _spec_view(_uuid(spec_id))

    @app.put("/api/admin/users/{username}/plan")
    async def admin_set_plan(username: str, request: Request) -> dict:
        admin = _admin(request)
        target = _known_user(username)
        body = _body(await request.body())
        try:
            base.plans.activate(target, str(body.get("plan", "")), str(body.get("period", "monthly")), by=admin)
        except ValueError as error:
            raise HTTPException(400, str(error)) from None
        return base.plans.summary(target)

    @app.delete("/api/admin/users/{username}/plan")
    def admin_end_plan(username: str, request: Request) -> dict:
        _admin(request)
        target = _known_user(username)
        base.plans.end(target)
        return base.plans.summary(target)

    @app.post("/api/admin/users/{username}/disable")
    def admin_disable(username: str, request: Request) -> dict:
        admin = _admin(request)
        target = _known_user(username)
        if target == admin:
            raise HTTPException(400, "you cannot disable your own account")
        base.auth.set_disabled(target, True)
        return {"username": target, "disabled": True}

    @app.post("/api/admin/users/{username}/enable")
    def admin_enable(username: str, request: Request) -> dict:
        _admin(request)
        target = _known_user(username)
        base.auth.set_disabled(target, False)
        return {"username": target, "disabled": False}

    # The agent ────────────────────────────────────────────────────────────

    @app.get("/api/agent/approvals")
    def agent_approvals(request: Request) -> list[dict]:
        _need(request, "agent_chat")
        out = []
        for a in b.runtime().sink.pending():
            out.append({"id": str(a.id), "tool": a.tool, "account": a.account, "arguments": a.arguments,
                        "requested_by": a.requested_by, "reason": a.reason,
                        "requested_at": a.requested_at.isoformat(), "expires_at": a.expires_at.isoformat()})
        return out

    async def _agent_decision(approval_id: str, request: Request, approve: bool) -> dict:
        _need(request, "agent_chat")
        try:
            ident = uuid.UUID(approval_id)
        except ValueError:
            raise HTTPException(404, "no such request") from None
        note = str(_body(await request.body()).get("note", "")).strip()[:300]
        runtime = b.runtime()
        try:
            if approve:
                result = runtime.approve(ident, by=_user(request), note=note, role="owner")
                return {"outcome": result.outcome, "reason": result.reason}
            runtime.reject(ident, by=_user(request), note=note, role="owner")
            return {"outcome": "rejected"}
        except Exception as error:      # noqa: BLE001 - AuditError and friends carry the reason
            raise HTTPException(409, str(error)) from None

    @app.post("/api/agent/approvals/{approval_id}/approve")
    async def approve_agent(approval_id: str, request: Request) -> dict:
        return await _agent_decision(approval_id, request, True)

    @app.post("/api/agent/approvals/{approval_id}/reject")
    async def reject_agent(approval_id: str, request: Request) -> dict:
        return await _agent_decision(approval_id, request, False)

    @app.get("/api/agent/note")
    def agent_note(request: Request) -> dict:
        _need(request, "agent_chat")
        folder = b.root / json.loads((b.config_dir / "llm.json").read_text(encoding="utf-8"))["agents"]["daily_note"]["folder"]
        notes = sorted(folder.glob("*.md")) if folder.is_dir() else []
        if not notes:
            return {"day": None, "text": None}
        return {"day": notes[-1].stem, "text": notes[-1].read_text(encoding="utf-8")}

    @app.get("/api/agent/spend")
    def agent_spend(request: Request) -> dict:
        _need(request, "agent_chat")
        from quantforge.config.loader import load_agents_llm_config
        from quantforge.llm.daily_budget import DailySpendGuard

        config = load_agents_llm_config(b.config_dir)
        today = DailySpendGuard(config, b.root / config.spend_log).today()
        return {"model": config.provider.model, "enabled": config.enabled, "spent_usd": today.spent_usd,
                "limit_usd": today.limit_usd, "remaining_usd": today.remaining_usd, "calls": today.calls}

    @app.post("/api/agent/chat")
    async def agent_chat(request: Request) -> dict:
        from starlette.concurrency import run_in_threadpool

        _need(request, "agent_chat")

        text = str(_body(await request.body(), 10_000).get("message", "")).strip()
        if not text:
            raise HTTPException(400, "write a message")

        mine = b.current()

        def talk() -> dict:
            with mine._chat_lock:
                if mine._chat is None:
                    if mine.chat_factory is None:
                        raise HTTPException(503, "chat is not available")
                    mine._chat = mine.chat_factory()
                turn = mine._chat.say(text[:4000])
            return {"reply": turn.reply, "notes": turn.notes,
                    "calls": [{"decision": c.decision, "outcome": c.outcome, "reason": c.reason,
                               "approval_id": str(c.approval_id) if c.approval_id else None} for c in turn.calls]}
        return await run_in_threadpool(talk)

    @app.get("/api/audit")
    def audit(request: Request, limit: int = Query(100, ge=1, le=1000)) -> dict:
        from quantforge.database.models.agent import AgentAuditRecord
        from quantforge.database.models.auth import WebAuthEventRecord

        mine = _scope(request)
        with b.sessions() as db:
            agent_rows = db.scalars(select(AgentAuditRecord).where(mine.clause(AgentAuditRecord.owner))
                                    .order_by(AgentAuditRecord.created_at.desc()).limit(limit)).all()
            auth_rows = db.scalars(select(WebAuthEventRecord).where(WebAuthEventRecord.username == mine.name)
                                   .order_by(WebAuthEventRecord.id.desc()).limit(limit)).all()
            agent = [{"at": r.created_at.isoformat(), "actor": r.actor, "role": r.role, "tool": r.tool, "event": r.event,
                      "decision": r.decision, "outcome": r.outcome, "account": r.account,
                      "reason": r.reason} for r in agent_rows]
            sign_in = [{"at": r.at.isoformat(), "username": r.username, "event": r.event, "detail": r.detail}
                       for r in auth_rows]
        return {"agent": agent, "sign_in": sign_in}

    # Papers and specs ─────────────────────────────────────────────────────

    def _mine(owner: str | None, user: str) -> bool:
        """A record is someone's when it carries their name; one with no name is the owner account's."""
        return owner == user or (owner is None and user == base.owner_name())

    def _scope(request: Request) -> Scope:
        user = _user(request)
        return Scope(user, legacy=user == base.owner_name())

    def _own_paper(paper_uuid: uuid.UUID, request: Request) -> None:
        """404 unless the paper is in this person's library (someone else's paper looks like no paper)."""
        from quantforge.database.models.paper import PaperRecord

        with b.sessions() as db:
            found = db.get(PaperRecord, paper_uuid)
            if found is None or not _mine(found.owner, _user(request)):
                raise HTTPException(404, "no such paper")

    def _own_spec(spec_uuid: uuid.UUID, request: Request) -> None:
        from quantforge.database.models.paper import PaperRecord
        from quantforge.database.models.strategy import StrategyRecord as Spec

        with b.sessions() as db:
            spec = db.get(Spec, spec_uuid)
            found = db.get(PaperRecord, spec.paper_id) if spec is not None else None
            if found is None or not _mine(found.owner, _user(request)):
                raise HTTPException(404, "no such spec")

    def _specs_by_paper(db: Session) -> dict:
        from quantforge.database.models.strategy import StrategyRecord as Spec

        out: dict = {}
        for s in db.scalars(select(Spec).order_by(Spec.created_at)).all():
            out.setdefault(s.paper_id, []).append({
                "id": str(s.id), "version": s.version, "variant": s.variant, "status": getattr(s.status, "value", s.status),
                "completeness": s.completeness_class, "reviewed_by": s.reviewed_by,
                "created_at": s.created_at.isoformat() if s.created_at else None})
        return out

    @app.get("/api/papers")
    def papers(request: Request) -> list[dict]:
        return _paper_rows(_user(request))

    def _paper_rows(user: str) -> list[dict]:
        from quantforge.database.models.paper import PaperRecord

        with b.sessions() as db:
            specs = _specs_by_paper(db)
            rows = [p for p in db.scalars(select(PaperRecord).order_by(PaperRecord.updated_at.desc())).all()
                    if _mine(p.owner, user)]
            out = []
            for p in rows:
                paper_specs = specs.get(p.id, [])
                out.append({"id": str(p.id), "title": p.title, "arxiv_id": p.arxiv_id, "state": getattr(p.state, "value", p.state),
                            "sources": p.sources, "updated_at": p.updated_at.isoformat() if p.updated_at else None,
                            "has_pdf": bool(p.file_path), "specs": paper_specs,
                            "step": _paper_step(getattr(p.state, "value", p.state), paper_specs)})
        for item in out:
            job = b.jobs.busy_with(item["id"])
            item["job"] = job.public() if job and job.by == user else None
        return out

    @app.get("/api/papers/{paper_id}")
    def paper_detail(paper_id: str, request: Request) -> dict:
        from quantforge.database.models.paper import PaperRecord

        ident = _uuid(paper_id)
        with b.sessions() as db:
            p = db.get(PaperRecord, ident)
            if p is None or not _mine(p.owner, _user(request)):
                raise HTTPException(404, "no such paper")
            specs = _specs_by_paper(db).get(p.id, [])
            data = {"id": str(p.id), "title": p.title, "abstract": p.abstract, "arxiv_id": p.arxiv_id,
                    "doi": p.doi, "authors": p.authors, "state": getattr(p.state, "value", p.state), "sources": p.sources,
                    "has_pdf": bool(p.file_path), "specs": specs, "step": _paper_step(getattr(p.state, "value", p.state), specs),
                    "created_at": p.created_at.isoformat() if p.created_at else None}
        data["jobs"] = [j.public() for j in b.jobs.all() if j.subject == data["id"] and j.by == _user(request)][:10]
        data["extraction_cost"] = PAST_EXTRACTION_COST
        return data

    def _submit(mine: Backend, kind: str, label: str, user: str, args: list[str], subject: str | None = None,
                then=None, env: dict | None = None):
        """Start a command in this person's own folder, told whose it is (so papers get the right owner)."""
        return mine.jobs.submit(kind, label, user, args, subject=subject, then=then, cwd=mine.root,
                                env={"QUANTFORGE_OWNER": user, **(env or {})})

    def _start(kind: str, label: str, request: Request, args: list[str], subject: str | None = None,
               env: dict | None = None, then=None) -> dict:
        if subject and b.jobs.busy_with(subject):
            raise HTTPException(409, "a job for this paper is already running")
        return _submit(b.current(), kind, label, _user(request), args, subject, then, env).public()

    if base.vault is None:
        base.vault = KeyVault(base.root, base.sessions)

    def _keys(call):
        try:
            return call()
        except KeyError_ as error:
            raise HTTPException(error.status, str(error)) from None

    @app.get("/api/me/keys")
    def my_keys(request: Request) -> dict:
        return {"hosted": b.hosted, "keys": b.vault.listing(_user(request))}

    @app.put("/api/me/keys/{provider}")
    async def save_key(provider: str, request: Request) -> dict:
        value = str(_body(await request.body()).get("key", ""))
        _keys(lambda: b.vault.save(_user(request), provider, value))
        return {"keys": b.vault.listing(_user(request))}

    @app.delete("/api/me/keys/{provider}")
    def remove_key(provider: str, request: Request) -> dict:
        _keys(lambda: b.vault.remove(_user(request), provider))
        return {"keys": b.vault.listing(_user(request))}

    @app.post("/api/papers/arxiv")
    async def import_arxiv(request: Request) -> dict:
        arxiv = str(_body(await request.body()).get("arxiv_id", "")).strip()
        arxiv = re.sub(r"^(https?://arxiv\.org/(abs|pdf)/|arxiv:)", "", arxiv, flags=re.I).removesuffix(".pdf")
        if not ARXIV_ID.match(arxiv):
            raise HTTPException(400, "that is not an arXiv id (for example 2412.14361)")
        user = _user(request)

        mine = b.current()                              # the worker thread below has no request to ask

        def download(job) -> None:                      # `research add` only records the paper
            found = re.search(r'"paper_id":\s*"([0-9a-f-]{36})"', job.output)
            if job.state == "done" and found:
                job.subject = found[1]
                _submit(mine, "acquire", f"arXiv {arxiv}: download the PDF", user,
                        ["research", "acquire", "--paper-id", found[1], "--json"], found[1])
        return _submit(mine, "import_arxiv", f"arXiv {arxiv}: add", user,
                       ["research", "add", "--source", "arxiv", "--id", arxiv, "--json"], then=download).public()

    @app.post("/api/papers/upload")
    async def upload_pdf(request: Request, title: str = Query(..., min_length=3, max_length=500),
                         abstract: str = Query("", max_length=5000), source: str = Query("user_supplied", max_length=40),
                         source_url: str = Query("", max_length=500)) -> dict:
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_PDF_BYTES:
                raise HTTPException(413, "the PDF is larger than 50 MB")
        if not body.startswith(b"%PDF-"):
            raise HTTPException(400, "that file is not a PDF")
        if source_url and not re.match(r"^https?://", source_url):
            raise HTTPException(400, "the link must start with http:// or https://")
        if not re.match(r"^[a-z0-9_]{2,40}$", source):
            raise HTTPException(400, "the source is a short name like ssrn or journal")
        inbox = b.root / "research_library" / "_uploads"
        inbox.mkdir(parents=True, exist_ok=True)
        target = inbox / f"{uuid.uuid4().hex}.pdf"          # our own name: nothing from the browser
        target.write_bytes(body)
        args = ["research", "ingest", "--file", str(target), "--title", title.strip(), "--source", source,
                "--process", "--json"]
        if abstract.strip():
            args += ["--abstract", abstract.strip()]
        if source_url:
            args += ["--source-url", source_url]

        def tidy(job) -> None:
            target.unlink(missing_ok=True)
            # Remember which paper this made, so the Jobs page can offer the next step (open the paper).
            found = re.search(r'"paper_id":\s*"([0-9a-f-]{36})"', job.output or "")
            if job.state == "done" and found:
                job.subject = found[1]
        return _submit(b.current(), "upload_pdf", f"PDF: {title.strip()[:80]}", _user(request), args, then=tidy).public()

    @app.post("/api/papers/{paper_id}/acquire")
    def acquire(paper_id: str, request: Request) -> dict:
        _own_paper(_uuid(paper_id), request)
        ident = str(_uuid(paper_id))
        return _start("acquire", "download the PDF", request, ["research", "acquire", "--paper-id", ident, "--json"],
                      ident)

    @app.post("/api/papers/{paper_id}/process")
    def process(paper_id: str, request: Request) -> dict:
        _own_paper(_uuid(paper_id), request)
        ident = str(_uuid(paper_id))
        return _start("process", "split the PDF into sections", request,
                      ["research", "process", "--paper-id", ident, "--json"], ident)

    @app.post("/api/papers/{paper_id}/extract")
    async def extract(paper_id: str, request: Request) -> dict:
        ident = str(_uuid(paper_id))
        if _body(await request.body()).get("confirm_paid") is not True:
            raise HTTPException(400, f"extraction is a paid run ({PAST_EXTRACTION_COST}): confirm it first")
        _own_paper(_uuid(paper_id), request)
        user = _user(request)
        provider = json.loads((b.config_dir / "llm.json").read_text(encoding="utf-8"))["strategy_extraction"]["provider"]["name"]
        own = b.vault.environment(user).get(PROVIDERS[provider][0])
        reserved = None
        if own is None:
            # No key of their own: the run is on the platform, so the plan's extraction allowance applies.
            try:
                reserved = base.plans.reserve_extraction(user, ident)
            except PlanError as error:
                raise HTTPException(error.status, error.detail) from None

        def settle(job) -> None:
            if reserved and job.state != "done":
                base.plans.release(reserved)            # a failed run does not use up an extraction
        try:
            return _start("extract", "extract the strategy (paid)", request,
                          ["strategy", "extract", "single", ident, "--json"], ident,
                          env={PROVIDERS[provider][0]: own} if own else None, then=settle)
        except HTTPException:
            if reserved:
                base.plans.release(reserved)
            raise

    @app.get("/api/specs/{spec_id}")
    def spec_detail(spec_id: str, request: Request) -> dict:
        """The same review sheet `strategy review show` prints: checklist, flags and the rules, as Markdown."""
        from quantforge.cli.commands.strategy_review import _render_markdown
        from quantforge.strategy.review import ReviewService

        ident = _uuid(spec_id)
        _own_spec(ident, request)
        return _spec_view(ident)

    def _spec_view(ident: uuid.UUID) -> dict:
        from quantforge.cli.commands.strategy_review import _render_markdown
        from quantforge.strategy.coverage import coverage_report
        from quantforge.strategy.review import ReviewService

        with b.sessions() as db:
            try:
                summary = ReviewService(db).get_review_summary(ident)
            except ValueError as error:
                raise HTTPException(404, str(error)) from None
            r = summary.record
            return {
                "strategy_id": str(r.id), "paper_id": str(r.paper_id), "version": r.version, "variant": r.variant,
                "status": getattr(r.status, "value", r.status), "completeness_class": r.completeness_class,
                "extracted_by": r.extracted_by, "reviewed_by": r.reviewed_by, "load_error": summary.load_error,
                "checklist": [{"number": i.number, "description": i.description, "passed": i.passed,
                               "detail": i.detail} for i in summary.checklist.items],
                "checklist_passed": summary.checklist.passed,
                "sheet": _render_markdown(summary),
                "coverage": _coverage(db, r.id, summary.spec),
            }

    def _gaps(db: Session) -> GapService:
        return GapService(db, b.root / "research_library")

    def _coverage(db: Session, strategy_id: uuid.UUID, spec) -> dict | None:
        if spec is None:
            return None
        gaps = _gaps(db)
        return coverage_report(spec, gaps.choices(strategy_id), gaps.options(strategy_id))

    def _loaded_spec(db: Session, ident: uuid.UUID):
        from quantforge.database.models.strategy import StrategyRecord as Spec

        record = db.get(Spec, ident)
        summary = ReviewService(db).get_review_summary(ident)
        if record is None or summary.spec is None:
            raise HTTPException(409, summary.load_error or "the spec file could not be read")
        return record, summary

    @app.get("/api/specs/{spec_id}/export")
    def spec_export(spec_id: str, request: Request, format: str = "prompt") -> dict:
        """The spec as text to copy into the person's own AI: a ready prompt, the review sheet, or the raw spec JSON."""
        from quantforge.cli.commands.strategy_review import _render_markdown
        from quantforge.database.models.paper import PaperRecord

        ident = _uuid(spec_id)
        _own_spec(ident, request)
        if format not in {"prompt", "markdown", "json"}:
            raise HTTPException(400, "format must be prompt, markdown or json")
        with b.sessions() as db:
            record, summary = _loaded_spec(db, ident)
            sheet = _render_markdown(summary)
            if format == "markdown":
                text, name = sheet, "spec.md"
            elif format == "json":
                text, name = summary.spec.model_dump_json(indent=2), "spec.json"
            else:
                paper = db.get(PaperRecord, record.paper_id)
                text, name = build_prompt(paper.title if paper else "", sheet, _coverage(db, ident, summary.spec)), "prompt.md"
        return {"format": format, "filename": name, "text": text, "characters": len(text)}

    @app.post("/api/specs/{spec_id}/import")
    async def spec_import(spec_id: str, request: Request) -> dict:
        """Read the AI's answer into rules to review. Writes nothing; fill each part with POST .../gaps/{pillar}."""
        ident = _uuid(spec_id)
        _own_spec(ident, request)
        text = _body(await request.body()).get("text")
        with b.sessions() as db:
            _, summary = _loaded_spec(db, ident)
            try:
                return parse_reply(text, _coverage(db, ident, summary.spec), _user(request))
            except GapError as error:
                raise HTTPException(400, str(error)) from None

    @app.post("/api/specs/{spec_id}/gaps/{pillar}")
    async def spec_gap_decide(spec_id: str, pillar: str, request: Request) -> dict:
        """Supply a rule, use an existing variant, or skip a part the paper did not give."""
        ident = _uuid(spec_id)
        _own_spec(ident, request)
        body = _body(await request.body())
        with b.sessions() as db:
            _, summary = _loaded_spec(db, ident)
            try:
                _gaps(db).decide(summary.spec, ident, pillar, body, _user(request))
            except GapError as error:
                raise HTTPException(409 if "approve the spec" in str(error) else 400, str(error)) from None
            db.commit()
            return _coverage(db, ident, summary.spec)

    # Deleting a spec or a paper ───────────────────────────────────────────

    def _inside(path: str | None) -> Path | None:
        """A stored file path, only when it is inside this person's own folder (never delete anything elsewhere)."""
        if not path:
            return None
        target = Path(path).absolute()
        try:
            target.relative_to(b.root.absolute())
        except ValueError:
            return None
        return target

    def _in_use(db: Session, spec_ids: list[uuid.UUID]) -> str | None:
        """Why these specs cannot go: a backtest run or a contract built from them. None when they are free."""
        from quantforge.database.models.backtest import BacktestRunRecord

        if db.scalar(select(BacktestRunRecord.id).where(BacktestRunRecord.strategy_id.in_(spec_ids)).limit(1)):
            return "a backtest was run from it; delete that backtest first"
        wanted = {str(i) for i in spec_ids}
        for contract in (b.root / "backtest_contracts").glob("*.json"):
            try:
                text = contract.read_text(encoding="utf-8")
            except OSError:
                continue
            if any(i in text for i in wanted):
                return f"the contract {contract.stem} was built from it; remove the contract first"
        return None

    def _variants_of(db: Session, base) -> list:
        """Variants made from this base spec: they mean nothing without it, so they go with it."""
        from quantforge.strategy.variant_service import VariantError, VariantService

        service = VariantService(db, b.root / "research_library")
        out = []
        for record in service.list_variants(base.paper_id):
            try:
                if service.get_variant_spec(record.id).based_on_strategy_id == base.id:
                    out.append(record)
            except VariantError:
                continue
        return out

    def _drop_spec_rows(db: Session, records: list) -> list[Path]:
        files = []
        for record in records:
            found = _inside(record.file_path)
            if found is not None:
                files.append(found)
            db.delete(record)
        db.flush()
        return files

    @app.delete("/api/specs/{spec_id}")
    def delete_spec(spec_id: str, request: Request, confirm: bool = False) -> dict:
        """Delete one spec (and the variants built on it). Refused while a backtest or contract uses it."""
        from quantforge.database.models.strategy import StrategyRecord as Spec

        ident = _uuid(spec_id)
        _own_spec(ident, request)
        if not confirm:
            raise HTTPException(400, "confirm the delete first")
        with b.sessions() as db:
            record = db.get(Spec, ident)
            if record is None:
                raise HTTPException(404, "no such spec")
            if (job := b.jobs.busy_with(str(record.paper_id))) is not None:
                raise HTTPException(409, f"wait for the running job ({job.label}) to end first")
            group = [record] + (_variants_of(db, record) if record.variant == "base" else [])
            why = _in_use(db, [r.id for r in group])
            if why:
                raise HTTPException(409, f"this spec cannot be deleted: {why}")
            files = _drop_spec_rows(db, group)
            db.commit()
        for f in files:
            f.unlink(missing_ok=True)
        return {"deleted": [str(r.id) for r in group], "paper_id": str(record.paper_id)}

    @app.delete("/api/papers/{paper_id}")
    def delete_paper(paper_id: str, request: Request, confirm: bool = False) -> dict:
        """Delete a paper from this person's library with its specs and its downloaded files."""
        import shutil

        from quantforge.database.models.paper import PaperRecord
        from quantforge.database.models.strategy import StrategyRecord as Spec

        ident = _uuid(paper_id)
        _own_paper(ident, request)
        if not confirm:
            raise HTTPException(400, "confirm the delete first")
        if (job := b.jobs.busy_with(str(ident))) is not None:
            raise HTTPException(409, f"wait for the running job ({job.label}) to end first")
        with b.sessions() as db:
            paper = db.get(PaperRecord, ident)
            if paper is None:
                raise HTTPException(404, "no such paper")
            records = list(db.scalars(select(Spec).where(Spec.paper_id == ident)).all())
            why = _in_use(db, [r.id for r in records]) if records else None
            if why:
                raise HTTPException(409, f"this paper cannot be deleted: a spec of it is in use ({why})")
            _drop_spec_rows(db, records)
            title = paper.title
            db.delete(paper)
            db.commit()
        folder = (b.root / "research_library" / str(ident)).absolute()
        if folder.is_dir() and (b.root / "research_library").absolute() in folder.parents:
            shutil.rmtree(folder, ignore_errors=True)
        return {"deleted": str(ident), "title": title, "specs_deleted": len(records)}

    @app.delete("/api/specs/{spec_id}/gaps/{pillar}")
    def spec_gap_undo(spec_id: str, pillar: str, request: Request) -> dict:
        """Take a decision back; the part is open again. A variant made by 'supply' stays, it is just not chosen."""
        ident = _uuid(spec_id)
        _own_spec(ident, request)
        with b.sessions() as db:
            _, summary = _loaded_spec(db, ident)
            _gaps(db).undo(ident, pillar)
            db.commit()
            return _coverage(db, ident, summary.spec)

    @app.post("/api/specs/{spec_id}/approve")
    async def approve_spec(spec_id: str, request: Request) -> dict:
        _own_spec(_uuid(spec_id), request)
        ident = str(_uuid(spec_id))
        if _body(await request.body()).get("formulas_checked") is not True:
            raise HTTPException(400, "confirm that you compared every formula against the PDF")
        code, output = b.cli(["strategy", "review", "approve", ident, "--reviewer", _user(request), "--yes",
                              "--formulas-checked"], b.root, 120)
        if code != 0:
            raise HTTPException(409, output.strip()[-800:])
        return {"approved": True, "output": output[-2000:]}

    @app.post("/api/specs/{spec_id}/reject")
    async def reject_spec(spec_id: str, request: Request) -> dict:
        _own_spec(_uuid(spec_id), request)
        ident = str(_uuid(spec_id))
        notes = str(_body(await request.body()).get("notes", "")).strip()
        if not notes:
            raise HTTPException(400, "say what needs correcting")
        code, output = b.cli(["strategy", "review", "reject", ident, "--reviewer", _user(request),
                              "--notes", notes[:2000]], b.root, 120)
        if code != 0:
            raise HTTPException(409, output.strip()[-800:])
        return {"rejected": True}

    @app.get("/api/jobs")
    def jobs(request: Request) -> list[dict]:
        return [j.public() for j in b.jobs.all() if j.by == _user(request)]

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str, request: Request) -> dict:
        found = b.jobs.get(job_id)
        if found is None or found.by != _user(request):
            raise HTTPException(404, "no such job")
        return found.public()

    # Pipeline, backtests, system ──────────────────────────────────────────

    @app.get("/api/backtests")
    def backtests() -> list[dict]:
        folder = b.root / "backtest_results"
        out = [_run_summary(p) for p in sorted(folder.iterdir())] if folder.is_dir() else []
        return sorted([r for r in out if r], key=lambda r: r["created_at"] or "", reverse=True)

    @app.get("/api/backtests/{run_id}")
    def backtest(run_id: str) -> dict:
        if not RUN_ID.match(run_id):
            raise HTTPException(404, "no such run")
        path = b.root / "backtest_results" / run_id
        summary = _run_summary(path) if path.is_dir() else None
        if summary is None:
            raise HTTPException(404, "no such run")
        report = path / "report.md"
        summary["report"] = report.read_text(encoding="utf-8")[:200_000] if report.is_file() else None
        summary["curve"] = _run_curve(path)
        return summary

    @app.get("/api/contracts")
    def contracts() -> list[dict]:
        folder = b.root / "backtest_contracts"
        out = []
        for p in sorted(folder.glob("*.json")) if folder.is_dir() else []:
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
            except ValueError:
                continue
            out.append({"name": p.stem, "title": raw.get("name") or raw.get("title") or p.stem,
                        "bar": raw.get("bar"), "spec": raw.get("spec_id") or raw.get("spec")})
        return out

    @app.get("/api/contracts/{name}", response_class=PlainTextResponse)
    def contract(name: str) -> str:
        if not RUN_ID.match(name):
            raise HTTPException(404, "no such contract")
        path = b.root / "backtest_contracts" / f"{name}.json"
        if not path.is_file():
            raise HTTPException(404, "no such contract")
        return path.read_text(encoding="utf-8")

    @app.get("/api/system")
    def system(request: Request) -> dict:
        from quantforge.charts.settings import load_chart_settings

        user = _user(request)
        live_ok = base.plans.allows(user, "live_prices")
        info: dict = {"today": str(b.today()), "live_prices_included": live_ok}
        daily = sorted((b.data_dir / "nse" / "daily").glob("*.parquet")) if (b.data_dir / "nse" / "daily").is_dir() else []
        try:
            info["prices_through"] = str(pd.read_parquet(daily[-1], columns=["date"]).date.max().date()) if daily else None
        except (OSError, ValueError):
            info["prices_through"] = None
        manifest = b.data_dir / load_chart_settings(b.config_dir).folder / "manifest.json"
        info["charts_through"] = json.loads(manifest.read_text())["through"] if manifest.is_file() else None
        try:
            from quantforge.prices.auth import TokenStore
            from quantforge.prices.config import load_prices_config

            config = load_prices_config(b.config_dir)
            saved = TokenStore(config.path("token", b.root)).saved_at()
            info["upstox_token_saved_at"] = saved.isoformat() if saved else None
            info["feed_stale_after_seconds"] = config.storage.stale_after_seconds
        except Exception:      # noqa: BLE001
            info["upstox_token_saved_at"] = None
        live = _live_prices(b) if live_ok else {}
        newest = max((v["updated_at"] for v in live.values() if v["updated_at"]), default=None)
        info["live_prices"] = len(live)
        info["live_newest"] = newest
        calendar = b.calendar()
        info["calendar"] = None
        if calendar is not None:
            upcoming, day = [], b.today()
            for _ in range(60):
                day = day.fromordinal(day.toordinal() + 1)
                if day.weekday() < 5 and calendar.is_trading_day(day) is False:
                    upcoming.append(str(day))
            info["calendar"] = {"next_holidays": upcoming[:5]}
        info["scheduler"] = b.scheduler.status() if b.scheduler is not None and user == base.owner_name() else None
        info["upstox_web_login"] = b.upstox_web_login and live_ok
        if not live_ok:
            info["upstox_token_saved_at"] = None
        return info


def _uuid(text: str) -> uuid.UUID:
    try:
        return uuid.UUID(text)
    except ValueError:
        raise HTTPException(404, "not found") from None


def _paper_step(state: str, specs: list[dict]) -> str:
    """Where a paper is on the page's journey: imported, processed, extracted, under review, approved, rejected."""
    if any(s["status"] == "approved" for s in specs):
        return "approved"
    if specs:
        latest = specs[-1]["status"]
        return {"under_review": "under review", "rejected": "rejected", "draft": "extracted"}.get(latest, latest)
    if state == "processed":
        return "processed"
    if state == "rejected":
        return "rejected"
    if state == "acquired":
        return "downloaded"
    return "imported"


def _run_frame(path: Path) -> dict[str, pd.Series]:
    """A run's equity curves, one per case (runs store several cases in one file, in their own order)."""
    frame = pd.read_parquet(path / "equity.parquet")
    if "date" in frame:
        frame = frame.set_index(pd.to_datetime(frame["date"]))
    elif not isinstance(frame.index, pd.DatetimeIndex):
        frame.index = pd.to_datetime(frame.index)
    if "case" not in frame:
        frame = frame.assign(case="run")
    out = {}
    for case in frame["case"].unique():
        series = frame.loc[frame["case"] == case, "equity"].astype(float).dropna().sort_index()
        if len(series) >= 2:
            out[str(case)] = series
    return out


def _case_summary(case: str, series: pd.Series) -> dict:
    start, end = float(series.iloc[0]), float(series.iloc[-1])
    years = max((series.index[-1] - series.index[0]).days / 365.25, 1e-9)
    cagr = (end / start) ** (1 / years) - 1 if start > 0 and end > 0 else None
    return {"case": case, "starting_capital": round(start, 2), "final_capital": round(end, 2),
            "cagr_pct": round(cagr * 100, 2) if cagr is not None else None,
            "max_drawdown_pct": round(float((1 - series / series.cummax()).max()) * 100, 2),
            "first_day": str(series.index[0].date()), "last_day": str(series.index[-1].date())}


def _run_summary(path: Path) -> dict | None:
    """Final capital, CAGR and worst drawdown for every case of a run; its main case leads the list."""
    if not (path / "equity.parquet").is_file():
        return None
    try:
        curves = _run_frame(path)
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None
    if not curves:
        return None
    cases = [_case_summary(case, series) for case, series in curves.items()]
    main = _json_file(path / "metrics.json").get("main")
    cases.sort(key=lambda c: c["case"] != main)            # the run's own main case first, then file order
    stamp = datetime.fromtimestamp((path / "equity.parquet").stat().st_mtime, tz=timezone.utc).isoformat()
    return {"id": path.name, **cases[0], "cases": cases, "created_at": stamp,
            "has_report": (path / "report.md").is_file()}


def _run_curve(path: Path, points: int = 600, most: int = 4) -> dict:
    main = _json_file(path / "metrics.json").get("main")
    curves = sorted(_run_frame(path).items(), key=lambda kv: kv[0] != main)[:most]
    dates = sorted(set().union(*(set(s.index) for _, s in curves)))
    step = max(1, len(dates) // points)
    keep = dates[::step] + ([dates[-1]] if (len(dates) - 1) % step else [])
    return {"dates": [d.strftime("%Y-%m-%d") for d in keep],
            "series": [{"case": case, "equity": [None if pd.isna(v) else round(float(v), 2)
                                                  for v in s.reindex(keep)]} for case, s in curves]}


# ── Strategies and evidence ─────────────────────────────────────────────────

STRATEGY_FOLDERS = (("contract", "backtest_contracts"), ("ranking", "backtest_rankings"))


def _json_file(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _as_uuid(text) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(text))
    except ValueError:
        return None


def _strategy_files(root: Path) -> dict[str, dict]:
    """Every strategy the backtests know: one per contract or ranking-rules file, by its contract_id."""
    out = {}
    for kind, folder in STRATEGY_FOLDERS:
        for path in sorted((root / folder).glob("*.json")) if (root / folder).is_dir() else []:
            raw = _json_file(path)
            ident = raw.get("contract_id") or path.stem
            spec = raw.get("strategy_id") if kind == "contract" else raw.get("spec_id")
            out[ident] = {"id": ident, "kind": kind, "file": f"{folder}/{path.name}", "title": raw.get("title") or ident,
                          "variant": raw.get("variant"), "bar": raw.get("bar") or ("1d" if kind == "ranking" else None),
                          "spec_id": str(_as_uuid(spec)) if _as_uuid(spec) else None,
                          "spec_note": None if _as_uuid(spec) else spec,
                          "paper_id": str(_as_uuid(raw.get("paper_id"))) if _as_uuid(raw.get("paper_id")) else None,
                          "sources": raw.get("sources") or [],
                          "components": [c.get("rules", {}).get("contract_id") or Path(c.get("rules_file", "")).stem
                                         for c in raw.get("components", [])],
                          "_raw": raw}
    return out


def _runs_by_strategy(root: Path) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    folder = root / "backtest_results"
    for path in sorted(folder.iterdir()) if folder.is_dir() else []:
        config = _json_file(path / "config.json").get("config") or {}
        metrics = _json_file(path / "metrics.json")
        main = metrics.get("main")
        figures = (metrics.get("cases") or {}).get(main) or {}
        if not config.get("contract_id") or not figures:
            continue
        stamp = datetime.fromtimestamp((path / "metrics.json").stat().st_mtime, tz=timezone.utc).isoformat()
        out.setdefault(config["contract_id"], []).append({
            "id": path.name, "experiment": config.get("experiment_id"), "first_day": config.get("start"),
            "last_day": config.get("end"), "case": main, "currency": config.get("currency"),
            "cost_profile": config.get("cost_profile"), "starting_capital": config.get("starting_capital"),
            "final_capital": figures.get("final_equity"), "cagr_pct": _pct(figures.get("annual_return")),
            "max_drawdown_pct": _pct(figures.get("max_drawdown")), "sharpe": _round(figures.get("sharpe_ratio")),
            "costs_paid": figures.get("costs_paid"), "created_at": stamp})
    for runs in out.values():
        runs.sort(key=lambda r: r["created_at"], reverse=True)
    return out


def _pct(value) -> float | None:
    return None if value is None else round(float(value) * 100, 2)


def _round(value) -> float | None:
    return None if value is None else round(float(value), 3)


_SCORES: dict[tuple, dict] = {}
_SCORES_LOCK = threading.Lock()


def _score(b: Backend, run_id: str, curve_points: int = 0) -> dict:
    """The four pass marks of a run (cached until its metrics change)."""
    from quantforge.backtesting import research

    path = b.root / "backtest_results" / run_id
    if not RUN_ID.match(run_id) or not (path / "metrics.json").is_file():
        raise HTTPException(404, "no such run")
    key = (str(path), (path / "metrics.json").stat().st_mtime, curve_points)
    with _SCORES_LOCK:
        if key in _SCORES:
            return _SCORES[key]
    try:
        found = research.score(b.config_dir / "backtest.json", path, b.data_dir, curve_points)
    except Exception as error:      # noqa: BLE001 - research, data and file errors all say why
        found = {"error": str(error)}
    with _SCORES_LOCK:
        if len(_SCORES) > 500:
            _SCORES.clear()
        _SCORES[key] = found
    return found


def _paper_titles(b: Backend, strategies: list[dict]) -> None:
    """Fill in each strategy's paper (contracts name it; rankings reach it through their spec)."""
    from quantforge.database.models.paper import PaperRecord
    from quantforge.database.models.strategy import StrategyRecord

    try:
        with b.sessions() as db:
            for item in strategies:
                paper_id = _as_uuid(item["paper_id"]) if item["paper_id"] else None
                if paper_id is None and item["spec_id"]:
                    spec = db.get(StrategyRecord, uuid.UUID(item["spec_id"]))
                    paper_id = spec.paper_id if spec else None
                record = db.get(PaperRecord, paper_id) if paper_id else None
                item["paper"] = {"id": str(record.id), "title": record.title} if record else None
    except Exception:      # noqa: BLE001 - the page still shows the strategy without its paper
        for item in strategies:
            item.setdefault("paper", None)


def _accounts_for(b: Backend) -> dict[str, list[str]]:
    """Which paper accounts run each strategy (by the rules file the account was opened with)."""
    out: dict[str, list[str]] = {}
    for account in _account_ids(b):
        definition = _json_file(b.accounts_dir / account / "account.json").get("definition", "")
        ident = _json_file(b.root / definition).get("contract_id") if definition else None
        if ident:
            out.setdefault(ident, []).append(account)
    return out


def install_strategies(app: FastAPI, b: Backend) -> None:

    def listing() -> list[dict]:
        files, runs, accounts = _strategy_files(b.root), _runs_by_strategy(b.root), _accounts_for(b)
        items = []
        for ident, item in files.items():
            item = {k: v for k, v in item.items() if k != "_raw"}
            item.update({"runs": runs.get(ident, []), "accounts": accounts.get(ident, [])})
            items.append(item)
        _paper_titles(b, items)
        return items

    @app.get("/api/strategies")
    def strategies() -> list[dict]:
        return listing()

    @app.get("/api/strategies/compare")
    def compare(runs: str = Query(..., max_length=2000)) -> list[dict]:
        out = []
        for run_id in [r for r in runs.split(",") if r][:12]:
            found = _score(b, run_id, 400)
            out.append({"run": run_id, **found})
        return out

    @app.get("/api/strategies/{ident}")
    def strategy(ident: str, run: str | None = Query(None, max_length=120)) -> dict:
        files = _strategy_files(b.root)
        if ident not in files:
            raise HTTPException(404, "no such strategy")
        item = next(i for i in listing() if i["id"] == ident)
        chosen = run or (item["runs"][0]["id"] if item["runs"] else None)
        if chosen and chosen not in {r["id"] for r in item["runs"]}:
            raise HTTPException(404, "that run is not a run of this strategy")
        exam = _json_file(b.config_dir / "paper_exam.json")
        return {**item, "rules": json.dumps(files[ident]["_raw"], indent=2), "run": chosen,
                "score": _score(b, chosen, 600) if chosen else None,
                "account_facts": [_facts(b, a) for a in item["accounts"]],
                "exam": {"checkpoint_months": exam.get("checkpoint_months"),
                         "verdict_months": exam.get("verdict_checkpoint_months"),
                         "benchmark": (exam.get("benchmark") or {}).get("label"), "source": exam.get("source")}}
