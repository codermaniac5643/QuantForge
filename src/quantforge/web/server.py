# src/quantforge/web/server.py
"""
QuantForge's local web service. Binds to 127.0.0.1 only (see `quantforge serve`); there is
no login, so it must never listen on another address. Read only, apart from your own chart
watchlists: nothing here changes a ledger, an account or a strategy.

    /charts/                 the chart page (white MarketSmith design)
    /api/charts/...          its data
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from quantforge.charts import benchmark, indicators, series, store, watchlists
from quantforge.charts.settings import ChartSettings, load_chart_settings

BUILD = "charts-m2"


def create_app(root: Path, data_dir: Path | None = None, settings: ChartSettings | None = None) -> FastAPI:
    settings = settings or load_chart_settings(root / "config")
    data_dir = data_dir or root / "market_data"
    web_dir = root / "web" / "charts"
    bars_store = store.ChartStore(data_dir, settings)
    watch_file = store.folder(data_dir, settings) / "watchlists.json"
    cache: dict[str, object] = {}

    app = FastAPI(title="QuantForge", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def no_cache(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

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
        return watchlists.load(watch_file)

    @app.put("/api/charts/watchlists")
    async def put_watchlists(request: Request) -> dict:
        body = b""
        async for chunk in request.stream():       # counted as it arrives: Content-Length can be absent
            body += chunk
            if len(body) > 1_000_000:
                raise HTTPException(413, "too large")
        try:
            return watchlists.save(watch_file, json.loads(body), set(known()))
        except ValueError as error:
            raise HTTPException(400, str(error)) from None

    @app.get("/api/charts/trades")
    def trades() -> list[dict]:
        """Paper fills as trades: milestone 3. Until then, none."""
        return []

    @app.get("/", include_in_schema=False)
    def home() -> RedirectResponse:
        return RedirectResponse("/charts/")

    @app.get("/charts/", include_in_schema=False)
    def charts_page() -> HTMLResponse:
        """index.html with ?v=<last change> on the scripts, so a browser never mixes old and new files."""
        version_stamp = int(max(f.stat().st_mtime for f in web_dir.glob("*") if f.is_file()))
        html = (web_dir / "index.html").read_text(encoding="utf-8")
        html = html.replace('src="app.js"', f'src="app.js?v={version_stamp}"').replace(
            'href="styles.css"', f'href="styles.css?v={version_stamp}"')
        return HTMLResponse(html)

    app.mount("/charts", StaticFiles(directory=web_dir), name="charts")
    return app
