# src/quantforge/web/jobs.py
"""
Long work started from the web page (download, PDF processing, paid extraction) runs as
the same `quantforge` commands the terminal uses, one at a time, in a background thread.

Each job is a subprocess with an argument list (never a shell), a time limit, and its
output kept (the last 20,000 characters). The page asks for the job's state. Jobs live
in memory only: restarting the server forgets them, the work they did stays done.
"""

from __future__ import annotations

import inspect
import os
import subprocess
import sys
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from quantforge.strategy.extraction.progress import MARKER, parse as parse_progress

KEEP_OUTPUT = 20_000
KEEP_JOBS = 100


@dataclass
class Job:
    id: str
    kind: str                         # import_arxiv, upload_pdf, process, extract, ...
    label: str
    by: str
    args: list[str]
    cwd: Path | None = field(default=None, repr=False)        # the person's folder the command runs in
    env: dict = field(default_factory=dict, repr=False)   # one run's extra environment (a person's key)
    state: str = "queued"             # queued, running, done, failed
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    started_at: str | None = None
    finished_at: str | None = None
    exit_code: int | None = None
    output: str = ""
    progress: dict | None = None      # extraction only: {stage, label, step, steps, percent, detail, updated_at}
    subject: str | None = None        # the paper id it is about, when known

    def public(self) -> dict:
        data = asdict(self)
        data.pop("args")
        data.pop("env")
        data.pop("cwd")
        return data


Runner = Callable[..., tuple[int, str]]      # (args, cwd, timeout[, env=...]) -> (exit code, output)


def run_cli(args: list[str], cwd: Path, timeout: float, env: dict | None = None,
            on_line: Callable[[str], None] | None = None) -> tuple[int, str]:
    """`quantforge <args>` in a child process. Returns (exit code, combined output); `on_line` sees each line as it appears."""
    command = [sys.executable, "-c", "from quantforge.cli.main import cli; cli()", *args]
    # A job's own settings: no SQL echo in its output, and progress lines for the screen's loading bar.
    child_env = {**os.environ, "QUANTFORGE_ENV": "production", "QUANTFORGE_PROGRESS": "1", "QUANTFORGE_TIMINGS": "1", **(env or {})}
    process = subprocess.Popen(command, cwd=cwd, env=child_env, text=True, bufsize=1,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    timed_out = threading.Event()

    def stop() -> None:
        timed_out.set()
        process.kill()

    timer = threading.Timer(timeout, stop)
    timer.start()
    lines: list[str] = []
    try:
        for line in process.stdout:               # type: ignore[union-attr]
            lines.append(line)
            if on_line is not None:
                on_line(line.rstrip("\n"))
        process.wait()
    finally:
        timer.cancel()
    output = "".join(lines)
    if timed_out.is_set():
        return 124, f"stopped after {timeout:.0f} seconds\n{output}"
    return process.returncode, output


class JobQueue:
    def __init__(self, root: Path, runner: Runner = run_cli, timeout: float = 1800) -> None:
        self._root, self._runner, self._timeout = root, runner, timeout
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._lock = threading.Lock()
        self._work = threading.Semaphore(1)            # one job at a time: they share the database

    def submit(self, kind: str, label: str, by: str, args: list[str], subject: str | None = None,
               then: Callable[[Job], None] | None = None, env: dict | None = None,
               cwd: Path | None = None) -> Job:
        job = Job(id=uuid.uuid4().hex[:12], kind=kind, label=label, by=by, args=list(args), subject=subject,
                  env=dict(env or {}), cwd=cwd)
        with self._lock:
            self._jobs[job.id] = job
            while len(self._jobs) > KEEP_JOBS:
                self._jobs.popitem(last=False)
        threading.Thread(target=self._run, args=(job, then), daemon=True).start()
        return job

    def _run(self, job: Job, then) -> None:
        with self._work:
            job.state, job.started_at = "running", datetime.now(timezone.utc).isoformat()
            try:
                extra = {}
                if job.env:
                    extra["env"] = job.env
                if "on_line" in inspect.signature(self._runner).parameters:
                    extra["on_line"] = lambda line: self._seen(job, line)
                code, output = self._runner(job.args, job.cwd or self._root, self._timeout, **extra)
                for secret in job.env.values():          # a key must never be kept in the output
                    output = output.replace(secret, "[key]")
            except Exception as error:          # noqa: BLE001 - a job must always end in a state
                code, output = 1, f"could not run: {error}"
            output = "\n".join(l for l in output.split("\n") if not l.startswith(MARKER))
            job.exit_code, job.output = code, output[-KEEP_OUTPUT:]
            job.state = "done" if code == 0 else "failed"
            if code == 0 and job.progress:
                job.progress = {**job.progress, "percent": 100}
            job.finished_at = datetime.now(timezone.utc).isoformat()
            if then is not None:                # runs whatever the outcome; it reads job.state
                try:
                    then(job)
                except Exception as error:      # noqa: BLE001
                    job.output += f"\nfollow-up failed: {error}"

    def _seen(self, job: Job, line: str) -> None:
        """A line of a running job's output: progress lines move the loading bar, the rest is kept for "show output"."""
        found = parse_progress(line)
        if found is not None:
            job.progress = {**found, "updated_at": datetime.now(timezone.utc).isoformat()}
        elif not line.startswith(MARKER):
            secret_free = line
            for secret in job.env.values():
                secret_free = secret_free.replace(secret, "[key]")
            job.output = (job.output + secret_free + "\n")[-KEEP_OUTPUT:]

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def all(self) -> list[Job]:
        with self._lock:
            return list(reversed(self._jobs.values()))

    def busy_with(self, subject: str) -> Job | None:
        return next((j for j in self.all() if j.subject == subject and j.state in ("queued", "running")), None)

    def wait(self, timeout: float = 30) -> bool:
        """True once no job is queued or running (for tests and a clean shutdown)."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if not any(j.state in ("queued", "running") for j in self.all()):
                return True
            time.sleep(0.02)
        return False
