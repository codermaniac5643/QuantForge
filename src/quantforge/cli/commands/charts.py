# src/quantforge/cli/commands/charts.py
"""
quantforge charts build     the chart store and the Nifty 200 benchmark
quantforge charts export    printable charts of the traded shares, into outputs/charts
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
from sqlalchemy.exc import SQLAlchemyError

from quantforge.backtesting.data.store import DatasetError

HOST = "127.0.0.1"          # on this Mac only; a host sets QUANTFORGE_PUBLIC_HOST (web/production.py) to go public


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


@charts_group.command("export")
@click.option("--scope", type=click.Choice(["traded", "open"]), default="traded", show_default=True,
              help="Every share the accounts traded, or only open positions.")
@click.option("--tf", type=click.Choice(["D", "W", "M"]), default="D", show_default=True)
@click.option("--fmt", type=click.Choice(["jpg", "png", "pdf"]), default="jpg", show_default=True)
@click.option("--size", default="a4", show_default=True, help="a4, screen, or WxH inches.")
@click.option("--months-before", default=9, show_default=True, type=click.IntRange(0, 120),
              help="Start the chart this many months before the share's first trade.")
@click.option("--accounts-dir", type=click.Path(file_okay=False, path_type=Path), default=None,
              help="Ledgers to read (default: the paper accounts).")
def export_cmd(scope: str, tf: str, fmt: str, size: str, months_before: int, accounts_dir: Path | None) -> None:
    """Save the printable chart of every traded share (with its arrows) into outputs/charts."""
    from quantforge.charts import export
    from quantforge.web.server import create_sources

    root = Path.cwd()
    try:
        export.parse_size(size)
        report = export.batch(create_sources(root, accounts_dir=accounts_dir), root / "outputs" / "charts",
                              scope=scope, tf=tf, size=size, fmt=fmt, months_before=months_before,
                              progress=click.echo)
    except (ValueError, OSError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(f"{len(report['saved'])} saved, {len(report['failed'])} failed -> {report['folder']}")
    if not report["saved"] and not report["failed"]:
        click.echo("no paper trades yet: nothing to export")


def _tunnel_hint(port: int) -> str:
    """The SSH command another computer runs to reach this page. The server itself stays on 127.0.0.1."""
    import getpass
    import socket
    import subprocess

    try:
        name = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True,
                              timeout=2).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        name = ""
    host = f"{name}.local" if name else socket.gethostname()
    return (f"ssh -N -L {port}:127.0.0.1:{port} {getpass.getuser()}@{host}  then open http://localhost:{port}/ "
            "there (needs Remote Login on this Mac; docs/spec/WEB_APP.md)")


def _single_sign_on():
    """(settings, client) for "Continue with single sign-on" when SSO_* are set, else None (password only)."""
    from quantforge.web import sso

    found = sso.load_sso_settings(Path.cwd())
    if found:
        click.echo(f"single sign-on through {found.issuer}")
    return (found, sso.OidcClient(found)) if found else None


@click.command("serve")
@click.option("--port", default=8765, show_default=True, type=click.IntRange(1024, 65535),
              help="Port on 127.0.0.1 (8000 is left for the Upstox login).")
@click.option("--no-browser", is_flag=True, help="Do not open the page.")
@click.option("--accounts-dir", type=click.Path(exists=True, file_okay=False, path_type=Path), default=None,
              help="Ledgers to show (default: the paper accounts), e.g. paper_accounts/_replays for rehearsals.")
def serve_cmd(port: int, no_browser: bool, accounts_dir: Path | None) -> None:
    """Open the local web page: charts of every share, with the paper accounts' trades."""
    import uvicorn

    from quantforge.web.server import create_app

    from quantforge.auth.service import AuthError, build_service

    from quantforge.web import production as hosting

    try:
        hosted = hosting.from_env()
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    try:
        auth = build_service(Path.cwd())
        if not auth.users() and hosted and hosted.admin_user and hosted.admin_password:
            # The hosted copy has no terminal: its first user comes from two environment variables,
            # used only while there is no user at all. Remove the password variable afterwards.
            auth.add_user(hosted.admin_user, hosted.admin_password, admin=True)
            click.echo(f"created the first user, {hosted.admin_user}; remove QUANTFORGE_ADMIN_PASSWORD from the host's settings")
        if not auth.users():
            click.echo("no web users yet: run `quantforge auth add-user <name>` first, or you cannot sign in")
    except AuthError as error:
        raise click.ClickException(str(error)) from error
    except SQLAlchemyError as error:
        raise click.ClickException(f"database error ({type(error).__name__}); "
                                   "is migration 006 applied? run: alembic upgrade head") from error
    if not (Path.cwd() / "web" / "app" / "index.html").is_file():
        click.echo("the web app is missing: web/app/index.html was not found (the charts page works without it)")
    if hosted:
        from quantforge.web import api as web_api
        from quantforge.web import scheduler as web_scheduler

        folder = accounts_dir.resolve() if accounts_dir else Path(json.loads(
            (Path.cwd() / "config" / "backtest.json").read_text(encoding="utf-8"))["paper"]["accounts_dir"]).resolve()
        backend = web_api.default_backend(Path.cwd(), folder)
        jobs = web_scheduler.build(Path.cwd(), backend.jobs, backend)
        app = create_app(Path.cwd(), accounts_dir=folder, auth=auth, backend=backend, production=hosted, scheduler=jobs,
                         sso=_single_sign_on())
        jobs.start()
        click.echo(f"serving https://{hosted.host}/app/ from port {hosted.port}; the morning update and the price feed run by themselves")
        try:
            uvicorn.run(app, host="0.0.0.0", port=hosted.port, log_level="warning",
                        proxy_headers=True, forwarded_allow_ips="*")
        finally:
            jobs.stop()
        return
    app = create_app(Path.cwd(), accounts_dir=accounts_dir.resolve() if accounts_dir else None, auth=auth,
                     sso=_single_sign_on())
    url = f"http://{HOST}:{port}/app/"   # sends you to /signin/ first when not signed in
    click.echo(f"serving {url}  (Ctrl+C to stop)")
    click.echo(f"from another computer: {_tunnel_hint(port)}")
    if not no_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(app, host=HOST, port=port, log_level="warning")
