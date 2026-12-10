// web/app/js/core.js — requests, formatting and DOM helpers shared by every page.
// Data from the server is only ever put on the page as text (textContent), never as HTML.

function csrfToken() {
  const m = document.cookie.match(/(?:^|;\s*)qf_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

export async function send(path, opts = {}) {
  const method = (opts.method || "GET").toUpperCase();
  const headers = { ...(opts.headers || {}) };
  if (!["GET", "HEAD"].includes(method)) headers["X-CSRF-Token"] = csrfToken();
  const r = await fetch(path, { ...opts, method, headers, credentials: "same-origin" });
  if (r.status === 401) {
    location.href = "/signin/?next=" + encodeURIComponent(location.pathname + location.hash);
    throw new Error("signed out");
  }
  return r;
}

async function detail(r) {
  const body = await r.json().catch(() => ({}));
  return typeof body.detail === "string" ? body.detail : (r.statusText || `error ${r.status}`);
}

export async function get(path) {
  const r = await send(path);
  if (!r.ok) throw new Error(await detail(r));
  return r.json();
}

export async function getText(path) {
  const r = await send(path);
  if (!r.ok) throw new Error(await detail(r));
  return r.text();
}

export async function post(path, body = {}, raw = false) {
  const r = await send(path, raw ? { method: "POST", body, headers: { "Content-Type": "application/pdf" } }
                                 : { method: "POST", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } });
  if (!r.ok) throw new Error(await detail(r));
  return r.json();
}

export async function signOut() {
  await send("/api/auth/logout", { method: "POST" }).catch(() => {});
  location.href = "/signin/";
}

// ── formatting ────────────────────────────────────────────────────────────
const RUPEES = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const NUM = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });

export const inr = (v) => (v === null || v === undefined || Number.isNaN(+v) ? "—" : RUPEES.format(+v));
export const num = (v) => (v === null || v === undefined ? "—" : NUM.format(+v));
export const pct = (v, sign = true) =>
  v === null || v === undefined ? "—" : `${sign && v > 0 ? "+" : ""}${(+v).toFixed(2)}%`;
export const tone = (v) => (v > 0 ? "good" : v < 0 ? "bad" : "");
export function day(iso) {
  if (!iso) return "—";
  const d = new Date(iso.length === 10 ? iso + "T00:00:00" : iso);
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}
export function when(iso) {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}
export function ago(iso) {
  if (!iso) return "never";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 90) return `${Math.max(0, Math.round(s))} s ago`;
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 172800) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}

