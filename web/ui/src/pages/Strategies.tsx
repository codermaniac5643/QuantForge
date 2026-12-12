// Strategies and the evidence behind them: every strategy side by side on its
// chosen backtest run, scored on the four pass marks against Nifty 200 with
// dividends, a growth-of-100 chart, and one strategy's page with its paper, its
// spec, its runs, its marks and its paper account.
import {useMemo, useState} from 'react';
import {Banner} from '@astryxdesign/core/Banner';
import {CheckboxInput} from '@astryxdesign/core/CheckboxInput';
import {CodeBlock} from '@astryxdesign/core/CodeBlock';
import {Grid} from '@astryxdesign/core/Grid';
import {HStack} from '@astryxdesign/core/HStack';
import {Link} from '@astryxdesign/core/Link';
import {Selector} from '@astryxdesign/core/Selector';
import {pixel, proportional, type TableColumn} from '@astryxdesign/core/Table';
import {Text} from '@astryxdesign/core/Text';
import {Token} from '@astryxdesign/core/Token';
import {VStack} from '@astryxdesign/core/VStack';
import {get, useLoad, type FullRun, type FullScore, type StrategyListItem, type StrategyPage} from '../api';
import {date, inr, num, pct, short} from '../format';
import {go, href, type Route} from '../router';
import {Await, Became, CountUp, Empty, LineChart, MarksToken, Mono, Note, PageHead, Panel, SimulatedToken, Stat, Stats, StateToken, type Series, DataTable} from '../ui';

const runLabel = (r: FullRun) => `${r.experiment ?? r.id}, ${r.first_day} to ${r.last_day}`;
/** The run's years and a shortened name, to fit the picker in a table cell. */
const runTag = (r: FullRun) => short((r.experiment ?? r.id).replace(/_/g, ' '), 24);
const fraction = (v: number | undefined | null) => (v == null ? '—' : `${(v * 100).toFixed(1)}%`);

// ── every strategy ──────────────────────────────────────────────────────────

const PICKS = 'qf.strategies.runs';
const SHOWN = 'qf.strategies.shown';

export function Strategies() {
  return <Await load={() => get<StrategyListItem[]>('/api/strategies')}>{list => <StrategyBoard list={list} />}</Await>;
}

