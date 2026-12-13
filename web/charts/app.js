/* QuantForge chart page, ported from post_analysis/web/app.js (2026-12-10).
   Every colour / size / band comes from /api/charts/design (src/quantforge/charts/indicators.py),
   the frozen design the printable matplotlib render also uses. Do not hard-code design values here.
   NSE stocks only; prices are QuantForge's adjusted prices; trades are the paper accounts' fills. */
"use strict";
const LW = LightweightCharts;
const $ = (id) => document.getElementById(id);

const PLAIN = new URLSearchParams(location.search).get("plain") === "1";   // ?plain=1: only the chart
// ?ind=ma,bench,rs picks the indicators drawn (all when absent); the app's overview card sets it
const IND = new Set((new URLSearchParams(location.search).get("ind") ?? "ma,bench,rs").split(",").filter(Boolean));
let D = null;            // design
let chart = null, S = {}; // chart + series
let P = null;            // current payload
let COLOR_BY_IDX = [];
let TRADES = [];           // enriched trades from /api/trades
let MARKERS = [];          // [{idx, side, qty, price, tradeId}] for the current symbol/timeframe
let SELECTED = null;       // selected trade id (others are dimmed)
const state = { market: "stocks", symbol: "", tf: "D" };
const TF_NAME = { D: "Daily", W: "Weekly", M: "Monthly" };

// ---------- number formatting (ports of indicators.num / price_text / humanize_volume) ----------
const num = (v, sig = 6) => v === 0 ? "0" : Number(v).toLocaleString("en-US", { maximumSignificantDigits: sig, useGrouping: false });
const priceText = (v) => Math.abs(v) >= 1 ? Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : num(v, 4);
function humanize(v, kind) {
  const units = kind === "crypto" ? [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "k"]] : [[1e7, "Cr"], [1e5, "L"], [1e3, "k"]];
  for (const [d, s] of units) if (v >= d) return num(v / d, 3) + s;
  return num(v);
}
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const fmtDate = (t) => `${MON[+t.slice(5, 7) - 1]} ${t.slice(8, 10)}`;

// ---------- custom volume series: thin bars on a log scale, coloured like the price bars ----------
class VolumeRenderer {
  update(data, opts) { this.d = data; this.o = opts; }
  draw(target, conv) {
    target.useBitmapCoordinateSpace(({ context: c, horizontalPixelRatio: hr, verticalPixelRatio: vr, bitmapSize }) => {
      const { bars, barSpacing, visibleRange } = this.d;
      if (!bars.length || !visibleRange) return;
      const w = Math.max(1, Math.round((barSpacing * D.sizes.volumeBarWidth + 1.1) * hr));
      for (let i = visibleRange.from; i < visibleRange.to; i++) {
        const b = bars[i], v = b.originalData.volume;
        if (!(v > 0)) continue;
        const y = conv(v);
        if (y === null) continue;
        c.fillStyle = COLOR_BY_IDX[i] || D.colors.up;
        const top = Math.round(y * vr);
        c.fillRect(Math.round(b.x * hr - w / 2), top, w, bitmapSize.height - top);
      }
    });
  }
}
class VolumeView {
  constructor() { this._r = new VolumeRenderer(); }
  renderer() { return this._r; }
  update(data, opts) { this._r.update(data, opts); }
  priceValueBuilder(d) { return [d.volume || 0]; }
  isWhitespace(d) { return d.volume === undefined; }
  defaultOptions() { return { lastValueVisible: false, priceLineVisible: false }; }
}

