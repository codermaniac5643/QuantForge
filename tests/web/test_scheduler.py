"""The server's own schedule: the morning update, the daily note and the price feed."""

from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from quantforge.web.jobs import JobQueue
from quantforge.web.production import from_env
from quantforge.web.scheduler import Plan, Scheduler

ROOT = Path(__file__).resolve().parents[2]
IST = ZoneInfo("Asia/Kolkata")
TUESDAY = datetime(2026, 12, 15, 7, 0, tzinfo=IST)       # 15 Dec 2026 is a Tuesday


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


class Proc:
    def __init__(self):
        self.alive = True

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.alive = False


@pytest.fixture
def rig(tmp_path):
    ran: list[list[str]] = []
    outcome = {"code": 0}

    def runner(args, cwd, timeout):
        ran.append(args)
        return outcome["code"], "out"

    jobs = JobQueue(tmp_path, runner=runner)
    clock, procs, token = Clock(TUESDAY), [], {"has": True}
    holidays: set[date] = set()

    def make():
        return Scheduler(root=tmp_path, jobs=jobs, plan=Plan.load(ROOT / "config"), now=clock,
                         is_trading_day=lambda d: d.weekday() < 5 and d not in holidays, close_at=time(15, 30),
                         has_token=lambda: token["has"], spawn_feed=lambda: procs.append(Proc()) or procs[-1],
                         state_path=tmp_path / "scheduler.json")

    class Rig:
        pass

    r = Rig()
    r.make, r.sched, r.ran, r.outcome, r.clock, r.procs, r.jobs, r.token, r.holidays = make, make(), ran, outcome, clock, procs, jobs, token, holidays
    return r


def settle(rig):
    """Wait for the update job and the note its follow-up submits."""
    import time as clock

    rig.jobs.wait()
    clock.sleep(0.05)
    rig.jobs.wait()


def only(did, name):
    return [d for d in did if d == name]


def at(rig, hour, minute=0, day=None):
    base = day or TUESDAY
    rig.clock.now = base.replace(hour=hour, minute=minute)


def test_nothing_runs_before_half_past_seven(rig):
    assert rig.sched.tick() == []


def test_the_update_runs_once_then_the_note_follows_without_a_model_call(rig):
    at(rig, 7, 30)
    assert rig.sched.tick() == ["update"]
    settle(rig)
    assert rig.ran[0] == ["backtest", "paper", "update"]
    assert rig.ran[1] == ["agent", "note", "--by", "scheduler", "--no-model"]
    at(rig, 9, 0)
    assert only(rig.sched.tick(), "update") == [] and len(rig.ran) == 2
    assert rig.sched.status()["update_done"] is True


def test_a_restart_the_same_day_does_not_repeat_the_update(rig):
    at(rig, 8, 0)
    rig.sched.tick()
    settle(rig)
    again = rig.make()
    assert again.tick() == [] and len(rig.ran) == 2


def test_a_failed_update_is_retried_each_hour_and_gives_up_after_five(rig):
    rig.outcome["code"] = 1
    at(rig, 7, 30)
    for attempt in range(1, 6):
        assert only(rig.sched.tick(), "update") == ["update"], attempt
        settle(rig)
        rig.clock.now += timedelta(minutes=30)
        assert only(rig.sched.tick(), "update") == []       # too soon after the last try
        rig.clock.now += timedelta(minutes=31)
    assert only(rig.sched.tick(), "update") == []           # five tries made
    assert [a for a in rig.ran if a[:2] == ["agent", "note"]] == []   # no note after a failure


def test_no_update_on_sunday_or_monday_morning(rig):
    for offset in (5, 6):                                   # Sunday, Monday
        at(rig, 8, 0, day=TUESDAY + timedelta(days=offset))
        assert rig.sched.tick() == []


def test_the_next_day_starts_fresh(rig):
    at(rig, 8, 0)
    rig.sched.tick()
    settle(rig)
    at(rig, 8, 0, day=TUESDAY + timedelta(days=1))
    assert only(rig.sched.tick(), "update") == ["update"]


def test_the_feed_starts_at_five_to_nine_with_a_token_and_is_not_started_twice(rig):
    rig.sched._state["update"]["done"] = True
    at(rig, 8, 54)
    assert rig.sched.tick() == []
    at(rig, 8, 55)
    assert rig.sched.tick() == ["feed"] and len(rig.procs) == 1
    at(rig, 10, 0)
    assert rig.sched.tick() == [] and len(rig.procs) == 1
    assert rig.sched.status()["feed_running"] is True


