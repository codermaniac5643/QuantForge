// web/app/js/pages.js — one function per page. Each fills `el` and returns the tab title.
import { get, getText, post, h, clear, inr, num, pct, tone, day, when, ago, table, stat, card, badge,
         toast, ask, lineChart } from "./core.js";
import { cache, go, refresh, loadLists } from "./main.js";

const chartLink = (symbol) => h("a", { href: `/charts/?symbol=${encodeURIComponent(symbol)}`, target: "_blank",
  rel: "noopener" }, symbol);
const STEP_TONE = { approved: "good", rejected: "bad", "under review": "warn", extracted: "accent" };

// ── Pipeline (home) ───────────────────────────────────────────────────────
async function pipeline(el) {
  await loadLists();
  const o = cache.overview || { accounts: [] };
  const papers = cache.papers || [], contracts = cache.contracts || [], runs = cache.backtests || [];
  const withSpecs = papers.filter((p) => p.specs.length);
  const ordersWaiting = o.reviews_waiting.reduce((n, r) => n + r.orders, 0);

  el.append(h("div.spread", h("h1", "Research pipeline"),
    h("span.small.muted", "Next review list on ", h("b", { class: "" }, o.next_review ? day(o.next_review) : "—"),
      " · prices to ", h("b", o.data_through ? day(o.data_through) : "—"))));

  el.append(h("section.grid4",
    h("div.column", h("div.column-head", h("span", "PAPER → SPEC"), h("b", withSpecs.length)),
      withSpecs.slice(0, 7).map((p) => {
        const spec = p.specs[p.specs.length - 1];
        return h("a.tile", { href: `#/papers/${p.id}` }, h("div.t", p.title),
          h("div.s", { class: STEP_TONE[p.step] || "" }, `● spec v${spec.version} ${p.step}`));
      }),
      papers.length > withSpecs.length ? h("a.tile.dashed", { href: "#/papers" },
        h("div.s", `${papers.length - withSpecs.length} more papers without a spec yet`)) : null),
    h("div.column", h("div.column-head", h("span", "CONTRACT"), h("b", contracts.length)),
      contracts.slice(0, 8).map((c) => h("a.tile.mono", { href: `#/contracts/${c.name}` }, h("div.m", { class: "" }, c.name)))),
    h("div.column", h("div.column-head", h("span", "BACKTEST"), h("b", runs.length)),
      runs.slice(0, 6).map((r) => h("a.tile", { href: `#/backtests/${r.id}` }, h("div.t.mono", r.id),
        h("div.m", `${r.case} · ${inr(r.starting_capital)} → `, h("span", { class: tone(r.final_capital - r.starting_capital) }, inr(r.final_capital)),
          ` · CAGR ${pct(r.cagr_pct, false)}`)))),
    h("div.column", h("div.column-head", h("span", "PAPER TRADING"), h("b", o.accounts.length)),
      o.accounts.map((a) => h("a.tile", { href: `#/accounts/${a.account}`, class: a.exam_day !== undefined ? "exam" : "" },
        a.exam_day !== undefined ? h("div.small.mono", { class: "" }, `EXAM DAY ${a.exam_day}`) : null,
        h("div.t", a.account, a.frozen ? "  ❄ frozen" : ""),
        h("div.m", `${inr(a.starting_capital)} → ${inr(a.value)}`,
          a.return_since_start_pct !== undefined ? h("span", { class: tone(a.return_since_start_pct) }, `  ${pct(a.return_since_start_pct)}`) : null,
          a.holdings === 0 ? " · all cash" : a.holdings ? ` · ${a.holdings} held` : ""))))));

  el.append(h("section.stats",
    stat(inr(o.money), `paper money across ${o.accounts.length} accounts`),
    stat(String(ordersWaiting), "orders waiting for you", ordersWaiting ? "warn" : ""),
    stat(String(o.alerts), "alerts breached", o.alerts ? "bad" : ""),
    stat(o.data_age_days === null ? "—" : `${o.data_age_days} day${o.data_age_days === 1 ? "" : "s"}`, "data age (trading days missing)")));

  const attention = [];
  for (const r of o.reviews_waiting) attention.push(["warn", h("span", `${r.account}: ${r.orders} orders decided ${day(r.decided)} wait for your decision. `, h("a", { href: "#/reviews" }, "Open the list"))]);
  if (o.approvals_waiting) attention.push(["warn", h("span", `The agent asks for ${o.approvals_waiting} approval(s). `, h("a", { href: "#/reviews" }, "Decide"))]);
  for (const a of o.frozen) attention.push(["bad", h("span", `${a} is frozen. `, h("a", { href: `#/accounts/${a}` }, "Open"))]);
  for (const a of o.accounts) for (const b of a.alerts_breached || [])
    attention.push(["bad", `${a.account}: ${b.alert} is ${b.value} (limit ${b.limit})`]);
  const underReview = papers.filter((p) => p.step === "under review" || p.step === "extracted");
  if (underReview.length) attention.push(["accent", h("span", `${underReview.length} spec(s) wait for your review. `, h("a", { href: "#/papers" }, "Papers"))]);
  el.append(card("Needs attention", attention.length
    ? h("ul.attention", attention.map(([t, text]) => h("li", badge(t === "accent" ? "review" : t === "bad" ? "alert" : "waiting", t), text)))
    : h("p.muted", "Nothing needs you right now.")));

  // all accounts' value over time, on one chart
  const details = await Promise.all(o.accounts.map((a) => get(`/api/accounts/${a.account}?fills=1`).catch(() => null)));
  const curves = details.filter(Boolean).map((d) => ({ name: d.facts.account, curve: d.curve }));
  if (curves.length) {
    const dates = [...new Set(curves.flatMap((c) => c.curve.dates))].sort();
    const series = curves.map((c, i) => {
      const at = Object.fromEntries(c.curve.dates.map((d, k) => [d, c.curve.equity[k]]));
      return { name: c.name, values: dates.map((d) => at[d] ?? null), cls: ["", "s2", "s3", "s4"][i % 4] };
    });
    const bench = curves.find((c) => c.curve.benchmark.length)?.curve;
    if (bench) {
      const at = Object.fromEntries(bench.dates.map((d, k) => [d, bench.benchmark[k]]));
      series.push({ name: `${bench.benchmark_name} (same start)`, values: dates.map((d) => at[d] ?? null), cls: "bench" });
    }
    el.append(card("Paper accounts against Nifty 200", lineChart(dates, series)));
  }
  return "Pipeline";
}

