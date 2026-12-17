// The kit every screen of the app is built from: requests to the server, formatting, and the
// pieces of the page (head, panels, figures, tables, tags, buttons, banners, the line chart,
// Markdown, the confirm dialog, toasts). No build step, no framework.
// Every value from the server goes in as text (h() and textContent), never as HTML.
'use strict';

const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

/** An element with attributes and children; strings become text nodes; on* attributes take functions. */
function h(tag, attrs = {}, ...kids) {
  const el = tag.includes(':') ? document.createElementNS('http://www.w3.org/2000/svg', tag.split(':')[1]) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.setAttribute('class', v);
    else if (k === 'style') Object.entries(v).forEach(([p, val]) => val != null && el.style.setProperty(p, val));
    else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
    else if (k === 'value') el.value = v;
    else if (k === 'checked') el.checked = Boolean(v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(Infinity)) if (kid != null && kid !== false) el.append(kid instanceof Node ? kid : String(kid));
  return el;
}

// ── formatting ──────────────────────────────────────────────────────────────
const fmt = (() => {
  const rupees = new Intl.NumberFormat('en-IN', {style: 'currency', currency: 'INR', maximumFractionDigits: 0});
  const day = new Intl.DateTimeFormat('en-GB', {day: 'numeric', month: 'short', year: 'numeric'});
  const dm = new Intl.DateTimeFormat('en-GB', {day: 'numeric', month: 'short'});
  const moment = new Intl.DateTimeFormat('en-GB', {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
  const whole = new Intl.NumberFormat('en-IN');
  const decimal = new Intl.NumberFormat('en-IN', {maximumFractionDigits: 2});
  const asDate = iso => new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
  return {
    inr: n => (n == null ? '—' : rupees.format(n)),
    count: n => (n == null ? '—' : whole.format(n)),
    num: n => (n == null ? '—' : decimal.format(n)),
    pct: n => (n == null ? '—' : `${n.toFixed(1)}%`),
    signedPct: n => (n == null ? '—' : `${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(n).toFixed(1)}%`),
    pctOf: f => (f == null ? '—' : `${(f * 100).toFixed(1)}%`),
    date: iso => (iso ? day.format(asDate(iso)) : '—'),
    dayMonth: iso => (iso ? dm.format(asDate(iso)) : '—'),
    when: iso => (iso ? moment.format(new Date(iso)) : '—'),
    ago(iso) {
      if (!iso) return '—';
      const s = (Date.now() - new Date(iso).getTime()) / 1000;
      if (s < 90) return 'just now';
      if (s < 5400) return `${Math.round(s / 60)} minutes ago`;
      if (s < 129600) return `${Math.round(s / 3600)} hours ago`;
      return `${Math.round(s / 86400)} days ago`;
    },
    short: (text, n = 60) => (text && text.length > n ? `${text.slice(0, n - 1)}…` : text || ''),
    nice: id => String(id || '').replace(/_/g, ' '),
    strategyName: t => t.replace(/ rebuild\b/g, '').replace(/ on the .*$/, '').trim(),
  };
})();

// ── requests ────────────────────────────────────────────────────────────────
const api = (() => {
  const csrf = () => decodeURIComponent((document.cookie.match(/(?:^|;\s*)qf_csrf=([^;]+)/) || [])[1] || '');
  // detail is a sentence, or an object when a plan stops the request. A change that a plan
  // stops opens the upgrade prompt here, so every screen behaves the same.
  async function problem(r, method) {
    const {detail} = await r.json().catch(() => ({}));
    if (detail && typeof detail === 'object') {
      const error = new Error(detail.message || r.statusText);
      error.detail = detail;
      if (method !== 'GET' && ['upgrade_required', 'limit_reached'].includes(detail.code)) upgradePrompt(detail);
      return error;
    }
    return new Error(typeof detail === 'string' ? detail : r.statusText || `error ${r.status}`);
  }
  async function send(path, init = {}) {
    const method = (init.method || 'GET').toUpperCase();
    const headers = new Headers(init.headers);
    if (method !== 'GET' && method !== 'HEAD') headers.set('X-CSRF-Token', csrf());
    const r = await fetch(path, {...init, method, headers, credentials: 'same-origin'});
    if (r.status === 401) {
      location.href = `/signin/?next=${encodeURIComponent(location.pathname + location.hash)}`;
      throw new Error('signed out');
    }
    return r;
  }
  const ok = async (r, method = 'GET') => { if (!r.ok) throw await problem(r, method); return r; };
  return {
    send,
    get: async path => (await ok(await send(path))).json(),
    text: async path => (await ok(await send(path))).text(),
    post: async (path, body = {}) => (await ok(await send(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}), 'POST')).json(),
    del: async path => (await ok(await send(path, {method: 'DELETE'}), 'DELETE')).json(),
    postFile: async (path, file) => (await ok(await send(path, {method: 'POST', headers: {'Content-Type': 'application/pdf'}, body: file}), 'POST')).json(),
  };
})();

const errText = e => (e instanceof Error ? e.message : String(e));
const q = s => encodeURIComponent(s);

// ── routes ──────────────────────────────────────────────────────────────────
/** "#/papers/<id>?run=x" for a path and its query; empty query values are left out. */
function href(path, query) {
  const qs = query ? new URLSearchParams(Object.entries(query).filter(e => e[1] != null && e[1] !== '')).toString() : '';
  return `#/${path}${qs ? `?${qs}` : ''}`;
}
const go = (path, query) => { location.hash = href(path, query); };

// ── motion ──────────────────────────────────────────────────────────────────
function countUp(el, to, format = fmt.count, delay = 0, ms = 1100) {
  if (to == null || Number.isNaN(to)) { el.textContent = '—'; return el; }
  el.setAttribute('aria-label', format(to));
  if (reduceMotion) { el.textContent = format(to); return el; }
  el.textContent = format(0);
  setTimeout(() => {
    const t0 = performance.now();
    const step = now => {
      const t = Math.min(1, (now - t0) / ms);
      el.textContent = format(to * (1 - Math.pow(1 - t, 3)));
      if (t < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }, delay);
  return el;
}
const counter = (value, format, delay) => countUp(h('span'), value, format, delay);

const seen = new IntersectionObserver(entries => entries.forEach(e => {
  if (!e.isIntersecting) return;
  e.target.classList.add('in');
  seen.unobserve(e.target);
}), {threshold: 0.08});
function reveal(root) { $$('.reveal', root).forEach(el => seen.observe(el)); }

/** The main button leans toward the pointer and ripples where it is pressed. */
function liven(btn) {
  btn.addEventListener('pointermove', e => {
    if (reduceMotion || !btn.classList.contains('go')) return;
    const b = btn.getBoundingClientRect();
    btn.style.setProperty('--gx', `${((e.clientX - b.left) / b.width - 0.5) * 6}px`);
    btn.style.setProperty('--gy', `${((e.clientY - b.top) / b.height - 0.5) * 4}px`);
  });
  btn.addEventListener('pointerleave', () => { btn.style.removeProperty('--gx'); btn.style.removeProperty('--gy'); });
  btn.addEventListener('pointerdown', e => {
    if (reduceMotion || btn.disabled) return;
    const b = btn.getBoundingClientRect(), size = Math.max(b.width, b.height) / 2;
    const r = h('span', {class: 'ripple', style: {width: `${size}px`, height: `${size}px`, left: `${e.clientX - b.left - size / 2}px`, top: `${e.clientY - b.top - size / 2}px`}});
    btn.append(r);
    r.addEventListener('animationend', () => r.remove());
  });
  return btn;
}
/** A light follows the pointer across a soft panel. */
function spotlight(el) {
  el.addEventListener('pointermove', e => {
    const b = el.getBoundingClientRect();
    el.style.setProperty('--mx', `${((e.clientX - b.left) / b.width) * 100}%`);
    el.style.setProperty('--my', `${((e.clientY - b.top) / b.height) * 100}%`);
  });
  return el;
}

// ── page pieces ─────────────────────────────────────────────────────────────
/** A button, or a link styled as one. kind: go, ghost, danger. */
function btn(label, {kind = 'ghost', onClick, href: to, disabled, size, title, type = 'button', solid} = {}) {
  const cls = [kind, size, solid ? 'solid' : ''].filter(Boolean).join(' ');
  const el = to
    ? h('a', {class: cls, href: to, title, 'aria-disabled': disabled ? 'true' : null}, label)
    : h('button', {class: cls, type, title, disabled: disabled || null, onclick: onClick}, label);
  return liven(el);
}
/** Runs an action with the button showing it is busy; returns what the action returned. */
async function busy(button, action) {
  button.classList.add('busy');
  button.disabled = true;
  try { return await action(); } finally { button.classList.remove('busy'); button.disabled = false; }
}

function pageHead({title, sub, tags, actions}) {
  return h('header', {class: 'head'},
    h('div', {class: 'head-text'},
      tags && h('div', {class: 'tags'}, tags),
      h('h1', {}, title),
      sub && h('p', {class: 'sub'}, sub)),
    actions && h('div', {class: 'acts'}, actions));
}

function panel({title, sub, end, soft, cls, reveal: rv = true}, ...body) {
  const el = h('section', {class: ['panel', soft ? 'soft' : '', cls, rv ? 'reveal' : ''].filter(Boolean).join(' ')},
    (title || end) && h('div', {class: 'panel-head'},
      h('div', {}, title && h('h2', {}, title), sub && h('p', {}, sub)),
      end),
    body);
  return soft ? spotlight(el) : el;
}

/** Headline figures. value: string or node; count: {value, format} rolls the number up. tone: a number whose sign colours it. */
function stats(items) {
  return h('div', {class: 'stats reveal'}, items.filter(Boolean).map((s, i) => {
    const value = s.count ? counter(s.count.value, s.count.format || fmt.count, 150 + i * 80) : s.value;
    const tone = s.warn ? 'warn' : s.tone == null || s.tone === 0 ? '' : s.tone > 0 ? 'up' : 'down';
    return h('div', {class: `stat ${tone}`}, h('span', {}, s.label), h('b', {}, value ?? '—'), s.note && h('small', {}, s.note));
  }));
}

const STEP_COLOR = {
  approved: 'green', rejected: 'red', 'under review': 'orange', under_review: 'orange', extracted: 'purple', draft: 'purple',
  done: 'green', failed: 'red', running: 'orange', queued: '', allow: 'green', deny: 'red', processed: 'purple',
  buy: 'green', add: 'green', sell: 'red', trim: 'red', keep: '', pass: 'green', fail: 'red', late: 'red', waiting: 'orange',
  frozen: 'red', alert: 'red', on: 'green',
};
function tag(label, color) {
  const text = String(label).replace(/_/g, ' ');
  const c = color ?? STEP_COLOR[label] ?? STEP_COLOR[text] ?? '';
  return h('span', {class: `tag ${c}`}, text);
}
const simulatedTag = () => h('span', {class: 'tag orange dot'}, 'Simulated money');
function replayTag(from, through) {
  const title = `Simulated${from ? ` from ${fmt.date(from)}` : ''}${through ? ` to ${fmt.date(through)}` : ''}. The strategy's real rules and Dhan costs were stepped through those past days one at a time, on each day's prices. No orders were placed and nobody approved the lists. It is not counted in the totals, the review list or the forward exam.`;
  const sameYear = from && new Date(from).getFullYear() === new Date().getFullYear();
  return h('span', {class: 'tag pink dot', title}, from ? `Simulated, from ${sameYear ? fmt.dayMonth(from) : fmt.date(from)}` : 'Simulated');
}
function marks(passed, outOf, delay = 0.2) {
  const color = passed === outOf ? 'green' : passed >= outOf - 1 ? 'purple' : 'orange';
  return h('span', {class: 'row', title: 'backtest marks passed'},
    h('span', {class: 'marks', 'aria-hidden': 'true'}, Array.from({length: outOf}, (_, k) => h('i', {class: k < passed ? 'on' : '', style: {'--d': `${delay + k * 0.08}s`}}))),
    h('span', {class: `tag ${color}`}, `${passed} of ${outOf}`));
}
/** Starting money and what it became, the gain coloured. */
function became(from, to) {
  const gain = (to ?? 0) - (from ?? 0);
  return h('span', {class: 'became'}, h('span', {class: gain > 0 ? 'up-ink' : gain < 0 ? 'down-ink' : ''}, fmt.inr(to)), h('small', {}, `from ${fmt.inr(from)}`));
}
const signed = (value, text) => h('span', {class: value > 0 ? 'up-ink' : value < 0 ? 'down-ink' : ''}, text);
const mono = text => h('span', {class: 'mono'}, text);
const note = (...text) => h('p', {class: 'note'}, text);
const link = (text, to) => h('a', {class: 'link', href: to}, text);

function banner(kind, title, desc, end) {
  return h('div', {class: `banner ${kind}`, role: kind === 'error' ? 'alert' : 'status'}, h('div', {}, h('b', {}, title), desc && h('span', {}, desc)), end);
}
function empty(title, desc, action) {
  return h('div', {class: 'empty'}, h('b', {}, title), desc && h('span', {}, desc), action);
}

/** Rows: cols [{head, cell(row, i), end, wrap}]. */
function table({rows, cols, empty: none, compact}) {
  if (!rows.length) return none || empty('Nothing here yet');
  return h('div', {class: 'tbl-wrap'},
    h('table', {class: `tbl${compact ? ' compact' : ''}`},
      h('thead', {}, h('tr', {}, cols.map(c => h('th', {class: c.end ? 'r' : ''}, c.head || '')))),
      h('tbody', {}, rows.map((r, i) => h('tr', {style: {'--i': i}}, cols.map(c => h('td', {class: [c.end ? 'r' : '', c.wrap ? 'wrap' : ''].join(' ')}, c.cell(r, i))))))));
}

function codeBlock(text, {max, lines, wrap} = {}) {
  const pre = h('pre', {class: ['code', lines ? 'lines-on' : '', wrap ? 'wrap' : ''].join(' '), style: max ? {'--max': max} : null, tabindex: '0'});
  if (lines) String(text).split('\n').forEach(l => pre.append(h('span', {}, l)));
  else pre.textContent = text;
  return pre;
}

function select({label, value, options, onChange, size, hideLabel, width}) {
  const el = h('select', {class: `input${size === 'sm' ? ' sm' : ''}`, 'aria-label': label, style: width ? {width} : null,
    onchange: e => onChange(e.target.value)},
    options.map(o => h('option', {value: o.value, selected: o.value === value ? true : null}, o.label)));
  el.value = value ?? '';
  return hideLabel ? el : h('label', {class: 'field'}, h('span', {}, label), el);
}
function field(label, control, {hint, optional} = {}) {
  return h('label', {class: 'field'}, h('span', {}, label, optional && h('em', {}, ' (optional)')), control, hint && h('small', {}, hint));
}

// ── loading a screen ────────────────────────────────────────────────────────
const skeleton = () => h('div', {class: 'skel-page', 'aria-busy': 'true', 'aria-label': 'Loading'},
  h('div', {class: 'skel h1'}), h('div', {class: 'skel p'}), h('div', {class: 'skel box'}), h('div', {class: 'skel box'}));

/**
 * Loads a screen's data, then draws it. draw(data, reload) returns the nodes; reload loads again
 * without the skeleton. Answers that arrive after the person has moved on are dropped.
 */
async function screen(view, load, draw) {
  const token = App.token;
  view.replaceChildren(skeleton());
  const run = async quiet => {
    try {
      const data = await load();
      if (token !== App.token) return;
      App.leave.splice(0).forEach(fn => fn());   // the last drawing's timers; this one sets its own
      const y = scrollY;
      view.replaceChildren(...[draw(data, () => run(true))].flat(Infinity).filter(Boolean));
      if (!quiet) view.classList.remove('view-in'), void view.offsetWidth, view.classList.add('view-in');
      if (quiet) scrollTo({top: y});
      reveal(view);
      if (quiet) $$('.reveal', view).forEach(el => el.classList.add('in'));
      const heading = view.querySelector('h1');
      if (heading) document.title = `${heading.textContent} · QuantForge`;
    } catch (e) {
      if (token !== App.token) return;
      if (quiet) return toast(`Could not refresh: ${errText(e)}`, true);
      view.replaceChildren(pageHead({title: 'This page did not load'}),
        banner('error', errText(e), 'Check that the server is running, then try again.', btn('Try again', {kind: 'go', size: 'sm', onClick: () => run(false)})));
    }
  };
  await run(false);
}
/** Called when the person leaves the screen: timers stop. */
function onLeave(fn) { App.leave.push(fn); }
function every(ms, fn) { const t = setInterval(fn, ms); onLeave(() => clearInterval(t)); }

// ── toasts ──────────────────────────────────────────────────────────────────
function toast(text, error = false) {
  let box = $('.toasts');
  if (!box) document.body.append(box = h('div', {class: 'toasts', role: 'status', 'aria-live': 'polite'}));
  const t = h('div', {class: `toast${error ? ' error' : ''}`}, h('span', {}, text));
  box.append(t);
  setTimeout(() => { t.classList.add('out'); t.addEventListener('animationend', () => t.remove()); }, error ? 7000 : 4200);
}

// ── the confirm dialog ──────────────────────────────────────────────────────
/**
 * Asks before an action. With `field`, answers the text typed (or true when left empty and not
 * required); without, true. Cancel answers null. `check` must be ticked; `required` (default
 * true) needs text in the field.
 */
function ask({title, body, field: fieldLabel, required = true, check, confirm, danger}) {
  return new Promise(resolve => {
    const text = fieldLabel ? h('textarea', {class: 'input', rows: '3'}) : null;
    const tick = check ? h('input', {type: 'checkbox'}) : null;
    const yes = btn(confirm, {kind: danger ? 'danger' : 'go', solid: danger, type: 'submit'});
    const update = () => { yes.disabled = Boolean((tick && !tick.checked) || (text && required && !text.value.trim())); };
    const dlg = h('dialog', {class: 'ask', 'aria-label': title},
      h('form', {method: 'dialog'},
        h('button', {class: 'x', type: 'button', 'aria-label': 'Close', onclick: () => finish(null)}, '×'),
        h('h2', {}, title),
        body && h('div', {class: 'body'}, body),
        text && field(fieldLabel, text, {optional: !required}),
        tick && h('label', {class: 'check'}, tick, h('span', {}, check)),
        h('div', {class: 'row end'}, btn('Cancel', {onClick: () => finish(null)}), yes)));
    let done = false;
    const finish = answer => {
      if (done) return;
      done = true;
      dlg.close();
      dlg.remove();
      resolve(answer);
    };
    text && text.addEventListener('input', update);
    tick && tick.addEventListener('change', update);
    dlg.addEventListener('cancel', e => { e.preventDefault(); finish(null); });
    dlg.querySelector('form').addEventListener('submit', e => {
      e.preventDefault();
      if (yes.disabled) return;
      finish(text ? text.value.trim() || true : true);
    });
    update();
    document.body.append(dlg);
    dlg.showModal();
    (text || tick || yes).focus();
  });
}

/** Posts a change and says how it went. Answers the server's reply, or null when it failed. */
async function act(path, body, message, button) {
  try {
    const run = () => api.post(path, body);
    const r = button ? await busy(button, run) : await run();
    if (message) toast(typeof message === 'function' ? message(r) : message);
    return r;
  } catch (e) {
    if (!e.detail) toast(errText(e), true);   // a plan limit has its own prompt
    return null;
  }
}

// ── the line chart ──────────────────────────────────────────────────────────
const SERIES = ['#6D4AFF', '#D9477E', '#12A27E', '#E08A1E', '#2E8BD8', '#9B59D0'];
/** Lines over dates; a benchmark is dashed and grey. Hover reads every line on that day. */
function lineChart({dates, series, money = true, height = 300}) {
  const drawn = series.filter(s => s.values.some(v => v != null));
  if (dates.length < 2 || !drawn.length) return note('Not enough days recorded to draw a line yet.');
  const W = 960, pad = {top: 14, right: 18, bottom: 30, left: money ? 96 : 54};
  const all = drawn.flatMap(s => s.values.filter(v => v != null));
  const min = Math.min(...all), max = Math.max(...all);
  const spread = max - min || Math.abs(max) * 0.02 || 1;
  const lo = min - spread * 0.06, hi = max + spread * 0.06;
  const x = i => pad.left + (i / (dates.length - 1)) * (W - pad.left - pad.right);
  const y = v => pad.top + (1 - (v - lo) / (hi - lo)) * (height - pad.top - pad.bottom);
  const label = v => (money ? fmt.inr(v) : fmt.count(Math.round(v)));
  let k = 0;
  const colours = drawn.map(s => (s.isBenchmark ? '#8C88A8' : SERIES[k++ % SERIES.length]));
  const path = values => {
    let d = '', pen = false;
    values.forEach((v, i) => {
      if (v == null) { pen = false; return; }
      d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      pen = true;
    });
    return d;
  };
  const svg = h('svg:svg', {viewBox: `0 0 ${W} ${height}`, role: 'img',
    'aria-label': `${drawn.map(s => s.name).join(', ')} from ${dates[0]} to ${dates[dates.length - 1]}`});
  const defs = h('svg:defs', {}, h('svg:linearGradient', {id: `fill${App.uid}`, x1: '0', x2: '0', y1: '0', y2: '1'},
    h('svg:stop', {offset: '0', 'stop-color': colours[0], 'stop-opacity': '0.18'}), h('svg:stop', {offset: '1', 'stop-color': colours[0], 'stop-opacity': '0'})));
  svg.append(defs);
  [0, 0.25, 0.5, 0.75, 1].map(t => lo + t * (hi - lo)).forEach(t => {
    svg.append(h('svg:line', {class: 'grid-l', x1: pad.left, x2: W - pad.right, y1: y(t), y2: y(t)}));
    svg.append(h('svg:text', {class: 'axis', x: pad.left - 8, y: y(t) + 4, 'text-anchor': 'end'}, label(t)));
  });
  [0, Math.floor((dates.length - 1) / 2), dates.length - 1].forEach((i, n) =>
    svg.append(h('svg:text', {class: 'axis', x: x(i), y: height - 8, 'text-anchor': n === 0 ? 'start' : n === 2 ? 'end' : 'middle'}, fmt.date(dates[i]))));
  // the first line gets a soft fill beneath it
  const first = drawn[0].values;
  const firstIdx = first.findIndex(v => v != null), lastIdx = first.length - 1 - [...first].reverse().findIndex(v => v != null);
  if (!drawn[0].isBenchmark && first.every((v, i) => v != null || i < firstIdx || i > lastIdx))
    svg.append(h('svg:path', {class: 'area', d: `${path(first)}L${x(lastIdx)},${height - pad.bottom}L${x(firstIdx)},${height - pad.bottom}Z`, fill: `url(#fill${App.uid++})`}));
  drawn.forEach((s, i) => svg.append(h('svg:path', {class: s.isBenchmark ? 'ln bench' : 'ln', d: path(s.values), stroke: colours[i]})));
  const cross = h('svg:line', {class: 'cross', y1: pad.top, y2: height - pad.bottom, visibility: 'hidden'});
  const dots = drawn.map((s, i) => h('svg:circle', {class: 'dotp', r: '4.5', fill: colours[i], visibility: 'hidden'}));
  svg.append(cross, ...dots);

  const legendVals = drawn.map(() => h('b'));
  const dayLabel = h('b');
  const legend = h('div', {class: 'legend'}, drawn.map((s, i) => h('span', {}, h('i', {class: s.isBenchmark ? 'dash' : '', style: {'--c': colours[i]}}), s.name, legendVals[i])), dayLabel);
  const at = i => {
    if (i == null) {
      cross.setAttribute('visibility', 'hidden'); dots.forEach(d => d.setAttribute('visibility', 'hidden'));
      legendVals.forEach(b => (b.textContent = '')); dayLabel.textContent = '';
      return;
    }
    cross.setAttribute('x1', x(i)); cross.setAttribute('x2', x(i)); cross.setAttribute('visibility', 'visible');
    drawn.forEach((s, n) => {
      const v = s.values[i];
      legendVals[n].textContent = v != null ? `: ${label(v)}` : '';
      if (v == null) return dots[n].setAttribute('visibility', 'hidden');
      dots[n].setAttribute('cx', x(i)); dots[n].setAttribute('cy', y(v)); dots[n].setAttribute('visibility', 'visible');
    });
    dayLabel.textContent = fmt.date(dates[i]);
  };
  svg.addEventListener('pointermove', e => {
    const b = svg.getBoundingClientRect();
    const px = ((e.clientX - b.left) / b.width) * W;
    at(Math.max(0, Math.min(dates.length - 1, Math.round(((px - pad.left) / (W - pad.left - pad.right)) * (dates.length - 1)))));
  });
  svg.addEventListener('pointerleave', () => at(null));
  const box = h('div', {class: 'chart'}, legend, svg);
  // the lines trace themselves in when the chart comes into view
  requestAnimationFrame(() => {
    $$('.ln', svg).forEach(p => { try { p.style.setProperty('--len', String(Math.ceil(p.getTotalLength()) + 2)); } catch { /* not laid out */ } });
    if (!reduceMotion) box.classList.add('draw');
  });
  return box;
}

// ── Markdown, built as nodes ────────────────────────────────────────────────
/** The Markdown the review sheets, reports and notes use, built as DOM nodes: never as HTML. */
function markdown(src, {headingStart = 3} = {}) {
  const out = h('div', {class: 'prose'});
  const lines = String(src || '').replace(/\r\n/g, '\n').split('\n');
  const inline = text => {
    const frag = document.createDocumentFragment();
    const re = /(`[^`]+`)|(\*\*[^*]+\*\*|(?<!\w)__[^_]+__(?!\w))|(\*[^*\s][^*]*\*|(?<!\w)_[^_\s][^_]*_(?!\w))|(\[[^\]]+\]\([^)\s]+\))/g;
    let last = 0, m;
    while ((m = re.exec(text))) {
      if (m.index > last) frag.append(text.slice(last, m.index));
      const t = m[0];
      if (m[1]) frag.append(h('code', {}, t.slice(1, -1)));
      else if (m[2]) frag.append(h('strong', {}, inline(t.slice(2, -2))));
      else if (m[3]) frag.append(h('em', {}, inline(t.slice(1, -1))));
      else {
        const [, label, url] = t.match(/^\[([^\]]+)\]\(([^)\s]+)\)$/);
        const safe = /^(https?:|#|\/|mailto:)/i.test(url) && !/^\/\//.test(url);
        frag.append(safe ? h('a', {href: url, rel: 'noopener', target: /^https?:/i.test(url) ? '_blank' : null}, label) : label);
      }
      last = re.lastIndex;
    }
    if (last < text.length) frag.append(text.slice(last));
    return frag;
  };
  const cells = row => row.trim().replace(/^\|/, '').replace(/\|$/, '').split(/(?<!\\)\|/).map(c => c.trim().replace(/\\\|/g, '|'));
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    const fence = line.match(/^\s*(```|~~~)/);
    if (fence) {
      const body = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith(fence[1])) body.push(lines[i++]);
      i++;
      out.append(codeBlock(body.join('\n'), {max: '28rem'}));
      continue;
    }
    const head = line.match(/^(#{1,6})\s+(.*)$/);
    if (head) { out.append(h(`h${Math.min(6, head[1].length + headingStart - 1)}`, {}, inline(head[2].replace(/\s+#+\s*$/, '')))); i++; continue; }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { out.append(h('hr')); i++; continue; }
    if (line.includes('|') && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(lines[i + 1])) {
      const header = cells(line), rows = [];
      i += 2;
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) rows.push(cells(lines[i++]));
      out.append(h('div', {class: 'tbl-wrap'}, h('table', {class: 'tbl compact'},
        h('thead', {}, h('tr', {}, header.map(c => h('th', {}, inline(c))))),
        h('tbody', {}, rows.map(r => h('tr', {}, header.map((_, n) => h('td', {}, inline(r[n] ?? '')))))))));
      continue;
    }
    if (/^\s*>/.test(line)) {
      const body = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) body.push(lines[i++].replace(/^\s*>\s?/, ''));
      out.append(h('blockquote', {}, inline(body.join(' '))));
      continue;
    }
    const bullet = /^\s*([-*+]|\d+[.)])\s+/;
    if (bullet.test(line)) {
      const ordered = /^\s*\d/.test(line);
      const list = h(ordered ? 'ol' : 'ul');
      while (i < lines.length && (bullet.test(lines[i]) || (/^\s{2,}\S/.test(lines[i]) && list.lastChild))) {
        if (bullet.test(lines[i])) list.append(h('li', {}, inline(lines[i].replace(bullet, ''))));
        else list.lastChild.append(' ', inline(lines[i].trim()));
        i++;
      }
      out.append(list);
      continue;
    }
    const para = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,6}\s|\s*```|\s*~~~|\s*>|\s*([-*+]|\d+[.)])\s+)/.test(lines[i])
      && !(lines[i].includes('|') && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1]))) para.push(lines[i++].trim());
    if (!para.length) { out.append(h('p', {}, inline(lines[i++]))); continue; }
    out.append(h('p', {}, inline(para.join(' '))));
  }
  return out;
}

/** The app's shared state: which screen is current (token), what to stop on leaving it. */
const App = {token: 0, leave: [], uid: 0};
const PAGES = {};