// ---------- custom price bars: OHLC with a minimum on-screen thickness so they stay bold on white ----------
const BAR_MIN_PX = 1.8, BAR_MAX_PX = 3.6, BAR_WIDTH_FRAC = 0.42, TICK_FRAC = 0.5;
class OhlcRenderer {
  update(data, opts) { this.d = data; this.o = opts; }
  draw(target, conv) {
    target.useBitmapCoordinateSpace(({ context: c, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
      const { bars, barSpacing, visibleRange } = this.d;
      if (!bars.length || !visibleRange) return;
      const lw = Math.max(BAR_MIN_PX, Math.min(BAR_MAX_PX, barSpacing * BAR_WIDTH_FRAC)) * hr;
      const tick = Math.min(Math.max(barSpacing * TICK_FRAC, 2), 12) * hr;
      c.lineWidth = lw; c.lineCap = "butt";
      for (let i = visibleRange.from; i < visibleRange.to; i++) {
        const b = bars[i], d = b.originalData;
        const yh = conv(d.high), yl = conv(d.low), yo = conv(d.open), yc = conv(d.close);
        if (yh === null || yl === null) continue;
        const x = Math.round(b.x * hr), half = (Math.round(lw) % 2) / 2;
        c.strokeStyle = COLOR_BY_IDX[i] || D.colors.up;
        c.beginPath();
        c.moveTo(x + half, yh * vr); c.lineTo(x + half, yl * vr);
        c.moveTo(x - tick, Math.round(yo * vr) + half); c.lineTo(x, Math.round(yo * vr) + half);
        c.moveTo(x, Math.round(yc * vr) + half); c.lineTo(x + tick, Math.round(yc * vr) + half);
        c.stroke();
      }
      this._markers(c, conv, bars, visibleRange, hr, vr);
    });
  }
}
OhlcRenderer.prototype._markers = function (c, conv, bars, vr_, hr, vr) {
  const size = D.sizes.arrow * 1.45 * hr;          // ARROW_SIZE is in points; ~1.45 px per point on screen
  const byBar = new Map();
  for (const m of MARKERS) (byBar.get(m.idx) || byBar.set(m.idx, []).get(m.idx)).push(m);
  for (const [idx, list] of byBar) {
    if (idx < vr_.from || idx >= vr_.to || !bars[idx]) continue;
    const y0 = conv(bars[idx].originalData.low * 0.985);
    if (y0 === null) continue;
    const x = Math.round(bars[idx].x * hr);
    ["buy", "sell"].forEach((side, k) => {
      const group = list.filter((m) => m.side === side);
      if (!group.length) return;
      const dim = SELECTED !== null && !group.some((m) => m.tradeId === SELECTED);
      const y = y0 * vr + size * 0.15 + (side === "sell" && list.some((m) => m.side === "buy") ? size * 1.25 : 0);
      c.globalAlpha = dim ? 0.25 : 1;
      c.fillStyle = side === "buy" ? D.colors.buy : D.colors.sell;
      c.beginPath(); c.moveTo(x, y); c.lineTo(x - size / 2, y + size * 0.9); c.lineTo(x + size / 2, y + size * 0.9); c.closePath(); c.fill();
      c.globalAlpha = 1;
    });
  }
};
class OhlcView {
  constructor() { this._r = new OhlcRenderer(); }
  renderer() { return this._r; }
  update(data, opts) { this._r.update(data, opts); }
  priceValueBuilder(d) { return [d.high, d.low, d.close]; }
  isWhitespace(d) { return d.close === undefined; }
  defaultOptions() { return { lastValueVisible: false, priceLineVisible: false }; }
}

// ---------- chart construction ----------
function buildChart() {
  if (chart) { chart.remove(); chart = null; }
  const c = D.colors;
  chart = LW.createChart($("chart"), {
    autoSize: true,
    layout: { background: { color: "#fff" }, textColor: c.axis, fontSize: 11,
              panes: { separatorColor: c.axis, separatorHoverColor: c.axis, enableResize: false } },
    grid: { vertLines: { color: c.grid, style: LW.LineStyle.Dotted }, horzLines: { color: c.grid, style: LW.LineStyle.Dotted } },
    rightPriceScale: { borderColor: c.axis, mode: LW.PriceScaleMode.Logarithmic },
    timeScale: { borderColor: c.axis, rightOffset: 4, tickMarkFormatter: (t) => fmtDate(typeof t === "string" ? t : "") || "" },
    crosshair: { mode: LW.CrosshairMode.Normal },
  });
  // The matplotlib render zooms the price axis to [lowest low x0.8, highest high x1.06] of the window
  const priceRange = () => {
    const r = chart.timeScale().getVisibleLogicalRange();
    if (!r || !P) return null;
    const a = Math.max(0, Math.floor(r.from)), b = Math.min(P.time.length - 1, Math.ceil(r.to));
    let lo = Infinity, hi = -Infinity;
    for (let i = a; i <= b; i++) { lo = Math.min(lo, P.low[i]); hi = Math.max(hi, P.high[i]); }
    return isFinite(lo) ? { priceRange: { minValue: lo * 0.8, maxValue: hi * 1.06 } } : null;
  };
  S.bars = chart.addCustomSeries(new OhlcView(), {
    autoscaleInfoProvider: priceRange,
    priceFormat: { type: "custom", formatter: (v) => num(v), minMove: 0.01 },
  }, 0);
  S.ma = D.movingAverages.map((m) => chart.addSeries(LW.LineSeries, {
    color: m.color, lineWidth: 1, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false,
    autoscaleInfoProvider: () => null,
  }, 0));
  // Benchmark (top band) and RS (bottom band): own hidden log scales, like the inset axes in the JPG
  const overlay = (id, color, width, band) => {
    const s = chart.addSeries(LW.LineSeries, {
      priceScaleId: id, color, lineWidth: width, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false,
    }, 0);
    chart.priceScale(id, 0).applyOptions({ visible: false, mode: LW.PriceScaleMode.Logarithmic,
      scaleMargins: { top: 1 - band[1], bottom: band[0] } });
    return s;
  };
  S.bench = overlay("bench", c.benchmark, Math.max(1, Math.round(D.sizes.benchLineWidth)), D.bands.benchmark);
  S.rs = overlay("rs", c.rs, Math.max(1, Math.round(D.sizes.rsLineWidth)), D.bands.rs);

  const volFmt = { type: "custom", formatter: (v) => humanize(v, P ? P.kind : "stock"), minMove: 1 };
  S.vol = chart.addCustomSeries(new VolumeView(), {
    priceFormat: volFmt,
    autoscaleInfoProvider: () => {
      const r = chart.timeScale().getVisibleLogicalRange();
      if (!r || !P) return null;
      const a = Math.max(0, Math.floor(r.from)), b = Math.min(P.time.length - 1, Math.ceil(r.to));
      let lo = Infinity, hi = 0;
      for (let i = a; i <= b; i++) { const v = P.volume[i]; if (v > 0) { lo = Math.min(lo, v); hi = Math.max(hi, v); } }
      return isFinite(lo) ? { priceRange: { minValue: Math.max(lo * 0.6, 1), maxValue: hi * 1.3 } } : null;
    },
  }, 1);
  S.volAvg = chart.addSeries(LW.LineSeries, {
    color: c.volumeAvg, lineWidth: 1, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false,
    autoscaleInfoProvider: () => null, priceFormat: volFmt,
  }, 1);
  // Black last-value tags (as in the JPG): invisible lines whose only job is the axis label
  const tag = (pane, fmt) => chart.addSeries(LW.LineSeries, { color: "#000", lineVisible: false, lastValueVisible: true,
    priceLineVisible: false, crosshairMarkerVisible: false, autoscaleInfoProvider: () => null, ...(fmt ? { priceFormat: fmt } : {}) }, pane);
  S.priceTag = tag(0);
  S.volTag = tag(1, volFmt);
  chart.priceScale("right", 1).applyOptions({ mode: LW.PriceScaleMode.Logarithmic, borderColor: c.axis });
  const panes = chart.panes();
  panes[0].setStretchFactor(3.2);
  panes[1].setStretchFactor(1);
  chart.timeScale().subscribeVisibleLogicalRangeChange(updateHeader);
  chart.subscribeCrosshairMove(onCrosshair);
}

// ---------- data -> series ----------
const series = (arr, key) => P.time.map((t, i) => ({ time: t, value: arr[i] })).filter((p) => p.value !== null && p.value !== undefined);

function placeLog() {
  const el = chart.panes()[1].getHTMLElement();
  if (!el) return;
  $("logv").style.top = (el.getBoundingClientRect().top - $("chartwrap").getBoundingClientRect().top + 4) + "px";
}

// Daily: the leg's own bar (or the last bar before it). Weekly/monthly: the bar that contains the date.
function barIndexFor(date) {
  const t = P.time; let lo = 0, hi = t.length - 1, ans = -1;
  if (P.tf === "D") { while (lo <= hi) { const m = (lo + hi) >> 1; if (t[m] <= date) { ans = m; lo = m + 1; } else hi = m - 1; } return ans; }
  while (lo <= hi) { const m = (lo + hi) >> 1; if (t[m] >= date) { ans = m; hi = m - 1; } else lo = m + 1; }
  return ans;
}
function placeMarkers() {
  MARKERS = [];
  if (!P) return;
  for (const tr of TRADES.filter((x) => x.ticker === P.symbol && x.market === P.market))
    for (const m of tr.markers) {
      if (m.hidden) continue;
      const idx = barIndexFor(m.date);
      if (idx >= 0 && (!$("fAccount").value || tr.account === $("fAccount").value))
        MARKERS.push({ idx, side: m.side, qty: m.qty, price: m.price, tradeId: tr.id, account: tr.account, reason: m.reason });
    }
  S.bars && S.bars.applyOptions({});   // repaint
}

function setData() {
  const n0 = P.time.length;
  const up = (i) => P.open[i] < P.close[i];
  S.bars.setData(P.time.map((t, i) => ({ time: t, open: P.open[i], high: P.high[i], low: P.low[i], close: P.close[i],
    color: up(i) ? D.colors.up : D.colors.down })));
  D.movingAverages.forEach((m, k) => S.ma[k].setData(!IND.has("ma") ? [] : series(P.ma[m.kind + m.period])));
  COLOR_BY_IDX = P.time.map((t, i) => (up(i) ? D.colors.up : D.colors.down));
  S.vol.setData(P.time.map((t, i) => ({ time: t, volume: P.volume[i], color: up(i) ? D.colors.up : D.colors.down })));
  S.volAvg.setData(series(P.volAvg));
  S.priceTag.setData([{ time: P.time[n0 - 1], value: P.close[n0 - 1] }]);
  S.volTag.setData([{ time: P.time[n0 - 1], value: P.volAvg[n0 - 1] }]);
  const b = P.benchmark;
  S.bench.setData(b && IND.has("bench") ? series(b.smooth) : []);
  S.rs.setData(b && IND.has("rs") ? series(b.rs) : []);
  const n = P.time.length;
  chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - 520), to: n + 3 });
  placeMarkers();
  updateHeader();
  placeLog();
}

