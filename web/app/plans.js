// Plans and keys: what this person's plan includes, the one upgrade prompt used everywhere, the
// plans page, and the optional API keys. Prices and limits come from the server (/api/plans and
// /api/me/plan); none are written here. Nothing on these screens changes a plan.
'use strict';

const Plan = (() => {
  let mine = null, list = null;
  const once = (path, get, set) => get() || set(api.get(path).catch(e => { set(null); throw e; }));
  return {
    mine: () => once('/api/me/plan', () => mine, p => (mine = p)),
    catalogue: () => once('/api/plans', () => list, p => (list = p)),
    forget: () => { mine = null; },
  };
})();

const PER = {day: 'a day', month: 'a month', lifetime: 'in total'};
const unlimited = me => Boolean(me.is_owner || me.is_admin);

const FEATURES = {
  agent_chat: {name: 'The agent', what: 'Chat, the daily note, its requests and what it spends.'},
  live_prices: {name: 'Live prices', what: 'Prices while the market is open, through your Upstox sign-in.'},
  extractions: {name: 'More extractions', what: 'Pull the trading rules out of more papers.'},
};

/** An amount of a catalogue plan, or --- while its price is not announced. */
const amount = (p, v) => (p.price_announced === false ? '---' : fmt.inr(v));
const saving = p => (p.price_announced === false ? '' : ` (saves ${fmt.inr(p.yearly_saves)})`);

/** What a catalogue plan includes, as [name, value]; value true/false or words. */
function planFeatures(p) {
  const x = p.extractions;
  return [
    ['Paid extractions', x.limit == null ? 'No limit set' : `${x.limit} ${PER[x.per] || 'in total'}`],
    ['Agent chat, daily note and requests', p.agent_chat],
    ['Live prices and Upstox sign-in', p.live_prices],
    ['Your own private data', true],
    ['Your own API keys (optional)', true],
  ];
}
const featureList = p => h('ul', {class: 'incl'}, planFeatures(p).map(([name, v]) =>
  h('li', {class: v === false ? 'no' : ''}, h('i', {'aria-hidden': 'true'}), h('span', {}, name),
    h('b', {}, v === true ? 'Included' : v === false ? 'Not included' : v))));

/** Where a checkout plugs in. There is none yet, so it says so and changes nothing. */
function checkout(plan) {
  const dlg = h('dialog', {class: 'ask', 'aria-label': 'Payment is coming soon'});
  const close = () => { dlg.close(); dlg.remove(); };
  dlg.append(h('form', {method: 'dialog'},
    h('h2', {}, 'Payment is coming soon'),
    h('div', {class: 'body'}, h('p', {}, `There is no checkout yet, so nothing is charged. Ask the owner of this QuantForge to put you on ${plan.label}.`)),
    h('div', {class: 'row end'}, btn('Close', {kind: 'go', onClick: close}))));
  dlg.addEventListener('cancel', e => { e.preventDefault(); close(); });
  document.body.append(dlg);
  dlg.showModal();
}

/** The one upgrade card, from the server's {code, feature, needed_plan, message}. */
function upgradeCard(detail, {onLeaveCard} = {}) {
  const f = FEATURES[detail.feature] || {name: 'This feature', what: ''};
  const price = h('div', {class: 'stack'}, h('span', {class: 'faint'}, 'Loading the price…'));
  Plan.catalogue().then(c => {
    const p = c.plans.find(x => x.plan === (detail.needed_plan || 'pro'));
    if (!p) return price.replaceChildren();
    price.replaceChildren(
      h('p', {}, h('b', {class: 'mid'}, amount(p, p.monthly)), ' a month, or ', h('b', {}, amount(p, p.yearly)),
        ` a year${saving(p)}`),
      featureList(p),
      h('div', {class: 'row'}, btn(`Upgrade to ${p.label}`, {kind: 'go', onClick: () => checkout(p)}),
        btn('Compare plans', {href: '#/plans', onClick: onLeaveCard})));
  }).catch(() => price.replaceChildren(link('See the plans', '#/plans')));
  const limit = detail.code === 'limit_reached';
  return h('div', {class: 'upgrade'},
    h('span', {class: 'lock', 'aria-hidden': 'true'}, '🔒'),
    h('h2', {}, limit ? `You have used your ${detail.limit} extractions` : `${f.name} is part of the Pro plan`),
    h('p', {class: 'note'}, limit
      ? `${detail.used} of ${detail.limit} used${detail.per === 'month' ? ' this month' : detail.per === 'day' ? ' today' : ''}. ${f.what} Your own API key also works, without using the allowance.`
      : f.what),
    price,
    limit && link('Add your own API key', '#/keys'));
}

