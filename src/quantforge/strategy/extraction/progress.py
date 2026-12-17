"""Where an extraction has got to, for the screen's loading bar.

The pipeline calls `report(...)` at each stage. Nothing happens unless a sink is installed: the `strategy extract` command
installs one when it runs under the web app (QUANTFORGE_PROGRESS=1), which prints one marker line per report; the web
job reads those lines. A terminal run is unchanged. A report can never stop an extraction.
"""

from __future__ import annotations

import json
from collections.abc import Callable

MARKER = "QF-PROGRESS "

# (key, what the person reads, share of the whole run). The extraction call is the long one.
STAGES: tuple[tuple[str, str, int], ...] = (
    ("reading", "Reading the paper", 8),
    ("routing", "Finding where the rules are", 12),
    ("extracting", "Extracting the strategy rules", 55),
    ("checking", "Checking the result", 5),
    ("validating", "Reviewing the extraction", 15),
    ("saving", "Saving the spec", 5),
)

_sink: Callable[[dict], None] | None = None


def set_sink(sink: Callable[[dict], None] | None) -> None:
    global _sink
    _sink = sink


def report(stage: str, done: int = 0, of: int = 1, detail: str | None = None) -> None:
    if _sink is None:
        return
    try:
        _sink({"stage": stage, "done": done, "of": of, "detail": detail})
    except Exception:  # noqa: BLE001 - a progress report must never stop an extraction
        pass


def stdout_sink(event: dict) -> None:
    import sys

    print(MARKER + json.dumps(event), file=sys.stderr, flush=True)


def describe(event: dict) -> dict | None:
    """An event as the screen needs it: the stage, its words, how far through the whole run (0 to 100)."""
    keys = [k for k, _, _ in STAGES]
    stage = event.get("stage")
    if stage not in keys:
        return None
    before = sum(w for k, _, w in STAGES[: keys.index(stage)])
    weight = STAGES[keys.index(stage)][2]
    of = max(1, int(event.get("of") or 1))
    inside = min(1.0, max(0.0, int(event.get("done") or 0) / of))
    return {"stage": stage, "label": STAGES[keys.index(stage)][1], "step": keys.index(stage) + 1, "steps": len(STAGES),
            "percent": round(before + weight * inside), "detail": event.get("detail")}


def parse(line: str) -> dict | None:
    """The progress in a marker line, or None for any other line."""
    if not line.startswith(MARKER):
        return None
    try:
        return describe(json.loads(line[len(MARKER):]))
    except ValueError:
        return None