function buildLegend(a, b) {
  const items = IND.has("ma") ? D.movingAverages.map((m) => `<span><i style="border-color:${m.color}"></i>${m.kind} ${m.period}</span>`) : [];
  const bm = P.benchmark;
  if (bm && IND.has("bench")) {
    const raw = bm.raw.slice(a, b + 1).filter((v) => v !== null);
    if (raw.length) {
      const b0 = raw[0], b1 = raw[raw.length - 1], pct = (b1 / b0 - 1) * 100;
      items.push(`<span><i style="border-color:${D.colors.benchmark}"></i>${bm.name} ${priceText(b0)} → ${priceText(b1)} (${pct >= 0 ? "+" : ""}${pct.toFixed(1)}%)</span>`);
    }
  }
  if (bm && IND.has("rs")) items.push(`<span><i style="border-color:${D.colors.rs}"></i>Relative Strength</span>`);
  $("legend").innerHTML = items.join("");
}

// ---------- header (same fields and layout as the JPG) ----------
function updateHeader() {
  if (!P) return;
  placeLog();
  const s = P.stats, c = D.colors, up = s.change >= 0, col = up ? c.up : c.down;
  const r = chart.timeScale().getVisibleLogicalRange();
  const n = P.time.length;
  const a = r ? Math.max(0, Math.floor(r.from)) : 0, b = r ? Math.min(n - 1, Math.ceil(r.to)) : n - 1;
  let hi = -Infinity, lo = Infinity;
  for (let i = a; i <= b; i++) { hi = Math.max(hi, P.high[i]); lo = Math.min(lo, P.low[i]); }
  buildLegend(a, b);
  const oh = (s.last / hi - 1) * 100, ol = (s.last / lo - 1) * 100;
  const sign = (v) => (v >= 0 ? "+" : "") + v.toFixed(2);
  const t = (cls, style, html) => `<div class="abs" style="${style}">${html}</div>`;
  $("header").innerHTML =
    t("", "left:0;top:4px;font-size:15px;font-weight:700", P.symbol) +
    t("", `left:0;top:26px;font-size:10px;color:${c.mutedText}`, TF_NAME[P.tf]) +
    [["50-Day Avg Volume", humanize(s.avgVolume, P.kind), "#000"],
     ["Off 52-Week High", sign(s.offHigh) + " %", s.offHigh < 0 ? c.down : "#000"],
     ["52-Week Hi-Lo", `${priceText(s.yearHigh)} - ${priceText(s.yearLow)}`, "#000"]]
      .map(([k, v, vc], i) => t("", `left:40%;top:${2 + i * 14}px;font-size:10px;font-weight:700;width:12em`, k) +
        t("", `left:40%;top:${2 + i * 14}px;font-size:10px;width:21%;text-align:right;color:${vc}`, v)).join("") +
    t("", `left:67%;top:2px;font-size:10px;font-weight:700;color:${c.down}`, `OH ${sign(oh)}%`) +
    t("", `left:67%;top:16px;font-size:10px;font-weight:700;color:${c.down}`, `OL ${sign(ol)}%`) +
    t("", "right:9%;top:6px;font-size:15px;font-weight:700", priceText(s.last)) +
    t("", `right:0;top:3px;font-size:12px;font-weight:700;color:${col}`, (up ? "+" : "-") + priceText(Math.abs(s.change))) +
    t("", `right:0;top:20px;font-size:12px;font-weight:700;color:${col}`, sign(s.changePct) + "%");
}

// ---------- crosshair tooltip ----------
function onCrosshair(p) {
  const tip = $("tip");
  if (!P || !p.time || !p.point || p.point.x < 0) { tip.hidden = true; return; }
  const i = P.time.indexOf(p.time);
  if (i < 0) { tip.hidden = true; return; }
  const prev = i > 0 ? P.close[i - 1] : P.open[i], chg = P.close[i] - prev;
  const col = P.open[i] < P.close[i] ? D.colors.up : D.colors.down;
  const f = (v) => v === null ? "–" : priceText(v);
  const legs = MARKERS.filter((m) => m.idx === i).map((m) => `<div style="color:${m.side === 'buy' ? D.colors.buy : D.colors.sell}"><b>${m.side.toUpperCase()}</b> ${num(m.qty, 6)} @ ${priceText(m.price)} <small>${esc(m.account || "")}${m.reason ? " · " + esc(m.reason) : ""}</small></div>`).join("");
  const rows = D.movingAverages.map((m) => {
    const v = P.ma[m.kind + m.period][i];
    return `<div style="color:${m.color}">${m.kind} ${m.period}: <b>${f(v)}</b>${v ? ` (${((P.close[i] / v - 1) * 100).toFixed(1)}%)` : ""}</div>`;
  }).join("");
  tip.innerHTML = `<b>${p.time}</b><br>O ${f(P.open[i])} H ${f(P.high[i])} L ${f(P.low[i])} C <b style="color:${col}">${f(P.close[i])}</b>` +
    ` <span style="color:${col}">${chg >= 0 ? "+" : ""}${(chg / prev * 100).toFixed(2)}%</span><br>` +
    `Vol <b>${humanize(P.volume[i], P.kind)}</b>${P.volAvg[i] ? ` (${(P.volume[i] / P.volAvg[i] * 100).toFixed(0)}% of avg)` : ""}${rows}${legs}`;
  tip.hidden = false;
  const w = $("chartwrap").clientWidth;
  tip.style.left = Math.min(p.point.x + 16, w - tip.offsetWidth - 70) + "px";
  tip.style.top = "26px";
}