// ── Papers ────────────────────────────────────────────────────────────────
async function papers(el) {
  await loadLists();
  const list = cache.papers || [];
  const arxiv = h("input", { type: "text", placeholder: "arXiv id or link, e.g. 2412.14361", required: true });
  const file = h("input", { type: "file", accept: "application/pdf,.pdf", required: true });
  const title = h("input", { type: "text", placeholder: "Title as printed on the paper", minLength: 3, maxLength: 500, required: true });
  const abstract = h("textarea", { rows: 3, placeholder: "Abstract (optional, helps the screener)", maxLength: 5000 });
  const source = h("input", { type: "text", value: "user_supplied", maxLength: 40, pattern: "[a-z0-9_]{2,40}" });
  const link = h("input", { type: "url", placeholder: "https://… (optional)", maxLength: 500 });

  el.append(h("div.spread", h("h1", "Papers"), h("span.small.muted", `${list.length} in the library`)));
  el.append(h("section.grid2",
    card("Import from arXiv", h("form.form", { onsubmit: async (e) => {
      e.preventDefault();
      try {
        const job = await post("/api/papers/arxiv", { arxiv_id: arxiv.value });
        toast(`Started: ${job.label}. The download follows. Watch the Console tab.`);
        arxiv.value = "";
      } catch (error) { toast(error.message, true); }
    } }, h("label.field", "arXiv id", arxiv),
      h("p.small.muted", "Adds the paper and downloads its PDF. An id already in the library is not added twice. Free."),
      h("div.row", h("button.btn.primary", { type: "submit" }, "Import")))),
    card("Upload a PDF", h("form.form", { onsubmit: async (e) => {
      e.preventDefault();
      const f = file.files[0];
      if (!f) return;
      if (f.size > 50 * 1024 * 1024) { toast("The PDF is larger than 50 MB.", true); return; }
      const q = new URLSearchParams({ title: title.value.trim(), abstract: abstract.value.trim(), source: source.value.trim() });
      if (link.value.trim()) q.set("source_url", link.value.trim());
      try {
        const job = await post(`/api/papers/upload?${q}`, f, true);
        toast(`Started: ${job.label}. It is split into sections next. Watch the Console tab.`);
        e.target.reset();
      } catch (error) { toast(error.message, true); }
    } }, h("label.field", "PDF (50 MB at most)", file), h("label.field", "Title", title),
      h("label.field", "Abstract", abstract),
      h("div.grid2", h("label.field", "Source", source), h("label.field", "Link", link)),
      h("div.row", h("button.btn.primary", { type: "submit" }, "Upload and process"))))));

  const filter = h("select", {}, ["all", "imported", "downloaded", "processed", "extracted", "under review", "approved", "rejected"]
    .map((s) => h("option", { value: s }, s)));
  const holder = h("div");
  const draw = () => clear(holder, table([
    { label: "Title", cell: (p) => h("a", { href: `#/papers/${p.id}` }, p.title) },
    { label: "Source", cell: (p) => p.arxiv_id ? `arXiv ${p.arxiv_id}` : (p.sources?.[0]?.source_name || "—") },
    { label: "Step", cell: (p) => h("span", badge(p.step, STEP_TONE[p.step] || ""), p.job ? h("span.small.warn", `  ${p.job.state}…`) : null) },
    { label: "Specs", cls: "num", cell: (p) => String(p.specs.length) },
    { label: "Updated", cls: "num", cell: (p) => day(p.updated_at) },
  ], list.filter((p) => filter.value === "all" || p.step === filter.value), "No paper is at this step."));
  filter.addEventListener("change", draw);
  draw();
  el.append(card(null, h("div.spread", h("h2", "Library"), h("label.row.small.muted", "Step ", filter)), holder));
  return "Papers";
}

const JOURNEY = ["imported", "downloaded", "processed", "extracted", "under review", "approved"];
async function paper(el, id) {
  const p = await get(`/api/papers/${id}`);
  const running = p.jobs.find((j) => j.state === "queued" || j.state === "running");
  const index = JOURNEY.indexOf(p.step);
  el.append(h("div", h("h1", p.title),
    h("p.small.muted", [p.arxiv_id ? `arXiv ${p.arxiv_id}` : null, p.doi, (p.authors || []).map((a) => a.name || a).slice(0, 6).join(", ")]
      .filter(Boolean).join(" · "))));
  el.append(h("div.steps", JOURNEY.map((s, i) => h("div.step", {
    class: p.step === "rejected" && i === Math.max(index, 3) ? "stop" : i < index ? "done" : i === index ? "now" : "" }, s))));

  const act = async (path, body, message) => {
    try { await post(path, body); toast(message); setTimeout(refresh, 600); } catch (error) { toast(error.message, true); }
  };
  const buttons = [];
  if (!p.has_pdf && p.arxiv_id) buttons.push(h("button.btn", { type: "button", disabled: !!running,
    onclick: () => act(`/api/papers/${p.id}/acquire`, {}, "Downloading the PDF.") }, "Download the PDF"));
  if (p.has_pdf && p.state !== "processed") buttons.push(h("button.btn", { type: "button", disabled: !!running,
    onclick: () => act(`/api/papers/${p.id}/process`, {}, "Splitting the PDF into sections.") }, "Process the PDF"));
  if (p.state === "processed") buttons.push(h("button.btn.primary", { type: "button", disabled: !!running, onclick: async () => {
    const ok = await ask({ title: "Start a paid extraction?",
      body: [h("p", "This runs the screener, then the routing, extraction and validation model calls, then the guards."),
        h("p", h("b", `Cost: ${p.extraction_cost}.`), " It counts against the strategy-extraction budget in config/llm.json. If the budget is used up, it stops and does not retry."),
        p.specs.length ? h("p.warn", `This paper already has ${p.specs.length} spec(s). A new run makes another version.`) : null],
      check: "I understand this run costs money.", confirm: "Extract (paid)" });
    if (ok) act(`/api/papers/${p.id}/extract`, { confirm_paid: true }, "Extraction started. Watch the Console tab.");
  } }, p.specs.length ? "Extract again (paid)" : "Extract strategy (paid)"));
  el.append(card("Next step", running ? h("p.warn", `Running: ${running.label} (${running.state}). This page refreshes when you reopen it.`) : null,
    buttons.length ? h("div.row", buttons) : h("p.muted", p.specs.length ? "Review the spec below." : "Nothing to do here."),
    h("p.small.muted", "Import, download and processing are free. Extraction is paid and asks first.")));

  el.append(card("Specs", table([
    { label: "Version", cell: (s) => h("a", { href: `#/specs/${s.id}` }, `v${s.version} · ${s.variant}`) },
    { label: "Status", cell: (s) => badge(s.status, { approved: "good", rejected: "bad", under_review: "warn", draft: "accent" }[s.status] || "") },
    { label: "Completeness", cell: (s) => s.completeness || "—" },
    { label: "Reviewed by", cell: (s) => s.reviewed_by || "—" },
    { label: "Made", cls: "num", cell: (s) => day(s.created_at) },
  ], p.specs, "No spec extracted yet.")));
  if (p.abstract) el.append(card("Abstract", h("p", p.abstract)));
  if (p.jobs.length) el.append(card("Jobs for this paper", p.jobs.map((j) => h("details",
    h("summary", `${when(j.created_at)} · ${j.label} · `, h("span", { class: j.state === "done" ? "good" : j.state === "failed" ? "bad" : "warn" }, j.state)),
    h("pre.markdown", j.output || "(no output yet)")))));
  return p.title.length > 28 ? p.title.slice(0, 26) + "…" : p.title;
}

