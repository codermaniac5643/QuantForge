// Sign in or create an account, then go back to the page that sent us here (only a path on
// this server). The motion: figures count up, a light follows the pointer, the main button
// presses, leans and turns into a spinner then a tick, and the two forms slide between each
// other. Reduce Motion turns all of it off.
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
let minPassword = 12;

function nextPage() {
  const n = new URLSearchParams(location.search).get('next') || '/';
  return n.startsWith('/') && !n.startsWith('//') && !n.includes('\\') ? n : '/';
}

// ── what the server allows ────────────────────────────────────────────────
fetch('/api/auth/options', {credentials: 'same-origin'})
  .then(r => (r.ok ? r.json() : null))
  .then(o => {
    if (!o) return;
    minPassword = o.min_password_length;
    $('#signup [name=password]').placeholder = `At least ${minPassword} characters`;
    if (o.sso) {
      $$('[data-sso-only]').forEach(el => { el.hidden = false; });
      $$('.provider').forEach(a => { a.href = `/api/auth/sso/start?provider=${a.dataset.provider}&next=${encodeURIComponent(nextPage())}`; });
    }
    if (o.signup) {
      $$('[data-signup-only]').forEach(el => { el.hidden = false; });
      if (location.hash === '#signup') { $('#signin').hidden = true; $('#signup').hidden = false; }
    }
  })
  .catch(() => {});

// ── figures count up ──────────────────────────────────────────────────────
const inr = new Intl.NumberFormat('en-IN', {style: 'currency', currency: 'INR', maximumFractionDigits: 0});
function show(el, n) {
  const f = el.dataset.format;
  el.textContent = f === 'inr' ? inr.format(n) : f === '2dp' ? n.toFixed(2) : Math.round(n).toLocaleString('en-IN');
}
$$('[data-count]').forEach((el, i) => {
  const to = parseFloat(el.dataset.count);
  if (reduce) return show(el, to);
  setTimeout(() => {
    const t0 = performance.now();
    const step = now => {
      const t = Math.min(1, (now - t0) / 1400);
      show(el, to * (1 - Math.pow(1 - t, 3)));
      if (t < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }, 600 + i * 150);
});

// ── a light follows the pointer; the cards lean away from it ──────────────
const art = $('#art');
art.addEventListener('pointermove', e => {
  const b = art.getBoundingClientRect();
  const x = (e.clientX - b.left) / b.width, y = (e.clientY - b.top) / b.height;
  art.style.setProperty('--mx', `${x * 100}%`);
  art.style.setProperty('--my', `${y * 100}%`);
  if (reduce) return;
  $$('.card', art).forEach(c => {
    const d = +c.dataset.depth;
    c.style.setProperty('--px', `${(0.5 - x) * d}px`);
    c.style.setProperty('--py', `${(0.5 - y) * d}px`);
  });
});
art.addEventListener('pointerleave', () => $$('.card', art).forEach(c => { c.style.removeProperty('--px'); c.style.removeProperty('--py'); }));

// ── the main button leans toward the pointer and ripples where pressed ────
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
    const b = btn.getBoundingClientRect(), r = document.createElement('span');
    const size = Math.max(b.width, b.height) / 2;
    r.className = 'ripple';
    r.style.width = r.style.height = `${size}px`;
    r.style.left = `${e.clientX - b.left - size / 2}px`;
    r.style.top = `${e.clientY - b.top - size / 2}px`;
    btn.appendChild(r);
    r.addEventListener('animationend', () => r.remove());
  });
});

// ── show / hide password ──────────────────────────────────────────────────
$$('.eye').forEach(eye => eye.addEventListener('click', () => {
  const input = eye.parentElement.querySelector('input');
  const showing = input.type === 'text';
  input.type = showing ? 'password' : 'text';
  eye.setAttribute('aria-pressed', String(!showing));
  eye.setAttribute('aria-label', showing ? 'Show password' : 'Hide password');
}));

// ── password strength (a guide only: the server checks length and the username) ──
const pw = $('#signup [name=password]');
pw.addEventListener('input', () => {
  const v = pw.value;
  const score = !v ? 0 : [v.length >= minPassword, /[A-Z]/.test(v) && /[a-z]/.test(v), /\d/.test(v), /[^A-Za-z0-9]/.test(v)].filter(Boolean).length || 1;
  const colors = ['#D14343', '#E08A1E', '#6D4AFF', '#12A27E'];
  $$('.strength i').forEach((bar, i) => { bar.classList.toggle('on', i < score); bar.style.setProperty('--c', colors[score - 1] || colors[0]); });
  $('.strength-word').textContent = v ? ['Weak', 'Fair', 'Good', 'Strong'][score - 1] : '';
});