function StrategyBoard({list}: {list: StrategyListItem[]}) {
  const withRuns = list.filter(x => x.runs.length);
  const [picked, setPicked] = useState<Record<string, string>>(() => {
    const saved = JSON.parse(sessionStorage.getItem(PICKS) ?? '{}') as Record<string, string>;
    return Object.fromEntries(withRuns.map(x => [x.id, x.runs.some(r => r.id === saved[x.id]) ? saved[x.id] : x.runs[0].id]));
  });
  const [shown, setShown] = useState<Set<string>>(() => {
    const saved = JSON.parse(sessionStorage.getItem(SHOWN) ?? 'null') as string[] | null;
    return new Set(saved ?? withRuns.filter(x => x.accounts.length).map(x => x.id));
  });

  const runs = withRuns.map(x => picked[x.id]).join(',');
  const scores = useLoad(() => get<FullScore[]>(`/api/strategies/compare?runs=${encodeURIComponent(runs)}`), [runs]);
  const scoreOf = (id: string) => (scores.state === 'ready' ? scores.data.find(s => s.run === picked[id]) : undefined);

  const pick = (id: string, run: string) => {
    const next = {...picked, [id]: run};
    setPicked(next);
    sessionStorage.setItem(PICKS, JSON.stringify(next));
  };
  const toggle = (id: string, on: boolean) => {
    const next = new Set(shown);
    if (on) next.add(id);
    else next.delete(id);
    setShown(next);
    sessionStorage.setItem(SHOWN, JSON.stringify([...next]));
  };

  const columns: TableColumn<StrategyListItem>[] = [
    {key: 'chart', header: 'Chart', width: pixel(88), renderCell: x => <CheckboxInput label={`Draw ${x.title}`} isLabelHidden value={shown.has(x.id)} onChange={on => toggle(x.id, on)} />},
    {
      key: 'title',
      header: 'Strategy',
      width: proportional(2.2, {minWidth: 200}),
      renderCell: x => (
        <VStack gap={0.5}>
          <Link href={href(`strategies/${x.id}`)}>{x.title}</Link>
          <Text type="supporting" color="secondary">{short(x.paper ? x.paper.title : x.spec_note ?? 'no paper recorded', 64)}</Text>
        </VStack>
      ),
    },
    {
      key: 'run',
      header: 'Run',
      width: proportional(2.6, {minWidth: 200}),
      renderCell: x => {
        const run = x.runs.find(r => r.id === picked[x.id]);
        return (
          <VStack gap={1}>
            <Selector label="Run" isLabelHidden size="sm" value={picked[x.id]} onChange={v => v && pick(x.id, v)} options={x.runs.map(r => ({value: r.id, label: runTag(r)}))} />
            {run && <Note>{date(run.first_day)} to {date(run.last_day)}</Note>}
          </VStack>
        );
      },
    },
    {
      key: 'became',
      header: 'Start to final capital',
      align: 'end',
      width: proportional(1.8),
      renderCell: x => {
        const r = x.runs.find(y => y.id === picked[x.id])!;
        return <Became from={r.starting_capital} to={r.final_capital} />;
      },
    },
    {key: 'cagr', header: 'Yearly', align: 'end', renderCell: x => <Mono>{pct(x.runs.find(y => y.id === picked[x.id])!.cagr_pct)}</Mono>},
    {key: 'bench', header: 'Nifty 200 yearly', align: 'end', renderCell: x => <Mono>{fraction(scoreOf(x.id)?.held_benchmark?.annual_return)}</Mono>},
    {key: 'dd', header: 'Worst fall', align: 'end', renderCell: x => <Mono>{pct(x.runs.find(y => y.id === picked[x.id])!.max_drawdown_pct)}</Mono>},
    {
      key: 'marks',
      header: 'Marks',
      align: 'end',
      renderCell: x => {
        const s = scoreOf(x.id);
        if (scores.state === 'loading') return <Note>scoring</Note>;
        return s && !s.error ? <MarksToken passed={s.passed} outOf={s.out_of} /> : <Note>{s?.error ? 'not scored' : '—'}</Note>;
      },
    },
    {
      key: 'account',
      header: 'Paper account',
      renderCell: x =>
        x.accounts.length ? (
          <HStack gap={1} wrap="wrap">{x.accounts.map(a => <Link key={a} href={href(`accounts/${a}`)}>{a.replace(/_/g, ' ')}</Link>)}</HStack>
        ) : (
          <Note>none</Note>
        ),
    },
  ];

  const chart = useMemo(() => {
    if (scores.state !== 'ready') return null;
    const drawn = withRuns
      .filter(x => shown.has(x.id))
      .map(x => ({x, s: scores.data.find(s => s.run === picked[x.id])}))
      .filter((p): p is {x: StrategyListItem; s: FullScore} => Boolean(p.s && !p.s.error && p.s.curve))
      .slice(0, 6);
    if (!drawn.length) return null;
    const dates = [...new Set(drawn.flatMap(p => p.s.curve!.dates))].sort();
    const series: Series[] = drawn.map(p => {
      const c = p.s.curve!;
      const at = new Map(c.dates.map((d, k) => [d, (c.strategy[k] / c.strategy[0]) * 100]));
      return {name: short(p.x.title, 40), values: dates.map(d => at.get(d) ?? null)};
    });
    const longest = drawn.reduce((a, p) => (p.s.curve!.dates.length > a.s.curve!.dates.length ? p : a)).s.curve!;
    const bench = new Map(longest.dates.map((d, k) => [d, (longest.benchmark[k] / longest.benchmark[0]) * 100]));
    series.push({name: 'Nifty 200 with dividends', values: dates.map(d => bench.get(d) ?? null), isBenchmark: true});
    const starts = new Set(drawn.map(p => p.s.curve!.dates[0]));
    return {dates, series, mixedStarts: starts.size > 1};
  }, [scores, withRuns, shown, picked]);

  const others = list.filter(x => !x.runs.length);

  return (
    <VStack gap={6}>
      <PageHead
        title="Strategies and evidence"
        sub="Each strategy's rules, the paper it came from, its backtests and its paper account. The marks are the four pass marks of the testing protocol, scored against Nifty 200 with dividends over the same days."
      />
      <Panel title="Side by side" sub="Each row starts on its newest run. Pick another in its list.">
        <DataTable data={withRuns} columns={columns} idKey="id" verticalAlign="middle" />
      </Panel>
      <Panel title="Growth of 100" sub="Each line starts at 100 on its own first day.">
        {scores.state === 'loading' && <Note>Scoring the chosen runs.</Note>}
        {scores.state === 'error' && <Banner status="error" title="The scores did not load" description={scores.error} />}
        {scores.state === 'ready' && !chart && <Note>Tick strategies in the Chart column to draw them.</Note>}
        {chart?.mixedStarts && <Banner status="warning" title="These runs start on different days. Compare yearly return and marks, not where the lines end." />}
        {chart && <LineChart dates={chart.dates} series={chart.series} money={false} />}
      </Panel>
      {others.length > 0 && (
        <Panel title="Not backtested yet">
          <VStack gap={1}>{others.map(x => <Link key={x.id} href={href(`strategies/${x.id}`)}>{x.title}</Link>)}</VStack>
        </Panel>
      )}
    </VStack>
  );
}