async function spec(el, id) {
  const s = await get(`/api/specs/${id}`);
  const decidable = s.status === "draft" || s.status === "under_review";
  el.append(h("div.spread", h("h1", `Spec v${s.version} · ${s.variant}`),
    h("span.row", badge(s.status, { approved: "good", rejected: "bad" }[s.status] || "warn"),
      h("a.small", { href: `#/papers/${s.paper_id}` }, "the paper"))));
  if (s.load_error) el.append(h("section.panel", h("p.bad", `The spec file could not be read: ${s.load_error}`)));
  el.append(card(`Checklist · ${s.checklist.filter((c) => c.passed).length} of ${s.checklist.length} pass`, table([
    { label: "#", cls: "num", cell: (c) => String(c.number) },
    { label: "Check", cell: (c) => c.description },
    { label: "", cell: (c) => badge(c.passed ? "pass" : "fail", c.passed ? "good" : "bad") },
    { label: "Detail", cell: (c) => c.detail || "" },
  ], s.checklist)));
  el.append(card("Review sheet (rules, formulas, evidence and flags)", h("pre.markdown", s.sheet)));
  if (decidable) el.append(card("Your decision",
    h("p.small.muted", "Compare every formula and parameter with the PDF pages the sheet cites before approving."),
    h("div.row",
      h("button.btn.primary", { type: "button", onclick: async () => {
        const ok = await ask({ title: "Approve this spec?", body: h("p", "Approval lets this spec become a backtest contract."),
          check: "I compared every listed formula against the PDF.", confirm: "Approve" });
        if (!ok) return;
        try { await post(`/api/specs/${id}/approve`, { formulas_checked: true }); toast("Spec approved."); refresh(); }
        catch (error) { toast(error.message, true); }
      } }, "Approve"),
      h("button.btn.danger", { type: "button", onclick: async () => {
        const notes = await ask({ title: "Reject this spec?", label: "What needs correcting", confirm: "Reject", danger: true });
        if (!notes) return;
        try { await post(`/api/specs/${id}/reject`, { notes }); toast("Spec rejected."); refresh(); }
        catch (error) { toast(error.message, true); }
      } }, "Reject"))));
  return `spec v${s.version}`;
}

// ── Backtests and contracts ───────────────────────────────────────────────
async function backtests(el) {
  await loadLists();
  const runs = cache.backtests || [];
  el.append(h("div.spread", h("h1", "Backtests"), h("span.small.muted", `${runs.length} runs in backtest_results/`)));
  el.append(card(null, h("p.small.muted", "Each run holds several cases; the list shows its first case. Open a run for all of them."), table([
    { label: "Run", cell: (r) => h("a.mono", { href: `#/backtests/${r.id}` }, r.id) },
    { label: "First case", cell: (r) => h("span", h("span.mono.small", r.case), r.cases.length > 1 ? h("span.small.muted", ` +${r.cases.length - 1}`) : null) },
    { label: "Period", cls: "num", cell: (r) => `${r.first_day} → ${r.last_day}` },
    { label: "First day", cls: "num", cell: (r) => inr(r.starting_capital) },
    { label: "Final capital", cls: "num", cell: (r) => h("span", { class: tone(r.final_capital - r.starting_capital) }, inr(r.final_capital)) },
    { label: "CAGR", cls: "num", cell: (r) => pct(r.cagr_pct, false) },
    { label: "Worst drawdown", cls: "num", cell: (r) => `${num(r.max_drawdown_pct)}%` },
    { label: "Run on", cls: "num", cell: (r) => day(r.created_at) },
  ], runs, "No backtest has been run yet.")));
  el.append(card("Contracts", table([
    { label: "Contract", cell: (c) => h("a.mono", { href: `#/contracts/${c.name}` }, c.name) },
    { label: "Name", cell: (c) => c.title },
    { label: "Bar", cell: (c) => c.bar || "—" },
  ], cache.contracts || [])));
  return "Backtests";
}

