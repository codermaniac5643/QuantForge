// Paper trading: the simulated accounts, one account's value, holdings and fills, freezing and
// unfreezing, replays, and review day: each account's proposed orders, which fill only after you
// approve them. Rejecting freezes the account. Every decision is written to the audit log.
'use strict';

const share = symbol => link(symbol, href('charts', {symbol}));

function accountCards(list, {replay = false} = {}) {
  const base = replay ? 'replays' : 'accounts';
  return h('div', {class: 'grid reveal', style: {'--min': '19rem'}}, list.map((a, i) => a.error
    ? h('div', {class: 'card'}, link(fmt.nice(a.account), href(`${base}/${a.account}`)), banner('error', a.error))
    : h('a', {class: 'card', href: href(`${base}/${a.account}`), style: {'animation-delay': `${i * 0.05}s`}},
      h('div', {class: 'row between'}, h('span', {class: 'name'}, fmt.nice(a.account)),
        replay ? replayTag(a.replay_from, a.replay_through) : a.frozen ? tag('frozen') : simulatedTag()),
      replay && h('span', {class: 'faint'}, `${fmt.date(a.replay_from)} to ${fmt.date(a.replay_through)}`),
      countUp(h('span', {class: 'mid'}), a.value, fmt.inr, 200 + i * 80),
      h('span', {class: 'note'}, `Started with ${fmt.inr(a.starting_capital)}${replay ? '' : ` on ${fmt.date(a.start)}`}: `,
        signed(a.return_since_start_pct, fmt.signedPct(a.return_since_start_pct)),
        replay ? ` against ${fmt.signedPct(a.benchmark_return_since_start_pct)} for ${a.benchmark_label}` : ''),
      h('div', {class: 'figs'},
        h('div', {}, h('span', {}, 'Cash'), h('b', {}, `${Math.round(a.cash_share_pct)}%`)),
        replay ? h('div', {}, h('span', {}, 'Worst fall'), h('b', {}, `${fmt.num(a.worst_drawdown_pct)}%`))
          : [h('div', {}, h('span', {}, 'Waiting'), h('b', {class: a.orders_waiting ? 'down-ink' : ''}, `${a.orders_waiting} orders`)),
            h('div', {}, h('span', {}, 'Next review'), h('b', {}, fmt.date(a.next_review)))]))));
}

PAGES.accounts = view => screen(view, () => api.get('/api/accounts'), list => {
  const ok = list.filter(a => !a.error);
  const total = ok.reduce((n, a) => n + a.value, 0), start = ok.reduce((n, a) => n + a.starting_capital, 0);
  return [
    pageHead({title: 'Paper accounts', tags: simulatedTag(), sub: 'Simulated money that follows a strategy on live days: the forward exam.'}),
    list.length > 0 && stats([
      {label: 'Total value', count: {value: total, format: fmt.inr}, tone: total - start, note: `from ${fmt.inr(start)}`},
      {label: 'Accounts', count: {value: list.length}},
      {label: 'Orders waiting', count: {value: ok.reduce((n, a) => n + a.orders_waiting, 0)}, warn: ok.some(a => a.orders_waiting)},
      {label: 'Frozen', count: {value: ok.filter(a => a.frozen).length}},
    ]),
    list.length === 0 ? panel({}, empty('No paper accounts yet', 'A strategy that passes its backtest can start one. It all begins with a paper.', btn('Import a paper', {kind: 'go', href: '#/papers/import'}))) : accountCards(list),
  ];
});

PAGES.replays = view => screen(view, () => api.get('/api/replays'), list => [
  pageHead({title: 'Replays', sub: 'Each strategy run over past days as the bot would have run it, to show how its rules behave.'}),
  list.length === 0 ? panel({}, empty('No replays yet', 'A replay runs a strategy over past days. None has been made for you.')) : accountCards(list, {replay: true}),
]);

PAGES.account = (view, id) => screen(view, async () => {
  const [d, me] = await Promise.all([api.get(`/api/accounts/${q(id)}`), Plan.mine()]);
  return {d, me};
}, ({d, me}, reload) => accountView(id, d, reload, false, me.live_prices));
PAGES.replay = (view, id) => screen(view, () => api.get(`/api/replays/${q(id)}`), (d, reload) => accountView(id, d, reload, true));