def test_without_a_token_the_feed_waits_and_the_status_says_so(rig):
    rig.sched._state["update"]["done"] = True
    rig.token["has"] = False
    at(rig, 9, 0)
    assert rig.sched.tick() == [] and rig.procs == []
    assert rig.sched.status()["feed_waiting_for_login"] is True
    rig.token["has"] = True
    at(rig, 9, 5)
    assert rig.sched.tick() == ["feed"]


def test_no_feed_after_the_close_on_a_holiday_or_a_weekend(rig):
    rig.sched._state["update"]["done"] = True
    at(rig, 15, 31)
    assert only(rig.sched.tick(), "feed") == []
    rig.holidays.add(TUESDAY.date())
    at(rig, 9, 30)
    assert only(rig.sched.tick(), "feed") == []
    at(rig, 9, 30, day=TUESDAY + timedelta(days=4))         # Saturday
    assert only(rig.sched.tick(), "feed") == []
    assert rig.procs == []


def test_a_feed_that_dies_is_started_again_up_to_three_times(rig):
    rig.sched._state["update"]["done"] = True
    at(rig, 9, 0)
    for _ in range(3):
        assert rig.sched.tick() == ["feed"]
        rig.procs[-1].alive = False
        rig.clock.now += timedelta(minutes=21)
    assert rig.sched.tick() == [] and len(rig.procs) == 3


def test_stopping_ends_the_feed(rig):
    rig.sched._state["update"]["done"] = True
    at(rig, 9, 0)
    rig.sched.tick()
    rig.sched.stop()
    assert rig.procs[0].alive is False


def test_production_is_off_unless_the_public_host_is_set_and_it_is_a_bare_name():
    assert from_env({}) is None
    hosted = from_env({"QUANTFORGE_PUBLIC_HOST": "QuantForge.onrender.com", "PORT": "10000"})
    assert hosted.host == "quantforge.onrender.com" and hosted.port == 10000
    for bad in ("https://x.onrender.com", "x.onrender.com/app", "x.onrender.com:443"):
        with pytest.raises(ValueError):
            from_env({"QUANTFORGE_PUBLIC_HOST": bad})


# ── Upstox login from the web page ──────────────────────────────────────────

from types import SimpleNamespace  # noqa: E402

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from quantforge.prices.auth import AppCredentials, AuthError, TokenStore  # noqa: E402
from quantforge.web import upstox_login  # noqa: E402


def login_app(tmp_path, redirect="https://qf.example.com/prices/callback", exchange=None):
    app = FastAPI()
    saved = TokenStore(tmp_path / "token.json")
    pending = upstox_login.install(
        app, SimpleNamespace(config_dir=ROOT / "config", root=tmp_path),
        credentials=lambda: AppCredentials("key", "secret", redirect),
        exchange=exchange or (lambda code: "the-token"), store=lambda: saved)
    return TestClient(app), saved, pending


def test_connect_upstox_makes_a_state_and_the_callback_saves_the_token_once(tmp_path):
    client, saved, _ = login_app(tmp_path)
    url = client.post("/api/prices/login").json()["url"]
    state = url.split("state=")[1]
    assert "redirect_uri=https%3A%2F%2Fqf.example.com%2Fprices%2Fcallback" in url
    done = client.get("/prices/callback", params={"code": "abc", "state": state})
    assert done.status_code == 200 and "Upstox connected" in done.text and "abc" not in done.text
    assert saved.load() == "the-token"
    again = client.get("/prices/callback", params={"code": "abc", "state": state})
    assert again.status_code == 400                         # a state works once


def test_a_callback_with_an_unknown_state_or_no_code_saves_nothing(tmp_path):
    client, saved, _ = login_app(tmp_path)
    assert client.get("/prices/callback", params={"code": "abc", "state": "guess"}).status_code == 400
    assert client.get("/prices/callback", params={"code": "abc"}).status_code == 400
    state = client.post("/api/prices/login").json()["url"].split("state=")[1]
    assert client.get("/prices/callback", params={"state": state, "error": "access_denied"}).status_code == 400
    assert saved.load() is None