async function backtest(el, id) {
  const r = await get(`/api/backtests/${encodeURIComponent(id)}`);
  el.append(h("div.spread", h("h1.mono", r.id), h("span.small.muted", `${day(r.first_day)} to ${day(r.last_day)}`)));
  el.append(card(`Cases · ${r.cases.length}`, table([
    { label: "Case", cell: (c) => h("span.mono", c.case) },
    { label: "First day", cls: "num", cell: (c) => inr(c.starting_capital) },
    { label: "Final capital", cls: "num", cell: (c) => h("span", { class: tone(c.final_capital - c.starting_capital) }, inr(c.final_capital)) },
    { label: "CAGR", cls: "num", cell: (c) => pct(c.cagr_pct, false) },
    { label: "Worst drawdown", cls: "num", cell: (c) => `${num(c.max_drawdown_pct)}%` },
    { label: "Period", cls: "num", cell: (c) => `${c.first_day} → ${c.last_day}` },
  ], r.cases)));
  el.append(card(r.cases.length > 4 ? "Equity (first four cases)" : "Equity",
    lineChart(r.curve.dates, r.curve.series.map((x, i) => ({ name: x.case, values: x.equity, cls: ["", "s2", "s3", "s4"][i] })))));
  el.append(card("Report", r.report ? h("pre.markdown", r.report) : h("p.muted", "This run has no report.md.")));
  return `bt ${id.slice(0, 14)}`;
}

async function contract(el, name) {
  const text = await getText(`/api/contracts/${encodeURIComponent(name)}`);
  el.append(h("div.spread", h("h1.mono", `${name}.json`), h("span.small.muted", "read only: contracts change in the files, never here")));
  el.append(h("pre.markdown", text));
  return `${name}.json`;
}

// ── Paper trading ─────────────────────────────────────────────────────────
async function accounts(el) {
  const list = await get("/api/accounts");
  el.append(h("h1", "Paper accounts"));
  el.append(h("section.grid3", list.map((a) => h("a.tile", { href: `#/accounts/${a.account}` },
    h("div.spread", h("h3", a.account), a.frozen ? badge("frozen", "bad") : badge("simulated", "warn")),
    a.error ? h("p.bad", a.error) : [
      h("div.stat-value", inr(a.value)),
      h("div.m", `started with ${inr(a.starting_capital)} on ${day(a.start)} · `,
        h("span", { class: tone(a.return_since_start_pct) }, pct(a.return_since_start_pct))),
      h("div.m", a.gap_to_benchmark_pct !== undefined ? `gap to ${a.benchmark_label}: ${pct(a.gap_to_benchmark_pct)}` : "no benchmark yet"),
      h("div.m", `${a.holdings ?? 0} held · cash ${inr(a.cash)} · data to ${day(a.as_of)}`),
      a.next_review ? h("div.m", `next review ${day(a.next_review)}`) : null]))));
  return "Paper trading";
}

async function account(el, id) {
  const d = await get(`/api/accounts/${id}`);
  const f = d.facts;
  el.append(h("div.spread", h("h1", id, "  ", f.frozen ? badge("frozen", "bad") : badge("simulated money", "warn")),
    h("div.row",
      h("a.btn.small", { href: "/charts/", target: "_blank", rel: "noopener" }, "Charts ↗"),
      f.frozen
        ? h("button.btn.small", { type: "button", onclick: () => freezeToggle(id, false) }, "Unfreeze")
        : h("button.btn.small.danger", { type: "button", onclick: () => freezeToggle(id, true) }, "Freeze account"))));
  if (f.frozen) el.append(h("section.panel", h("p.bad", `Frozen: ${f.frozen_reason || "no reason recorded"}. `, "Nothing trades until it is unfrozen.")));
  if (d.review) el.append(h("section.panel.callout",
    h("b", `${d.review.orders.length} orders decided ${day(d.review.decided)} wait for your decision.`),
    h("div", h("a.btn.primary.small", { href: "#/reviews", role: "button" }, "Open the review list"))));
  el.append(h("section.stats.five",
    stat(inr(f.value), `from ${inr(f.starting_capital)}`),
    stat(pct(f.return_since_start_pct), "return since start", tone(f.return_since_start_pct)),
    stat(f.gap_to_benchmark_pct === undefined ? "—" : pct(f.gap_to_benchmark_pct), `gap to ${f.benchmark_label || "benchmark"}`, tone(f.gap_to_benchmark_pct)),
    stat(f.drawdown_from_peak_pct === undefined ? "—" : `${num(f.drawdown_from_peak_pct)}%`, "below the peak"),
    stat(f.exam_day === undefined ? "—" : `day ${f.exam_day}`, f.next_review ? `next review ${day(f.next_review)}` : "forward exam")));
  if (f.alerts_breached?.length) el.append(card("Alerts", h("ul.attention", f.alerts_breached.map((b) =>
    h("li", badge("alert", "bad"), `${b.alert}: ${b.value} (limit ${b.limit})`)))));
  el.append(card("Value against Nifty 200", lineChart(d.curve.dates, [
    { name: id, values: d.curve.equity }, { name: `${d.curve.benchmark_name} (same start)`, values: d.curve.benchmark, cls: "bench" }])));

  const total = f.value || 1;
  el.append(card(`Holdings · ${d.holdings.length}`, table([
    { label: "Share", cell: (x) => chartLink(x.asset) },
    { label: "Units", cls: "num", cell: (x) => num(x.units) },
    { label: "Close", cls: "num", cell: (x) => inr(x.price) },
    { label: "Live", cls: "num", cell: (x) => x.live ? inr(x.live.ltp) : "—" },
    { label: "Today", cls: "num", cell: (x) => x.live?.prev_close
      ? h("span", { class: tone(x.live.ltp - x.live.prev_close) }, pct((x.live.ltp / x.live.prev_close - 1) * 100)) : "—" },
    { label: "Value", cls: "num", cell: (x) => inr(x.value) },
    { label: "Weight", cls: "num", cell: (x) => `${num((x.value / total) * 100)}%` },
  ], d.holdings, "All cash: nothing held.")));
  el.append(card(`Fills · ${d.fills_total}${d.fills_total > d.fills.length ? ` (newest ${d.fills.length})` : ""}`, table([
    { label: "Date", cls: "num", cell: (x) => x.date },
    { label: "Share", cell: (x) => h("a", { href: `/charts/?symbol=${encodeURIComponent(x.asset)}`, target: "_blank", rel: "noopener" }, x.asset) },
    { label: "", cell: (x) => badge(x.units > 0 ? "buy" : "sell", x.units > 0 ? "good" : "bad") },
    { label: "Units", cls: "num", cell: (x) => num(Math.abs(x.units)) },
    { label: "Price", cls: "num", cell: (x) => inr(x.price) },
    { label: "Cost", cls: "num", cell: (x) => inr(x.cost) },
    { label: "Reason", cell: (x) => x.reason || "" },
  ], d.fills, "No fills yet.")));
  el.append(h("section.grid2",
    card("Ledger notes", d.notes.length ? h("ul", d.notes.map((n) => h("li", n))) : h("p.muted", "No notes.")),
    card("Review decisions", table([
      { label: "List of", cls: "num", cell: (x) => x.decided },
      { label: "", cell: (x) => badge(x.decision, x.decision === "approved" ? "good" : "bad") },
      { label: "By", cell: (x) => x.by },
      { label: "When", cls: "num", cell: (x) => h("span", when(x.at), x.late ? h("span.warn", " late") : "") },
      { label: "Note", cell: (x) => x.note || "" },
    ], d.decisions, "No review decided yet."))));
  if (d.settings) el.append(card("Settings (read only)", h("pre.markdown", JSON.stringify(d.settings, null, 2))));
  return id;
}

