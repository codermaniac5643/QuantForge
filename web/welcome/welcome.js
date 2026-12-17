// The public landing page, the same for every visitor. Its one request is for the public plan prices.
// Motion: the top bar turns to glass on scroll, the nav highlight and the evidence switch
// slide, sections rise in, the hero scene leans away from the pointer, feature cards tilt
// toward it, buttons lean and ripple. Reduce Motion turns it off.
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

// ── the top bar turns to glass once you scroll ─────────────────────────────
const topBar = $('#top');
const onScroll = () => topBar.classList.toggle('scrolled', scrollY > 8);
addEventListener('scroll', onScroll, {passive: true});
onScroll();

// ── the nav highlight slides to the link under the pointer ─────────────────
const links = $('.links'), glow = $('.glow');
$$('.links a').forEach(a => {
  const move = () => {
    glow.style.width = `${a.offsetWidth}px`;
    glow.style.transform = `translateX(${a.offsetLeft}px)`;
    glow.style.opacity = '1';
  };
  a.addEventListener('pointerenter', move);
  a.addEventListener('focus', move);
});
links.addEventListener('pointerleave', () => { glow.style.opacity = '0'; });

// ── sections rise in as they come into view ────────────────────────────────
const seen = new IntersectionObserver(entries => entries.forEach(e => {
  if (!e.isIntersecting) return;
  e.target.classList.add('in');
  seen.unobserve(e.target);
}), {threshold: 0.2});
$$('.reveal, #steps, #marks').forEach(el => seen.observe(el));

// ── the hero figure counts up once its card has appeared ───────────────────
const inr = new Intl.NumberFormat('en-IN', {style: 'currency', currency: 'INR', maximumFractionDigits: 0});
$$('[data-count]').forEach(el => {
  const to = parseFloat(el.dataset.count);
  if (reduce) { el.textContent = inr.format(to); return; }
  setTimeout(() => {
    const t0 = performance.now();
    const step = now => {
      const t = Math.min(1, (now - t0) / 1600);
      el.textContent = inr.format(to * (1 - Math.pow(1 - t, 3)));
      if (t < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }, 5000);
});

// ── the scene: a light follows the pointer, the cards lean away from it ────
const scene = $('#scene');
const depth = {'.paper-card': 14, '.rule-card': 22, '.curve-card': 18};
scene.addEventListener('pointermove', e => {
  const b = scene.getBoundingClientRect();
  const x = (e.clientX - b.left) / b.width, y = (e.clientY - b.top) / b.height;
  scene.style.setProperty('--mx', `${x * 100}%`);
  scene.style.setProperty('--my', `${y * 100}%`);
  if (reduce) return;
  for (const [sel, d] of Object.entries(depth)) {
    const card = $(sel, scene);
    card.style.setProperty('--px', `${(0.5 - x) * d}px`);
    card.style.setProperty('--py', `${(0.5 - y) * d}px`);
  }
});
scene.addEventListener('pointerleave', () => Object.keys(depth).forEach(sel => {
  const card = $(sel, scene);
  card.style.removeProperty('--px');
  card.style.removeProperty('--py');
}));

// ── feature cards tilt toward the pointer, with a light under it ───────────
$$('.feat').forEach(card => {
  card.addEventListener('pointermove', e => {
    const b = card.getBoundingClientRect();
    const x = (e.clientX - b.left) / b.width, y = (e.clientY - b.top) / b.height;
    card.style.setProperty('--mx', `${x * 100}%`);
    card.style.setProperty('--my', `${y * 100}%`);
    if (reduce) return;
    card.style.setProperty('--rx', `${(0.5 - y) * 6}deg`);
    card.style.setProperty('--ry', `${(x - 0.5) * 8}deg`);
  });
  card.addEventListener('pointerleave', () => { card.style.removeProperty('--rx'); card.style.removeProperty('--ry'); });
});

// ── buttons lean toward the pointer and ripple where pressed ───────────────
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
    const b = btn.getBoundingClientRect(), size = Math.max(b.width, b.height) / 2, r = document.createElement('span');
    r.className = 'ripple';
    r.style.width = r.style.height = `${size}px`;
    r.style.left = `${e.clientX - b.left - size / 2}px`;
    r.style.top = `${e.clientY - b.top - size / 2}px`;
    btn.append(r);
    r.addEventListener('animationend', () => r.remove());
  });
});

