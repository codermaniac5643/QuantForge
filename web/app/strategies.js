// Strategies and the evidence behind them: every strategy side by side on its chosen backtest run,
// scored on the four pass marks against Nifty 200 with dividends, a growth-of-100 chart, one
// strategy's page; backtests case by case; contracts (read only); and the chart page.
'use strict';

const runLabel = r => `${r.experiment || r.id}, ${r.first_day} to ${r.last_day}`;
const runTag = r => fmt.short((r.experiment || r.id).replace(/_/g, ' '), 28);
const fraction = v => (v == null ? '—' : `${(v * 100).toFixed(1)}%`);
const PICKS = 'qf.strategies.runs', SHOWN = 'qf.strategies.shown';

// ── every strategy ──────────────────────────────────────────────────────────
PAGES.strategies = view => screen(view, () => api.get('/api/strategies'), list => {
  const withRuns = list.filter(x => x.runs.length);
  const saved = JSON.parse(sessionStorage.getItem(PICKS) || '{}');
  const picked = Object.fromEntries(withRuns.map(x => [x.id, x.runs.some(r => r.id === saved[x.id]) ? saved[x.id] : x.runs[0].id]));
  const savedShown = JSON.parse(sessionStorage.getItem(SHOWN) || 'null');
  const shown = new Set(savedShown || withRuns.filter(x => x.accounts.length).map(x => x.id));
  let scores = null, scoreError = null;
  const runOf = x => x.runs.find(r => r.id === picked[x.id]);
  const scoreOf = x => scores && scores.find(s => s.run === picked[x.id]);

  const tableBox = h('div'), chartBox = h('div', {class: 'stack'});
  const drawTable = () => tableBox.replaceChildren(table({rows: withRuns, empty: empty('No strategy has been backtested yet', 'Start by importing a paper.', btn('Import a paper', {kind: 'go', href: '#/papers/import'})), cols: [
    {head: 'Chart', cell: x => h('label', {class: 'check bare', title: `Draw ${x.title}`},
      h('input', {type: 'checkbox', checked: shown.has(x.id), 'aria-label': `Draw ${x.title}`, onchange: e => {
        e.target.checked ? shown.add(x.id) : shown.delete(x.id);
        sessionStorage.setItem(SHOWN, JSON.stringify([...shown]));
        drawChart();
      }}))},
    {head: 'Strategy', wrap: true, cell: x => h('div', {class: 'stack', style: {gap: '0.125rem'}},
      link(x.title, href(`strategies/${x.id}`)), h('span', {class: 'faint'}, fmt.short(x.paper ? x.paper.title : x.spec_note || 'no paper recorded', 64)))},
    {head: 'Run', cell: x => h('div', {class: 'stack', style: {gap: '0.25rem'}},
      select({label: 'Run', hideLabel: true, size: 'sm', value: picked[x.id], options: x.runs.map(r => ({value: r.id, label: runTag(r)})),
        onChange: v => { picked[x.id] = v; sessionStorage.setItem(PICKS, JSON.stringify(picked)); loadScores(); }}),
      h('span', {class: 'faint'}, `${fmt.date(runOf(x).first_day)} to ${fmt.date(runOf(x).last_day)}`))},
    {head: 'Start to final capital', end: true, cell: x => became(runOf(x).starting_capital, runOf(x).final_capital)},
    {head: 'Yearly', end: true, cell: x => mono(fmt.pct(runOf(x).cagr_pct))},
    {head: 'Nifty 200 yearly', end: true, cell: x => mono(fraction(scoreOf(x) && scoreOf(x).held_benchmark && scoreOf(x).held_benchmark.annual_return))},
    {head: 'Worst fall', end: true, cell: x => mono(fmt.pct(runOf(x).max_drawdown_pct))},
    {head: 'Marks', end: true, cell: x => {
      const s = scoreOf(x);
      if (!scores && !scoreError) return h('span', {class: 'faint'}, 'scoring…');
      return s && !s.error ? marks(s.passed, s.out_of) : h('span', {class: 'faint'}, s && s.error ? 'not scored' : '—');
    }},
    {head: 'Paper account', cell: x => x.accounts.length
      ? h('span', {class: 'row'}, x.accounts.map(a => link(fmt.nice(a), href(`accounts/${a}`)))) : h('span', {class: 'faint'}, 'none')},
  ]}));

  const drawChart = () => {
    if (scoreError) return chartBox.replaceChildren(banner('error', 'The scores did not load', scoreError));
    if (!scores) return chartBox.replaceChildren(note('Scoring the chosen runs.'));
    const drawn = withRuns.filter(x => shown.has(x.id)).map(x => ({x, s: scoreOf(x)})).filter(p => p.s && !p.s.error && p.s.curve).slice(0, 6);
    if (!drawn.length) return chartBox.replaceChildren(note('Tick strategies in the Chart column to draw them.'));
    const dates = [...new Set(drawn.flatMap(p => p.s.curve.dates))].sort();
    const series = drawn.map(p => {
      const c = p.s.curve, at = new Map(c.dates.map((d, k) => [d, (c.strategy[k] / c.strategy[0]) * 100]));
      return {name: fmt.short(p.x.title, 40), values: dates.map(d => at.get(d) ?? null)};
    });
    const longest = drawn.reduce((a, p) => (p.s.curve.dates.length > a.s.curve.dates.length ? p : a)).s.curve;
    const bench = new Map(longest.dates.map((d, k) => [d, (longest.benchmark[k] / longest.benchmark[0]) * 100]));
    series.push({name: 'Nifty 200 with dividends', values: dates.map(d => bench.get(d) ?? null), isBenchmark: true});
    const mixed = new Set(drawn.map(p => p.s.curve.dates[0])).size > 1;
    chartBox.replaceChildren(mixed ? banner('warn', 'These runs start on different days. Compare yearly return and marks, not where the lines end.') : '',
      lineChart({dates, series, money: false}));
  };

  const token = App.token;
  const loadScores = () => {
    scores = null; scoreError = null; drawTable(); drawChart();
    const runs = withRuns.map(x => picked[x.id]).join(',');
    if (!runs) { scores = []; drawTable(); drawChart(); return; }
    api.get(`/api/strategies/compare?runs=${q(runs)}`).then(s => { scores = s; }, e => { scoreError = errText(e); })
      .then(() => { if (token === App.token) { drawTable(); drawChart(); } });
  };
  loadScores();

  const others = list.filter(x => !x.runs.length);
  const best = withRuns.reduce((m, x) => Math.max(m, runOf(x).cagr_pct ?? -Infinity), -Infinity);
  return [
    pageHead({title: 'Strategies and evidence', sub: 'Each strategy\'s rules, the paper it came from, its backtests and its paper account. The marks are the four pass marks of the testing protocol, scored against Nifty 200 with dividends over the same days.'}),
    stats([
      {label: 'Strategies', count: {value: list.length}},
      {label: 'Backtested', count: {value: withRuns.length}},
      {label: 'Runs', count: {value: list.reduce((n, x) => n + x.runs.length, 0)}},
      {label: 'Best yearly return', value: Number.isFinite(best) ? fmt.pct(best) : '—', tone: Number.isFinite(best) ? best : 0},
      {label: 'In paper trading', count: {value: list.filter(x => x.accounts.length).length}},
    ]),
    panel({title: 'Side by side', sub: 'Each row starts on its newest run. Pick another in its list.'}, tableBox),
    panel({title: 'Growth of 100', sub: 'Each line starts at 100 on its own first day.'}, chartBox),
    others.length > 0 && panel({title: 'Not backtested yet'}, h('div', {class: 'grid', style: {'--min': '16rem'}},
      others.map(x => h('a', {class: 'tile', href: href(`strategies/${x.id}`)}, h('b', {}, x.title), h('span', {}, x.kind === 'ranking' ? 'Ranking rules' : 'Contract'))))),
  ];
});