async function freezeToggle(id, freeze) {
  const reason = await ask({ title: freeze ? `Freeze ${id}?` : `Unfreeze ${id}?`,
    body: h("p", freeze ? "A frozen account makes no trades until you unfreeze it. This is recorded in the audit log."
      : "The account trades again at its next review. This is recorded in the audit log."),
    label: "Reason", confirm: freeze ? "Freeze" : "Unfreeze", danger: freeze });
  if (!reason) return;
  try {
    await post(`/api/accounts/${id}/${freeze ? "freeze" : "unfreeze"}`, { reason });
    toast(freeze ? `${id} is frozen.` : `${id} is unfrozen.`);
    loadLists(); refresh();
  } catch (error) { toast(error.message, true); }
}

// ── Review day: the gate, and the agent's requests ───────────────────────
const ACTION_TONE = { sell: "bad", trim: "bad", buy: "good", add: "good", keep: "" };
async function reviews(el) {
  const [data, approvals] = await Promise.all([get("/api/reviews"), get("/api/agent/approvals").catch(() => [])]);
  el.append(h("div", h("h1", "Review day"), h("p.small.muted",
    "On a review day each account proposes its new holdings. Nothing fills until you approve the list. ",
    "Rejecting freezes the account. Both are written to the audit log.")));
  for (const a of data.accounts) {
    const w = a.waiting;
    if (!w) {
      const last = a.decisions[0];
      el.append(card(a.account, h("p.muted", "Nothing waiting. ",
        last ? `Last list (${day(last.decided)}) was ${last.decision} by ${last.by} ${when(last.at)}${last.late ? ", late" : ""}.` : "No list decided yet.")));
      continue;
    }
    const late = new Date(a.deadline) <= new Date(data.now);
    const counts = w.orders.reduce((m, o) => ({ ...m, [o.action]: (m[o.action] || 0) + 1 }), {});
    const decide = async (approve) => {
      const reason = approve
        ? await ask({ title: `Approve ${a.account}'s list?`,
            body: [h("p", `${w.orders.length} orders fill at the open on ${day(a.fill_day)}.`),
              late ? h("p.warn", "The deadline has passed: this decision is recorded as late.") : null],
            label: "Note (optional)", required: false, confirm: "Approve" })
        : await ask({ title: `Reject ${a.account}'s list?`,
            body: h("p", "Nothing fills, and the account is frozen until you unfreeze it."),
            label: "Why", confirm: "Reject and freeze", danger: true });
      if (reason === null) return;
      try {
        await post(`/api/reviews/${a.account}/${approve ? "approve" : "reject"}`,
          { decided: w.decided, note: reason === true ? "" : reason });
        toast(approve ? "Approved. The orders fill at the next update." : "Rejected; the account is frozen.");
        loadLists(); refresh();
      } catch (error) { toast(error.message, true); }
    };
    el.append(card(null,
      h("div.spread", h("h3", `${a.account} · list of ${day(w.decided)}`),
        h("span.small", { class: late ? "bad" : "warn" }, `fills at the open ${day(a.fill_day)} · decide before ${when(a.deadline)}`)),
      h("section.stats.five",
        stat(inr(a.equity), "account value now"),
        stat(inr(a.cash), "cash now"),
        stat(inr(a.buys), "to buy", "good"),
        stat(inr(a.sells), "to sell", "bad"),
        stat(inr((a.cash ?? 0) - a.buys + a.sells), "cash after (before costs)")),
      h("p.small.muted", Object.entries(counts).map(([k, v]) => `${v} ${k}`).join(" · "),
        " · prices are the last close; fills use the next open, so amounts move a little."),
      table([
        { label: "Share", cell: (o) => chartLink(o.asset) },
        { label: "", cell: (o) => badge(o.action, ACTION_TONE[o.action]) },
        { label: "Held now", cls: "num", cell: (o) => inr(o.held_value) },
        { label: "Target", cls: "num", cell: (o) => inr(o.target_value) },
        { label: "Change", cls: "num", cell: (o) => h("span", { class: tone(o.change) }, inr(o.change)) },
        { label: "Units held", cls: "num", cell: (o) => num(o.held_units) },
        { label: "Est. units", cls: "num", cell: (o) => o.last_price ? num(Math.round(o.change / o.last_price)) : "at the open" },
      ], w.orders),
      h("div.row.end",
        h("button.btn.danger", { type: "button", onclick: () => decide(false) }, "Reject and freeze"),
        h("button.btn.primary", { type: "button", onclick: () => decide(true) }, `Approve ${w.orders.length} orders`))));
  }

  el.append(card(`Agent requests · ${approvals.length}`, approvals.length ? table([
    { label: "Tool", cell: (a) => h("span.mono", a.tool) },
    { label: "Account", cell: (a) => a.account || "—" },
    { label: "Why", cell: (a) => a.reason },
    { label: "Arguments", cell: (a) => h("span.mono.small", JSON.stringify(a.arguments)) },
    { label: "Expires", cls: "num", cell: (a) => when(a.expires_at) },
    { label: "", cell: (a) => h("div.row",
      h("button.btn.small.primary", { type: "button", onclick: () => agentDecide(a, true) }, "Approve"),
      h("button.btn.small.danger", { type: "button", onclick: () => agentDecide(a, false) }, "Reject")) },
  ], approvals) : h("p.muted", "The agent is not asking for anything.")));
  return "Review day";
}

