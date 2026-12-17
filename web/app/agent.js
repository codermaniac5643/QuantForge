// The agent (its daily note, a conversation, the requests it waits on, what it spent today), the
// audit log and the system's state. The agent reads and asks; it never places orders,
// edits rules or approves its own requests. Audit rows are read only here.
'use strict';

const usd = (n, digits = 3) => `$${Number(n).toFixed(digits)}`;

// ── agent ───────────────────────────────────────────────────────────────────
PAGES.agent = view => screen(view, async () => {
  const me = await Plan.mine();
  if (!me.agent_chat) return {locked: true};
  const [note_, approvals, spend] = await Promise.all([
    api.get('/api/agent/note'), api.get('/api/agent/approvals').catch(() => []), api.get('/api/agent/spend').catch(() => null)]);
  return {dailyNote: note_, approvals, spend};
}, ({locked, dailyNote, approvals, spend}, reload) => {
  if (locked) return [pageHead({title: 'Agent', tags: tag('locked', 'orange'), sub: 'It reads the accounts, writes a daily note and answers questions. It cannot place orders, change rules or approve its own requests.'}),
    lockedPanel('agent_chat')];
  const lines = App.chat || (App.chat = []);   // the conversation survives a refresh of this screen
  const log = h('div', {class: 'chat', 'aria-live': 'polite'});
  const drawLog = typing => {
    log.replaceChildren(...(lines.length ? [] : [note('Try: why is the account in cash? What fills on the next review?')]),
      ...lines.map(l => h('div', {class: `bubble${l.me ? ' me' : ''}${l.failed ? ' failed' : ''}`},
        h('span', {class: 'faint'}, l.me ? 'You' : l.failed ? 'Could not answer' : 'Agent'),
        h('span', {}, l.text),
        l.calls && l.calls.length ? h('span', {class: 'faint'}, l.calls.map(c => `${c.decision}, ${c.outcome}`).join('; ')) : null)),
      typing ? h('div', {class: 'bubble typing', 'aria-label': 'The agent is answering'}, h('i'), h('i'), h('i')) : '');
    log.scrollTop = log.scrollHeight;
  };
  drawLog(false);
  const input = h('input', {class: 'input', placeholder: 'What changed since yesterday?', 'aria-label': 'Message', enterkeyhint: 'send'});
  const sendBtn = btn('Send', {kind: 'go', type: 'submit'});
  const send = async e => {
    e.preventDefault();
    const message = input.value.trim();
    if (!message || sendBtn.disabled) return;
    input.value = '';
    lines.push({me: true, text: message});
    drawLog(true);
    try {
      const turn = await busy(sendBtn, () => api.post('/api/agent/chat', {message}));
      lines.push({text: turn.reply, calls: turn.calls});
      if (turn.calls.some(c => c.approval_id)) return reload();
    } catch (err) {
      lines.push({text: errText(err), failed: true});
    }
    drawLog(false);
  };
  const left = spend ? Math.max(0, Math.min(1, spend.remaining_usd / (spend.limit_usd || 1))) : 0;
  return [
    pageHead({title: 'Agent', sub: 'It reads the accounts, writes a daily note and answers questions. Every action it takes is checked against its policy and written to the audit log. It cannot place orders, change rules or approve its own requests.'}),
    spend && stats([
      {label: 'Model', value: mono(spend.model), note: spend.enabled ? 'on' : 'off'},
      {label: 'Spent today', value: usd(spend.spent_usd), note: `of ${usd(spend.limit_usd, 2)}`},
      {label: 'Left today', value: usd(spend.remaining_usd), tone: left < 0.2 ? -1 : 0},
      {label: 'Calls today', count: {value: spend.calls}},
    ]),
    h('div', {class: 'grid', style: {'--min': '24rem'}},
      panel({title: 'Daily note', sub: dailyNote.day ? fmt.date(dailyNote.day) : null},
        dailyNote.text ? markdown(dailyNote.text) : empty('No note yet', 'The agent writes one after each daily update.')),
      panel({title: 'Ask the agent', sub: 'Answers come from the accounts and the audit log. A question costs a model call.', soft: true},
        log, h('form', {class: 'send', onsubmit: send}, input, sendBtn))),
    agentRequests(approvals, reload),
  ];
});