// ---------- loading ----------
// Every call goes through send(): it adds the CSRF token to changes, and an ended session
// (401) goes to the sign-in page and back here afterwards.
function csrfToken() {
  const m = document.cookie.match(/(?:^|;\s*)qf_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}
async function send(path, opts = {}) {
  const method = (opts.method || "GET").toUpperCase();
  const headers = { ...(opts.headers || {}) };
  if (!["GET", "HEAD"].includes(method)) headers["X-CSRF-Token"] = csrfToken();
  const r = await fetch(path, { ...opts, method, headers, credentials: "same-origin" });
  if (r.status === 401) {
    location.href = "/signin/?next=" + encodeURIComponent(location.pathname + location.search);
    throw new Error("signed out");
  }
  return r;
}
async function signOut() {
  await send("/api/auth/logout", { method: "POST" }).catch(() => {});
  location.href = "/welcome/";
}
async function api(path) {
  const r = await send(path);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
}
let loadSeq = 0;
async function load() {
  if (!state.symbol) return;
  const mine = ++loadSeq, want = `${state.market}/${state.symbol}/${state.tf}`;
  $("status").textContent = `loading ${state.symbol}…`;
  $("chartwrap").style.opacity = "0.55";
  try {
    const data = await api(`/api/charts/bars/${encodeURIComponent(state.symbol)}?tf=${state.tf}`);
    if (mine !== loadSeq) return;                 // a newer click already replaced this request
    P = data;
    setData();
    renderTrades();
    renderChips();
    const moves = P.largeMoves || [];
    $("status").textContent = `data to ${P.lastDate} · ${P.time.length} ${TF_NAME[state.tf].toLowerCase()} bars`
      + (moves.length ? ` · ⚠ ${moves.length} one-day move${moves.length > 1 ? "s" : ""} over 40%` : "");
    $("status").title = moves.length ? "Possibly a corporate action that is not adjusted (for example a demerger):\n"
      + moves.map((m) => `${m.date}: ${(m.change * 100).toFixed(1)}%`).join("\n") : "";
    localStorage.setItem("chart.state", JSON.stringify(state));
  } catch (e) {
    if (mine !== loadSeq) return;
    console.error("load failed", want, e);
    $("status").textContent = `could not load ${state.symbol}: ${e.message || e}`;
    toast(`Could not load ${state.symbol}: ${e.message || e}`, 9000);
  } finally {
    if (mine === loadSeq) $("chartwrap").style.opacity = "";
  }
}
let DEFAULT_SYMBOL = "RELIANCE";   // replaced by config/charts.json via /api/charts/version

// Central way to show a symbol (search, watchlist, chips, trade rows all use it)
async function openSymbol(market, symbol, { remember = true } = {}) {
  state.market = market; state.symbol = symbol; SELECTED = null;
  $("symbol").value = symbol;
  $("mkt").textContent = "NSE";
  if (remember) pushRecent(market, symbol);
  await load();
  renderSide(); updateStar();
}

// ---------- search with suggestions ----------
const recent = () => JSON.parse(localStorage.getItem("chart.recent") || "[]");
function pushRecent(market, symbol) {
  const r = [{ market, symbol }, ...recent().filter((x) => !(x.market === market && x.symbol === symbol))].slice(0, 8);
  localStorage.setItem("chart.recent", JSON.stringify(r));
}
let sugItems = [], sugIdx = -1, sugTimer = null;
function showSuggest(items, head) {
  sugItems = items; sugIdx = items.length ? 0 : -1;
  const box = $("suggest");
  box.hidden = false;
  box.innerHTML = (head ? `<div class="head">${head}</div>` : "") +
    (items.length ? items.map((s, k) => `<div data-k="${k}" class="${k === sugIdx ? "act" : ""}"><span>${esc(s.symbol)}</span><small>${esc(s.name || "")}</small></div>`).join("") : '<div class="head">no match</div>');
  box.querySelectorAll("div[data-k]").forEach((d) => (d.onmousedown = (e) => { e.preventDefault(); chooseSuggest(+d.dataset.k); }));
}
function chooseSuggest(k) {
  const s = sugItems[k];
  if (!s) return;
  $("suggest").hidden = true; $("symbol").blur();
  openSymbol(s.market, s.symbol);
}
function moveSuggest(d) {
  if (!sugItems.length) return;
  sugIdx = (sugIdx + d + sugItems.length) % sugItems.length;
  [...$("suggest").querySelectorAll("div[data-k]")].forEach((el, k) => el.classList.toggle("act", k === sugIdx));
  $("suggest").querySelector("div.act")?.scrollIntoView({ block: "nearest" });
}
function initSearch() {
  const input = $("symbol");
  input.onfocus = () => { input.select(); if (!input.value || input.value === state.symbol) showSuggest(recent(), recent().length ? "Recent" : ""); };
  input.oninput = () => {
    clearTimeout(sugTimer);
    const q = input.value.trim();
    if (!q) return showSuggest(recent(), "Recent");
    sugTimer = setTimeout(async () => { try { if (input.value.trim() === q) showSuggest((await api(`/api/charts/search?q=${encodeURIComponent(q)}&limit=15`)).map((s) => ({ market: "stocks", ...s }))); } catch (e) { $("status").textContent = String(e.message || e); } }, 120);
  };
  input.onkeydown = (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); moveSuggest(1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); moveSuggest(-1); }
    else if (e.key === "Enter") { e.preventDefault(); chooseSuggest(Math.max(sugIdx, 0)); }
    else if (e.key === "Escape") { $("suggest").hidden = true; input.value = state.symbol; input.blur(); }
  };
  input.onblur = () => { $("suggest").hidden = true; input.value = state.symbol; };
  addEventListener("keydown", (e) => {            // "/" focuses search, like TradingView
    if (e.key === "/" && document.activeElement.tagName !== "INPUT" && document.activeElement.tagName !== "TEXTAREA") { e.preventDefault(); input.focus(); }
  });
}