// ── one strategy ────────────────────────────────────────────────────────────
PAGES.strategy = (view, id, route) => {
  const run = route.query.get('run');
  return screen(view, () => api.get(`/api/strategies/${q(id)}${run ? `?run=${q(run)}` : ''}`), d => {
    const r = d.runs.find(x => x.id === d.run);
    const sc = d.score;
    const ok = sc && !sc.error;
    const rows = ok ? [
      ['Yearly return', 'annual_return', true], ['Volatility', 'volatility', true], ['Sharpe ratio', 'sharpe_ratio', false],
      ['Worst fall', 'max_drawdown', true], ['Return per worst fall', 'return_over_drawdown', false],
    ] : [];
    const f = (v, isPct) => (v == null ? '—' : isPct ? `${(v * 100).toFixed(2)}%` : v.toFixed(2));
    const line = (label, ...value) => h('div', {}, h('span', {}, label), h('div', {}, value));
    return [
      pageHead({title: d.title, tags: [tag(d.kind === 'ranking' ? 'Ranking rules' : 'Contract', 'purple'), d.bar && tag(`${d.bar} bars`), d.variant && tag(d.variant)]}),
      !r ? panel({title: 'Evidence'}, note('This strategy has not been backtested yet.')) : [
        panel({title: 'Evidence', soft: true, sub: `Case ${r.case}, ${r.cost_profile ? r.cost_profile.replace(/_/g, ' ') : 'no cost profile'}.`,
          end: select({label: 'Run', hideLabel: true, size: 'sm', value: d.run, width: '22rem', options: d.runs.map(x => ({value: x.id, label: runLabel(x)})),
            onChange: v => go(`strategies/${d.id}`, {run: v})})},
          sc && sc.error && banner('warn', 'Not scored against the protocol', sc.error),
          h('div', {class: 'grid', style: {'--min': '14rem', 'align-items': 'end'}},
            h('div', {class: 'stack', style: {gap: '0.25rem'}}, h('span', {class: 'note'}, 'Final capital'),
              countUp(h('span', {class: 'big'}), r.final_capital, fmt.inr, 200),
              h('span', {class: 'faint mono'}, `from ${fmt.inr(r.starting_capital)} · ${fmt.date(r.first_day)} to ${fmt.date(r.last_day)}`)),
            ok && h('div', {class: 'stack', style: {gap: '0.375rem', 'justify-items': 'end'}}, h('span', {class: 'note'}, 'Pass marks'), marks(sc.passed, sc.out_of, 0.6))),
          stats([
            {label: 'Starting capital', value: fmt.inr(r.starting_capital)},
            {label: 'Yearly return', value: fmt.pct(r.cagr_pct), tone: r.cagr_pct},
            {label: 'Worst fall', value: fmt.pct(r.max_drawdown_pct)},
            {label: 'Sharpe ratio', value: fmt.num(r.sharpe)},
            {label: 'Costs paid', value: fmt.inr(r.costs_paid)},
          ])),
        ok && sc.curve && panel({title: 'Value against the benchmark'}, lineChart({dates: sc.curve.dates, series: [
          {name: 'Strategy', values: sc.curve.strategy}, {name: 'Nifty 200 with dividends', values: sc.curve.benchmark, isBenchmark: true}]})),
        ok && h('div', {class: 'grid', style: {'--min': '22rem'}},
          panel({title: 'Pass marks', end: marks(sc.passed, sc.out_of)},
            h('div', {class: 'stack'}, sc.marks.map(m => h('div', {class: 'row'}, tag(m.passed == null ? 'not computed' : m.passed ? 'pass' : 'fail'), m.mark))),
            note(`Protocol ${sc.protocol}, periods ${sc.periods.join(' and ') || 'none'}.`)),
          panel({title: 'Against the benchmark', sub: 'Nifty 200 with dividends, held from the same capital.'},
            table({compact: true, rows: [...rows, ['Final capital', 'money', false]], cols: [
              {head: '', cell: x => x[0]},
              {head: 'Strategy', end: true, cell: x => mono(x[1] === 'money' ? fmt.inr(sc.final_capital) : f(sc.strategy[x[1]], x[2]))},
              {head: 'Nifty 200', end: true, cell: x => mono(x[1] === 'money' ? fmt.inr(sc.benchmark_final_capital) : f(sc.held_benchmark[x[1]], x[2]))},
            ]}),
            note(sc.benchmark_note))),
        panel({title: 'Every run'}, table({rows: d.runs, cols: [
          {head: 'Run', wrap: true, cell: x => link(`${x.id}${x.id === d.run ? ' (shown)' : ''}`, href(`strategies/${d.id}`, {run: x.id}))},
          {head: 'Period', cell: x => mono(`${x.first_day} to ${x.last_day}`)},
          {head: 'Costs', cell: x => h('span', {class: 'faint'}, x.cost_profile ? x.cost_profile.replace(/_/g, ' ') : '—')},
          {head: 'Final capital', end: true, cell: x => became(x.starting_capital, x.final_capital)},
          {head: 'Yearly', end: true, cell: x => mono(fmt.pct(x.cagr_pct))},
          {head: 'Worst fall', end: true, cell: x => mono(fmt.pct(x.max_drawdown_pct))},
          {head: '', cell: x => link('Report', href(`backtests/${x.id}`))},
        ]})),
      ],
      h('div', {class: 'grid', style: {'--min': '22rem'}},
        panel({title: 'Where it comes from'}, h('div', {class: 'lines'},
          line('Paper', d.paper ? link(d.paper.title, href(`papers/${d.paper.id}`)) : h('span', {class: 'faint'}, 'none recorded')),
          line('Spec', d.spec_id ? link('The approved spec and its review sheet', href(`specs/${d.spec_id}`)) : h('span', {class: 'faint'}, d.spec_note || 'none')),
          d.components.length > 0 && line('Made of', h('span', {class: 'row'}, d.components.map(c => link(c, href(`strategies/${c}`))))),
          line('Rules file', mono(d.file)),
          d.sources.length > 0 && line('Sources', d.sources.map(s => h('div', {class: 'faint'}, s))))),
        panel({title: 'Paper trading', sub: 'The forward exam: live days, simulated money.'},
          d.account_facts.length ? h('div', {class: 'stack'}, d.account_facts.map(a => h('div', {class: 'tile'},
            h('div', {class: 'row between'}, link(fmt.nice(a.account), href(`accounts/${a.account}`)), a.frozen ? tag('frozen') : simulatedTag()),
            became(a.starting_capital, a.value),
            h('span', {}, `Started ${fmt.date(a.start)}, exam day ${a.exam_day ?? '—'}, next review ${fmt.date(a.next_review)}.`,
              d.exam.verdict_months ? ` The verdict comes at ${d.exam.verdict_months} months; earlier checkpoints are progress reports.` : ''))))
            : note('No paper account runs this strategy.'))),
      panel({title: 'Rules', sub: h('span', {}, 'Read only: rules change in ', mono(d.file), ', never here.')}, codeBlock(d.rules, {max: '30rem'})),
    ];
  });
};