// ── audit log ───────────────────────────────────────────────────────────────
PAGES.audit = view => screen(view, () => api.get('/api/audit?limit=500'), data => {
  const filter = h('input', {class: 'input', type: 'search', placeholder: 'Tool, account, person or outcome', 'aria-label': 'Filter'});
  const agentBox = h('div'), signBox = h('div');
  const agentHead = h('p'), signHead = h('p');
  const policy = d => tag(d, {allow: 'green', deny: 'red'}[d] || 'orange');
  const draw = () => {
    const term = filter.value.trim().toLowerCase();
    const hit = row => !term || Object.values(row).some(v => String(v ?? '').toLowerCase().includes(term));
    const agent = data.agent.filter(hit), signIn = data.sign_in.filter(hit);
    agentHead.textContent = `${agent.length} of the newest ${data.agent.length}`;
    signHead.textContent = `${signIn.length} of the newest ${data.sign_in.length}`;
    agentBox.replaceChildren(table({compact: true, rows: agent, empty: empty(term ? 'No matching rows' : 'No agent actions yet'), cols: [
      {head: 'When', cell: r => mono(fmt.when(r.at))},
      {head: 'Who', cell: r => `${r.actor} (${r.role})`},
      {head: 'Tool', cell: r => mono(r.tool)},
      {head: 'Account', cell: r => r.account || '—'},
      {head: 'Policy', cell: r => policy(r.decision)},
      {head: 'Outcome', cell: r => r.outcome},
      {head: 'Reason', wrap: true, cell: r => h('span', {class: 'faint'}, r.reason)},
    ]}));
    signBox.replaceChildren(table({compact: true, rows: signIn, empty: empty(term ? 'No matching rows' : 'No sign-ins recorded'), cols: [
      {head: 'When', cell: r => mono(fmt.when(r.at))},
      {head: 'User', cell: r => r.username},
      {head: 'Event', cell: r => tag(r.event, /fail|lock|refused/.test(r.event) ? 'red' : '')},
      {head: 'Detail', wrap: true, cell: r => h('span', {class: 'faint'}, r.detail || '')},
    ]}));
  };
  filter.addEventListener('input', draw);
  draw();
  const panelWith = (title, sub, body) => {
    const p = panel({title}, body);
    p.querySelector('.panel-head > div').append(sub);
    return p;
  };
  return [
    pageHead({title: 'Audit log', sub: 'Every agent action, every owner decision and every sign-in. Rows are never changed or deleted.'}),
    stats([
      {label: 'Agent and owner actions', count: {value: data.agent.length}},
      {label: 'Refused by policy', count: {value: data.agent.filter(r => r.decision === 'deny').length}},
      {label: 'Sign-in events', count: {value: data.sign_in.length}},
      {label: 'Failed sign-ins', count: {value: data.sign_in.filter(r => /fail|lock|refused/.test(r.event)).length}},
    ]),
    field('Filter', filter),
    panelWith('Agent and owner actions', agentHead, agentBox),
    panelWith('Sign-in events', signHead, signBox),
  ];
});

// ── system ──────────────────────────────────────────────────────────────────
PAGES.system = view => screen(view, async () => {
  const [s, me] = await Promise.all([api.get('/api/system'), Plan.mine()]);
  const spend = me.agent_chat ? await api.get('/api/agent/spend').catch(() => null) : null;
  return {s, me, spend};
}, ({s, me, spend}) => {
  const hours = s.upstox_token_saved_at ? (Date.now() - new Date(s.upstox_token_saved_at).getTime()) / 3.6e6 : null;
  const connect = async e => {
    const r = await act('/api/prices/login', {}, null, e.currentTarget);
    if (r && r.url) window.location.assign(r.url);
  };
  const sch = s.scheduler;
  return [
    pageHead({title: 'System', sub: `Today on this server: ${fmt.date(s.today)}.`}),
    !s.live_prices_included ? lockedPanel('live_prices') : (hours == null || hours > 20) && banner('warn', hours == null ? 'No Upstox sign-in saved' : 'The Upstox sign-in is probably out of date',
      s.upstox_web_login ? 'Upstox tokens end every morning. Connect again to start the live prices.' : 'Upstox tokens end every morning. Run quantforge prices login.',
      s.upstox_web_login ? btn('Connect Upstox', {kind: 'go', size: 'sm', onClick: connect}) : null),
    stats([
      {label: 'Daily prices through', value: fmt.date(s.prices_through)},
      {label: 'Chart data through', value: fmt.date(s.charts_through)},
      s.live_prices_included && {label: 'Newest live price', value: s.live_newest ? fmt.ago(s.live_newest) : 'none', note: `${s.live_prices} shares`},
      s.live_prices_included && {label: 'Upstox sign-in saved', value: s.upstox_token_saved_at ? fmt.when(s.upstox_token_saved_at) : 'none'},
    ]),
    h('div', {class: 'grid', style: {'--min': '20rem'}},
      panel({title: 'Agent model'}, !me.agent_chat ? note('The agent is part of the Pro plan. ', link('See the plans', '#/plans')) : spend ? h('div', {class: 'stack'},
        h('div', {class: 'row'}, mono(spend.model), tag(spend.enabled ? 'on' : 'off')),
        h('p', {}, `${usd(spend.spent_usd, 4)} spent today of ${usd(spend.limit_usd, 2)}, ${spend.calls} calls.`),
        h('div', {class: 'meter', style: {'--w': `${Math.min(100, (spend.spent_usd / (spend.limit_usd || 1)) * 100)}%`}})) : note('Spend is not available.')),
      panel({title: 'Trading calendar', sub: 'Weekday holidays in the next 60 days.'},
        s.calendar == null ? note('No calendar loaded.') : s.calendar.next_holidays.length
          ? h('div', {class: 'row'}, s.calendar.next_holidays.map(d => tag(fmt.date(d), 'purple'))) : note('None.'))),
    panel({title: 'Keeping it current'}, sch ? h('div', {class: 'stack'},
      h('p', {}, 'The server does this itself, so no terminal is needed.'),
      h('div', {class: 'row'}, tag(sch.update_done ? 'done' : 'waiting'), `Daily prices and accounts: ${sch.update_done ? 'done today' : `not done yet today (${sch.update_attempts} tries)`}.`),
      h('div', {class: 'row'}, tag(sch.feed_running ? 'running' : 'off', sch.feed_running ? 'green' : ''),
        `Live prices: ${sch.feed_running ? 'running' : sch.feed_waiting_for_login ? 'waiting for you to connect Upstox' : 'not running now'}.`))
: !me.is_owner ? h('p', {}, 'The server adds each day\'s prices and runs your accounts itself. There is nothing for you to do.')
      : h('div', {class: 'stack'},
        h('p', {}, 'Sign in to Upstox each morning: ', mono('quantforge prices login')),
        h('p', {}, 'Add the day\'s prices and run the accounts: ', mono('quantforge backtest paper update')))),
  ];
});
