# src/quantforge/web/scheduler.py
"""
The jobs a person would otherwise start from the terminal, run by the server itself, so a hosted
copy keeps going with nobody logged in. Off on a laptop; on when production.py says so.

  morning update   Tuesday to Saturday at 07:30 India time: `backtest paper update` (calendar, NSE files,
                   every open account, chart data), then the daily note (facts only unless config says
                   otherwise). A failed update is tried again each hour, at most five times a day.
                   An account that waits for your review decision is left waiting, as always.
  price feed       On trading days from 08:55: `prices run`, which ends by itself at the close. Needs the
                   day's Upstox token (the System page's "Connect Upstox"); without one it waits and says so.

Nothing here places an order, approves a list or calls a paid model: the update is the same command
you run by hand, and the note makes no model call unless config/scheduler.json turns that on.
What ran today is kept in logs/scheduler.json, so a restart in the middle of the day does not repeat it.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from quantforge.web.jobs import JobQueue


@dataclass(frozen=True)
class Plan:
    zone: str
    update_at: time
    update_weekdays: tuple[int, ...]
    update_retry: timedelta
    update_max_attempts: int
    update_timeout: float
    note_after_update: bool
    note_with_model: bool
    feed_at: time
    feed_retry: timedelta
    feed_max_attempts: int
    tick_seconds: float

    @classmethod
    def load(cls, config_dir: Path) -> "Plan":
        raw = json.loads((config_dir / "scheduler.json").read_text(encoding="utf-8"))
        update, note, feed = raw["update"], raw["note"], raw["feed"]
        return cls(
            zone=raw["timezone"], update_at=time.fromisoformat(update["at"]),
            update_weekdays=tuple(int(d) for d in update["weekdays"]),
            update_retry=timedelta(minutes=float(update["retry_minutes"])),
            update_max_attempts=int(update["max_attempts"]), update_timeout=float(update["timeout_seconds"]),
            note_after_update=bool(note["write_after_update"]), note_with_model=bool(note["with_model"]),
            feed_at=time.fromisoformat(feed["start_at"]), feed_retry=timedelta(minutes=float(feed["retry_minutes"])),
            feed_max_attempts=int(feed["max_attempts"]), tick_seconds=float(raw["tick_seconds"]))


def start_feed(root: Path) -> subprocess.Popen:
    """`quantforge prices run` in a child process; it ends by itself at the close."""
    (root / "prices_data").mkdir(parents=True, exist_ok=True)
    log = open(root / "prices_data" / "feed.log", "ab")
    command = [sys.executable, "-c", "from quantforge.cli.main import cli; cli()", "prices", "run"]
    return subprocess.Popen(command, cwd=root, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)


class Scheduler:
    def __init__(self, *, root: Path, jobs: JobQueue, plan: Plan, now: Callable[[], datetime],
                 is_trading_day: Callable[[date], bool], close_at: time, has_token: Callable[[], bool],
                 spawn_feed: Callable[[], object] | None = None, state_path: Path | None = None,
                 workspaces: Callable[[], list[Path]] | None = None,
                 note_workspaces: Callable[[], list[Path]] | None = None,
                 feed_root: Callable[[], Path | None] | None = None) -> None:
        """On a shared host: `workspaces` are the folders to update (one per person with paper accounts),
        `note_workspaces` those whose owner has the agent, and `feed_root` the folder of a person who may
        have live prices and has logged in to Upstox. Left out, everything runs in `root` as before."""
        self._root, self._jobs, self._plan = root, jobs, plan
        self._now = now
        self._is_trading_day, self._close_at, self._has_token = is_trading_day, close_at, has_token
        self._workspaces = workspaces or (lambda: [root])
        self._note_workspaces = note_workspaces or (lambda: [root])
        self._feed_root = feed_root
        self._spawn_feed = spawn_feed
        self._path = state_path or root / "logs" / "scheduler.json"
        self._feed: object | None = None
        self._update_jobs: list = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._state = self._load()

    # ── state ───────────────────────────────────────────────────────────────

    def _fresh(self, day: date) -> dict:
        return {"day": str(day), "update": {"done": False, "attempts": 0, "last": None},
                "note": {"done": False}, "feed": {"attempts": 0, "last": None, "waiting_for_login": False}}

    def _load(self) -> dict:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) and "day" in data else self._fresh(self._now().date())
        except (OSError, ValueError):
            return self._fresh(self._now().date())

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._state, indent=1), encoding="utf-8")
        except OSError:
            pass          # the record is for restarts only; losing it repeats an idempotent update

    def status(self) -> dict:
        with self._lock:
            alive = self._feed is not None and getattr(self._feed, "poll", lambda: 0)() is None
            return {"day": self._state["day"], "update_done": self._state["update"]["done"],
                    "update_attempts": self._state["update"]["attempts"],
                    "feed_running": alive, "feed_waiting_for_login": self._state["feed"]["waiting_for_login"]}

    # ── one look at the clock ───────────────────────────────────────────────

    def tick(self) -> list[str]:
        """Do whatever is due now. Returns what it started, for the log and the tests."""
        with self._lock:
            now = self._now()
            if self._state["day"] != str(now.date()):
                self._state = self._fresh(now.date())
            did: list[str] = []
            self._maybe_update(now, did)
            self._maybe_feed(now, did)
            self._save()
            return did

    def _gap_over(self, last: str | None, wait: timedelta, now: datetime) -> bool:
        return last is None or now - datetime.fromisoformat(last) >= wait

    def _maybe_update(self, now: datetime, did: list[str]) -> None:
        s, p = self._state["update"], self._plan
        running = any(j.state in ("queued", "running") for j in self._update_jobs)
        if (s["done"] or running or now.weekday() not in p.update_weekdays or now.time() < p.update_at
                or s["attempts"] >= p.update_max_attempts or not self._gap_over(s["last"], p.update_retry, now)):
            return
        s["attempts"] += 1
        s["last"] = now.isoformat()
        folders = self._workspaces()
        left, failed = [len(folders)], []

        def finished(job) -> None:
            with self._lock:
                left[0] -= 1
                if job.state != "done":
                    failed.append(job)
                if left[0] == 0 and not failed:
                    self._state["update"]["done"] = True
                    self._save()
            if job.state == "done" and p.note_after_update and job.cwd in self._note_workspaces():
                args = ["agent", "note", "--by", "scheduler"] + ([] if p.note_with_model else ["--no-model"])
                self._jobs.submit("note", "Daily note", "scheduler", args, cwd=job.cwd)

        self._update_jobs = [self._jobs.submit("update", "Morning data update and accounts", "scheduler",
                                               ["backtest", "paper", "update"], then=finished, cwd=folder)
                             for folder in folders]
        did.append("update")

    def _maybe_feed(self, now: datetime, did: list[str]) -> None:
        s, p = self._state["feed"], self._plan
        if self._feed is not None and getattr(self._feed, "poll", lambda: 0)() is None:
            return                                           # already streaming
        if not self._is_trading_day(now.date()) or not (p.feed_at <= now.time() < self._close_at):
            return
        if s["attempts"] >= p.feed_max_attempts or not self._gap_over(s["last"], p.feed_retry, now):
            return
        folder = self._feed_root() if self._feed_root is not None else (self._root if self._has_token() else None)
        if folder is None:
            s["waiting_for_login"] = True                    # shown on the System page: press "Connect Upstox"
            return
        s["waiting_for_login"] = False
        s["attempts"] += 1
        s["last"] = now.isoformat()
        self._feed = self._spawn_feed() if self._spawn_feed else start_feed(folder)
        did.append("feed")

    # ── the thread ──────────────────────────────────────────────────────────

    def start(self) -> None:
        def loop() -> None:
            while not self._stop.is_set():
                try:
                    self.tick()
                except Exception as error:       # noqa: BLE001 - a bad tick must not end the schedule
                    print(f"scheduler: {type(error).__name__}: {error}", file=sys.stderr, flush=True)
                self._stop.wait(self._plan.tick_seconds)

        threading.Thread(target=loop, name="scheduler", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        proc = self._feed
        if proc is not None and getattr(proc, "poll", lambda: 0)() is None:
            proc.terminate()                                 # the feed buffers nothing it cannot lose


def build(root: Path, jobs: JobQueue, backend=None) -> Scheduler:
    """The scheduler for this checkout, with the real clock, calendar and Upstox token file.
    With a `backend` (a shared host) it works for everyone: it updates each person's accounts, writes the agent's
    note only for people on a plan that includes it, and runs the one price feed on the login of a person
    whose plan includes live prices."""
    from quantforge.backtesting.data import calendar
    from quantforge.plans.service import build as build_plans
    from quantforge.prices.auth import TokenStore
    from quantforge.prices.config import load_prices_config

    plan = Plan.load(root / "config")
    prices = load_prices_config(root / "config")
    app = json.loads((root / "config" / "backtest.json").read_text(encoding="utf-8"))
    store = TokenStore(prices.path("token", root))
    zone = ZoneInfo(plan.zone)

    def trading(day: date) -> bool:
        known = calendar.Calendar.load(root / app["paths"]["data_dir"], calendar.CalendarSettings(**app["calendar"]))
        verdict = known.is_trading_day(day) if known else None
        return verdict if verdict is not None else day.weekday() < 5

    extra: dict = {}
    if backend is not None and backend.workspaces is not None:
        people = backend.workspaces
        plans = backend.plans or build_plans(root, backend.sessions, owner=people.owner)
        accounts = app["paper"]["accounts_dir"]

        def has_accounts(folder: Path) -> bool:
            base = folder / accounts
            return base.is_dir() and any((p / "account.json").is_file() for p in base.iterdir() if p.is_dir())

        def feed_root() -> Path | None:
            for name, folder in people.all():
                if name and plans.allows(name, "live_prices") and TokenStore(prices.path("token", folder)).load():
                    return folder
            return None

        extra = {"workspaces": lambda: [f for _, f in people.all() if has_accounts(f)] or [root],
                 "note_workspaces": lambda: [f for n, f in people.all() if n and plans.allows(n, "agent_chat")],
                 "feed_root": feed_root}

    return Scheduler(root=root, jobs=jobs, plan=plan, now=lambda: datetime.now(zone), is_trading_day=trading,
                     close_at=prices.session.close_at, has_token=lambda: store.load() is not None, **extra)
