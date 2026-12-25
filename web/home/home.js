// The landing page: who is signed in, the paper money, the pipeline counts, the best
// strategies and the accounts, all from the same APIs the app uses. Every value from the
// server goes in as text, never as HTML. Motion: sections rise in, figures count up, bars
// grow, the nav highlight slides, the light follows the pointer. Reduce Motion turns it off.
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

const inr = new Intl.NumberFormat('en-IN', {style: 'currency', currency: 'INR', maximumFractionDigits: 0});
const whole = new Intl.NumberFormat('en-IN');
const day = new Intl.DateTimeFormat('en-GB', {day: 'numeric', month: 'short', year: 'numeric'});
const dayShort = new Intl.DateTimeFormat('en-GB', {day: 'numeric', month: 'short'});
const asDate = iso => new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
const date = iso => (iso ? day.format(asDate(iso)) : '—');
const pct = n => (n == null ? '—' : `${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(n).toFixed(1)}%`);
const strategyName = t => t.replace(/ rebuild\b/g, '').replace(/ on the .*$/, '').trim();

/** An element with attributes and children; strings become text nodes. */
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'style') Object.entries(v).forEach(([p, val]) => el.style.setProperty(p, val));
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid instanceof Node ? kid : String(kid));
  return el;
}

async function get(path) {
  const r = await fetch(path, {credentials: 'same-origin'});
  if (r.status === 401) { location.replace(`/signin/?next=${encodeURIComponent(location.pathname)}`); throw new Error('signed out'); }
  if (!r.ok) throw new Error(`${path} answered ${r.status}`);
  return r.json();
}