async function agentDecide(a, approve) {
  const note = await ask({ title: `${approve ? "Approve" : "Reject"} the agent's ${a.tool}?`,
    body: h("pre", JSON.stringify(a.arguments, null, 2)), label: "Note", required: !approve,
    confirm: approve ? "Approve and run" : "Reject", danger: !approve });
  if (note === null) return;
  try {
    const r = await post(`/api/agent/approvals/${a.id}/${approve ? "approve" : "reject"}`, { note: note === true ? "" : note });
    toast(`${a.tool}: ${r.outcome}${r.reason ? " · " + r.reason : ""}`);
    refresh();
  } catch (error) { toast(error.message, true); }
}

// ── Audit log ─────────────────────────────────────────────────────────────
async function audit(el) {
  const data = await get("/api/audit?limit=500");
  const search = h("input", { type: "search", placeholder: "Filter: tool, account, actor, outcome…" });
  const holder = h("div");
  const draw = () => {
    const q = search.value.trim().toLowerCase();
    const hit = (r) => !q || Object.values(r).some((v) => String(v ?? "").toLowerCase().includes(q));
    clear(holder,
      card("Agent and owner actions", table([
        { label: "When", cls: "num", cell: (r) => when(r.at) },
        { label: "Who", cell: (r) => `${r.actor} (${r.role})` },
        { label: "Tool", cell: (r) => h("span.mono", r.tool) },
        { label: "Account", cell: (r) => r.account || "—" },
        { label: "Policy", cell: (r) => badge(r.decision, r.decision === "allow" ? "good" : r.decision === "deny" ? "bad" : "warn") },
        { label: "Outcome", cell: (r) => r.outcome },
        { label: "Reason", cell: (r) => r.reason },
      ], data.agent.filter(hit), "No matching rows.")),
      card("Sign-in events", table([
        { label: "When", cls: "num", cell: (r) => when(r.at) },
        { label: "User", cell: (r) => r.username },
        { label: "Event", cell: (r) => badge(r.event, /fail|lock|refused/.test(r.event) ? "bad" : "") },
        { label: "Detail", cell: (r) => r.detail || "" },
      ], data.sign_in.filter(hit), "No matching rows.")));
  };
  search.addEventListener("input", draw);
  draw();
  el.append(h("div.spread", h("h1", "Audit log"), h("span.small.muted", "read only · rows are never changed or deleted")), search, holder);
  return "Audit log";
}

// ── System ────────────────────────────────────────────────────────────────
async function system(el) {
  const [s, spend] = await Promise.all([get("/api/system"), get("/api/agent/spend").catch(() => null)]);
  const tokenAge = s.upstox_token_saved_at ? (Date.now() - new Date(s.upstox_token_saved_at)) / 3.6e6 : null;
  el.append(h("h1", "System"));
  el.append(h("section.stats",
    stat(day(s.prices_through), "daily prices to"),
    stat(day(s.charts_through), "chart data to"),
    stat(s.live_newest ? ago(s.live_newest) : "none", `newest live price · ${s.live_prices} shares`),
    stat(s.upstox_token_saved_at ? when(s.upstox_token_saved_at) : "none", "Upstox token saved",
      tokenAge === null ? "bad" : tokenAge > 20 ? "warn" : "good")));
  el.append(h("section.grid2",
    card("Agent model", spend ? [h("p", `${spend.model} · ${spend.enabled ? "on" : "off"}`),
      h("p.mono", `$${spend.spent_usd.toFixed(4)} spent today of $${spend.limit_usd.toFixed(2)} · ${spend.calls} calls`)]
      : h("p.muted", "Spend is not available.")),
    card("Trading calendar", s.calendar?.next_holidays?.length
      ? h("ul", s.calendar.next_holidays.map((d) => h("li", `${day(d)} (weekday holiday)`)))
      : h("p.muted", s.calendar ? "No weekday holidays in the next 60 days." : "No calendar loaded."))));
  el.append(card("Notes", h("ul",
    h("li", "Upstox tokens end every morning: sign in again with ", h("span.mono", "quantforge prices login"), "."),
    h("li", "Daily prices come from ", h("span.mono", "quantforge backtest paper update"), "."),
    h("li", "Today on this server: ", day(s.today), "."))));
  return "System";
}

// ── Strategies and evidence ───────────────────────────────────────────────
const MARK_TONE = (m) => (m.passed === true ? "good" : m.passed === false ? "bad" : "");
const marksBadge = (sc) => !sc ? "—" : sc.error ? h("span.small.muted", { title: sc.error }, "not scored")
  : badge(`${sc.passed} of ${sc.out_of}`, sc.passed === sc.out_of ? "good" : sc.passed >= sc.out_of / 2 ? "warn" : "bad");
const runLabel = (r) => `${r.experiment || r.id} · ${r.first_day} → ${r.last_day}`;
const SERIES = ["", "s2", "s3", "s4", "s5", "s6"];

