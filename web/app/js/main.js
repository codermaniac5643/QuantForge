// web/app/js/main.js — the app shell: routes, explorer, tabs, bottom dock and the agent panel.
import { get, post, signOut, h, clear, day, ago, toast, inr } from "./core.js";
import { PAGES } from "./pages.js";

const $ = (id) => document.getElementById(id);
const TABS_KEY = "qf.tabs";
let tabs = JSON.parse(sessionStorage.getItem(TABS_KEY) || "[]");
let dock = "audit";
let renderSeq = 0;
export const cache = {};               // last lists fetched, shared by the explorer and the pages

// ── routes ────────────────────────────────────────────────────────────────
// "#/papers/<id>" → { name: "paper", args: [id] }
const ROUTES = [
  [/^\/?$/, "pipeline"], [/^\/papers$/, "papers"], [/^\/papers\/([\w-]+)$/, "paper"],
  [/^\/specs\/([\w-]+)$/, "spec"], [/^\/backtests$/, "backtests"], [/^\/backtests\/([\w.-]+)$/, "backtest"],
  [/^\/contracts\/([\w.-]+)$/, "contract"], [/^\/strategies$/, "strategies"], [/^\/strategies\/([\w.-]+)(?:\?.*)?$/, "strategy"], [/^\/accounts$/, "accounts"], [/^\/accounts\/([a-z0-9_]+)$/, "account"],
  [/^\/reviews$/, "reviews"], [/^\/audit$/, "audit"], [/^\/system$/, "system"],
];
const SECTION = { pipeline: "pipeline", papers: "papers", paper: "papers", spec: "papers", backtests: "backtests",
  backtest: "backtests", contract: "strategies", strategies: "strategies", strategy: "strategies", accounts: "accounts", account: "accounts", reviews: "reviews",
  audit: "audit", system: "system" };

