// The navbar shared by the dashboard (/) and the app (/app/): each section opens a menu of its
// pages on hover or tap, the highlight slides to the item under the pointer, Escape or a click
// elsewhere closes it. Self-contained, so any page can load it beside its own script.
// Use: QFNav.build(navElement, {current}) — current is the first part of the app route, or 'home'.
'use strict';

window.QFNav = (() => {
  const GROUPS = [
    {title: 'Research', owns: ['papers', 'specs', 'pipeline', 'jobs'], pages: [
      ['papers/import', 'Import a paper', 'Upload a PDF or bring a paper in from arXiv'],
      ['papers', 'Papers', 'Every paper and its place in the pipeline'],
      ['pipeline', 'Pipeline', 'Papers moving from found to read to extracted'],
      ['jobs', 'Jobs', 'Imports, reads and extractions running or done'],
    ]},
    {title: 'Strategies', owns: ['strategies', 'backtests', 'contracts', 'charts'], pages: [
      ['strategies', 'Strategies', 'Each strategy, the evidence behind it and its marks'],
      ['backtests', 'Backtests', 'Every run, case by case, with the final capital'],
      ['charts', 'Charts', 'Any NSE share against Nifty 200, with the paper fills marked'],
    ]},
    {title: 'Paper trading', owns: ['accounts', 'reviews', 'replays'], pages: [
      ['accounts', 'Accounts', 'Simulated accounts, their holdings and fills'],
      ['reviews', 'Reviews', 'Approve or reject proposed orders on review day'],
      ['replays', 'Replays', 'Past days run through the rules as a rehearsal'],
    ]},
    {title: 'Agent', owns: ['agent', 'audit'], pages: [
      ['agent', 'Agent', 'The daily note, the chat and requests waiting for you'],
      ['audit', 'Audit log', 'Every agent action and sign-in, kept unchanged'],
    ]},
  ];

  const el = (tag, attrs = {}, ...kids) => {
    const node = document.createElement(tag);
    Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
    kids.forEach(k => node.append(k));
    return node;
  };

  function close() {
    document.querySelectorAll('.grp.open, .me.open').forEach(t => {
      t.classList.remove('open');
      t.querySelector('button').setAttribute('aria-expanded', 'false');
    });
  }

  /** Opens on hover (mouse) and on click or tap; a click right after a hover keeps it open. */
  function toggleable(t, hover) {
    const b = t.querySelector('button');
    b.addEventListener('click', e => {
      e.stopPropagation();
      const hovered = Date.now() - (Number(t.dataset.hoverAt) || 0) < 500;
      const open = hovered || !t.classList.contains('open');
      close();
      t.classList.toggle('open', open);
      b.setAttribute('aria-expanded', String(open));
    });
    if (!hover) return;
    t.addEventListener('pointerenter', e => {
      if (e.pointerType !== 'mouse' || t.classList.contains('open')) return;
      close();
      t.classList.add('open');
      b.setAttribute('aria-expanded', 'true');
      t.dataset.hoverAt = String(Date.now());
    });
    t.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse') { t.classList.remove('open'); b.setAttribute('aria-expanded', 'false'); } });
  }

  /** The highlight slides to this item when it is pointed at or focused. */
  function follow(nav, a) {
    const move = () => {
      const glow = nav.querySelector('.nav-glow');
      glow.style.width = `${a.offsetWidth}px`;
      glow.style.transform = `translateX(${a.offsetLeft - nav.scrollLeft}px)`;
      glow.style.opacity = '1';
    };
    a.addEventListener('pointerenter', move);
    a.addEventListener('focus', move);
  }

  function build(nav) {
    nav.replaceChildren();
    const glow = el('span', {class: 'nav-glow', 'aria-hidden': 'true'});
    nav.append(el('a', {href: '/', 'data-nav': 'home'}, 'Home'));
    GROUPS.forEach(g => {
      const menu = el('div', {class: 'menu', role: 'menu'});
      g.pages.forEach(([path, label, what]) =>
        menu.append(el('a', {href: `/app/#/${path}`, role: 'menuitem', 'data-path': path}, el('b', {}, label), el('span', {}, what))));
      nav.append(el('div', {class: 'grp', 'data-owns': g.owns.join(' ')},
        el('button', {type: 'button', 'aria-haspopup': 'true', 'aria-expanded': 'false'}, g.title), menu));
    });
    nav.append(el('a', {href: '/app/#/plans', 'data-nav': 'plans'}, 'Plans'), glow);

    nav.querySelectorAll('.grp').forEach(t => toggleable(t, true));
    const me = document.querySelector('.me');
    if (me) toggleable(me, false);
    document.addEventListener('click', e => { if (!e.target.closest('.grp, .me')) close(); });
    document.addEventListener('keydown', e => { if (e.key === 'Escape') close(); });
    nav.querySelectorAll(':scope > a, .grp > button').forEach(a => follow(nav, a));
    nav.addEventListener('pointerleave', () => { glow.style.opacity = '0'; });
  }

  /** Marks the section and page shown now: first is the route's first part ('home' on the dashboard). */
  function mark(first, path = '') {
    document.querySelectorAll('.nav .grp').forEach(g => g.classList.toggle('on', g.dataset.owns.split(' ').includes(first)));
    document.querySelectorAll('.nav > a').forEach(a => a.classList.toggle('on', a.dataset.nav === first.split('-')[0]));
    document.querySelectorAll('.nav .menu a[data-path]').forEach(a => a.classList.toggle('on', a.dataset.path === path));
  }

  /** The Admin entry, for admins only. The server refuses everyone else whatever the page shows. */
  function admin(is) {
    const nav = document.querySelector('.nav');
    if (!is || !nav || nav.querySelector('[data-nav="admin"]')) return;
    const a = el('a', {href: '/app/#/admin', 'data-nav': 'admin'}, 'Admin');
    nav.insertBefore(a, nav.querySelector('.nav-glow'));
    a.classList.toggle('on', /^#\/admin/.test(location.hash));
    follow(nav, a);
  }

  /** A lock on what this person's plan leaves out. The entry stays: nothing is hidden. */
  function lock(plan) {
    admin(plan.is_admin);
    const item = document.querySelector('.nav .menu a[data-path="agent"]');
    if (!item) return;
    item.classList.toggle('locked', !plan.agent_chat);
    item.closest('.grp').classList.toggle('locked', !plan.agent_chat);
    if (!plan.agent_chat) item.querySelector('span').textContent = 'Part of the Pro plan';
  }

  return {GROUPS, build, mark, close, lock};
})();
