# src/quantforge/web/workspace.py
"""
One private folder of working files per person, so nobody sees anyone else's data.

The owner account (the first user, or `owner` in config/plans.json, or QUANTFORGE_WORKSPACE_OWNER) keeps working in
the project folder itself, so everything that existed before sign-up stays where it is. Everyone else gets
workspaces/<name>/ with their own empty copies of the data folders and links to the shared, read-only
parts (config, market prices). Commands started for a person run inside their workspace, because every
path in the project is relative to the folder it runs in.

Shared on purpose: config/ and market_data/ (public market prices). Everything else is private.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from contextvars import ContextVar
from pathlib import Path

# The person whose request is being served; set by the sign-in check, read by the scoped backend.
CURRENT_USER: ContextVar[str | None] = ContextVar("current_user", default=None)

PRIVATE_DIRS = (
    "paper_accounts", "backtest_results", "backtest_contracts", "backtest_experiments", "backtest_rankings",
    "research_library", "research_log", "agent_chat", "agent_notes", "agent_spend", "prices_data", "logs",
    "outputs", "docs/reviews", "scratch",
)
SHARED_LINKS = ("config", "market_data")
NAME = re.compile(r"^[a-z0-9._-]{3,64}$")


class Workspaces:
    def __init__(self, root: Path, owner: str | None = None, folder: str = "workspaces",
                 lookup: Callable[[], str | None] | None = None) -> None:
        self.root, self._owner, self.folder, self._lookup = Path(root), owner, folder, lookup

    def owner(self) -> str | None:
        """The account that keeps the project folder. Resolved late: the first user may not exist yet."""
        if self._owner is None:
            self._owner = os.environ.get("QUANTFORGE_WORKSPACE_OWNER") or (self._lookup() if self._lookup else None) or None
        return self._owner

    def path(self, username: str | None) -> Path:
        """The folder a person's commands run in. The owner's is the project folder."""
        if not username or username == self.owner():
            return self.root
        if not NAME.match(username):
            raise ValueError("not a valid user name")
        base = self.root / self.folder / username
        if not base.is_dir():
            self._make(base)
        return base

    def _make(self, base: Path) -> None:
        for name in PRIVATE_DIRS:
            (base / name).mkdir(parents=True, exist_ok=True)
        for name in SHARED_LINKS:
            link, target = base / name, self.root / name
            if not link.exists() and not link.is_symlink() and target.exists():
                link.symlink_to(target, target_is_directory=True)
        os.chmod(base, 0o700)

    def all(self) -> list[tuple[str | None, Path]]:
        """(name, folder) for the owner and everyone with a workspace that exists."""
        found: list[tuple[str | None, Path]] = [(self.owner(), self.root)]
        base = self.root / self.folder
        if base.is_dir():
            found += [(p.name, p) for p in sorted(base.iterdir()) if p.is_dir() and NAME.match(p.name)]
        return found


def oldest_user(sessions) -> Callable[[], str | None]:
    """The owner account when nobody named one: the user created first."""
    def find() -> str | None:
        from sqlalchemy import select

        from quantforge.database.models.auth import WebUserRecord

        with sessions() as db:
            return db.scalar(select(WebUserRecord.username).order_by(WebUserRecord.created_at).limit(1))
    return find