// ── DOM ───────────────────────────────────────────────────────────────────
// h("div.card.wide", {onclick}, "text", child, [more children])
export function h(tag, props, ...kids) {
  const [name, ...classes] = tag.split(".");
  const el = document.createElement(name || "div");
  if (classes.length) el.className = classes.join(" ");
  if (props && (typeof props !== "object" || props instanceof Node || Array.isArray(props))) {
    kids.unshift(props);
    props = null;
  }
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className += (el.className ? " " : "") + v;
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (k in el && k !== "list" && k !== "form") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  append(el, kids);
  return el;
}
function append(el, kids) {
  for (const k of kids.flat(Infinity)) {
    if (k === null || k === undefined || k === false) continue;
    el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
}
export const clear = (el, ...kids) => { el.replaceChildren(); append(el, kids); return el; };

export function table(columns, rows, empty = "Nothing here yet.") {
  // columns: [{label, cell: row => node|text, cls}]
  if (!rows.length) return h("p.muted", empty);
  return h("div.tablewrap", h("table",
    h("thead", h("tr", columns.map((c) => h("th", { class: c.cls || "" }, c.label)))),
    h("tbody", rows.map((r) => h("tr", columns.map((c) => h("td", { class: c.cls || "" }, c.cell(r))))))));
}

export function stat(value, label, cls = "") {
  return h("div.stat", h("div.stat-value", { class: cls }, value), h("div.stat-label", label));
}

export function card(title, ...kids) {
  return h("section.panel", title ? h("h2", title) : null, ...kids);
}

export function badge(text, cls = "") {
  return h("span.badge", { class: cls }, text);
}

export function toast(message, bad = false) {
  const el = h("div.toast", { class: bad ? "bad" : "" }, message);
  document.body.append(el);
  setTimeout(() => el.remove(), bad ? 7000 : 3500);
}

// A dialog that asks for a reason or a confirmation. Resolves to the text (or true) or null.
export function ask({ title, body, label, placeholder = "", confirm = "Confirm", danger = false,
                      required = true, check = null }) {
  return new Promise((resolve) => {
    const input = label ? h("textarea", { rows: 3, placeholder, maxLength: 2000 }) : null;
    const tick = check ? h("input", { type: "checkbox" }) : null;
    const error = h("p.bad.small");
    const dialog = h("dialog.dialog",
      h("h2", title),
      body ? h("div.dialog-body", body) : null,
      input ? h("label.field", label, input) : null,
      tick ? h("label.check", tick, check) : null,
      error,
      h("div.row.end",
        h("button.btn.ghost", { type: "button", onclick: () => done(null) }, "Cancel"),
        h("button.btn", { type: "button", class: danger ? "danger" : "primary", onclick: () => {
          const text = input ? input.value.trim() : true;
          if (input && required && !text) { error.textContent = "This needs an answer."; return; }
          if (tick && !tick.checked) { error.textContent = "Tick the box to go on."; return; }
          done(text);
        } }, confirm)));
    function done(value) { dialog.close(); dialog.remove(); resolve(value); }
    dialog.addEventListener("cancel", (e) => { e.preventDefault(); done(null); });
    document.body.append(dialog);
    dialog.showModal();
    (input || dialog.querySelector("button.primary, button.danger"))?.focus();
  });
}

// ── a small SVG line chart (equity against the benchmark) ────────────────
const SVG = "http://www.w3.org/2000/svg";
function s(tag, attrs = {}) {
  const el = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
}

export function lineChart(dates, series, { height = 220, money = true } = {}) {
  // series: [{name, values, cls}]
  const wrap = h("div.chart");
  const usable = series.filter((x) => x.values && x.values.some((v) => v !== null));
  if (dates.length < 2 || !usable.length) return h("p.muted", "Not enough days recorded to draw a chart yet.");
  const W = 800, H = height, L = 8, R = 92, T = 10, B = 22;
  const all = usable.flatMap((x) => x.values.filter((v) => v !== null));
  let lo = Math.min(...all), hi = Math.max(...all);
  if (lo === hi) { lo -= 1; hi += 1; }
  const pad = (hi - lo) * 0.06; lo -= pad; hi += pad;
  const X = (i) => L + (i / (dates.length - 1)) * (W - L - R);
  const Y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", role: "img" });
  for (let k = 0; k <= 4; k++) {
    const v = lo + ((hi - lo) * k) / 4;
    svg.append(s("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: "grid" }));
    const t = s("text", { x: W - R + 6, y: Y(v) + 4, class: "axis" });
    t.textContent = money ? inr(v) : num(v);
    svg.append(t);
  }
  [0, Math.floor((dates.length - 1) / 2), dates.length - 1].forEach((i, n) => {
    const t = s("text", { x: X(i), y: H - 6, class: "axis", "text-anchor": ["start", "middle", "end"][n] });
    t.textContent = day(dates[i]);
    svg.append(t);
  });
  for (const x of usable) {
    let d = "", pen = false;
    x.values.forEach((v, i) => {
      if (v === null) { pen = false; return; }
      d += `${pen ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`;
      pen = true;
    });
    svg.append(s("path", { d, class: `line ${x.cls || ""}` }));
  }
  const tip = h("div.chart-tip");
  const cursor = s("line", { y1: T, y2: H - B, class: "cursor" });
  svg.append(cursor);
  svg.addEventListener("mousemove", (e) => {
    const box = svg.getBoundingClientRect();
    const fx = ((e.clientX - box.left) / box.width) * W;
    const i = Math.max(0, Math.min(dates.length - 1, Math.round(((fx - L) / (W - L - R)) * (dates.length - 1))));
    cursor.setAttribute("x1", X(i)); cursor.setAttribute("x2", X(i));
    clear(tip, h("b", day(dates[i])), usable.map((x) => h("span", { class: x.cls }, `${x.name} ${money ? inr(x.values[i]) : num(x.values[i])}`)));
    tip.style.display = "flex";
  });
  svg.addEventListener("mouseleave", () => { tip.style.display = "none"; });
  wrap.append(h("div.legend", usable.map((x) => h("span", { class: x.cls }, x.name))), svg, tip);
  return wrap;
}