async function strategies(el) {
  const list = await get("/api/strategies");
  const withRuns = list.filter((x) => x.runs.length);
  const chosen = JSON.parse(sessionStorage.getItem("qf.compare") || "{}");     // strategy -> run id
  const shown = new Set(JSON.parse(sessionStorage.getItem("qf.compareShown") || "null")
    ?? withRuns.filter((x) => x.accounts.length).map((x) => x.id));
  const save = () => {
    sessionStorage.setItem("qf.compare", JSON.stringify(chosen));
    sessionStorage.setItem("qf.compareShown", JSON.stringify([...shown]));
  };
  for (const x of withRuns) if (!x.runs.some((r) => r.id === chosen[x.id])) chosen[x.id] = x.runs[0].id;

  el.append(h("div", h("h1", "Strategies and evidence"), h("p.small.muted",
    "Each strategy's rules file, the paper it came from, its backtests and its paper account. Marks are the four pass marks ",
    "of the testing protocol, scored on a run's main case against Nifty 200 with dividends over the same days. ",
    "Each row starts on its newest run; pick another in the list.")));

  const tableHolder = h("div"), chartHolder = h("div");
  const scores = {};
  async function scoreAll() {
    const runs = withRuns.map((x) => chosen[x.id]);
    const found = await get(`/api/strategies/compare?runs=${encodeURIComponent(runs.join(","))}`);
    for (const f of found) scores[f.run] = f;
  }
  function drawTable() {
    clear(tableHolder, table([
      { label: "Chart", cell: (x) => h("input", { type: "checkbox", checked: shown.has(x.id), title: "Show on the chart",
          onchange: (e) => { e.target.checked ? shown.add(x.id) : shown.delete(x.id); save(); drawChart(); } }) },
      { label: "Strategy", cell: (x) => h("div.strategy-name", h("a", { href: `#/strategies/${x.id}` }, x.title),
          h("div.small.muted", x.paper ? x.paper.title : x.spec_note ? "no paper spec" : "—")) },
      { label: "Run", cell: (x) => h("select.small", { onchange: async (e) => {
          chosen[x.id] = e.target.value; save();
          Object.assign(scores, Object.fromEntries((await get(`/api/strategies/compare?runs=${encodeURIComponent(e.target.value)}`)).map((f) => [f.run, f])));
          drawTable(); drawChart();
        } }, x.runs.map((r) => h("option", { value: r.id, selected: r.id === chosen[x.id] }, runLabel(r)))) },
      { label: "Start → final capital", cls: "num", cell: (x) => {
          const r = x.runs.find((y) => y.id === chosen[x.id]);
          return h("span", `${inr(r.starting_capital)} → `, h("span", { class: tone(r.final_capital - r.starting_capital) }, inr(r.final_capital)));
        } },
      { label: "CAGR", cls: "num", cell: (x) => pct(x.runs.find((y) => y.id === chosen[x.id]).cagr_pct, false) },
      { label: "Nifty 200 CAGR", cls: "num", cell: (x) => { const sc = scores[chosen[x.id]];
          return sc && !sc.error ? pct(sc.held_benchmark.annual_return * 100, false) : "—"; } },
      { label: "Worst DD", cls: "num", cell: (x) => `${num(x.runs.find((y) => y.id === chosen[x.id]).max_drawdown_pct)}%` },
      { label: "Sharpe", cls: "num", cell: (x) => num(x.runs.find((y) => y.id === chosen[x.id]).sharpe) },
      { label: "Marks", cell: (x) => marksBadge(scores[chosen[x.id]]) },
      { label: "Paper account", cell: (x) => x.accounts.length ? x.accounts.map((a) => h("a", { href: `#/accounts/${a}` }, a, " ")) : "—" },
    ], withRuns));
  }
  function drawChart() {
    const picked = withRuns.filter((x) => shown.has(x.id)).map((x) => ({ x, sc: scores[chosen[x.id]] }))
      .filter((p) => p.sc && !p.sc.error && p.sc.curve);
    if (!picked.length) { clear(chartHolder, h("p.muted", "Tick strategies in the Chart column to draw them.")); return; }
    const dates = [...new Set(picked.flatMap((p) => p.sc.curve.dates))].sort();
    const series = picked.slice(0, 6).map((p, i) => {
      const base = p.sc.curve.strategy[0];
      const at = Object.fromEntries(p.sc.curve.dates.map((d, k) => [d, (p.sc.curve.strategy[k] / base) * 100]));
      return { name: p.x.title.length > 40 ? p.x.title.slice(0, 38) + "…" : p.x.title, values: dates.map((d) => at[d] ?? null), cls: SERIES[i] };
    });
    const firsts = [...new Set(picked.map((p) => p.sc.curve.dates[0]))];
    const longest = picked.reduce((a, p) => (p.sc.curve.dates.length > a.sc.curve.dates.length ? p : a));
    const bAt = Object.fromEntries(longest.sc.curve.dates.map((d, k) => [d, (longest.sc.curve.benchmark[k] / longest.sc.curve.benchmark[0]) * 100]));
    series.push({ name: `Nifty 200 with dividends (from ${day(longest.sc.curve.dates[0])})`, values: dates.map((d) => bAt[d] ?? null), cls: "bench" });
    clear(chartHolder,
      firsts.length > 1 ? h("p.small.warn", "The runs start on different days; each line starts at 100 on its own first day. Compare CAGR and the marks, not the end of the lines.") : null,
      picked.length > 6 ? h("p.small.muted", "Only the first six ticked strategies are drawn.") : null,
      lineChart(dates, series, { money: false, height: 260 }));
  }
  el.append(card(null, tableHolder), card("Growth of 100 (log-free, each from its own first day)", chartHolder));
  const others = list.filter((x) => !x.runs.length);
  if (others.length) el.append(card("Without a backtest", h("ul", others.map((x) => h("li", h("a", { href: `#/strategies/${x.id}` }, x.title))))));
  drawTable(); clear(chartHolder, h("p.muted", "Scoring…"));
  await scoreAll();
  drawTable(); drawChart();
  return "Strategies";
}