function parse(hash) {
  const full = decodeURIComponent((hash || "#/").replace(/^#/, "")) || "/";
  const path = full.split("?")[0] || "/";
  for (const [re, name] of ROUTES) {
    const m = path.match(re);
    if (m) return { name, args: m.slice(1), path: full };
  }
  return { name: "pipeline", args: [], path: "/" };
}

export function go(path) { location.hash = "#" + path; }
export function refresh() { render(); }

async function render() {
  const seq = ++renderSeq;
  const route = parse(location.hash);
  document.querySelectorAll("#sections a[data-section]").forEach((a) =>
    a.classList.toggle("on", a.dataset.section === SECTION[route.name]));
  const page = $("page");
  clear(page, h("p.muted", "Loading…"));
  let title = route.name;
  try {
    const out = h("div.page-inner");
    title = (await PAGES[route.name](out, ...route.args)) || title;
    if (seq !== renderSeq) return;                 // a newer page was opened meanwhile
    page.replaceChildren(...out.childNodes);
  } catch (error) {
    if (seq !== renderSeq) return;
    clear(page, h("section.panel", h("h3.bad", "This page could not load"), h("p", error.message),
      h("button.btn.small", { type: "button", onclick: render }, "Try again")));
  }
  openTab(route.path, title);
  markExplorer(route.path);
  page.scrollTop = 0;
}

// ── tabs ──────────────────────────────────────────────────────────────────
function openTab(path, title) {
  const base = (x) => x.split("?")[0];
  const found = tabs.find((t) => base(t.path) === base(path));       // a page's tab follows its ?run= choice
  if (found) Object.assign(found, { title, path });
  else tabs.push({ path, title });
  if (tabs.length > 8) tabs = tabs.filter((t) => t.path === path || t.path === "/").slice(-8);
  sessionStorage.setItem(TABS_KEY, JSON.stringify(tabs));
  drawTabs(path);
}
let movingTab = null;
function saveTabs() { sessionStorage.setItem(TABS_KEY, JSON.stringify(tabs)); }
function tabDrag(t, current) {
  const side = (e, el) => (e.clientX - el.getBoundingClientRect().left < el.offsetWidth / 2 ? "before" : "after");
  const unmark = () => document.querySelectorAll(".tab").forEach((x) => x.classList.remove("drop-before", "drop-after"));
  return {
    draggable: true,
    ondragstart: (e) => { movingTab = t.path; e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", t.path); e.currentTarget.classList.add("moving"); },
    ondragend: (e) => { movingTab = null; e.currentTarget.classList.remove("moving"); unmark(); },
    ondragover: (e) => {
      if (!movingTab || movingTab === t.path) return;
      e.preventDefault();
      unmark();
      e.currentTarget.classList.add(`drop-${side(e, e.currentTarget)}`);
    },
    ondragleave: (e) => e.currentTarget.classList.remove("drop-before", "drop-after"),
    ondrop: (e) => {
      e.preventDefault();
      if (!movingTab || movingTab === t.path) return;
      const moved = tabs.find((x) => x.path === movingTab);
      tabs = tabs.filter((x) => x.path !== movingTab);
      const at = tabs.findIndex((x) => x.path === t.path) + (side(e, e.currentTarget) === "after" ? 1 : 0);
      tabs.splice(at, 0, moved);
      saveTabs();
      drawTabs(current);
    },
  };
}
function drawTabs(current) {
  clear($("tabs"), tabs.map((t) => h("a.tab", { href: "#" + t.path, class: t.path === current ? "on" : "", ...tabDrag(t, current) },
    t.title,
    t.path === "/" ? null : h("button", { type: "button", title: "Close", onclick: (e) => {
      e.preventDefault();
      tabs = tabs.filter((x) => x.path !== t.path);
      saveTabs();
      if (t.path === current) go(tabs.length ? tabs[tabs.length - 1].path : "/"); else drawTabs(current);
    } }, "×"))));
}

// ── explorer ──────────────────────────────────────────────────────────────
const collapsed = new Set(JSON.parse(localStorage.getItem("qf.collapsed") || "[]"));
function group(key, label, items) {
  const open = !collapsed.has(key);
  return [h("div.group", { onclick: () => {
    open ? collapsed.add(key) : collapsed.delete(key);
    localStorage.setItem("qf.collapsed", JSON.stringify([...collapsed]));
    drawExplorer();
  } }, `${open ? "▾" : "▸"} ${label}`), open ? items : null];
}
function drawExplorer() {
  const papers = cache.papers || [], strategies = cache.strategies || [], runs = cache.backtests || [];
  const accounts = cache.overview?.accounts || [];
  clear($("explorer"), h("div.head", "EXPLORER"),
    group("papers", `Papers · ${papers.length}`, [
      papers.slice(0, 12).map((p) => h("a", { href: `#/papers/${p.id}`, title: p.title }, p.title)),
      papers.length > 12 ? h("a", { href: "#/papers" }, `all ${papers.length} papers…`) : null]),
    group("strategies", `Strategies · ${strategies.length}`, strategies.map((x) => [
      h("a", { href: `#/strategies/${x.id}`, title: x.title }, x.title),
      h("a.leaf", { href: x.kind === "contract" ? `#/contracts/${x.id}` : `#/strategies/${x.id}`, title: x.file }, x.file.split("/").pop()),
      x.runs.slice(0, 2).map((r) => h("a.leaf", { href: `#/backtests/${r.id}`, title: r.id, class: "run" }, `bt ${r.id.slice(-12)}`))])),
    group("backtests", `Backtests · ${runs.length}`, [
      runs.slice(0, 10).map((r) => h("a.leaf", { href: `#/backtests/${r.id}`, title: r.id }, r.id)),
      runs.length > 10 ? h("a", { href: "#/backtests" }, `all ${runs.length} runs…`) : null]),
    group("accounts", "Paper accounts",
      accounts.map((a) => h("a", { href: `#/accounts/${a.account}` }, a.account, a.frozen ? " ❄" : ""))));
  markExplorer(parse(location.hash).path);
}
function markExplorer(path) {
  document.querySelectorAll("#explorer a").forEach((a) => a.classList.toggle("on", a.getAttribute("href") === "#" + path));
}

export async function loadLists() {
  const [overview, papers, contracts, backtests, strategies] = await Promise.allSettled(
    [get("/api/overview"), get("/api/papers"), get("/api/contracts"), get("/api/backtests"), get("/api/strategies")]);
  if (overview.status === "fulfilled") cache.overview = overview.value;
  if (papers.status === "fulfilled") cache.papers = papers.value;
  if (contracts.status === "fulfilled") cache.contracts = contracts.value;
  if (backtests.status === "fulfilled") cache.backtests = backtests.value;
  if (strategies.status === "fulfilled") cache.strategies = strategies.value;
  drawExplorer();
  const waiting = cache.overview?.reviews_waiting?.length || 0;
  $("reviewCount").hidden = !waiting;
  $("reviewCount").textContent = waiting;
  drawAgentCards();
}

// ── bottom dock ───────────────────────────────────────────────────────────
async function drawDock() {
  const body = $("dockBody");
  try {
    if (dock === "audit") {
      const a = await get("/api/audit?limit=40");
      clear(body, a.agent.length ? a.agent.map((r) => h("div.line", h("span.d", r.at.slice(0, 16).replace("T", " ")),
        `  ${r.actor} (${r.role})  `, h("span", { class: r.decision === "deny" ? "bad" : r.decision === "allow" ? "good" : "warn" },
          r.decision), `  ${r.tool}${r.account ? " · " + r.account : ""}  → ${r.outcome}`))
        : h("div.d", "No agent actions recorded yet."));
    } else if (dock === "console") {
      const jobs = await get("/api/jobs");
      clear(body, jobs.length ? jobs.map((j) => h("div.line", h("span.d", (j.started_at || j.created_at).slice(11, 19)),
        `  ${j.label}  `, h("span", { class: j.state === "done" ? "good" : j.state === "failed" ? "bad" : "warn" }, j.state),
        j.exit_code !== null ? `  exit ${j.exit_code}` : "", `  by ${j.by}`))
        : h("div.d", "No jobs started from this page since the server started."));
    } else {
      const accounts = cache.overview?.accounts || [];
      const lines = [];
      for (const a of accounts) for (const f of a.fills_on_last_day || [])
        lines.push(h("div.line", h("span.d", a.as_of), `  ${a.account}  `,
          h("span", { class: f.units > 0 ? "good" : "bad" }, f.units > 0 ? "BUY " : "SELL"),
          `  ${f.asset}  ${Math.abs(f.units)} @ ${inr(f.price)}  ${f.reason || ""}`));
      clear(body, lines.length ? lines : h("div.d", "No fills on the last recorded day of any account."));
    }
  } catch (error) {
    clear(body, h("div.bad", error.message));
  }
}

// ── agent panel ───────────────────────────────────────────────────────────
const chat = [];
let note = null, approvals = [];
function drawAgentCards() {
  const reviews = cache.overview?.reviews_waiting || [];
  const body = $("agentBody");
  clear(body,
    note?.text ? h("div", h("div.note-title", `Daily note · ${day(note.day)}`), h("div.bubble-agent", note.text))
      : h("div.muted", "No daily note yet."),
    reviews.map((r) => h("div.callout",
      h("b", `Review list · ${r.account}`),
      h("div.small", `${r.orders} orders decided ${day(r.decided)} wait for you. They fill at the next open only after you approve.`),
      h("div.row", h("a.btn.primary", { href: "#/reviews", role: "button" }, "Open list"),
        h("a.btn", { href: `#/accounts/${r.account}`, role: "button" }, "Account")))),
    approvals.map((a) => h("div.callout.warn",
      h("b", `Agent asks: ${a.tool}${a.account ? " · " + a.account : ""}`),
      h("div.small", a.reason || ""),
      h("div.small.muted", `expires ${ago(a.expires_at).replace(" ago", "")}`),
      h("div.row", h("a.btn.small", { href: "#/reviews", role: "button" }, "Decide")))),
    chat.map((m) => (m.me ? h("div.bubble-me", m.text)
      : h("div", h("div.bubble-agent", { class: m.bad ? "bad" : "" }, m.text),
        m.calls?.length ? h("div.small.muted", m.calls.map((c) => `${c.decision} → ${c.outcome}`).join(" · ")) : null))));
  body.scrollTop = chat.length ? body.scrollHeight : 0;
}
async function loadAgent() {
  const [n, a, s] = await Promise.allSettled([get("/api/agent/note"), get("/api/agent/approvals"), get("/api/agent/spend")]);
  if (n.status === "fulfilled") note = n.value;
  if (a.status === "fulfilled") approvals = a.value;
  if (s.status === "fulfilled") {
    const v = s.value;
    $("spend").textContent = v.enabled ? `· $${v.spent_usd.toFixed(3)} of $${v.limit_usd.toFixed(2)} today` : "· model off";
  }
  drawAgentCards();
}
$("askForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = $("askInput");
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  input.disabled = true;
  chat.push({ me: true, text }, { text: "…" });
  drawAgentCards();
  try {
    const turn = await post("/api/agent/chat", { message: text });
    chat[chat.length - 1] = { text: turn.reply, calls: turn.calls };
  } catch (error) {
    chat[chat.length - 1] = { text: error.message, bad: true };
  }
  input.disabled = false;
  input.focus();
  drawAgentCards();
  loadAgent();
});

// ── feed and user ─────────────────────────────────────────────────────────
async function loadStatus() {
  try {
    const s = await get("/api/system");
    const age = s.live_newest ? (Date.now() - new Date(s.live_newest)) / 1000 : null;
    const live = age !== null && age < (s.feed_stale_after_seconds || 120);
    clear($("feed"), h("span.dot", { class: live ? "good" : age === null ? "" : "warn" }),
      live ? "Upstox feed live" : age === null ? "no live prices" : `last price ${ago(s.live_newest)}`);
  } catch { clear($("feed"), h("span.dot.bad"), "status unknown"); }
}

// ── resizable panels (sizes kept in this browser) ────────────────────────
const LAYOUT_KEY = "qf.layout";
const SIZES = {   // css variable, smallest, largest (px; dock largest is a share of the window)
  splitLeft: { v: "--explorer-w", min: 140, max: () => 520, read: (e, box) => e.clientX - box.left },
  splitRight: { v: "--agent-w", min: 240, max: () => 720, read: (e, box) => box.right - e.clientX },
  splitDock: { v: "--dock-h", min: 50, max: () => window.innerHeight * 0.6,
               read: (e) => $("dock").getBoundingClientRect().bottom - e.clientY - 34 },
};
const layout = JSON.parse(localStorage.getItem(LAYOUT_KEY) || "{}");
function applyLayout() {
  for (const { v } of Object.values(SIZES)) {
    if (layout[v]) document.documentElement.style.setProperty(v, `${layout[v]}px`);
    else document.documentElement.style.removeProperty(v);
  }
}
for (const [id, size] of Object.entries(SIZES)) {
  const bar = $(id);
  bar.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    bar.setPointerCapture(e.pointerId);
    bar.classList.add("dragging");
    document.body.classList.add("resizing");
    const box = document.querySelector(".body").getBoundingClientRect();
    const move = (ev) => {
      layout[size.v] = Math.round(Math.max(size.min, Math.min(size.max(), size.read(ev, box))));
      applyLayout();
    };
    const stop = () => {
      bar.classList.remove("dragging");
      document.body.classList.remove("resizing");
      bar.removeEventListener("pointermove", move);
      localStorage.setItem(LAYOUT_KEY, JSON.stringify(layout));
    };
    bar.addEventListener("pointermove", move);
    bar.addEventListener("pointerup", stop, { once: true });
    bar.addEventListener("pointercancel", stop, { once: true });
  });
  bar.addEventListener("dblclick", () => {
    delete layout[size.v];
    localStorage.setItem(LAYOUT_KEY, JSON.stringify(layout));
    applyLayout();
  });
}
applyLayout();

// ── start ─────────────────────────────────────────────────────────────────
$("signOut").addEventListener("click", signOut);
$("dockTabs").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.id === "dockToggle") {
    $("dock").classList.toggle("closed");
    b.textContent = $("dock").classList.contains("closed") ? "▴" : "▾";
    return;
  }
  dock = b.dataset.dock;
  document.querySelectorAll("#dockTabs button[data-dock]").forEach((x) => x.classList.toggle("on", x === b));
  drawDock();
});
window.addEventListener("hashchange", render);

get("/api/auth/me").then((u) => { $("who").textContent = u.username; }).catch(() => {});
loadLists().then(render);
loadAgent();
loadStatus();
drawDock();
setInterval(() => { loadLists(); loadStatus(); drawDock(); }, 30_000);
setInterval(loadAgent, 120_000);
