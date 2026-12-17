// The app shell: the grouped navbar, who is signed in, the live-price light, and the hash router
// that draws one screen at a time into <main>. "#/" is the dashboard at "/".
'use strict';

const GROUPS = QFNav.GROUPS;

const PARENTS = {
  papers: ['papers', 'Papers'], specs: ['papers', 'Papers'], strategies: ['strategies', 'Strategies'],
  backtests: ['backtests', 'Backtests'], contracts: ['backtests', 'Backtests'], accounts: ['accounts', 'Accounts'],
  replays: ['replays', 'Replays'], legal: ['legal', 'Legal pages'],
  admin: ['admin', 'People'], 'admin-paper': ['admin', 'People'], 'admin-spec': ['admin', 'People'],
};

function readRoute() {
  const raw = location.hash.replace(/^#\/?/, '');
  const [pathPart, queryPart = ''] = raw.split('?');
  const parts = pathPart.split('/').filter(Boolean).map(p => { try { return decodeURIComponent(p); } catch { return p; } });
  return {path: parts.join('/'), parts, query: new URLSearchParams(queryPart)};
}

/** The screen for an address, or null when nothing lives there. */
function pick(route) {
  const [first = '', id] = route.parts;
  if (route.parts.length > 2) return null;
  if (id != null) {
    if (first === 'papers' && id === 'import') return v => PAGES.importPaper(v);
    const one = {papers: 'paper', specs: 'spec', strategies: 'strategy', backtests: 'backtest', contracts: 'contract',
      accounts: 'account', replays: 'replay', legal: 'legalDoc',
      admin: 'adminUser', 'admin-paper': 'adminPaper', 'admin-spec': 'adminSpec'}[first];
    return one ? v => PAGES[one](v, id, route) : null;
  }
  const all = {papers: 'papers', pipeline: 'pipeline', jobs: 'jobs', strategies: 'strategies', backtests: 'backtests',
    accounts: 'accounts', replays: 'replays', reviews: 'reviews', agent: 'agent', audit: 'audit', system: 'system',
    plans: 'plans', keys: 'keys', legal: 'legal', charts: 'charts', admin: 'admin'}[first];
  return all ? v => PAGES[all](v, route) : null;
}

function render() {
  const route = readRoute();
  if (!route.parts.length) { location.replace('/'); return; }
  App.leave.splice(0).forEach(fn => fn());
  App.token++;
  App.route = route;
  QFNav.close();
  QFNav.mark(route.parts[0], route.path);
  $('#frame').classList.toggle('wide', route.parts[0] === 'charts');
  const view = $('#view');
  const draw = pick(route);
  const parent = PARENTS[route.parts[0]];
  const back = route.parts.length === 2 && parent && !(route.parts[0] === 'papers' && route.parts[1] === 'import')
    ? h('a', {class: 'back', href: `#/${parent[0]}`}, `Back to ${parent[1]}`) : null;
  if (!draw) {
    document.title = 'Not found · QuantForge';
    view.replaceChildren(pageHead({title: 'No page lives at this address', sub: 'Pick a page from the navbar.'}),
      h('div', {}, btn('Go to the dashboard', {kind: 'go', href: '/'})));
    return;
  }
  const inner = h('div', {style: {display: 'grid', gap: '1.5rem', 'min-width': '0'}});
  view.replaceChildren(...[back, inner].filter(Boolean));
  const title = (GROUPS.flatMap(g => g.pages).find(p => p[0] === route.path) || [])[1];
  document.title = `${title || fmt.nice(route.parts[route.parts.length - 1])} · QuantForge`;
  Promise.resolve(draw(inner)).then(() => {
    const heading = inner.querySelector('h1');
    if (heading && !inner.querySelector('.skel-page')) document.title = `${heading.textContent} · QuantForge`;
  }).catch(e => inner.replaceChildren(banner('error', 'This page failed', errText(e))));
}

// ── who is signed in, live prices, footer ───────────────────────────────────
function shell() {
  QFNav.build($('#nav'));
  api.get('/api/auth/me').then(me => {
    $('#me-name').textContent = me.username;
    $('#avatar').textContent = me.username.slice(0, 1).toUpperCase();
  }).catch(() => {});
  $('#signout').addEventListener('click', async () => {
    await api.send('/api/auth/logout', {method: 'POST'}).catch(() => {});
    location.href = '/welcome/';
  });
  Plan.mine().then(me => {
    QFNav.lock(me);
    $('#me-plan').textContent = me.label;
  }).catch(() => {});
  api.get('/api/system').then(s => {
    if (s.live_prices_included === false) {
      const light = $('#live');
      light.classList.add('locked');
      light.title = 'Live prices are part of the Pro plan';
      light.setAttribute('role', 'button');
      light.tabIndex = 0;
      $('#live span').textContent = '🔒 Live prices';
      const open = () => upgradePrompt(lockedDetail('live_prices'));
      light.addEventListener('click', open);
      light.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); } });
      return;
    }
    const age = s.live_newest ? (Date.now() - new Date(s.live_newest).getTime()) / 1000 : Infinity;
    const on = s.live_prices > 0 && age <= s.feed_stale_after_seconds;
    $('#live').classList.toggle('on', on);
    $('#live span').textContent = on ? 'Live prices on' : 'Live prices off';
  }).catch(() => {});
  $('#disclaimer').textContent = DISCLAIMER;
  $('#legal-links').replaceChildren(...LEGAL_DOCS.map(d => h('a', {href: `#/legal/${d.slug}`}, d.title)));
}

shell();
addEventListener('hashchange', () => { render(); scrollTo({top: 0}); });
render();
