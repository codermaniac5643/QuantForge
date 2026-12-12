// Backtests: every run with its starting and final capital, one run case by
// case with its equity curves and report, and the contracts runs are built from.
import {Banner} from '@astryxdesign/core/Banner';
import {CodeBlock} from '@astryxdesign/core/CodeBlock';
import {Link} from '@astryxdesign/core/Link';
import {Markdown} from '@astryxdesign/core/Markdown';
import {proportional} from '@astryxdesign/core/Table';
import {Text} from '@astryxdesign/core/Text';
import {VStack} from '@astryxdesign/core/VStack';
import {get, getText, type Backtest, type BacktestDetail, type Contract} from '../api';
import {date} from '../format';
import {pct} from '../format';
import {href} from '../router';
import {Await, Became, Empty, LineChart, Mono, Note, PageHead, Panel, DataTable} from '../ui';

export function Backtests() {
  return (
    <Await
      load={async () => {
        const [runs, contracts] = await Promise.all([get<Backtest[]>('/api/backtests'), get<Contract[]>('/api/contracts')]);
        return {runs, contracts};
      }}
    >
      {({runs, contracts}) => (
        <VStack gap={6}>
          <PageHead title="Backtests" sub={`${runs.length} runs. Each holds one or more cases; the list shows the main case.`} />
          <Panel title="Runs">
            <DataTable
              data={runs}
              idKey="id"
              hasHover
              columns={[
                {
                  key: 'id',
                  header: 'Run',
                  width: proportional(2.6, {minWidth: 240}),
                  renderCell: r => (
                    <VStack gap={0.5}>
                      <Link href={href(`backtests/${r.id}`)}>{r.id}</Link>
                      <Note>{r.case}{r.cases.length > 1 ? `, and ${r.cases.length - 1} more cases` : ''}</Note>
                    </VStack>
                  ),
                },
                {key: 'period', header: 'Period', renderCell: r => <Mono>{r.first_day} to {r.last_day}</Mono>},
                {key: 'final', header: 'Start to final capital', align: 'end', width: proportional(1.6), renderCell: r => <Became from={r.starting_capital} to={r.final_capital} />},
                {key: 'cagr', header: 'Yearly', align: 'end', renderCell: r => <Mono>{pct(r.cagr_pct)}</Mono>},
                {key: 'dd', header: 'Worst fall', align: 'end', renderCell: r => <Mono>{pct(r.max_drawdown_pct)}</Mono>},
                {key: 'made', header: 'Run on', align: 'end', renderCell: r => <Text hasTabularNumbers>{date(r.created_at)}</Text>},
              ]}
              emptyState={<Empty title="No backtest has been run yet" description="Run one with quantforge backtest run." />}
            />
          </Panel>
          <Panel title="Contracts" sub="The machine-readable rules a backtest runs, made from an approved spec.">
            <DataTable
              data={contracts}
              idKey="name"
              columns={[
                {key: 'name', header: 'Contract', renderCell: c => <Link href={href(`contracts/${c.name}`)}>{c.name}</Link>},
                {key: 'title', header: 'Name', width: proportional(2), renderCell: c => <Text>{c.title}</Text>},
                {key: 'bar', header: 'Bars', renderCell: c => <Note>{c.bar ?? 'daily'}</Note>},
              ]}
              emptyState={<Empty title="No contracts yet" />}
            />
          </Panel>
        </VStack>
      )}
    </Await>
  );
}

export function BacktestPage({id}: {id: string}) {
  return (
    <Await load={() => get<BacktestDetail>(`/api/backtests/${encodeURIComponent(id)}`)} deps={[id]}>
      {r => (
        <VStack gap={6}>
          <PageHead title={r.id} sub={`${date(r.first_day)} to ${date(r.last_day)}, ${r.cases.length} ${r.cases.length === 1 ? 'case' : 'cases'}`} />
          <Panel title="Cases">
            <DataTable
              data={r.cases}
              idKey="case"
              columns={[
                {key: 'case', header: 'Case', width: proportional(2, {minWidth: 180}), renderCell: c => <Mono>{c.case}</Mono>},
                {key: 'final', header: 'Start to final capital', align: 'end', width: proportional(1.8), renderCell: c => <Became from={c.starting_capital} to={c.final_capital} />},
                {key: 'cagr', header: 'Yearly', align: 'end', renderCell: c => <Mono>{pct(c.cagr_pct)}</Mono>},
                {key: 'dd', header: 'Worst fall', align: 'end', renderCell: c => <Mono>{pct(c.max_drawdown_pct)}</Mono>},
                {key: 'period', header: 'Period', align: 'end', renderCell: c => <Mono>{c.first_day} to {c.last_day}</Mono>},
              ]}
            />
          </Panel>
          <Panel title="Value over time" sub={r.cases.length > 4 ? 'The first four cases.' : undefined}>
            <LineChart dates={r.curve.dates} series={r.curve.series.slice(0, 4).map(s => ({name: s.case, values: s.equity}))} />
          </Panel>
          <Panel title="Report">
            {r.report ? <Markdown headingLevelStart={3} contentWidth="100%">{r.report}</Markdown> : <Note>This run has no report.</Note>}
          </Panel>
        </VStack>
      )}
    </Await>
  );
}

export function ContractPage({name}: {name: string}) {
  return (
    <Await load={() => getText(`/api/contracts/${encodeURIComponent(name)}`)} deps={[name]}>
      {text => (
        <VStack gap={6}>
          <PageHead title={name} sub={<>Read only: contracts change in <Mono>backtest_contracts/{name}.json</Mono>, never here.</>} />
          <Banner status="info" title="Every rule carries its source: the spec entry and paper page it came from." />
          <CodeBlock code={text} language="json" hasLanguageLabel={false} width="100%" hasLineNumbers />
        </VStack>
      )}
    </Await>
  );
}