function accountView(id, d, reload, replay, livePrices = true) {
  const f = d.facts, total = f.value || 1;
  const toggleFreeze = async (freeze, button) => {
    const reason = await ask({
      title: freeze ? `Freeze ${fmt.nice(id)}?` : `Unfreeze ${fmt.nice(id)}?`,
      body: h('p', {}, freeze ? 'A frozen account makes no trades until you unfreeze it. This is written to the audit log.'
        : 'The account trades again at its next review. This is written to the audit log.'),
      field: 'Reason', confirm: freeze ? 'Freeze' : 'Unfreeze', danger: freeze,
    });
    if (typeof reason !== 'string') return;
    if (await act(`/api/accounts/${q(id)}/${freeze ? 'freeze' : 'unfreeze'}`, {reason}, freeze ? `${fmt.nice(id)} is frozen.` : `${fmt.nice(id)} is unfrozen.`, button)) reload();
  };
  return [
    pageHead({title: fmt.nice(id),
      tags: replay ? replayTag(f.replay_from, f.replay_through) : f.frozen ? tag('frozen') : simulatedTag(),
      sub: replay ? `${fmt.date(f.replay_from)} to ${fmt.date(f.replay_through)}` : `Recorded through ${fmt.date(f.as_of)}`,
      actions: [btn('Charts', {href: '#/charts'}),
        !replay && (f.frozen ? btn('Unfreeze', {onClick: e => toggleFreeze(false, e.currentTarget)})
          : btn('Freeze account', {kind: 'danger', onClick: e => toggleFreeze(true, e.currentTarget)}))]}),
    f.frozen && banner('error', `Frozen: ${f.frozen_reason || 'no reason recorded'}`, 'Nothing trades until it is unfrozen.'),
    d.review && banner('warn', `${d.review.orders.length} orders from the ${fmt.date(d.review.decided)} review wait for your decision.`, null,
      btn('Open the review list', {kind: 'go', size: 'sm', href: '#/reviews'})),
    h('div', {class: 'panel soft reveal'},
      h('div', {class: 'stack', style: {gap: '1rem'}},
        h('div', {class: 'stack', style: {gap: '0.25rem'}}, h('span', {class: 'note'}, 'Value'),
          countUp(h('span', {class: 'big'}), f.value, fmt.inr, 150), h('span', {class: 'faint mono'}, `from ${fmt.inr(f.starting_capital)}`)),
        stats([
          {label: 'Since start', value: fmt.signedPct(f.return_since_start_pct), tone: f.return_since_start_pct},
          {label: `Against ${f.benchmark_label}`, value: fmt.signedPct(f.gap_to_benchmark_pct), tone: f.gap_to_benchmark_pct, note: 'gap in points'},
          {label: 'Below the peak', value: `${fmt.num(f.drawdown_from_peak_pct)}%`},
          !replay && {label: 'Forward exam', value: f.exam_day != null ? `Day ${f.exam_day}` : '—', note: f.next_review ? `next review ${fmt.date(f.next_review)}` : null},
        ]))),
    !replay && f.alerts_breached && f.alerts_breached.length > 0 && panel({title: 'Alerts'},
      h('div', {class: 'stack'}, f.alerts_breached.map(b => h('div', {class: 'row'}, tag('alert'), `${b.alert.replace(/_/g, ' ')} is ${b.value}, limit ${b.limit}`)))),
    panel({title: `Value against ${d.curve.benchmark_name}`}, lineChart({dates: d.curve.dates, series: [
      {name: fmt.nice(id), values: d.curve.equity}, {name: `${d.curve.benchmark_name}, same start`, values: d.curve.benchmark, isBenchmark: true}]})),
    panel({title: 'Holdings', sub: `${d.holdings.length} shares`,
      end: !replay && !livePrices && btn('🔒 Live prices', {size: 'sm', onClick: () => upgradePrompt(lockedDetail('live_prices'))})}, table({rows: d.holdings, empty: empty('All cash', 'Nothing is held yet.'), cols: [
      {head: 'Share', cell: x => share(x.asset)},
      {head: 'Units', end: true, cell: x => mono(fmt.num(x.units))},
      {head: 'Close', end: true, cell: x => mono(fmt.inr(x.price))},
      ...(replay || !livePrices ? [] : [
        {head: 'Live', end: true, cell: x => mono(x.live ? fmt.inr(x.live.ltp) : '—')},
        {head: 'Today', end: true, cell: x => {
          if (!x.live || !x.live.prev_close) return mono('—');
          const move = (x.live.ltp / x.live.prev_close - 1) * 100;
          return mono(signed(move, fmt.signedPct(move)));
        }}]),
      {head: 'Value', end: true, cell: x => mono(fmt.inr(x.value))},
      {head: 'Weight', end: true, cell: x => h('span', {class: 'row end', style: {'flex-wrap': 'nowrap'}},
        h('span', {class: 'meter', style: {width: '4rem', '--w': `${Math.min(100, (x.value / total) * 100 * 3)}%`}}), mono(`${fmt.num((x.value / total) * 100)}%`))},
    ]})),
    panel({title: 'Fills', sub: `${d.fills_total} in all${d.fills_total > d.fills.length ? `, newest ${d.fills.length} shown` : ''}`},
      table({rows: d.fills, empty: empty('No fills yet'), cols: [
        {head: 'Date', cell: x => mono(x.date)},
        {head: 'Share', cell: x => share(x.asset)},
        {head: '', cell: x => tag(x.units > 0 ? 'buy' : 'sell')},
        {head: 'Units', end: true, cell: x => mono(fmt.num(Math.abs(x.units)))},
        {head: 'Price', end: true, cell: x => mono(fmt.inr(x.price))},
        {head: 'Cost', end: true, cell: x => mono(fmt.inr(x.cost))},
        {head: 'Reason', wrap: true, cell: x => h('span', {class: 'faint'}, x.reason || '')},
      ]})),
    h('div', {class: 'grid', style: {'--min': '22rem'}},
      panel({title: 'Ledger notes'}, d.notes.length ? h('div', {class: 'stack'}, d.notes.map(n => h('p', {class: 'note'}, n))) : note('No notes.')),
      !replay && panel({title: 'Review decisions'}, table({compact: true, rows: d.decisions, empty: empty('No review decided yet'), cols: [
        {head: 'List of', cell: x => mono(x.decided)},
        {head: '', cell: x => tag(x.decision)},
        {head: 'By', cell: x => x.by},
        {head: 'When', cell: x => h('span', {class: 'faint'}, `${fmt.when(x.at)}${x.late ? ', late' : ''}`)},
      ]}))),
    !replay && d.settings != null && panel({title: 'Settings', sub: 'Read only.'}, codeBlock(JSON.stringify(d.settings, null, 2), {max: '24rem'})),
  ];
}

