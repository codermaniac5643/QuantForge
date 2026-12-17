# src/quantforge/plans/service.py
"""
Plans: what each person may use. config/plans.json holds the prices and limits; the database
holds who is on which plan and how many paid extractions each person has used.

- Nobody changes their own plan here. A plan is set by `quantforge auth set-plan`, or by the payment
  step when one exists: it calls `activate(...)`, which is the only door.
- A plan that has run out counts as Free.
- A person's own provider key (user_keys) is their own money: those runs are not counted.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from zoneinfo import ZoneInfo
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from quantforge.database.models.auth import UsageEventRecord, UserPlanRecord

PERIODS = ("monthly", "yearly")
DAY_ZONE = ZoneInfo("Asia/Kolkata")           # a day for the free allowance runs midnight to midnight in India
WORDS = {"day": "a day", "month": "a month", "lifetime": "in total"}


class PlanError(Exception):
    """A request the plan does not allow. `detail` is what the page receives."""

    def __init__(self, status: int, detail: dict) -> None:
        super().__init__(detail.get("message", ""))
        self.status, self.detail = status, detail


@dataclass(frozen=True)
class Config:
    currency: str
    yearly_discount_percent: int
    plans: dict
    prices_announced: bool = True

    @classmethod
    def load(cls, config_dir: Path) -> "Config":
        raw = json.loads((config_dir / "plans.json").read_text(encoding="utf-8"))
        if "free" not in raw["plans"]:
            raise ValueError("config/plans.json needs a free plan")
        return cls(raw["currency"], int(raw["yearly_discount_percent"]), raw["plans"],
                   bool(raw.get("prices_announced", True)))

    def price(self, plan: str, period: str) -> int:
        """Whole rupees: monthly, or twelve months less the yearly discount."""
        monthly = int(self.plans[plan]["monthly_price"])
        if period == "monthly":
            return monthly
        return round(monthly * 12 * (100 - self.yearly_discount_percent) / 100)

    def catalogue(self) -> list[dict]:
        out = []
        for name, p in self.plans.items():
            out.append({
                "plan": name, "label": p["label"], "currency": self.currency,
                "monthly": self.price(name, "monthly"), "yearly": self.price(name, "yearly"),
                "yearly_saves": self.price(name, "monthly") * 12 - self.price(name, "yearly"),
                "yearly_discount_percent": self.yearly_discount_percent if p["monthly_price"] else 0,
                "price_announced": self.prices_announced or not p["monthly_price"],
                "extractions": p["extractions"], "agent_chat": p["agent_chat"], "live_prices": p["live_prices"],
            })
        return out


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    return value if value is None or value.tzinfo else value.replace(tzinfo=timezone.utc)


class PlanService:
    def __init__(self, config: Config, sessions: Callable[[], Session], clock: Callable[[], datetime] = _now,
                 owner: Callable[[], str | None] = lambda: None) -> None:
        self.config, self._sessions, self._clock, self._owner = config, sessions, clock, owner

    def _admin(self, username: str) -> bool:
        from quantforge.database.models.auth import WebUserRecord

        with self._sessions() as db:
            return bool(db.scalar(select(WebUserRecord.is_admin).where(WebUserRecord.username == username)))

    # ── who is on what ──────────────────────────────────────────────────────

    def current(self, username: str) -> dict:
        if username == self._owner() or self._admin(username):    # the owner and admins are not limited by a plan
            return {"plan": "premium", "period": None, "expires_at": None, "expired": False, "is_owner": True,
                    "is_admin": self._admin(username)}
        with self._sessions() as db:
            row = db.get(UserPlanRecord, username)
        if row is None or (_aware(row.expires_at) is not None and _aware(row.expires_at) <= self._clock()):
            return {"plan": "free", "period": None, "expires_at": None, "expired": row is not None, "is_owner": False, "is_admin": False}
        return {"plan": row.plan, "period": row.period,
                "expires_at": _aware(row.expires_at).isoformat() if row.expires_at else None, "expired": False,
                "is_owner": False, "is_admin": False}

    def activate(self, username: str, plan: str, period: str = "monthly", by: str = "owner") -> dict:
        """Put someone on a plan from now: a month, or a year. The payment step calls this once paid."""
        if plan not in self.config.plans or plan == "free":
            raise ValueError(f"plan must be one of: {', '.join(p for p in self.config.plans if p != 'free')}")
        if period not in PERIODS:
            raise ValueError("period must be monthly or yearly")
        now = self._clock()
        end = now + timedelta(days=365 if period == "yearly" else 31)
        with self._sessions() as db:
            row = db.get(UserPlanRecord, username)
            if row is None:
                db.add(UserPlanRecord(username=username, plan=plan, period=period, started_at=now,
                                      expires_at=end, set_by=by[:64], updated_at=now))
            else:
                row.plan, row.period, row.started_at, row.expires_at = plan, period, now, end
                row.set_by, row.updated_at = by[:64], now
            db.commit()
        return self.current(username)

    def end(self, username: str) -> None:
        with self._sessions() as db:
            db.execute(delete(UserPlanRecord).where(UserPlanRecord.username == username))
            db.commit()

    # ── what the plan allows ────────────────────────────────────────────────

    def _plan(self, username: str) -> dict:
        return self.config.plans[self.current(username)["plan"]]

    def require(self, username: str, feature: str) -> None:
        """Raise PlanError(403) when the person's plan does not include a yes/no feature."""
        if not self._plan(username).get(feature):
            needed = next((n for n, p in self.config.plans.items() if p.get(feature)), "pro")
            raise PlanError(403, {"code": "upgrade_required", "feature": feature, "needed_plan": needed,
                                  "message": f"{feature.replace('_', ' ')} is part of the {needed.title()} plan"})

    def allows(self, username: str, feature: str) -> bool:
        return bool(self._plan(username).get(feature))

    def _window_start(self, username: str, rule: dict) -> datetime | None:
        """When the current counting window began: None for lifetime. A day starts at midnight India time."""
        if rule["per"] == "lifetime":
            return None
        if rule["per"] == "day":
            local = self._clock().astimezone(DAY_ZONE)
            return local.replace(hour=0, minute=0, second=0, microsecond=0)
        if rule["per"] == "month":
            now = self._clock()
            return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        raise ValueError(f"unknown quota window {rule['per']!r}")

    def _window_end(self, rule: dict) -> str | None:
        """When the count starts again, for the screen to say "back at ..."; None when it never does."""
        if rule["per"] != "day":
            return None
        return (self._window_start("", rule) + timedelta(days=1)).isoformat()

    def used(self, username: str, kind: str = "extraction") -> int:
        rule = self._plan(username).get("extractions") or {"per": "lifetime"}
        since = self._window_start(username, rule)
        query = select(func.count()).select_from(UsageEventRecord).where(
            UsageEventRecord.username == username, UsageEventRecord.kind == kind)
        if since is not None:
            query = query.where(UsageEventRecord.at >= since)
        with self._sessions() as db:
            return int(db.scalar(query) or 0)

    def reserve_extraction(self, username: str, ref: str | None = None) -> str:
        """Count one paid extraction before it starts. Returns the id to give back if the run fails."""
        rule = self._plan(username)["extractions"]
        limit = None if self.current(username)["is_owner"] else rule["limit"]
        if limit is not None and self.used(username) >= limit:
            raise PlanError(402, {"code": "limit_reached", "feature": "extractions", "limit": limit,
                                  "used": self.used(username), "per": rule["per"],
                                  "resets_at": self._window_end(rule), "needed_plan": "pro",
                                  "message": f"the {self.current(username)['plan']} plan includes {limit} "
                                             f"extractions {WORDS.get(rule['per'], rule['per'])}; you have used them"})
        event = uuid.uuid4()
        with self._sessions() as db:
            db.add(UsageEventRecord(id=event, username=username, kind="extraction", at=self._clock(), ref=ref))
            db.commit()
        return str(event)

    def release(self, event_id: str) -> None:
        """A run that failed does not use up an extraction."""
        with self._sessions() as db:
            db.execute(delete(UsageEventRecord).where(UsageEventRecord.id == uuid.UUID(event_id)))
            db.commit()

    def summary(self, username: str) -> dict:
        now = self.current(username)
        plan = self.config.plans[now["plan"]]
        rule = plan["extractions"]
        return {**now, "label": "Admin" if now.get("is_admin") else ("Owner" if now["is_owner"] else plan["label"]),
                "extractions": {"limit": rule["limit"], "per": rule["per"], "used": self.used(username),
                                "resets_at": self._window_end(rule),
                                "left": None if rule["limit"] is None else max(0, rule["limit"] - self.used(username))},
                "agent_chat": plan["agent_chat"], "live_prices": plan["live_prices"],
                "price": {"currency": self.config.currency,
                          "monthly": self.config.price(now["plan"], "monthly"),
                          "yearly": self.config.price(now["plan"], "yearly")}}


def build(root: Path, sessions: Callable[[], Session], owner: Callable[[], str | None] = lambda: None) -> PlanService:
    return PlanService(Config.load(root / "config"), sessions, owner=owner)