let promptOpen = null;
/** The same card in a dialog: shown when the server says a plan stops what was asked. */
function upgradePrompt(detail) {
  if (promptOpen) return;
  const dlg = h('dialog', {class: 'ask', 'aria-label': 'Upgrade'});
  const close = () => { dlg.close(); dlg.remove(); promptOpen = null; removeEventListener('hashchange', close); };
  dlg.append(h('button', {class: 'x', type: 'button', 'aria-label': 'Close', onclick: close}, '×'), upgradeCard(detail, {}));
  dlg.addEventListener('cancel', e => { e.preventDefault(); close(); });
  addEventListener('hashchange', close);
  promptOpen = dlg;
  document.body.append(dlg);
  dlg.showModal();
}
const lockedDetail = feature => ({code: 'upgrade_required', feature, needed_plan: 'pro'});
/** A locked area: visible, saying what unlocks it. */
const lockedPanel = feature => h('section', {class: 'panel soft reveal'}, upgradeCard(lockedDetail(feature)));

// ── your plan, and the plans ────────────────────────────────────────────────
function yourPlan(me, catalogue, account) {
  const x = me.extractions;
  const entry = catalogue.plans.find(p => p.plan === me.plan);
  const share = x.limit ? Math.min(1, x.used / x.limit) : 0;
  return panel({title: 'Your plan', end: h('span', {class: 'tag purple'}, me.label)},
    me.expired && banner('warn', 'Your paid plan has ended', 'You are on Free now. Everything you made is still here.'),
    h('p', {}, me.is_owner ? 'You own this QuantForge, so no limit applies to you.'
      : me.is_admin ? 'You are an admin, so no limit applies to you.'
      : me.expires_at ? `Paid ${me.period === 'yearly' ? 'yearly' : 'monthly'}, until ${fmt.date(me.expires_at)}.`
      : 'Free, with no end date.'),
    h('div', {class: 'stack', style: {gap: '0.375rem'}},
      h('span', {class: 'note'}, x.limit == null || unlimited(me) ? `Paid extractions: ${x.used} used, no limit` : `Paid extractions: ${x.used} of ${x.limit} used`),
      x.limit != null && !unlimited(me) && h('div', {class: `meter${share >= 1 ? ' bad' : ''}`, style: {'--w': `${share * 100}%`}})),
    entry && !unlimited(me) && featureList(entry),
    h('p', {class: 'faint'}, `Signed in as ${account.username}. ${account.email ? `Email: ${account.email}` : 'No email on this account.'}`));
}