// ── backtests ───────────────────────────────────────────────────────────────
PAGES.backtests = view => screen(view, async () => {
  const [runs, contracts] = await Promise.all([api.get('/api/backtests'), api.get('/api/contracts')]);
  return {runs, contracts};
}, ({runs, contracts}) => {
  const best = runs.reduce((m, r) => Math.max(m, r.cagr_pct ?? -Infinity), -Infinity);
  return [
    pageHead({title: 'Backtests', sub: `${runs.length} runs. Each holds one or more cases; the list shows the main case.`}),
    stats([
      {label: 'Runs', count: {value: runs.length}},
      {label: 'Cases', count: {value: runs.reduce((n, r) => n + r.cases.length, 0)}},
      {label: 'Contracts', count: {value: contracts.length}},
      {label: 'Best yearly return', value: Number.isFinite(best) ? fmt.pct(best) : '—', tone: Number.isFinite(best) ? best : 0},
    ]),
    panel({title: 'Runs'}, table({rows: runs, empty: empty('No backtest has been run yet', 'Runs appear here once a strategy from your papers has been tested.', btn('Import a paper', {kind: 'go', href: '#/papers/import'})), cols: [
      {head: 'Run', wrap: true, cell: r => h('div', {class: 'stack', style: {gap: '0.125rem'}}, link(r.id, href(`backtests/${r.id}`)),
        h('span', {class: 'faint'}, `${r.case}${r.cases.length > 1 ? `, and ${r.cases.length - 1} more cases` : ''}`))},
      {head: 'Period', cell: r => mono(`${r.first_day} to ${r.last_day}`)},
      {head: 'Start to final capital', end: true, cell: r => became(r.starting_capital, r.final_capital)},
      {head: 'Yearly', end: true, cell: r => mono(fmt.pct(r.cagr_pct))},
      {head: 'Worst fall', end: true, cell: r => mono(fmt.pct(r.max_drawdown_pct))},
      {head: 'Run on', end: true, cell: r => mono(fmt.date(r.created_at))},
    ]})),
    panel({title: 'Contracts', sub: 'The machine-readable rules a backtest runs, made from an approved spec.'}, table({rows: contracts, empty: empty('No contracts yet'), cols: [
      {head: 'Contract', cell: c => link(c.name, href(`contracts/${c.name}`))},
      {head: 'Name', wrap: true, cell: c => c.title},
      {head: 'Bars', cell: c => h('span', {class: 'faint'}, c.bar || 'daily')},
    ]})),
  ];
});