// ── count up ───────────────────────────────────────────────────────────────
function countUp(el, to, format = n => whole.format(Math.round(n)), delay = 0) {
  if (to == null || Number.isNaN(to)) { el.textContent = '—'; return; }
  if (reduce) { el.textContent = format(to); return; }
  setTimeout(() => {
    const t0 = performance.now();
    const step = now => {
      const t = Math.min(1, (now - t0) / 1300);
      el.textContent = format(to * (1 - Math.pow(1 - t, 3)));
      if (t < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }, delay);
}

// ── sections rise in as they come into view ────────────────────────────────
const seen = new IntersectionObserver(entries => entries.forEach(e => {
  if (!e.isIntersecting) return;
  e.target.classList.add('in');
  $$('.flow', e.target).forEach(f => f.classList.add('in'));
  seen.unobserve(e.target);
}), {threshold: 0.15});
$$('.reveal').forEach(el => seen.observe(el));

// ── the navbar: the same sections and menus as the app ───────────────────
QFNav.build($('#nav'));
QFNav.mark('home');
fetch('/api/auth/me', {credentials: 'same-origin'}).then(r => (r.ok ? r.json() : null)).then(me => me && QFNav.lock(me)).catch(() => {});

// ── the light follows the pointer; the main button leans and ripples ───────
const spot = $('#spot');
spot.addEventListener('pointermove', e => {
  const b = spot.getBoundingClientRect();
  spot.style.setProperty('--mx', `${((e.clientX - b.left) / b.width) * 100}%`);
  spot.style.setProperty('--my', `${((e.clientY - b.top) / b.height) * 100}%`);
});
$$('.go').forEach(btn => {
  btn.addEventListener('pointermove', e => {
    if (reduce) return;
    const b = btn.getBoundingClientRect();
    btn.style.setProperty('--gx', `${((e.clientX - b.left) / b.width - 0.5) * 6}px`);
    btn.style.setProperty('--gy', `${((e.clientY - b.top) / b.height - 0.5) * 4}px`);
  });
  btn.addEventListener('pointerleave', () => { btn.style.removeProperty('--gx'); btn.style.removeProperty('--gy'); });
  btn.addEventListener('pointerdown', e => {
    if (reduce) return;
    const b = btn.getBoundingClientRect(), size = Math.max(b.width, b.height) / 2;
    const r = h('span', {class: 'ripple', style: {width: `${size}px`, height: `${size}px`,
      left: `${e.clientX - b.left - size / 2}px`, top: `${e.clientY - b.top - size / 2}px`}});
    btn.append(r);
    r.addEventListener('animationend', () => r.remove());
  });
});

// ── who is signed in, and signing out ──────────────────────────────────────
const hour = new Date().getHours();
$('#hello').textContent = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
$('#foot-date').textContent = day.format(new Date());
get('/api/auth/me').then(me => {
  $('#who').textContent = me.username;
  $('#hello-name').textContent = me.username;
  $('#avatar').textContent = me.username.slice(0, 1).toUpperCase();
}).catch(() => {});

$('#signout').addEventListener('click', async () => {
  const csrf = (document.cookie.match(/(?:^|;\s*)qf_csrf=([^;]+)/) || [])[1] || '';
  await fetch('/api/auth/logout', {method: 'POST', credentials: 'same-origin', headers: {'X-CSRF-Token': decodeURIComponent(csrf)}}).catch(() => {});
  location.replace('/welcome/');
});

// ── the data ───────────────────────────────────────────────────────────────
function problem(text) { const e = $('#error'); e.textContent = text; e.hidden = false; }

async function load() {
  const [overview, strategies, papers] = await Promise.all([
    get('/api/overview').catch(e => { problem(`The accounts did not load: ${e.message}.`); return null; }),
    get('/api/strategies').catch(e => { problem(`The strategies did not load: ${e.message}.`); return []; }),
    get('/api/papers').catch(e => { problem(`The papers did not load: ${e.message}.`); return []; }),
  ]);
  const accounts = overview ? overview.accounts.filter(a => !a.error) : [];

  // money
  if (overview) {
    countUp($('#money'), overview.money, n => inr.format(n), 300);
    $('#through').textContent = overview.data_through ? dayShort.format(asDate(overview.data_through)) : '—';
    const started = accounts.reduce((s, a) => s + a.starting_capital, 0);
    $('#money-sub').textContent = accounts.length
      ? `from ${inr.format(started)} across ${accounts.length} account${accounts.length === 1 ? '' : 's'}`
      : 'No paper accounts yet';
    drawAccountBars(accounts);
  } else {
    $('#money').textContent = '—';
    $('#money-sub').textContent = 'Not loaded';
  }

  // headline figures and pipeline counts
  const runs = strategies.reduce((s, x) => s + x.runs.length, 0);
  const read = papers.filter(p => !['imported', 'downloaded'].includes(p.step)).length;
  const extracted = papers.filter(p => p.specs && p.specs.length).length;
  const waiting = overview ? overview.reviews_waiting.reduce((s, r) => s + r.orders, 0) + (overview.approvals_waiting || 0) : null;
  const figures = {papers: papers.length, strategies: strategies.length, runs, accounts: accounts.length, waiting};
  $$('[data-k]').forEach((el, i) => countUp(el, figures[el.dataset.k], undefined, 200 + i * 90));
  if (waiting) $('#waiting-stat').classList.add('on');
  const steps = {found: papers.length, read, extracted, runs, accounts: accounts.length};
  $$('[data-step]').forEach((el, i) => countUp(el, steps[el.dataset.step], undefined, 500 + i * 220));

  $('#first').hidden = papers.length > 0 || accounts.length > 0;
  drawAccounts(accounts);
  await drawStrategies(strategies);
}

function drawAccountBars(accounts) {
  const box = $('#acct-bars');
  box.replaceChildren();
  if (!accounts.length) return;
  const shown = accounts.slice(0, 8);
  // Nothing has moved yet (new accounts): say so, and keep the bars short.
  const flat = shown.every(a => Math.abs(a.return_since_start_pct) < 0.05);
  box.classList.toggle('flat', flat);
  if (flat) {
    const first = shown.map(a => a.start).sort()[0];
    $('#money-sub').textContent += ` · no change yet since ${date(first)}`;
  }
  const most = Math.max(1, ...shown.map(a => Math.abs(a.return_since_start_pct)));
  shown.forEach((a, i) => {
    const r = a.return_since_start_pct;
    box.append(h('div', {class: `acct-bar ${r >= 0 ? 'up' : 'down'}`, title: `${a.account}: ${pct(r)} since ${date(a.start)}`},
      h('b', {}, pct(r)),
      h('div', {class: 'col', style: {'--h': `${12 + (Math.abs(r) / most) * 70}%`, '--d': `${0.5 + i * 0.08}s`}}),
      h('small', {}, a.account)));
  });
}

function drawAccounts(accounts) {
  const list = $('#accounts');
  list.replaceChildren();
  if (!accounts.length) {
    list.append(h('li', {class: 'empty'}, 'No paper accounts yet. A strategy that passes its backtest can start one.'));
    return;
  }
  const most = Math.max(1, ...accounts.map(a => Math.abs(a.return_since_start_pct)));
  accounts.slice(0, 6).forEach((a, i) => {
    const r = a.return_since_start_pct, bench = a.benchmark_return_since_start_pct;
    list.append(h('li', {style: {'--d': `${0.1 + i * 0.07}s`}},
      h('a', {href: `/app/#/accounts/${encodeURIComponent(a.account)}`},
        h('span', {class: 'name'}, a.account),
        h('span', {class: 'fig'}, inr.format(a.value), ' ', h('span', {class: r >= 0 ? 'up-ink' : 'down-ink'}, pct(r))),
        h('span', {class: 'meta'},
          h('span', {class: 'meter', style: {'--w': `${(Math.abs(r) / most) * 100}%`, '--c': r >= 0 ? 'var(--mint)' : 'var(--red)', '--d': `${0.3 + i * 0.07}s`}}),
          bench != null ? h('span', {}, `${a.benchmark_label} ${pct(bench)}`) : null,
          a.replay ? h('span', {class: 'tag'}, 'replay') : null,
          a.frozen ? h('span', {class: 'tag warn'}, 'frozen') : null,
          a.orders_waiting ? h('span', {class: 'tag warn'}, `${a.orders_waiting} to review`) : null))));
  });
}

async function drawStrategies(strategies) {
  const list = $('#strategies');
  if (!strategies.length) {
    list.replaceChildren(h('li', {class: 'empty'}, 'No strategies yet. Import a paper to extract the first one.'));
    return;
  }
  const details = await Promise.all(strategies.slice(0, 12).map(s =>
    get(`/api/strategies/${encodeURIComponent(s.id)}`).catch(() => ({...s, score: null}))));
  details.sort((a, b) => (b.score?.passed ?? -1) - (a.score?.passed ?? -1));
  list.replaceChildren();
  details.slice(0, 6).forEach((s, i) => {
    const sc = s.score;
    const gain = sc ? sc.final_capital - sc.starting_capital : null;
    const marks = sc ? Array.from({length: sc.out_of}, (_, k) =>
      h('i', {class: k < sc.passed ? 'on' : '', style: {'--d': `${0.3 + i * 0.07 + k * 0.08}s`}})) : [];
    list.append(h('li', {style: {'--d': `${0.1 + i * 0.07}s`}},
      h('a', {href: `/app/#/strategies/${encodeURIComponent(s.id)}`},
        h('span', {class: 'name', title: s.title}, strategyName(s.title)),
        h('span', {class: 'fig'}, sc ? h('span', {class: gain >= 0 ? 'up-ink' : 'down-ink'}, inr.format(sc.final_capital)) : 'not scored'),
        h('span', {class: 'meta'},
          sc ? h('span', {class: 'marks', 'aria-label': `${sc.passed} of ${sc.out_of} marks passed`}, marks) : null,
          h('span', {}, sc ? `${sc.passed} of ${sc.out_of} marks` : `${s.runs.length} run${s.runs.length === 1 ? '' : 's'}`),
          sc ? h('span', {}, `from ${inr.format(sc.starting_capital)}`) : null))));
  });
}

load();