// ── switch between the forms, sliding the way you are going ───────────────
const stage = $('#stage');
function go(to) {
  const from = to === 'signup' ? $('#signin') : $('#signup');
  const next = $('#' + to);
  const forward = to === 'signup';
  stage.style.height = `${from.offsetHeight}px`;
  next.hidden = false;
  next.className = 'view ' + (forward ? 'enter-right' : 'enter-left');
  from.className = 'view leaving ' + (forward ? 'leave-left' : 'leave-right');
  requestAnimationFrame(() => { stage.style.height = `${next.offsetHeight}px`; });
  setTimeout(() => { from.hidden = true; from.className = 'view'; stage.style.height = ''; }, reduce ? 0 : 460);
  history.replaceState(null, '', location.search + (forward ? '#signup' : ''));
  setTimeout(() => next.querySelector('input').focus({preventScroll: true}), reduce ? 0 : 300);
}
$$('[data-go]').forEach(b => b.addEventListener('click', () => go(b.dataset.go)));

// ── sending ───────────────────────────────────────────────────────────────
function bad(input, text) {
  const wrap = input.closest('.field');
  wrap.classList.remove('bad'); void wrap.offsetWidth; wrap.classList.add('bad');
  wrap.querySelector('.hint').textContent = text;
}
function clear(form) {
  $$('.field', form).forEach(f => { f.classList.remove('bad'); });
  $$('.field .hint', form).forEach(h => { h.textContent = ''; });
  $('.msg', form).hidden = true;
}
function say(form, text) { const m = $('.msg', form); m.className = 'msg err'; m.textContent = text; m.hidden = !text; }

async function send(form, url, checks) {
  clear(form);
  if (!checks(form)) return;
  const btn = $('.go', form);
  btn.classList.add('busy'); btn.disabled = true; $('.sr', btn).textContent = 'Working';
  const username = form.username.value.trim(), password = form.password.value;
  try {
    const r = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'},
      credentials: 'same-origin', body: JSON.stringify({username, password, ...(form.email && form.email.value.trim() ? {email: form.email.value.trim()} : {})})});
    if (r.ok) {
      btn.classList.replace('busy', 'ok'); $('.sr', btn).textContent = 'Done';
      setTimeout(() => location.replace(nextPage()), reduce ? 0 : 500);
      return;
    }
    const data = await r.json().catch(() => ({}));
    say(form, data.detail || `That did not work (${r.status})`);
    if (url.endsWith('login')) { form.password.value = ''; form.password.focus(); }
  } catch {
    say(form, 'The QuantForge server is not answering. Is `quantforge serve` running?');
  }
  btn.classList.remove('busy'); btn.disabled = false; $('.sr', btn).textContent = '';
}

$('#signin').addEventListener('submit', e => {
  e.preventDefault();
  send(e.target, '/api/auth/login', f => {
    let ok = true;
    if (!f.username.value.trim()) { bad(f.username, 'Enter your username or email.'); ok = false; }
    if (!f.password.value) { bad(f.password, 'Enter your password.'); ok = false; }
    return ok;
  });
});

$('#signup').addEventListener('submit', e => {
  e.preventDefault();
  send(e.target, '/api/auth/signup', f => {
    let ok = true;
    const name = f.username.value.trim().toLowerCase();
    if (!/^[a-z0-9._-]{3,64}$/.test(name)) { bad(f.username, '3 to 64 characters: letters, digits, . _ or -'); ok = false; }
    if (f.password.value.length < minPassword) { bad(f.password, `Use at least ${minPassword} characters.`); ok = false; }
    else if (f.password.value.trim().toLowerCase() === name) { bad(f.password, 'The password must not be the username.'); ok = false; }
    if (!/^[^@\s]+@[^@\s]+\.[^@\s.]{2,}$/.test(f.email.value.trim())) { bad(f.email, 'Enter your email address.'); ok = false; }
    if (f.again.value !== f.password.value) { bad(f.again, 'The two passwords are not the same.'); ok = false; }
    return ok;
  });
});

// ── a single sign-on attempt that did not work: the server sends us back with ?sso_error=<word> ──
{
  const problems = {
    denied: 'Single sign-on was cancelled.',
    state: 'That single sign-on attempt expired. Please try again.',
    server: 'The single sign-on server could not be reached. Try again in a moment.',
    exchange: 'Single sign-on could not be completed. Please try again.',
    token: 'The single sign-on answer could not be verified, so you were not signed in.',
    account: 'This single sign-on account cannot be used here. If you already have a QuantForge account, sign in with its password, then link single sign-on from your account.',
    busy: 'Too many sign-ups right now. Try again later.',
  };
  const code = new URLSearchParams(location.search).get('sso_error');
  if (code) say($('#signin'), problems[code] || 'Single sign-on did not work. Please try again.');
}