PAGES.backtest = (view, id) => screen(view, () => api.get(`/api/backtests/${q(id)}`), r => [
  pageHead({title: r.id, sub: `${fmt.date(r.first_day)} to ${fmt.date(r.last_day)}, ${r.cases.length} ${r.cases.length === 1 ? 'case' : 'cases'}`}),
  stats([
    {label: 'Final capital', count: {value: r.final_capital, format: fmt.inr}, tone: r.final_capital - r.starting_capital, note: `from ${fmt.inr(r.starting_capital)}`},
    {label: 'Yearly return', value: fmt.pct(r.cagr_pct), tone: r.cagr_pct},
    {label: 'Worst fall', value: fmt.pct(r.max_drawdown_pct)},
    {label: 'Cases', value: String(r.cases.length)},
  ]),
  panel({title: 'Value over time', sub: r.cases.length > 4 ? 'The first four cases.' : null},
    lineChart({dates: r.curve.dates, series: r.curve.series.slice(0, 4).map(s => ({name: s.case, values: s.equity}))})),
  panel({title: 'Cases'}, table({rows: r.cases, cols: [
    {head: 'Case', wrap: true, cell: c => mono(c.case)},
    {head: 'Start to final capital', end: true, cell: c => became(c.starting_capital, c.final_capital)},
    {head: 'Yearly', end: true, cell: c => mono(fmt.pct(c.cagr_pct))},
    {head: 'Worst fall', end: true, cell: c => mono(fmt.pct(c.max_drawdown_pct))},
    {head: 'Period', end: true, cell: c => mono(`${c.first_day} to ${c.last_day}`)},
  ]})),
  panel({title: 'Report'}, r.report ? markdown(r.report) : note('This run has no report.')),
]);

