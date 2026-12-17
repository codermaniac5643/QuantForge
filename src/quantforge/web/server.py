# src/quantforge/web/server.py
"""
QuantForge's local web service. Binds to 127.0.0.1 only (see `quantforge serve`), and every
page and API needs a sign-in (web/auth.py, docs/spec/WEB_AUTH.md). Read only, apart from your
own chart watchlists and the chart files you export into outputs/charts: nothing here changes
a ledger, an account or a strategy.

    /signin/                 the sign-in page (public)
    /welcome/                the public landing page; / sends visitors there until they sign in
    /                        the home page after sign-in (web/home/)
    /api/auth/...            sign in, sign out, who am I
    /charts/                 the chart page (white MarketSmith design)
    /api/charts/...          its data
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from quantforge.auth.service import AuthService, build_service
from quantforge.charts import benchmark, export, indicators, series, store, trades, watchlists
from quantforge.charts.settings import ChartSettings, load_chart_settings

BUILD = "charts-m4+auth"


def _accounts_dir(root: Path) -> Path:
    folder = Path(json.loads((root / "config" / "backtest.json").read_text(encoding="utf-8"))["paper"]["accounts_dir"])
    return folder if folder.is_absolute() else root / folder


def create_sources(root: Path, accounts_dir: Path | None = None):
    """What the CLI export needs, without starting a server."""
    from quantforge.charts import export

    settings = load_chart_settings(root / "config")
    data_dir = root / "market_data"
    bars_store = store.ChartStore(data_dir, settings)
    frame = benchmark.load(data_dir, settings)
    return export.Sources(bars=bars_store.bars, benchmark=frame["close"] if frame is not None else None,
                          benchmark_name=settings.benchmark.name,
                          trades=trades.build_all(accounts_dir or _accounts_dir(root), bars_store.bars),
                          known=set(bars_store.symbols()))


def create_app(root: Path, data_dir: Path | None = None, settings: ChartSettings | None = None,
               accounts_dir: Path | None = None, outputs_dir: Path | None = None,
               auth: AuthService | None = None, extra_hosts: set[str] = frozenset(),
               backend=None, app_dir: Path | None = None, production=None, scheduler=None, sso=None) -> FastAPI:
    settings = settings or load_chart_settings(root / "config")
    data_dir = data_dir or root / "market_data"
    accounts_dir = accounts_dir or _accounts_dir(root)
    outputs_dir = outputs_dir or root / "outputs" / "charts"
    web_dir = root / "web" / "charts"
    app_dir = app_dir or root / "web" / "app"
    bars_store = store.ChartStore(data_dir, settings)
    watch_file = store.folder(data_dir, settings) / "watchlists.json"
    cache: dict[str, object] = {}

    app = FastAPI(title="QuantForge", docs_url=None, redoc_url=None, openapi_url=None)
    from quantforge.web import auth as web_auth

    # Added first, so it runs after no_cache below (the last middleware added runs first): every
    # response, refusals included, still gets the no-store and nosniff headers.
    hosts = set(extra_hosts) | ({production.host} if production else set())
    sign_in_service = auth or build_service(root)
    web_auth.install(app, sign_in_service, root / "web" / "signin", hosts,
                     secure_cookies=production is not None, sso=sso)

    from quantforge.web import api as web_api

    chosen = backend or web_api.default_backend(root, accounts_dir)
    chosen.auth = sign_in_service
    if production is not None:
        import os

        from quantforge.web import upstox_login

        chosen.hosted = True
        chosen.upstox_web_login = os.environ.get("UPSTOX_REDIRECT_URI", "").endswith("/prices/callback")
        upstox_login.install(app, chosen)
    if scheduler is not None:
        chosen.scheduler = scheduler
    web_api.install(app, chosen)

    @app.middleware("http")
    async def no_cache(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        # The app shows the chart page in a frame, so /charts/ may be framed by this server; nothing else may be framed.
        framed = request.url.path.startswith("/charts/")
        response.headers["X-Frame-Options"] = "SAMEORIGIN" if framed else "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        # Scripts only from this server, never inline; the chart code sets inline styles.
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            "object-src 'none'; base-uri 'none'; form-action 'self'; "
            + ("frame-ancestors 'self'" if framed else "frame-ancestors 'none'"))
        return response

    from quantforge.web.workspace import CURRENT_USER

    def mine():
        """This person's backend: their own paper accounts, watchlists and export folder."""
        user = CURRENT_USER.get()
        if user is None:
            raise HTTPException(401, "not signed in")
        return chosen.scoped(user)

    def my_accounts() -> Path:
        return mine().accounts_dir

    def my_watch_file() -> Path:
        m = mine()
        return watch_file if m.root == chosen.root else m.root / "outputs" / "watchlists.json"

    def my_outputs() -> Path:
        m = mine()
        return outputs_dir if m.root == chosen.root else m.root / "outputs" / "charts"

    def known() -> dict[str, dict]:
        return bars_store.symbols()

    def check(symbol: str) -> None:
        if symbol not in known():
            raise HTTPException(404, f"no chart data for {symbol}")

    def bench_close():
        stamp = benchmark.path(data_dir, settings)
        mtime = stamp.stat().st_mtime if stamp.exists() else None
        if "bench" not in cache or cache.get("bench_mtime") != mtime:
            frame = benchmark.load(data_dir, settings)
            cache["bench"], cache["bench_mtime"] = (frame["close"] if frame is not None else None), mtime
        return cache["bench"]

    @app.get("/api/charts/version")
    def version() -> dict:
        manifest = bars_store.manifest()
        return {"build": BUILD, "through": manifest.get("through"), "shares": len(manifest.get("symbols", {})),
                "benchmark": settings.benchmark.name, "defaultSymbol": settings.default_symbol}

    @app.get("/api/charts/design")
    def design() -> dict:
        return indicators.design_dict()

    @app.get("/api/charts/search")
    def search(q: str = "", limit: int = Query(15, ge=1, le=50)) -> list[dict]:
        """Exact symbol, symbol prefix, company-name prefix, symbol substring, then name substring."""
        term = q.strip().upper()
        if not term:
            return []
        hits = []
        for symbol, meta in known().items():
            name = str(meta.get("name", "")).upper()
            rank = 0 if symbol == term else 1 if symbol.startswith(term) else 2 if name.startswith(term) else \
                3 if term in symbol else 4 if term in name else None
            if rank is not None:
                hits.append((rank, symbol, meta))
        hits.sort(key=lambda h: (h[0], h[1]))
        return [{"symbol": s, "name": m.get("name", ""), "last": m.get("last")} for _, s, m in hits[:limit]]

    @app.get("/api/charts/bars/{symbol}")
    def bars(symbol: str, tf: str = Query("D", pattern="^[DWM]$")) -> dict:
        check(symbol)
        payload = series.build_payload(symbol, bars_store.bars(symbol), bench_close(), settings.benchmark.name,
                                       tf, name=known()[symbol].get("name", ""))
        if payload is None:
            raise HTTPException(404, f"no chart data for {symbol}")
        return payload

    @app.get("/api/charts/watchlists")
    def get_watchlists() -> dict:
        return watchlists.load(my_watch_file())

    @app.put("/api/charts/watchlists")
    async def put_watchlists(request: Request) -> dict:
        body = b""
        async for chunk in request.stream():       # counted as it arrives: Content-Length can be absent
            body += chunk
            if len(body) > 1_000_000:
                raise HTTPException(413, "too large")
        try:
            return watchlists.save(my_watch_file(), json.loads(body), set(known()))
        except ValueError as error:
            raise HTTPException(400, str(error)) from None

    def all_trades() -> list[dict]:
        """Rebuilt only when a ledger or the chart bars change."""
        mine_dir = my_accounts()
        key = (str(mine_dir), trades.stamp(mine_dir), bars_store.manifest().get("built_at"))
        slot = ("trades", str(mine_dir))
        if cache.get(slot, (None, None))[0] != key:
            cache[slot] = (key, trades.build_all(mine_dir, bars_store.bars))
        return cache[slot][1]

    @app.get("/api/charts/trades")
    def list_trades(account: str | None = None, symbol: str | None = None,
                    status: str | None = Query(None, pattern="^(open|closed)$")) -> list[dict]:
        return [t for t in all_trades() if (not account or t["account"] == account)
                and (not symbol or t["ticker"] == symbol)
                and (not status or (status == "open") == t["is_open"])]

    @app.get("/api/charts/accounts")
    def accounts() -> dict:
        """Each account's starting and final capital, and the shares it holds now."""
        return {"accounts": trades.summaries(my_accounts()), "held": trades.held_now(my_accounts())}

    def sources() -> export.Sources:
        return export.Sources(bars=bars_store.bars, benchmark=bench_close(), benchmark_name=settings.benchmark.name,
                              trades=all_trades(), known=set(known()))

    @app.get("/api/charts/export/{symbol}")
    def export_one(symbol: str, tf: str = Query("D", pattern="^[DWM]$"),
                   fmt: str = Query("pdf", pattern="^(pdf|jpg|png)$"), size: str = "a4",
                   start: str | None = None, end: str | None = None, trades_on: bool = True,
                   download: bool = False) -> Response:
        """The printable render (A4 landscape by default) of one share, with its paper-trade arrows."""
        check(symbol)
        try:
            data = export.render(sources(), symbol, tf=tf, start=start, end=end, size=size, fmt=fmt,
                                 with_trades=trades_on)
        except (ValueError, LookupError) as error:
            raise HTTPException(400, str(error)) from None
        disposition = "attachment" if download else "inline"
        return Response(data, media_type=export.FORMATS[fmt], headers={
            "Content-Disposition": f'{disposition}; filename="{export.filename(symbol, tf, fmt)}"'})

    @app.post("/api/charts/export/bulk")
    async def export_bulk(request: Request, save: bool = False) -> Response:
        """Body: {symbols:[...], tf, fmt, size, window: trade|recent, months_before, combine_pdf}.
        A ZIP (or one combined PDF) to download; with ?save=true, files go into outputs/charts instead."""
        try:
            body = json.loads(await request.body())
            if not isinstance(body, dict):
                raise ValueError("expected a JSON object")
            symbols = body.get("symbols")
            if not isinstance(symbols, list):
                raise ValueError("symbols must be a list")
            options = dict(tf=str(body.get("tf", "D")), size=str(body.get("size", "a4")),
                           fmt=str(body.get("fmt", "jpg")),
                           window="trade" if body.get("window") == "trade" else "recent",
                           months_before=max(0, min(int(body.get("months_before", 9)), 120)),
                           combine_pdf=bool(body.get("combine_pdf")))
            data, name, mime, report = export.bulk(sources(), [str(s).upper() for s in symbols], **options)
        except (ValueError, LookupError, TypeError) as error:
            raise HTTPException(400, str(error)) from None
        if save:
            written = export.save_bulk(data, name, my_outputs())
            return Response(json.dumps({"folder": str(my_outputs()), "files": written, **report}),
                            media_type="application/json")
        return Response(data, media_type=mime, headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Export-Report": json.dumps({"saved": len(report["saved"]), "failed": report["failed"][:10]})})

    home_dir = root / "web" / "home"

    @app.get("/", include_in_schema=False)
    def home() -> Response:
        """The landing page after sign-in (web/home/); the app when that page is missing."""
        page = home_dir / "index.html"
        if page.is_file():
            return HTMLResponse(page.read_text(encoding="utf-8"))
        return RedirectResponse("/app/", status_code=303)

    if home_dir.is_dir():
        app.mount("/home", StaticFiles(directory=home_dir), name="home")
    welcome_dir = root / "web" / "welcome"
    if welcome_dir.is_dir():   # public: what QuantForge is, for a visitor who is not signed in
        app.mount("/welcome", StaticFiles(directory=welcome_dir, html=True), name="welcome")

    @app.get("/charts/", include_in_schema=False)
    def charts_page() -> HTMLResponse:
        """index.html with ?v=<last change> on the scripts, so a browser never mixes old and new files."""
        version_stamp = int(max(f.stat().st_mtime for f in web_dir.glob("*") if f.is_file()))
        html = (web_dir / "index.html").read_text(encoding="utf-8")
        html = html.replace('src="app.js"', f'src="app.js?v={version_stamp}"').replace(
            'href="styles.css"', f'href="styles.css?v={version_stamp}"')
        return HTMLResponse(html)

    app.mount("/charts", StaticFiles(directory=web_dir), name="charts")
    if (app_dir / "index.html").is_file():
        app.mount("/app", StaticFiles(directory=app_dir, html=True), name="app")
    else:
        @app.get("/app/", include_in_schema=False)
        def app_not_built() -> HTMLResponse:
            return HTMLResponse("<!doctype html><title>QuantForge</title><p>The web app is missing: "
                                "web/app/index.html was not found on this server.</p>",
                                status_code=503)
    return app