async function strategyPage(el, id) {
  const q = new URLSearchParams(location.hash.split("?")[1] || "");
  const d = await get(`/api/strategies/${encodeURIComponent(id)}${q.get("run") ? `?run=${encodeURIComponent(q.get("run"))}` : ""}`);
  const run = d.runs.find((r) => r.id === d.run);
  const sc = d.score;
  el.append(h("div.spread", h("h1", d.title), h("span.row",
    badge(d.kind === "ranking" ? "ranking rules" : "contract", "accent"), d.bar ? badge(d.bar) : null, d.variant ? badge(d.variant) : null)));
  el.append(h("section.grid2",
    card("Where it comes from", h("ul.attention",
      h("li", h("b", "Paper: "), d.paper ? h("a", { href: `#/papers/${d.paper.id}` }, d.paper.title) : h("span.muted", "none recorded")),
      h("li", h("b", "Spec: "), d.spec_id ? h("a", { href: `#/specs/${d.spec_id}` }, "the approved spec and its review sheet") : h("span.muted", d.spec_note || "none")),
      d.components.length ? h("li", h("b", "Made of: "), d.components.map((c) => h("a", { href: `#/strategies/${c}` }, c, " "))) : null,
      h("li", h("b", "Rules file: "), h("span.mono.small", d.file)),
      d.sources.length ? h("li", h("b", "Sources: "), h("ul", d.sources.map((x) => h("li.small", x)))) : null)),
    card("Paper trading (forward exam)", d.account_facts.length ? d.account_facts.map((f) => h("div",
      h("div.spread", h("a", { href: `#/accounts/${f.account}` }, h("b", f.account)), f.frozen ? badge("frozen", "bad") : badge("simulated", "warn")),
      f.error ? h("p.bad", f.error) : [
        h("p.mono", `${inr(f.starting_capital)} → ${inr(f.value)} `, h("span", { class: tone(f.return_since_start_pct) }, pct(f.return_since_start_pct)),
          f.gap_to_benchmark_pct !== undefined ? ` · gap to ${f.benchmark_label}: ${pct(f.gap_to_benchmark_pct)}` : ""),
        h("p.small", `Started ${day(f.start)} · exam day ${f.exam_day ?? "—"} · next review ${day(f.next_review)}`),
        f.exam_checkpoints ? h("p.small.muted", "Checkpoints: ", Object.entries(f.exam_checkpoints).map(([k, v]) =>
          `${k.replace("_", " ")} ${day(v)}${parseInt(k) === d.exam.verdict_months ? " (the verdict)" : ""}`).join(" · ")) : null,
        h("p.small.muted", `Judged on the same four marks against ${d.exam.benchmark || "the benchmark"}; early checkpoints are progress reports, not conclusions (${d.exam.source}).`)]))
      : h("p.muted", "No paper account runs this strategy."))));

  if (!run) {
    el.append(card("Backtests", h("p.muted", "This strategy has not been backtested yet.")));
  } else {
    el.append(h("div.spread", h("h2", "Evidence"), h("label.row.small.muted", "Run ",
      h("select", { onchange: (e) => go(`/strategies/${id}?run=${e.target.value}`) },
        d.runs.map((r) => h("option", { value: r.id, selected: r.id === d.run }, runLabel(r)))))));
    if (sc?.error) el.append(h("section.panel", h("p.warn", `Not scored against the protocol: ${sc.error}`)));
    el.append(h("section.stats.five",
      stat(inr(run.starting_capital), "starting capital"),
      stat(inr(run.final_capital), `final capital · ${run.case}`, tone(run.final_capital - run.starting_capital)),
      stat(pct(run.cagr_pct, false), "CAGR"),
      stat(`${num(run.max_drawdown_pct)}%`, "worst drawdown"),
      stat(num(run.sharpe), "Sharpe ratio")));
    if (sc && !sc.error) {
      const row = (label, key, isPct = true) => ({ label, a: sc.strategy[key], b: sc.held_benchmark[key], isPct });
      const rows = [row("Yearly return", "annual_return"), row("Volatility", "volatility"), row("Sharpe ratio", "sharpe_ratio", false),
        row("Worst drawdown", "max_drawdown"), row("Return / drawdown", "return_over_drawdown", false)];
      const fmt = (v, isPct) => v === null || v === undefined ? "—" : isPct ? `${(v * 100).toFixed(2)}%` : v.toFixed(2);
      el.append(h("section.grid2",
        card(`Pass marks · ${sc.passed} of ${sc.out_of}`, h("ul.attention", sc.marks.map((m) =>
          h("li", badge(m.passed === null ? "not computed" : m.passed ? "pass" : "fail", MARK_TONE(m)), m.mark))),
          h("p.small.muted", `Protocol ${sc.protocol}; periods touched: ${sc.periods.join(", ") || "none"}. Case ${sc.case}.`)),
        card(`Against ${sc.benchmark} (held from the same capital)`,
          table([
            { label: "", cell: (r) => r.label },
            { label: "Strategy", cls: "num", cell: (r) => r.money ? inr(sc.final_capital) : fmt(r.a, r.isPct) },
            { label: sc.benchmark, cls: "num", cell: (r) => r.money ? inr(sc.benchmark_final_capital) : fmt(r.b, r.isPct) },
          ], [...rows, { label: "Final capital", money: true }]),
          h("p.small.muted", sc.benchmark_note))));
      el.append(card("Equity against the benchmark", lineChart(sc.curve.dates, [
        { name: `strategy · ${sc.case}`, values: sc.curve.strategy }, { name: `${sc.benchmark} (same capital)`, values: sc.curve.benchmark, cls: "bench" }])));
    }
    el.append(card(`All runs · ${d.runs.length}`, table([
      { label: "Run", cell: (r) => h("a.mono", { href: `#/strategies/${id}?run=${r.id}` }, r.id, r.id === d.run ? " ◂" : "") },
      { label: "Period", cls: "num", cell: (r) => `${r.first_day} → ${r.last_day}` },
      { label: "Costs", cell: (r) => h("span.small", r.cost_profile || "—") },
      { label: "Final capital", cls: "num", cell: (r) => h("span", { class: tone(r.final_capital - r.starting_capital) }, inr(r.final_capital)) },
      { label: "CAGR", cls: "num", cell: (r) => pct(r.cagr_pct, false) },
      { label: "Worst DD", cls: "num", cell: (r) => `${num(r.max_drawdown_pct)}%` },
      { label: "Report", cell: (r) => h("a", { href: `#/backtests/${r.id}` }, "open") },
    ], d.runs)));
  }
  el.append(card("Rules (read only: they change in the file, never here)", h("pre.markdown", d.rules)));
  return d.title.length > 26 ? d.title.slice(0, 24) + "…" : d.title;
}

export const PAGES = { strategies, strategy: strategyPage, pipeline, papers, paper, spec, backtests, backtest, contract, accounts, account, reviews, audit, system };