// ---------- watchlists ----------
const TRADED = "Traded (paper)";
// The server stores plain symbols; the page works with {market, symbol} items.
const toObjects = (w) => ({ lists: Object.fromEntries(Object.entries((w && w.lists) || {}).map(([k, v]) => [k, v.map((s) => ({ market: "stocks", symbol: s }))])) });
let WL = { lists: {} }, listName = localStorage.getItem("chart.list") || TRADED;
let ACCOUNTS = { accounts: [], held: {} };          // /api/charts/accounts
const HELD = "Held now: ";
const autoNames = () => [TRADED, ...Object.keys(ACCOUNTS.held).sort().map((a) => HELD + a)];
const isAuto = (n) => n === TRADED || n.startsWith(HELD);
const heldItems = (account) => (ACCOUNTS.held[account] || []).map((s) => ({ market: "stocks", symbol: s, open: true }));

async function loadWatchlists() {
  try { WL = toObjects(await api("/api/charts/watchlists")); } catch (e) { WL = { lists: { "My list": [] } }; }
  if (!isAuto(listName) && !WL.lists[listName]) listName = TRADED;
  renderSide();
}
async function saveWatchlists() {
  const r = await send("/api/charts/watchlists", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(WL) });
  const data = await r.json();
  if (!r.ok) return toast("Could not save watchlist: " + (data.detail || r.statusText));
  WL = toObjects(data);
}
function tradedItems() {
  const seen = new Map();
  for (const t of TRADES) if (t.ticker) { const k = t.market + "|" + t.ticker; seen.set(k, { market: t.market, symbol: t.ticker, open: (seen.get(k)?.open) || t.is_open }); }
  return [...seen.values()].sort((a, b) => a.symbol.localeCompare(b.symbol));
}
const currentItems = () => (listName === TRADED ? tradedItems() : listName.startsWith(HELD) ? heldItems(listName.slice(HELD.length)) : WL.lists[listName] || []);
const inList = () => !isAuto(listName) && currentItems().some((i) => i.market === state.market && i.symbol === state.symbol);

function renderSide() {
  const sel = $("listSel");
  if (isAuto(listName) && !autoNames().includes(listName)) listName = TRADED;
  sel.innerHTML = [...autoNames(), ...Object.keys(WL.lists)].map((n) => `<option ${n === listName ? "selected" : ""}>${esc(n)}</option>`).join("");
  const auto = isAuto(listName);
  $("listRename").disabled = $("listDel").disabled = auto;
  const items = currentItems();
  $("listItems").innerHTML = items.length ? items.map((i, k) =>
    `<div data-k="${k}" class="${i.market === state.market && i.symbol === state.symbol ? "cur" : ""}"><span class="sym">${i.open ? '<span class="dot" title="open position">●</span>' : ""}${esc(i.symbol)}</span>${auto ? "" : '<span class="x" title="remove">×</span>'}</div>`).join("")
    : `<span class="empty">${auto ? (listName === TRADED ? "Filled from the paper accounts\u2019 trades." : "This account holds nothing yet.") : "Empty. Search a symbol and press ☆ to add it."}</span>`;
  $("listItems").querySelectorAll("div[data-k]").forEach((d) => {
    const it = items[+d.dataset.k];
    d.onclick = (e) => {
      const go = e.target.classList.contains("x") ? removeFromList(it) : openSymbol(it.market, it.symbol);
      Promise.resolve(go).catch((err) => { console.error(err); toast(`Could not open ${it.symbol}: ${err.message || err}`, 9000); });
    };
  });
  updateStar();
}
function updateStar() { const on = inList(); $("starBtn").textContent = on ? "★" : "☆"; $("starBtn").classList.toggle("on", on); }
async function removeFromList(it) {
  WL.lists[listName] = WL.lists[listName].filter((x) => !(x.market === it.market && x.symbol === it.symbol));
  await saveWatchlists(); renderSide();
}
async function toggleStar() {
  if (isAuto(listName)) { listName = Object.keys(WL.lists)[0] || "My list"; if (!WL.lists[listName]) WL.lists[listName] = []; }
  const here = { market: state.market, symbol: state.symbol };
  if (inList()) return removeFromList(here);
  WL.lists[listName].push(here);
  await saveWatchlists(); localStorage.setItem("chart.list", listName); renderSide();
  toast(`${state.symbol} added to “${listName}”`, 2500);
}
function stepSymbol(d) {
  const items = currentItems();
  if (!items.length) return toast("The selected list is empty", 2500);
  const k = items.findIndex((i) => i.market === state.market && i.symbol === state.symbol);
  const n = items[(k + d + items.length) % items.length];
  openSymbol(n.market, n.symbol);
}
function initWatchlists() {
  $("listSel").onchange = (e) => { listName = e.target.value; localStorage.setItem("chart.list", listName); renderSide(); };
  $("starBtn").onclick = toggleStar;
  $("prevBtn").onclick = () => stepSymbol(-1);
  $("nextBtn").onclick = () => stepSymbol(1);
  $("listNew").onclick = async () => {
    const name = (prompt("Name of the new watchlist:") || "").trim().slice(0, 40);
    if (!name || isAuto(name) || WL.lists[name]) return name && toast("That name is taken");
    WL.lists[name] = []; listName = name; localStorage.setItem("chart.list", name); await saveWatchlists(); renderSide();
  };
  $("listRename").onclick = async () => {
    const name = (prompt("Rename watchlist:", listName) || "").trim().slice(0, 40);
    if (!name || name === listName || isAuto(name) || WL.lists[name]) return;
    WL.lists = Object.fromEntries(Object.entries(WL.lists).map(([k, v]) => [k === listName ? name : k, v]));
    listName = name; localStorage.setItem("chart.list", name); await saveWatchlists(); renderSide();
  };
  $("listDel").onclick = async () => {
    if (!confirm(`Delete the watchlist “${listName}”?`)) return;
    delete WL.lists[listName];
    if (!Object.keys(WL.lists).length) WL.lists["My list"] = [];
    listName = TRADED; await saveWatchlists(); renderSide();
  };
  addEventListener("keydown", (e) => {            // ↑ / ↓ step through the list when not typing
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) return;
    if (e.key === "ArrowDown") { e.preventDefault(); stepSymbol(1); } else if (e.key === "ArrowUp") { e.preventDefault(); stepSymbol(-1); }
  });
  loadWatchlists();
}