// ── one strategy ────────────────────────────────────────────────────────────

export function Strategy({id, route}: {id: string; route: Route}) {
  const run = route.query.get('run') ?? undefined;
  return (
    <Await load={() => get<StrategyPage>(`/api/strategies/${encodeURIComponent(id)}${run ? `?run=${encodeURIComponent(run)}` : ''}`)} deps={[id, run]}>
      {d => <StrategyView d={d} />}
    </Await>
  );
}

function StrategyView({d}: {d: StrategyPage}) {
  const run = d.runs.find(r => r.id === d.run);
  const sc = d.score;
  const rows = sc && !sc.error
    ? [
        {label: 'Yearly return', key: 'annual_return', isPct: true},
        {label: 'Volatility', key: 'volatility', isPct: true},
        {label: 'Sharpe ratio', key: 'sharpe_ratio', isPct: false},
        {label: 'Worst fall', key: 'max_drawdown', isPct: true},
        {label: 'Return per worst fall', key: 'return_over_drawdown', isPct: false},
      ]
    : [];
  const fmt = (v: number | undefined, isPct: boolean) => (v == null ? '—' : isPct ? `${(v * 100).toFixed(2)}%` : v.toFixed(2));

  return (
    <VStack gap={6}>
      <PageHead
        title={d.title}
        tokens={
          <>
            <Token label={d.kind === 'ranking' ? 'Ranking rules' : 'Contract'} size="sm" color="purple" />
            {d.bar && <Token label={`${d.bar} bars`} size="sm" />}
            {d.variant && <Token label={d.variant} size="sm" />}
          </>
        }
      />
      {!run ? (
        <Panel title="Evidence"><Note>This strategy has not been backtested yet.</Note></Panel>
      ) : (
        <>
          <Panel
            title="Evidence"
            sub={`Case ${run.case}, ${run.cost_profile?.replace(/_/g, ' ') ?? 'no cost profile'}.`}
            end={
              <Selector label="Run" size="sm" width={360} value={d.run ?? undefined} onChange={v => v && go(`strategies/${d.id}`, {run: v})} options={d.runs.map(r => ({value: r.id, label: runLabel(r)}))} />
            }
          >
            <VStack gap={4}>
              {sc?.error && <Banner status="warning" title="Not scored against the protocol" description={sc.error} />}
              <Stats>
                <Stat label="Starting capital" value={inr(run.starting_capital)} />
                <Stat label="Final capital" value={<CountUp value={run.final_capital} format={inr} />} tone={run.final_capital - run.starting_capital} />
                <Stat label="Yearly return" value={pct(run.cagr_pct)} />
                <Stat label="Worst fall" value={pct(run.max_drawdown_pct)} />
                <Stat label="Sharpe ratio" value={num(run.sharpe)} />
              </Stats>
            </VStack>
          </Panel>
          {sc && !sc.error && (
            <>
              {sc.curve && (
                <Panel title="Value against the benchmark">
                  <LineChart
                    dates={sc.curve.dates}
                    series={[
                      {name: 'Strategy', values: sc.curve.strategy},
                      {name: 'Nifty 200 with dividends', values: sc.curve.benchmark, isBenchmark: true},
                    ]}
                  />
                </Panel>
              )}
              <Grid columns={{minWidth: 340, max: 2}} gap={4}>
                <Panel title="Pass marks" end={<MarksToken passed={sc.passed} outOf={sc.out_of} />}>
                  <VStack gap={2}>
                    {sc.marks.map(m => (
                      <HStack key={m.mark} gap={2} vAlign="center">
                        <StateToken label={m.passed == null ? 'not computed' : m.passed ? 'pass' : 'fail'} />
                        <Text>{m.mark}</Text>
                      </HStack>
                    ))}
                    <Note>Protocol {sc.protocol}, periods {sc.periods.join(' and ') || 'none'}.</Note>
                  </VStack>
                </Panel>
                <Panel title="Against the benchmark" sub="Nifty 200 with dividends, held from the same capital.">
                  <DataTable
                    data={[...rows, {label: 'Final capital', key: 'money', isPct: false}]}
                    idKey="label"
                    density="compact"
                    columns={[
                      {key: 'label', header: '', renderCell: r => <Text>{r.label}</Text>},
                      {key: 's', header: 'Strategy', align: 'end', renderCell: r => <Mono>{r.key === 'money' ? inr(sc.final_capital) : fmt(sc.strategy[r.key], r.isPct)}</Mono>},
                      {key: 'b', header: 'Nifty 200', align: 'end', renderCell: r => <Mono>{r.key === 'money' ? inr(sc.benchmark_final_capital) : fmt(sc.held_benchmark[r.key], r.isPct)}</Mono>},
                    ]}
                  />
                  <Note>{sc.benchmark_note}</Note>
                </Panel>
              </Grid>
            </>
          )}
          <Panel title="Every run">
            <DataTable
              data={d.runs}
              idKey="id"
              columns={[
                {key: 'id', header: 'Run', width: proportional(2.4, {minWidth: 240}), renderCell: r => <Link href={href(`strategies/${d.id}`, {run: r.id})}>{r.id}{r.id === d.run ? ' (shown)' : ''}</Link>},
                {key: 'period', header: 'Period', renderCell: r => <Mono>{r.first_day} to {r.last_day}</Mono>},
                {key: 'costs', header: 'Costs', renderCell: r => <Note>{r.cost_profile?.replace(/_/g, ' ') ?? '—'}</Note>},
                {key: 'final', header: 'Final capital', align: 'end', renderCell: r => <Became from={r.starting_capital} to={r.final_capital} />},
                {key: 'cagr', header: 'Yearly', align: 'end', renderCell: r => <Mono>{pct(r.cagr_pct)}</Mono>},
                {key: 'dd', header: 'Worst fall', align: 'end', renderCell: r => <Mono>{pct(r.max_drawdown_pct)}</Mono>},
                {key: 'report', header: '', renderCell: r => <Link href={href(`backtests/${r.id}`)}>Report</Link>},
              ]}
              emptyState={<Empty title="No runs" />}
            />
          </Panel>
        </>
      )}
      <Grid columns={{minWidth: 340, max: 2}} gap={4}>
        <Panel title="Where it comes from">
          <VStack gap={2}>
            <Line label="Paper">{d.paper ? <Link href={href(`papers/${d.paper.id}`)}>{d.paper.title}</Link> : <Note>none recorded</Note>}</Line>
            <Line label="Spec">{d.spec_id ? <Link href={href(`specs/${d.spec_id}`)}>The approved spec and its review sheet</Link> : <Note>{d.spec_note ?? 'none'}</Note>}</Line>
            {d.components.length > 0 && (
              <Line label="Made of">
                <HStack gap={2} wrap="wrap">{d.components.map(c => <Link key={c} href={href(`strategies/${c}`)}>{c}</Link>)}</HStack>
              </Line>
            )}
            <Line label="Rules file"><Mono>{d.file}</Mono></Line>
            {d.sources.length > 0 && <Line label="Sources"><VStack gap={0.5}>{d.sources.map(s => <Note key={s}>{s}</Note>)}</VStack></Line>}
          </VStack>
        </Panel>
        <Panel title="Paper trading" sub="The forward exam: live days, simulated money.">
          {d.account_facts.length ? (
            <VStack gap={3}>
              {d.account_facts.map(f => (
                <VStack key={f.account} gap={1}>
                  <HStack gap={2} vAlign="center" wrap="wrap">
                    <Link href={href(`accounts/${f.account}`)}>{f.account.replace(/_/g, ' ')}</Link>
                    {f.frozen ? <StateToken label="frozen" color="red" /> : <SimulatedToken />}
                  </HStack>
                  <Became from={f.starting_capital} to={f.value} />
                  <Note>
                    Started {date(f.start)}, exam day {f.exam_day ?? '—'}, next review {date(f.next_review)}.
                    {d.exam.verdict_months ? ` The verdict comes at ${d.exam.verdict_months} months; earlier checkpoints are progress reports.` : ''}
                  </Note>
                </VStack>
              ))}
            </VStack>
          ) : (
            <Note>No paper account runs this strategy.</Note>
          )}
        </Panel>
      </Grid>

      <Panel title="Rules" sub={<>Read only: rules change in <Mono>{d.file}</Mono>, never here.</>}>
        <CodeBlock code={d.rules} language="json" hasLanguageLabel={false} width="100%" maxHeight={480} />
      </Panel>
    </VStack>
  );
}

function Line({label, children}: {label: string; children: React.ReactNode}) {
  return (
    <VStack gap={0.5}>
      <Text type="supporting" color="secondary">{label}</Text>
      {children}
    </VStack>
  );
}