def test_an_expired_state_is_refused():
    clock = {"t": 0.0}
    pending = upstox_login.PendingLogins(clock=lambda: clock["t"])
    pending.add("s")
    clock["t"] = upstox_login.TTL_SECONDS + 1
    assert pending.take("s") is None


def test_a_refused_code_shows_a_plain_message_and_leaks_nothing(tmp_path):
    def refuse(code):
        raise AuthError("Upstox refused the login code (HTTP 400)")

    client, saved, _ = login_app(tmp_path, exchange=refuse)
    state = client.post("/api/prices/login").json()["url"].split("state=")[1]
    page = client.get("/prices/callback", params={"code": "topsecretcode", "state": state})
    assert page.status_code == 502 and "topsecretcode" not in page.text and saved.load() is None


def test_the_button_is_refused_while_the_redirect_is_the_local_one(tmp_path):
    client, _, _ = login_app(tmp_path, redirect="http://127.0.0.1:8000/callback")
    assert client.post("/api/prices/login").status_code == 503


# ── a shared host: one update per person, the note and the feed only for plans that include them ──────────

def shared_rig(tmp_path, allowed_note=(), feed_folder=None):
    seen: list[tuple[list[str], Path]] = []

    def runner(args, cwd, timeout):
        seen.append((args, cwd))
        return 0, "out"

    folders = [tmp_path / "owner", tmp_path / "ws" / "bob", tmp_path / "ws" / "eve"]
    jobs = JobQueue(tmp_path, runner=runner)
    started: list[Path] = []
    sched = Scheduler(root=tmp_path, jobs=jobs, plan=Plan.load(ROOT / "config"), now=Clock(TUESDAY),
                      is_trading_day=lambda d: d.weekday() < 5, close_at=time(15, 30), has_token=lambda: False,
                      state_path=tmp_path / "scheduler.json", workspaces=lambda: folders,
                      note_workspaces=lambda: list(allowed_note), feed_root=lambda: feed_folder)
    return sched, jobs, seen, folders, started


def test_each_persons_accounts_are_updated_in_their_own_folder(tmp_path):
    sched, jobs, seen, folders, _ = shared_rig(tmp_path)
    sched._now = Clock(TUESDAY.replace(hour=8))
    assert sched.tick() == ["update"]
    jobs.wait()
    assert sorted(str(c) for a, c in seen if a == ["backtest", "paper", "update"]) == sorted(str(f) for f in folders)
    assert sched.status()["update_done"] is True


def test_one_failed_update_keeps_the_day_open_for_a_retry(tmp_path):
    sched, jobs, seen, folders, _ = shared_rig(tmp_path)
    sched._jobs = JobQueue(tmp_path, runner=lambda a, c, t: (1 if c == folders[1] else 0, "x"))
    sched._now = Clock(TUESDAY.replace(hour=8))
    sched.tick()
    sched._jobs.wait()
    assert sched.status()["update_done"] is False


def test_the_note_is_written_only_for_people_whose_plan_includes_the_agent(tmp_path):
    sched, jobs, seen, folders, _ = shared_rig(tmp_path, allowed_note=[tmp_path / "ws" / "bob"])
    sched._now = Clock(TUESDAY.replace(hour=8))
    sched.tick()
    settle_all(jobs)
    notes = [c for a, c in seen if a[:2] == ["agent", "note"]]
    assert notes == [tmp_path / "ws" / "bob"]


def settle_all(jobs):
    import time as clock

    jobs.wait()
    clock.sleep(0.1)
    jobs.wait()


def test_the_feed_starts_from_a_logged_in_persons_folder_and_waits_when_nobody_has(tmp_path, monkeypatch):
    began: list[Path] = []
    monkeypatch.setattr("quantforge.web.scheduler.start_feed", lambda folder: began.append(folder) or Proc())
    sched, *_ = shared_rig(tmp_path, feed_folder=None)
    sched._now = Clock(TUESDAY.replace(hour=9, minute=30))
    sched.tick()
    assert began == [] and sched.status()["feed_waiting_for_login"] is True
    sched, *_ = shared_rig(tmp_path, feed_folder=tmp_path / "ws" / "bob")
    sched._now = Clock(TUESDAY.replace(hour=9, minute=30))
    assert "feed" in sched.tick() and began == [tmp_path / "ws" / "bob"]