PAGES.contract = (view, name) => screen(view, () => api.text(`/api/contracts/${q(name)}`), text => [
  pageHead({title: name, sub: h('span', {}, 'Read only: contracts change in ', mono(`backtest_contracts/${name}.json`), ', never here.')}),
  banner('', 'Every rule carries its source: the spec entry and paper page it came from.'),
  panel({}, codeBlock(text, {lines: true, max: '70vh'})),
]);

// ── charts ──────────────────────────────────────────────────────────────────
/** The white trading-chart page (/charts/), shown in a frame; a share or trade in the address opens on it. */
PAGES.charts = (view, route) => {
  const qs = new URLSearchParams();
  ['symbol', 'tf', 'trade'].forEach(k => { const v = route.query.get(k); if (v) qs.set(k, v); });
  const src = `/charts/${qs.toString() ? `?${qs}` : ''}`;
  view.replaceChildren(
    h('div', {class: 'row between'},
      h('p', {class: 'note'}, 'Every NSE share on the same adjusted prices the backtests use, with the Nifty 200 band and each paper fill as an arrow.'),
      h('a', {class: 'link', href: src, target: '_blank', rel: 'noopener'}, 'Open in its own tab ↗')),
    h('iframe', {class: 'frame-chart', src, title: 'Charts'}));
};