// ── review day ──────────────────────────────────────────────────────────────
PAGES.reviews = view => screen(view, async () => {
  const me = await Plan.mine();
  const [data, approvals] = await Promise.all([api.get('/api/reviews'), me.agent_chat ? api.get('/api/agent/approvals').catch(() => []) : []]);
  return {data, approvals, me};
}, ({data, approvals, me}, reload) => {
  const waiting = data.accounts.filter(a => a.waiting);
  return [
    pageHead({title: 'Review day', sub: 'On a review day each account proposes its new holdings. Nothing fills until you approve the list. Rejecting freezes the account. Both are written to the audit log.'}),
    stats([
      {label: 'Lists waiting', count: {value: waiting.length}, warn: waiting.length > 0},
      {label: 'Orders waiting', count: {value: waiting.reduce((n, a) => n + a.waiting.orders.length, 0)}, warn: waiting.length > 0},
      {label: 'Agent requests', count: {value: approvals.length}, warn: approvals.length > 0},
      {label: 'Accounts', count: {value: data.accounts.length}},
    ]),
    data.accounts.map(a => (a.waiting ? reviewList(a, data.now, reload) : panel({title: fmt.nice(a.account), end: tag('nothing waiting')},
      note(a.decisions[0] ? `The last list (${fmt.date(a.decisions[0].decided)}) was ${a.decisions[0].decision} by ${a.decisions[0].by}, ${fmt.when(a.decisions[0].at)}${a.decisions[0].late ? ', late' : ''}.` : 'No list decided yet.')))),
    data.accounts.length === 0 && panel({}, empty('No accounts to review', 'Review lists appear once you have a paper account.', btn('Import a paper', {kind: 'go', href: '#/papers/import'}))),
    me.agent_chat ? agentRequests(approvals, reload) : panel({title: 'Agent requests', end: btn('🔒 Part of Pro', {size: 'sm', onClick: () => upgradePrompt(lockedDetail('agent_chat'))})},
      note('The agent asks here before any action its policy keeps for you.')),
  ];
});