// The watchlist's right edge drags (or moves with the arrow keys); the width is remembered.
function initSideGrip() {
  const side = $("side"), grip = $("sideGrip");
  const setWidth = (w) => {
    const px = Math.round(Math.max(150, Math.min(w, 440, window.innerWidth * 0.5)));
    side.style.width = px + "px";
    grip.setAttribute("aria-valuenow", String(px));
    localStorage.setItem("chart.sideWidth", String(px));
  };
  const reset = () => { side.style.width = ""; grip.removeAttribute("aria-valuenow"); localStorage.removeItem("chart.sideWidth"); };
  const saved = Number(localStorage.getItem("chart.sideWidth"));
  if (saved) setWidth(saved);
  grip.onpointerdown = (e) => {
    if (e.button !== 0) return;
    e.preventDefault();
    grip.setPointerCapture(e.pointerId);
    const start = e.clientX, from = side.offsetWidth;
    document.body.classList.add("resizing");
    grip.onpointermove = (m) => setWidth(from + m.clientX - start);
    grip.onlostpointercapture = () => { grip.onpointermove = null; document.body.classList.remove("resizing"); };
  };
  grip.ondblclick = reset;
  grip.onkeydown = (e) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    e.stopPropagation();
    setWidth(side.offsetWidth + (e.key === "ArrowRight" ? 16 : -16));
  };
}

async function init() {
  Object.assign(state, JSON.parse(localStorage.getItem("chart.state") || "{}"));
  const q = new URLSearchParams(location.search);
  if (q.get("symbol")) state.symbol = q.get("symbol").toUpperCase();
  if (q.get("tf")) state.tf = q.get("tf").toUpperCase();
  state.market = "stocks";
  if (q.get("plain")) document.body.classList.add("plain");   // ?plain=1: only the chart, for a small card
  if (window.top !== window) document.body.classList.add("embedded");   // inside the app at /app/#/charts
  $("signOutBtn").onclick = signOut;
  // The watchlist can be folded away to give the chart the whole width; the choice is remembered.
  const showSide = (on) => {
    document.body.classList.toggle("noside", !on);
    $("sideToggle").setAttribute("aria-expanded", String(on));
    $("sideToggle").classList.toggle("on", on);
    localStorage.setItem("chart.side", on ? "1" : "0");
  };
  showSide(localStorage.getItem("chart.side") !== "0");
  $("sideToggle").onclick = () => showSide(document.body.classList.contains("noside"));
  initSideGrip();
  api("/api/auth/me").then((u) => ($("who").textContent = u.username)).catch(() => {});
  try {
    const v = await api("/api/charts/version");
    if (v.defaultSymbol) DEFAULT_SYMBOL = v.defaultSymbol;
    $("build").textContent = `prices to ${v.through || "?"} · benchmark ${v.benchmark} · ${v.build}`;
  } catch (e) { $("build").textContent = "server is old or down: restart quantforge serve"; }
  D = await api("/api/charts/design");
  buildChart();
  if (!state.symbol) state.symbol = DEFAULT_SYMBOL;
  $("symbol").value = state.symbol;
  $("mkt").textContent = "NSE";
  document.querySelectorAll("#tfs button").forEach((b) => b.classList.toggle("on", b.dataset.tf === state.tf));
  initSearch(); initWatchlists();
  await load();
  if (!P) await openSymbol("stocks", DEFAULT_SYMBOL, { remember: false });   // saved symbol no longer exists
  document.querySelectorAll("#tfs button").forEach((b) => b.onclick = () => {
    state.tf = b.dataset.tf;
    document.querySelectorAll("#tfs button").forEach((x) => x.classList.toggle("on", x === b));
    load();
  });
}
const INIT = init();

// ---------- trades panel ----------
const money = (v, market = "stocks") => (v === null || v === undefined ? "–" : (v < 0 ? "-" : "") + (market === "crypto"
  ? "$" + Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  : "₹" + Math.abs(v).toLocaleString("en-IN", { maximumFractionDigits: 0 })));
const cls = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
const esc = (x) => String(x).replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
const COLS = ["Symbol", "Account", "Status", "Entry", "Exit", "Avg buy", "Avg sell", "Qty", "P&L", "P&L %", "Days", ""];

// Every account's money: what it started with and what it is worth now (dividends are credited to
// cash by the ledger, outside the per-trade price P&L, so they are shown here).
function renderCapital() {
  const acc = $("fAccount").value;
  const rows = ACCOUNTS.accounts.filter((a) => !acc || a.account === acc);
  $("capital").innerHTML = rows.map((a) => {
    const chg = a.final_capital - a.starting_capital;
    return `<span title="as of ${esc(a.through || "–")} · dividends and other ${money(a.dividends_and_other)}">${esc(a.account)} ${money(a.starting_capital)} → <b class="${cls(chg)}">${money(a.final_capital)}</b></span>`;
  }).join(" · ");
}

async function loadTrades() {
  [TRADES, ACCOUNTS] = await Promise.all([api("/api/charts/trades"), api("/api/charts/accounts")]);
  const accs = ACCOUNTS.accounts.map((a) => a.account), curAcc = $("fAccount").value;
  $("fAccount").innerHTML = '<option value="">All accounts</option>' + accs.map((a) => `<option>${esc(a)}</option>`).join("");
  $("fAccount").value = accs.includes(curAcc) ? curAcc : "";
  const months = [...new Set(TRADES.map((t) => (t.last_date || "").slice(0, 7)).filter(Boolean))].sort().reverse();
  const cur = $("fMonth").value;
  $("fMonth").innerHTML = '<option value="">All months</option>' + months.map((m) => `<option>${m}</option>`).join("");
  $("fMonth").value = months.includes(cur) ? cur : "";
  renderChips();
  renderSide();
  $("tradeCount").textContent = TRADES.length ? `${TRADES.length} paper trades` : "";
  renderTrades();
  placeMarkers();
}

function toast(msg, ms = 6000) {
  const t = $("toast"); t.textContent = msg; t.hidden = false;
  clearTimeout(toast.h); toast.h = setTimeout(() => (t.hidden = true), ms);
}

