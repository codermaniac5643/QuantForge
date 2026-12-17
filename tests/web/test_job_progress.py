"""A running extraction says where it has got to, and a job's output streams as it happens."""

from __future__ import annotations

import json
import time

from quantforge.strategy.extraction import progress
from quantforge.web.jobs import JobQueue, run_cli


def marker(stage, done=0, of=1, detail=None):
    return progress.MARKER + json.dumps({"stage": stage, "done": done, "of": of, "detail": detail})


def test_progress_lines_become_a_stage_a_label_and_a_percentage():
    assert progress.parse(marker("reading"))["percent"] == 0
    assert progress.parse(marker("routing"))["percent"] == 8
    mid = progress.parse(marker("extracting", 1, 2, "part 2 of 2"))
    assert mid["percent"] == 8 + 12 + round(55 / 2) and mid["step"] == 3 and mid["steps"] == 6
    assert mid["label"] == "Extracting the strategy rules" and mid["detail"] == "part 2 of 2"
    assert progress.parse(marker("saving"))["percent"] == 95
    assert progress.parse("an ordinary line") is None
    assert progress.parse(progress.MARKER + "{not json") is None
    assert progress.parse(marker("nonsense")) is None
    assert progress.parse(marker("extracting", 9, 2))["percent"] <= 100           # never past the stage's share


def test_report_does_nothing_without_a_sink_and_never_raises(capsys):
    progress.set_sink(None)
    progress.report("reading")
    progress.set_sink(lambda event: 1 / 0)
    progress.report("reading")                    # a broken sink must not stop an extraction
    progress.set_sink(None)
    assert capsys.readouterr().err == ""


def test_a_running_job_shows_its_progress_and_live_output_without_the_marker_lines(tmp_path):
    seen = {}

    def runner(args, cwd, timeout, env=None, on_line=None):
        for line in ["starting", marker("routing"), "working", marker("extracting", 1, 3, "part 2 of 3")]:
            on_line(line)
        running = jobs.all()[0]
        seen["mid"] = dict(running.progress), running.output
        return 0, "starting\n" + marker("extracting", 1, 3) + "\nworking\nfinished"

    jobs = JobQueue(tmp_path, runner=runner)
    job = jobs.submit("extract", "extract", "me", ["x"])
    assert jobs.wait()
    assert seen["mid"][0]["stage"] == "extracting" and seen["mid"][0]["detail"] == "part 2 of 3"
    assert seen["mid"][1] == "starting\nworking\n"
    done = jobs.get(job.id)
    assert done.state == "done" and done.progress["percent"] == 100
    assert progress.MARKER not in done.output and "finished" in done.output
    assert "progress" in done.public()


def test_a_failed_job_keeps_the_stage_it_stopped_at(tmp_path):
    def runner(args, cwd, timeout, env=None, on_line=None):
        on_line(marker("routing"))
        return 1, "boom"

    jobs = JobQueue(tmp_path, runner=runner)
    job = jobs.submit("extract", "extract", "me", ["x"])
    assert jobs.wait()
    failed = jobs.get(job.id)
    assert failed.state == "failed" and failed.progress["stage"] == "routing" and failed.progress["percent"] == 8


def test_a_secret_never_shows_in_the_live_output(tmp_path):
    def runner(args, cwd, timeout, env=None, on_line=None):
        on_line("used sk-secret-123")
        return 0, "used sk-secret-123"

    jobs = JobQueue(tmp_path, runner=runner)
    job = jobs.submit("extract", "extract", "me", ["x"], env={"OPENAI_API_KEY": "sk-secret-123"})
    jobs.wait()
    assert "sk-secret" not in jobs.get(job.id).output


def test_run_cli_streams_lines_and_stops_a_job_that_runs_too_long(tmp_path):
    lines = []
    code, output = run_cli(["--help"], tmp_path, 120, on_line=lines.append)
    assert code == 0 and lines and "Usage" in output
    start = time.monotonic()
    code, output = run_cli(["--help"], tmp_path, 0.05)
    assert code == 124 and "stopped after" in output and time.monotonic() - start < 20