// ── the evidence switch: three things the extraction does ──────────────────
const EXAMPLES = {
  found: {
    quote: '“We go long an asset when its past 12-month excess return is positive, and short it otherwise.”',
    label: 'QuantForge keeps',
    out: 'signal = return(12 months) > 0 → long\nsource  = §3.2, page 7',
    tag: ['good', 'Rule kept, with its page'],
  },
  gap: {
    quote: '“Each position is scaled so that its weight is TargetVol / σ, where σ is the asset’s volatility.”',
    label: 'QuantForge flags',
    out: 'TargetVol = not defined in the paper\nstatus    = waiting for your decision',
    tag: ['warn', 'Flagged: a variable the paper never defines'],
  },
  date: {
    quote: '“Our sample runs from January 1985 to December 2015.”',
    label: 'QuantForge removes',
    out: 'in-sample 2000–2015   ✗\nthe paper states no in-sample split',
    tag: ['bad', 'Removed: not in the paper'],
  },
};
const panel = $('#ev-panel'), ind = $('.ev-ind');
function showExample(key, animate = true) {
  const ex = EXAMPLES[key];
  $('#ev-quote').textContent = ex.quote;
  $('#ev-label').textContent = ex.label;
  $('#ev-out').textContent = ex.out;
  const tag = $('#ev-tag');
  tag.className = `ev-tag ${ex.tag[0]}`;
  tag.textContent = ex.tag[1];
  $$('.ev-tabs button').forEach(b => b.setAttribute('aria-selected', String(b.dataset.ev === key)));
  const on = $(`.ev-tabs button[data-ev="${key}"]`);
  ind.style.width = `${on.offsetWidth}px`;
  ind.style.transform = `translateX(${on.offsetLeft - 5}px)`;
  if (animate && !reduce) { panel.classList.remove('swap'); void panel.offsetWidth; panel.classList.add('swap'); }
}
let current = 'found', paused = false;
$$('.ev-tabs button').forEach(b => b.addEventListener('click', () => { paused = true; current = b.dataset.ev; showExample(current); }));
showExample(current, false);
addEventListener('resize', () => showExample(current, false));
// Steps through the three on its own until someone picks one.
if (!reduce) setInterval(() => {
  if (paused || document.hidden) return;
  const keys = Object.keys(EXAMPLES);
  current = keys[(keys.indexOf(current) + 1) % keys.length];
  showExample(current);
}, 4500);

// ── only one question open at a time ───────────────────────────────────────
$$('.qs details').forEach(d => d.addEventListener('toggle', () => {
  if (d.open) $$('.qs details').forEach(o => { if (o !== d) o.open = false; });
}));

// ── pricing: every amount and limit comes from the server ──────────────────
function el(tag, cls, ...kids) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  node.append(...kids);
  return node;
}
fetch('/api/plans').then(r => (r.ok ? r.json() : Promise.reject(new Error(r.status)))).then(c => {
  let period = 'monthly';
  const included = p => {
    const x = p.extractions;
    return [
      x.limit == null ? 'Paid extractions: no limit set' : `${x.limit} paid extractions ${x.per === 'month' ? 'a month' : 'in total'}`,
      p.agent_chat ? 'Agent chat, daily note and requests' : null,
      p.live_prices ? 'Live prices' : null,
      'Your own private data',
      'Your own API keys (optional)',
    ].filter(Boolean);
  };
  const draw = () => $('#prices').replaceChildren(...c.plans.map(p => {
    const yearly = period === 'yearly';
    const cta = el('a', p.monthly ? 'ghost big' : 'go', el('span', '', p.monthly ? `Start free, then ${p.label}` : 'Start free'));
    cta.href = '/signin/#signup';
    return el('article', 'price-card',
      el('h3', '', p.label),
      el('p', 'amount', el('b', '', p.price_announced === false ? '---' : inr.format(yearly ? p.yearly : p.monthly)), ` a ${yearly ? 'year' : 'month'}`),
      el('p', 'saving', !p.monthly ? 'No card needed' : p.price_announced === false ? 'Price to be announced' : yearly ? `Saves ${inr.format(p.yearly_saves)} (${p.yearly_discount_percent}% off)` : `or ${inr.format(p.yearly)} a year`),
      el('ul', '', ...included(p).map(t => el('li', '', t))),
      cta);
  }));
  $$('#pricing [data-period]').forEach(b => b.addEventListener('click', () => {
    period = b.dataset.period;
    $$('#pricing [data-period]').forEach(o => o.setAttribute('aria-pressed', String(o === b)));
    draw();
  }));
  $('#price-note').textContent = `Yearly is twelve months less ${c.yearly_discount_percent}%.`;
  draw();
  $('#pricing').hidden = false;
}).catch(() => { $('.links a[href="#pricing"]').hidden = true; });