function reviewList(a, now, reload) {
  const w = a.waiting;
  const late = a.deadline ? new Date(a.deadline) <= new Date(now) : false;
  const counts = w.orders.reduce((m, o) => ({...m, [o.action]: (m[o.action] || 0) + 1}), {});
  const decide = async (approve, button) => {
    const answer = approve
      ? await ask({title: `Approve ${fmt.nice(a.account)}'s list?`,
        body: [h('p', {}, `${w.orders.length} orders fill at the open on ${fmt.date(a.fill_day)}.`), late && banner('warn', 'The deadline has passed: this decision is recorded as late.')],
        field: 'Note', required: false, confirm: `Approve ${w.orders.length} orders`})
      : await ask({title: `Reject ${fmt.nice(a.account)}'s list?`, body: h('p', {}, 'Nothing fills, and the account is frozen until you unfreeze it.'),
        field: 'Why', confirm: 'Reject and freeze', danger: true});
    if (answer === null) return;
    if (await act(`/api/reviews/${q(a.account)}/${approve ? 'approve' : 'reject'}`, {decided: w.decided, note: answer === true ? '' : answer},
      approve ? 'Approved. The orders fill at the next update.' : 'Rejected. The account is frozen.', button)) reload();
  };
  return panel({title: `${fmt.nice(a.account)}: list of ${fmt.date(w.decided)}`, sub: `Fills at the open on ${fmt.date(a.fill_day)}. Decide before ${fmt.when(a.deadline)}.`,
    end: late ? tag('late') : tag('waiting')},
    stats([
      {label: 'Value now', value: fmt.inr(a.equity)},
      {label: 'Cash now', value: fmt.inr(a.cash)},
      {label: 'To buy', value: fmt.inr(a.buys)},
      {label: 'To sell', value: fmt.inr(a.sells)},
      {label: 'Cash after, before costs', value: fmt.inr((a.cash || 0) - (a.buys || 0) + (a.sells || 0))},
    ]),
    note(`${Object.entries(counts).map(([k, v]) => `${v} ${k}`).join(', ')}. Prices are the last close; orders fill at the next open, so amounts move a little.`),
    table({compact: true, rows: w.orders, cols: [
      {head: 'Share', cell: o => share(o.asset)},
      {head: '', cell: o => tag(o.action)},
      {head: 'Held now', end: true, cell: o => mono(fmt.inr(o.held_value))},
      {head: 'Target', end: true, cell: o => mono(fmt.inr(o.target_value))},
      {head: 'Change', end: true, cell: o => mono(signed(o.change, fmt.inr(o.change)))},
      {head: 'Units held', end: true, cell: o => mono(fmt.num(o.held_units))},
      {head: 'Units to trade', end: true, cell: o => mono(o.last_price ? fmt.num(Math.round(o.change / o.last_price)) : 'at the open')},
    ]}),
    h('div', {class: 'row end'},
      btn('Reject and freeze', {kind: 'danger', onClick: e => decide(false, e.currentTarget)}),
      btn(`Approve ${w.orders.length} orders`, {kind: 'go', onClick: e => decide(true, e.currentTarget)})));
}

/** The requests the agent's policy keeps for you: approve to run it, or reject. */
function agentRequests(approvals, reload) {
  const decide = async (a, approve, button) => {
    const answer = await ask({
      title: `${approve ? 'Approve' : 'Reject'} the agent's ${a.tool.replace(/_/g, ' ')}?`,
      body: codeBlock(JSON.stringify(a.arguments, null, 2), {max: '16rem'}),
      field: 'Note', required: !approve, confirm: approve ? 'Approve and run' : 'Reject', danger: !approve,
    });
    if (answer === null) return;
    if (await act(`/api/agent/approvals/${q(a.id)}/${approve ? 'approve' : 'reject'}`, {note: answer === true ? '' : answer},
      r => `${a.tool.replace(/_/g, ' ')}: ${r.outcome}${r.reason ? `, ${r.reason}` : ''}`, button)) reload();
  };
  return panel({title: 'Agent requests', sub: 'The agent asks before any action its policy keeps for you.', end: approvals.length ? tag(`${approvals.length} waiting`, 'orange') : null},
    approvals.length ? h('div', {class: 'stack'}, approvals.map(a => h('div', {class: 'job'},
      h('div', {class: 'row between'}, h('b', {}, `${a.tool.replace(/_/g, ' ')}${a.account ? ` on ${fmt.nice(a.account)}` : ''}`), h('span', {class: 'faint'}, `Expires ${fmt.when(a.expires_at)}`)),
      h('p', {}, a.reason),
      h('span', {class: 'mono faint', style: {'overflow-wrap': 'anywhere'}}, JSON.stringify(a.arguments)),
      h('div', {class: 'row end'},
        btn('Reject', {kind: 'danger', size: 'sm', onClick: e => decide(a, false, e.currentTarget)}),
        btn('Approve', {kind: 'go', size: 'sm', onClick: e => decide(a, true, e.currentTarget)})))))
      : note('The agent is not asking for anything.'));
}