const CHIP_LIMIT = 40;
function renderChips() {
  const by = new Map();
  for (const t of TRADES) {
    const key = t.ticker || t.symbol, e = by.get(key) || { n: 0, open: false, ok: !!t.ticker, market: t.market, ticker: t.ticker };
    e.n++; e.open = e.open || t.is_open; by.set(key, e);
  }
  const box = $("chips");
  box.hidden = by.size === 0 || by.size > CHIP_LIMIT;   // past that, the side list "Traded (paper)" is the index
  box.innerHTML = '<span class="lbl">Traded:</span>' + [...by].sort((a, b) => a[0].localeCompare(b[0])).map(([k, e]) =>
    `<button data-k="${esc(k)}" class="${e.ok ? (e.open ? "open" : "") : "nodata"} ${P && P.symbol === k ? "on" : ""}" title="${e.ok ? "" : "no price data for this symbol"}${e.open ? " · open position" : ""}">${esc(k)}<small>${e.n}</small></button>`).join("");
  box.querySelectorAll("button").forEach((b) => (b.onclick = async () => {
    const e = by.get(b.dataset.k);
    if (!e.ok) return toast(`No chart data for ${b.dataset.k}`);
    await openSymbol(e.market, e.ticker);
    const last = TRADES.find((t) => t.ticker === e.ticker);
    if (last && P) zoomToTrade(last);
  }));
}

function visibleTrades() {
  const st = $("fStatus").value, mo = $("fMonth").value, only = $("fSymbol").checked, acc = $("fAccount").value;
  const q = $("fText").value.trim().toLowerCase();
  return TRADES.filter((t) => (!q || `${t.symbol} ${t.ticker || ""} ${t.setup}`.toLowerCase().includes(q)) && (!st || (st === "open") === t.is_open) && (!mo || (t.last_date || "").startsWith(mo))
    && (!only || (P && t.ticker === P.symbol)) && (!acc || t.account === acc));
}

function renderTrades() {
  const list = visibleTrades();
  $("tradeEmpty").hidden = TRADES.length > 0;
  $("tradetable").hidden = TRADES.length === 0;
  document.querySelector("#tradetable thead").innerHTML = "<tr>" + COLS.map((c) => `<th>${c}</th>`).join("") + "</tr>";
  document.querySelector("#tradetable tbody").innerHTML = list.map((t) => {
    const pnl = t.is_open ? t.realised_net + t.unrealised : t.realised_net;
    const warn = t.warnings.length ? `<span class="warn" title="${esc(t.warnings.join("\n"))}">⚠ ${t.warnings.length}</span>` : "";
    const sym = t.ticker ? esc(t.symbol) : `<span class="nodata" title="no price data">${esc(t.symbol)} ✕</span>`;
    return `<tr data-id="${esc(t.id)}" class="${t.id === SELECTED ? "sel" : ""}">
      <td>${sym}${t.is_fut ? '<span class="tag">FUT</span>' : ""}${t.direction === "short" ? '<span class="tag">SHORT</span>' : ""}</td>
      <td>${esc(t.setup || "")}</td><td title="${t.exit_reason ? "exit: " + esc(t.exit_reason) : ""}">${t.is_open ? "open" : "closed"}</td>
      <td>${t.entry_date || "–"}</td><td>${t.exit_date || "–"}</td>
      <td>${t.avg_in ? priceText(t.avg_in) : "–"}</td><td>${t.avg_out ? priceText(t.avg_out) : "–"}</td>
      <td>${num(t.qty_in, 6)}</td>
      <td class="${cls(pnl)}" title="gross ${money(t.realised_gross, t.market)}, charges ${money(t.charges, t.market)}${t.is_open ? ", unrealised " + money(t.unrealised, t.market) : ""}">${money(pnl, t.market)}</td>
      <td class="${cls(t.realised_pct)}">${t.realised_pct === null ? "–" : t.realised_pct.toFixed(2) + "%"}</td>
      <td>${t.days_held}</td><td>${warn}</td></tr>`;
  }).join("");
  document.querySelectorAll("#tradetable tbody tr").forEach((tr) => (tr.onclick = () => selectTrade(tr.dataset.id)));
  const done = list.filter((t) => t.qty_out > 0), wins = done.filter((t) => t.realised_net > 0).length;
  const sums = (mk) => { const l = list.filter((t) => t.market === mk); return { n: l.length, re: l.reduce((x, t) => x + t.realised_net, 0), un: l.reduce((x, t) => x + t.unrealised, 0) }; };
  const part = (mk, label) => { const s = sums(mk); return s.n ? `${label} realised <span class="${cls(s.re)}">${money(s.re, mk)}</span> · unrealised <span class="${cls(s.un)}">${money(s.un, mk)}</span>` : ""; };
  $("totals").innerHTML = TRADES.length
    ? `${list.length} trades · ` + part("stocks", "price P&L") + ` · win rate ${done.length ? Math.round((wins / done.length) * 100) + "%" : "–"}`
    : "";
  renderCapital();
}

async function selectTrade(id) {
  const t = TRADES.find((x) => x.id === id);
  if (!t) return;
  SELECTED = id;
  if (t.ticker && (state.symbol !== t.ticker || state.market !== t.market)) {
    await openSymbol(t.market, t.ticker);
    SELECTED = id;
    placeMarkers();
  } else placeMarkers();
  if (t.ticker && P) zoomToTrade(t);
  renderTrades();
  document.querySelector("#tradetable tr.sel")?.scrollIntoView({ block: "nearest" });
  const w = t.warnings.length ? " · ⚠ " + t.warnings.join(" · ") : "";
  $("status").textContent = `trade ${t.id}${w}`;
}

function zoomToTrade(t) {
  const a = barIndexFor(t.first_date), b = barIndexFor(t.last_date);
  if (a < 0) return;
  const hi = b < 0 ? P.time.length - 1 : b, pad = Math.max(20, Math.round((hi - a) * 0.6));
  chart.timeScale().setVisibleLogicalRange({ from: Math.max(-2, a - pad), to: Math.min(P.time.length + 3, hi + pad) });
}

