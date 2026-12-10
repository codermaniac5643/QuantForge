# src/quantforge/cli/commands/charts.py
"""
quantforge charts build     the chart store and the Nifty 200 benchmark
quantforge serve            the local web page (127.0.0.1 only)

Read only: nothing here changes a ledger, an account or a strategy.
"""

from __future__ import annotations

import json
import threading
import webbrowser
from datetime import date
from pathlib import Path

import click
import httpx

from quantforge.backtesting.data.store import DatasetError

HOST = "127.0.0.1"          # never another address: the page has no login


def _http_getter(timeout: float):
    def get(url: str) -> tuple[int, bytes]:
        response = httpx.get(url, timeout=timeout, headers={"Accept": "application/json"})
        return response.status_code, response.content
    return get


def build_charts(root: Path, progress=click.echo) -> dict:
    """Rebuild the chart bars, then bring the benchmark up to the same day."""
    from quantforge.backtesting.data import adjust
    from quantforge.backtesting.experiment import load_backtest_paths
    from quantforge.charts import benchmark, store
    from quantforge.charts.settings import load_chart_settings

    config_file = root / "config" / "backtest.json"
    config = json.loads(config_file.read_text(encoding="utf-8"))
    data_dir = load_backtest_paths(config_file).data_dir
    settings = load_chart_settings(root / "config")
    manifest = store.build(data_dir, settings, adjust.AdjustSettings(**config["nse_adjust"]),
                           Path(config["paper"]["accounts_dir"]), progress=progress)
    summary = benchmark.refresh(data_dir, settings, date.fromisoformat(manifest["through"]),
                                _http_getter(settings.benchmark.timeout_seconds))
    progress(f"{settings.benchmark.name}: +{summary['added']} days, through {summary['through']}")
    if manifest.get("missing"):
        progress(f"warning: no prices for shares the accounts hold: {', '.join(manifest['missing'])}")
    return manifest


@click.group("charts")
def charts_group() -> None:
    """The post-analysis chart page's data."""


@charts_group.command("build")
def build_cmd() -> None:
    """Rebuild the chart prices (adjusted) and the Nifty 200 benchmark. Takes about a minute."""
    try:
        build_charts(Path.cwd())
    except (DatasetError, ValueError, OSError, httpx.HTTPError) as error:
        raise click.ClickException(str(error)) from error


@click.command("serve")
@click.option("--port", default=8765, show_default=True, type=click.IntRange(1024, 65535),
              help="Port on 127.0.0.1 (8000 is left for the Upstox login).")
@click.option("--no-browser", is_flag=True, help="Do not open the page.")
def serve_cmd(port: int, no_browser: bool) -> None:
    """Open the local web page: charts of every share, with the paper accounts' trades."""
    import uvicorn

    from quantforge.web.server import create_app

    app = create_app(Path.cwd())
    url = f"http://{HOST}:{port}/charts/"
    click.echo(f"serving {url}  (Ctrl+C to stop)")
    if not no_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(app, host=HOST, port=port, log_level="warning")