function pricing(me, catalogue) {
  const grid = h('div', {class: 'grid prices', style: {'--min': '15rem'}});
  let period = me.period === 'yearly' ? 'yearly' : 'monthly';
  const draw = () => grid.replaceChildren(...catalogue.plans.map(p => {
    const current = !unlimited(me) && p.plan === me.plan;
    const free = !p.monthly;
    return h('div', {class: `price${current ? ' current' : ''}`},
      h('div', {class: 'row between'}, h('h3', {}, p.label), current && tag('Your plan', 'purple')),
      h('p', {}, h('b', {class: 'mid'}, amount(p, period === 'yearly' ? p.yearly : p.monthly)), ` a ${period === 'yearly' ? 'year' : 'month'}`),
      h('span', {class: 'faint'}, free ? 'No card needed'
        : p.price_announced === false ? 'Price to be announced'
        : period === 'yearly' ? `Saves ${fmt.inr(p.yearly_saves)} (${p.yearly_discount_percent}% off)`
        : `or ${fmt.inr(p.yearly)} a year, saving ${fmt.inr(p.yearly_saves)}`),
      featureList(p),
      !free && !current && !unlimited(me) && btn(`Upgrade to ${p.label}`, {kind: 'go', onClick: () => checkout(p)}));
  }));
  const choose = (value, label) => h('button', {type: 'button', 'aria-pressed': String(value === period), onclick: e => {
    period = value;
    $$('button', e.currentTarget.parentElement).forEach(b => b.setAttribute('aria-pressed', String(b === e.currentTarget)));
    draw();
  }}, label);
  draw();
  return panel({title: 'Plans', sub: `Yearly is twelve months less ${catalogue.yearly_discount_percent}%.`,
    end: h('div', {class: 'seg', role: 'group', 'aria-label': 'Billing period'}, choose('monthly', 'Monthly'), choose('yearly', 'Yearly'))}, grid);
}

PAGES.plans = view => screen(view, async () => {
  Plan.forget();
  const [me, catalogue, account] = await Promise.all([Plan.mine(), Plan.catalogue(), api.get('/api/auth/me')]);
  return {me, catalogue, account};
}, ({me, catalogue, account}) => [
  pageHead({title: 'Plans', sub: 'What you can use, what it costs, and how much you have used.'}),
  yourPlan(me, catalogue, account),
  pricing(me, catalogue),
  panel({title: 'Payment'}, note('There is no checkout yet: nothing is charged and no payment details are asked for. The owner of this QuantForge sets paid plans.')),
]);

// ── your own API keys (optional) ────────────────────────────────────────────
PAGES.keys = view => screen(view, () => api.get('/api/me/keys'), (data, reload) => [
  pageHead({title: 'API keys', tags: tag('optional'), sub: 'Add your own key to run extractions on your own account, without using your plan\'s allowance. You do not need one.'}),
  h('div', {class: 'grid', style: {'--min': '20rem'}}, data.keys.map(k => {
    const input = h('input', {class: 'input', type: 'password', autocomplete: 'off', spellcheck: 'false', placeholder: k.saved ? 'Paste a new key to replace it' : 'Paste your key'});
    const save = btn(k.saved ? 'Replace key' : 'Save key', {kind: 'go', type: 'submit'});
    const submit = async e => {
      e.preventDefault();
      const key = input.value.trim();
      if (!key) return;
      try {
        await busy(save, async () => {
          const r = await api.send(`/api/me/keys/${q(k.provider)}`, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({key})});
          if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
        });
        input.value = '';
        toast(`${k.label} key saved.`);
        reload();
      } catch (err) { toast(errText(err), true); }
    };
    const remove = async e => {
      const button = e.currentTarget;
      if (!await ask({title: `Remove your ${k.label} key?`, body: h('p', {}, 'Later extractions use your plan\'s allowance instead.'), confirm: 'Remove', danger: true})) return;
      try {
        await busy(button, async () => {
          const r = await api.send(`/api/me/keys/${q(k.provider)}`, {method: 'DELETE'});
          if (!r.ok) throw new Error(r.statusText);
        });
        toast(`${k.label} key removed.`);
        reload();
      } catch (err) { toast(errText(err), true); }
    };
    return panel({title: k.label, end: k.saved ? tag(`Saved, ends ${k.last4}`, 'green') : tag('not added')},
      h('form', {class: 'stack', onsubmit: submit},
        field(`${k.label} key`, input, {hint: 'Stored encrypted. It is never shown again.'}),
        h('div', {class: 'row'}, save, k.saved && btn('Remove', {kind: 'danger', onClick: remove}))),
      k.saved && h('span', {class: 'faint'}, `Saved ${fmt.when(k.updated_at)}`));
  })),
]);