// ---------- print / export (the matplotlib render, with the paper-trade arrows) ----------
function visibleWindow() {
  const r = chart.timeScale().getVisibleLogicalRange(), n = P.time.length;
  return { start: P.time[Math.max(0, Math.ceil(r.from))], end: P.time[Math.min(n - 1, Math.floor(r.to))] };
}
function exportUrl(fmt) {
  const q = new URLSearchParams({ tf: state.tf, fmt, size: "a4", ...visibleWindow() });
  return `/api/charts/export/${encodeURIComponent(state.symbol)}?${q}`;
}
const xv = (name) => document.querySelector(`input[name="${name}"]:checked`).value;
let xCandidates = [];
function xBuildCandidates() {
  const seen = new Map();
  const add = (symbol, extra = {}) => seen.set(symbol, { ...(seen.get(symbol) || {}), symbol, ...extra });
  for (const t of TRADES) if (t.ticker) add(t.ticker, { traded: true, open: (seen.get(t.ticker)?.open) || t.is_open });
  for (const items of Object.values(WL.lists)) for (const it of items) add(it.symbol, { watch: true });
  if (P) add(P.symbol);
  xCandidates = [...seen.values()].sort((a, b) => a.symbol.localeCompare(b.symbol));
}
function xRenderList() {
  const f = $("xFilter").value.trim().toUpperCase();
  $("xList").innerHTML = xCandidates.filter((c) => !f || c.symbol.includes(f)).map((c) =>
    `<label><input type="checkbox" data-k="${esc(c.symbol)}" ${c.checked ? "checked" : ""}> ${esc(c.symbol)}${c.open ? " ●" : ""}</label>`).join("")
    || '<span style="color:#888">No shares yet: they appear after the paper accounts trade, or add shares to a list (☆).</span>';
  $("xList").querySelectorAll("input").forEach((el) => (el.onchange = () => { xCandidates.find((c) => c.symbol === el.dataset.k).checked = el.checked; xCount(); }));
  xCount();
}
const xCount = () => ($("xCount").textContent = `${xCandidates.filter((c) => c.checked).length} selected`);
function xPreset(p) {
  const listKeys = new Set(currentItems().map((i) => i.symbol));
  const f = $("xFilter").value.trim().toUpperCase();
  for (const c of xCandidates) {
    const shown = !f || c.symbol.includes(f);
    if (p === "none") c.checked = false;
    else if (p === "all") c.checked = shown;
    else c.checked = p === "traded" ? !!c.traded : p === "open" ? !!c.open : listKeys.has(c.symbol);
  }
  xRenderList();
}
function xSync() {
  $("xMany").hidden = xv("xwhat") !== "many";
  $("xCombineRow").style.display = xv("xfmt") === "pdf" ? "" : "none";
  $("xMonthsWrap").style.display = $("xWindow").value === "trade" ? "" : "none";
}
function openExport() {
  if (!P) return;
  $("xCur").textContent = P.symbol;
  document.querySelector(`input[name="xtf"][value="${state.tf}"]`).checked = true;
  xBuildCandidates();
  if (!xCandidates.some((c) => c.checked)) xCandidates.forEach((c) => (c.checked = P && c.symbol === P.symbol));
  xRenderList(); xSync();
  $("xMsg").textContent = "";
  $("exportOverlay").hidden = false;
}
function saveBlob(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}
async function runExport() {
  const fmt = xv("xfmt"), size = xv("xsize"), tf = xv("xtf"), many = xv("xwhat") === "many", save = xv("xout") === "save";
  const btn = $("xGo"); btn.disabled = true; $("xMsg").textContent = "exporting… (a few seconds per 10 charts)";
  try {
    let r, name;
    if (!many) {
      if (save) throw new Error("Saving to the folder is for several shares: choose “Several shares”, or use Download.");
      const q = new URLSearchParams({ tf, fmt, size, download: "true" });
      if (tf === state.tf) { const w = visibleWindow(); q.set("start", w.start); q.set("end", w.end); }
      r = await send(`/api/charts/export/${encodeURIComponent(state.symbol)}?${q}`);
      name = `${state.symbol}_chart.${fmt}`;
    } else {
      const symbols = xCandidates.filter((c) => c.checked).map((c) => c.symbol);
      if (!symbols.length) throw new Error("Tick at least one share.");
      r = await send("/api/charts/export/bulk" + (save ? "?save=true" : ""), { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ symbols, tf, fmt, size, window: $("xWindow").value, months_before: +$("xMonths").value || 9,
          combine_pdf: $("xCombine").checked && fmt === "pdf" }) });
    }
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    if (save) {
      const rep = await r.json();
      $("xMsg").textContent = `Saved ${rep.files.length} file(s) to ${rep.folder}` + (rep.failed.length ? ` · failed: ${rep.failed.map((f) => f.symbol).join(", ")}` : "");
    } else {
      const cd = r.headers.get("Content-Disposition") || "", fromHeader = /filename="([^"]+)"/.exec(cd);
      saveBlob(await r.blob(), fromHeader ? fromHeader[1] : name);
      let note = "Downloaded.";
      try { const rep = JSON.parse(r.headers.get("X-Export-Report") || "{}"); if (rep.saved) note = `Downloaded ${rep.saved} chart(s)` + (rep.failed?.length ? ` · failed: ${rep.failed.map((f) => f.symbol).join(", ")}` : ""); } catch (e) { /* optional header */ }
      $("xMsg").textContent = note;
    }
  } catch (e) { $("xMsg").textContent = "Export failed: " + (e.message || e); }
  btn.disabled = false;
}
function initExport() {
  $("printBtn").onclick = () => { if (P && !window.open(exportUrl("pdf"), "_blank")) location.href = exportUrl("pdf"); };
  $("exportBtn").onclick = openExport;
  $("xClose").onclick = () => ($("exportOverlay").hidden = true);
  $("exportOverlay").onclick = (e) => { if (e.target.id === "exportOverlay") $("exportOverlay").hidden = true; };
  document.querySelectorAll('#exportDlg input[type=radio]').forEach((r) => (r.onchange = xSync));
  $("xWindow").onchange = xSync;
  $("xFilter").oninput = xRenderList;
  document.querySelectorAll("#exportDlg [data-pre]").forEach((b) => (b.onclick = () => xPreset(b.dataset.pre)));
  $("xGo").onclick = runExport;
}

function initTrades() {
  initExport();
  ["fStatus", "fMonth", "fSymbol"].forEach((id) => ($(id).onchange = renderTrades));
  $("fAccount").onchange = () => { renderTrades(); placeMarkers(); };
  $("fText").oninput = renderTrades;
  // The trades panel starts closed, so the chart has the height; a trade link opens it.
  const showPanel = (on) => { $("panel").classList.toggle("collapsed", !on); $("panelToggle").textContent = on ? "▾" : "▸"; };
  $("panelToggle").onclick = () => showPanel($("panel").classList.contains("collapsed"));
  Promise.all([INIT, loadTrades()]).then(() => {
    const id = new URLSearchParams(location.search).get("trade");   // deep link: ?trade=<id>
    if (id) { showPanel(true); selectTrade(id); }
  }).catch((e) => toast("Could not load the chart page: " + (e.message || e), 12000));
}
initTrades();
