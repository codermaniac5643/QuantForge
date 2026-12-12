// Paper trading: the simulated accounts, one account's value, holdings and
// fills, freezing and unfreezing, and review day: each account's proposed
// orders, which fill only after you approve them. Every decision is audited.
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {CodeBlock} from '@astryxdesign/core/CodeBlock';
import {Divider} from '@astryxdesign/core/Divider';
import {Grid} from '@astryxdesign/core/Grid';
import {Heading} from '@astryxdesign/core/Heading';
import {HStack} from '@astryxdesign/core/HStack';
import {Link} from '@astryxdesign/core/Link';
import {proportional} from '@astryxdesign/core/Table';
import {Text} from '@astryxdesign/core/Text';
import {useToast} from '@astryxdesign/core/Toast';
import {VStack} from '@astryxdesign/core/VStack';
import {get, post, type AccountDetail, type AccountFacts, type Holding, type Approval, type ReviewAccount, type Reviews as ReviewsData} from '../api';
import {date, inr, num, signedPct, when} from '../format';
import {href} from '../router';
import {Await, Empty, Figure, LineChart, Mono, Note, PageHead, Panel, ReplayToken, Signed, SimulatedToken, Stat, StateToken, Stats, useAsk, DataTable} from '../ui';

const nice = (id: string) => id.replace(/_/g, ' ');

/** Shares link to their chart. */
function Share({symbol}: {symbol: string}) {
  return <Link href={href('charts', {symbol})}>{symbol}</Link>;
}

// ── every account ───────────────────────────────────────────────────────────

export function Accounts() {
  return (
    <Await load={() => get<AccountFacts[]>('/api/accounts')}>
      {list => (
        <VStack gap={6}>
          <PageHead title="Paper accounts" sub="Simulated money that follows a strategy on live days: the forward exam." tokens={<SimulatedToken />} />
          {list.length === 0 ? (
            <Card padding={6}><Empty title="No paper accounts yet" description="Open one from a backtested strategy with quantforge backtest paper open." /></Card>
          ) : (
            <Grid columns={{minWidth: 300, max: 3}} gap={4}>
              {list.map(a => (
                <Card key={a.account} padding={5}>
                  {a.error ? (
                    <VStack gap={2}>
                      <Link href={href(`accounts/${a.account}`)}>{nice(a.account)}</Link>
                      <Banner status="error" title={a.error} />
                    </VStack>
                  ) : (
                    <VStack gap={3}>
                      <HStack hAlign="between" vAlign="center" gap={2}>
                        <Link href={href(`accounts/${a.account}`)} weight="semibold">{nice(a.account)}</Link>
                        {a.frozen ? <StateToken label="frozen" color="red" /> : <SimulatedToken />}
                      </HStack>
                      <Text size="3xl" weight="bold" hasTabularNumbers>{inr(a.value)}</Text>
                      <Note>
                        Started with {inr(a.starting_capital)} on {date(a.start)}:{' '}
                        <Signed value={a.return_since_start_pct}>{signedPct(a.return_since_start_pct)}</Signed>
                      </Note>
                      <Divider />
                      <Grid columns={3} gap={2}>
                        <Figure label="Cash" value={`${Math.round(a.cash_share_pct)}%`} />
                        <Figure label="Waiting" value={`${a.orders_waiting} orders`} />
                        <Figure label="Next review" value={date(a.next_review)} />
                      </Grid>
                    </VStack>
                  )}
                </Card>
              ))}
            </Grid>
          )}
        </VStack>
      )}
    </Await>
  );
}

// ── replays ─────────────────────────────────────────────────────────────────

export function Replays() {
  return (
    <Await load={() => get<AccountFacts[]>('/api/replays')}>
      {list => (
        <VStack gap={6}>
          <PageHead title="Replays" sub="Each strategy run over past days as the bot would have run it, to show how its rules behave." />
          {list.length === 0 ? (
            <Card padding={6}><Empty title="No replays yet" description="Open one with quantforge backtest paper --accounts-dir paper_accounts/_replays open, then replay." /></Card>
          ) : (
            <Grid columns={{minWidth: 300, max: 3}} gap={4}>
              {list.map(a => (
                <Card key={a.account} padding={5}>
                  {a.error ? (
                    <VStack gap={2}>
                      <Link href={href(`replays/${a.account}`)}>{nice(a.account)}</Link>
                      <Banner status="error" title={a.error} />
                    </VStack>
                  ) : (
                    <VStack gap={3}>
                      <HStack hAlign="between" vAlign="center" gap={2}>
                        <Link href={href(`replays/${a.account}`)} weight="semibold">{nice(a.account)}</Link>
                        <ReplayToken from={a.replay_from} through={a.replay_through} />
                      </HStack>
                      <Note>{date(a.replay_from)} to {date(a.replay_through)}</Note>
                      <Text size="3xl" weight="bold" hasTabularNumbers>{inr(a.value)}</Text>
                      <Note>
                        Started with {inr(a.starting_capital)}:{' '}
                        <Signed value={a.return_since_start_pct}>{signedPct(a.return_since_start_pct)}</Signed>
                        {' '}against {signedPct(a.benchmark_return_since_start_pct)} for {a.benchmark_label}
                      </Note>
                      <Divider />
                      <Grid columns={2} gap={2}>
                        <Figure label="Cash" value={`${Math.round(a.cash_share_pct)}%`} />
                        <Figure label="Worst fall" value={`${num(a.worst_drawdown_pct)}%`} />
                      </Grid>
                    </VStack>
                  )}
                </Card>
              ))}
            </Grid>
          )}
        </VStack>
      )}
    </Await>
  );
}

export function Replay({id}: {id: string}) {
  return (
    <Await load={() => get<AccountDetail>(`/api/replays/${id}`)} deps={[id]}>
      {(d, reload) => <AccountView id={id} d={d} reload={reload} replay />}
    </Await>
  );
}

// ── one account ─────────────────────────────────────────────────────────────

export function Account({id}: {id: string}) {
  return (
    <Await load={() => get<AccountDetail>(`/api/accounts/${id}`)} deps={[id]}>
      {(d, reload) => <AccountView id={id} d={d} reload={reload} />}
    </Await>
  );
}

function AccountView({id, d, reload, replay = false}: {id: string; d: AccountDetail; reload: () => void; replay?: boolean}) {
  const toast = useToast();
  const [dialog, ask] = useAsk();
  const f = d.facts;
  const total = f.value || 1;

  const toggleFreeze = async (freeze: boolean) => {
    const reason = await ask({
      title: freeze ? `Freeze ${nice(id)}?` : `Unfreeze ${nice(id)}?`,
      body: (
        <Text>
          {freeze
            ? 'A frozen account makes no trades until you unfreeze it. This is written to the audit log.'
            : 'The account trades again at its next review. This is written to the audit log.'}
        </Text>
      ),
      field: 'Reason',
      confirm: freeze ? 'Freeze' : 'Unfreeze',
      danger: freeze,
    });
    if (typeof reason !== 'string') return;
    try {
      await post(`/api/accounts/${id}/${freeze ? 'freeze' : 'unfreeze'}`, {reason});
      toast({body: freeze ? `${nice(id)} is frozen.` : `${nice(id)} is unfrozen.`});
      reload();
    } catch (e) {
      toast({body: e instanceof Error ? e.message : String(e), type: 'error'});
    }
  };

  return (
    <VStack gap={6}>
      {dialog}
      <PageHead
        title={nice(id)}
        tokens={replay ? <ReplayToken from={f.replay_from} through={f.replay_through} /> : f.frozen ? <StateToken label="frozen" color="red" /> : <SimulatedToken />}
        sub={replay ? `${date(f.replay_from)} to ${date(f.replay_through)}` : `Recorded through ${date(f.as_of)}`}
        actions={
          <>
            <Button label="Charts" href={href('charts')} variant="ghost" />
            {replay ? null : f.frozen ? (
              <Button label="Unfreeze" onClick={() => toggleFreeze(false)} />
            ) : (
              <Button label="Freeze account" variant="destructive" onClick={() => toggleFreeze(true)} />
            )}
          </>
        }
      />
      {f.frozen && <Banner status="error" title={`Frozen: ${f.frozen_reason ?? 'no reason recorded'}`} description="Nothing trades until it is unfrozen." />}
      {d.review && (
        <Banner
          status="warning"
          title={`${d.review.orders.length} orders from the ${date(d.review.decided)} review wait for your decision.`}
          endContent={<Button label="Open the review list" variant="primary" size="sm" href={href('reviews')} />}
        />
      )}
      <Stats>
        <Stat label="Value" value={inr(f.value)} note={`from ${inr(f.starting_capital)}`} />
        <Stat label="Since start" value={signedPct(f.return_since_start_pct)} tone={f.return_since_start_pct} />
        <Stat label={`Against ${f.benchmark_label}`} value={signedPct(f.gap_to_benchmark_pct)} tone={f.gap_to_benchmark_pct} note="gap in points" />
        <Stat label="Below the peak" value={`${num(f.drawdown_from_peak_pct)}%`} />
        {replay ? null : <Stat label="Forward exam" value={f.exam_day != null ? `Day ${f.exam_day}` : '—'} note={f.next_review ? `next review ${date(f.next_review)}` : undefined} />}
      </Stats>
      {!replay && f.alerts_breached?.length > 0 && (
        <Panel title="Alerts">
          <VStack gap={2}>
            {f.alerts_breached.map(b => (
              <HStack key={b.alert} gap={2} vAlign="center">
                <StateToken label="alert" color="red" />
                <Text>{b.alert.replace(/_/g, ' ')} is {b.value}, limit {b.limit}</Text>
              </HStack>
            ))}
          </VStack>
        </Panel>
      )}
      <Panel title={`Value against ${d.curve.benchmark_name}`}>
        <LineChart
          dates={d.curve.dates}
          series={[
            {name: nice(id), values: d.curve.equity},
            {name: `${d.curve.benchmark_name}, same start`, values: d.curve.benchmark, isBenchmark: true},
          ]}
        />
      </Panel>
      <Panel title="Holdings" sub={`${d.holdings.length} shares`}>
        <DataTable
          data={d.holdings}
          idKey="asset"
          columns={[
            {key: 'asset', header: 'Share', renderCell: x => <Share symbol={x.asset} />},
            {key: 'units', header: 'Units', align: 'end', renderCell: x => <Mono>{num(x.units)}</Mono>},
            {key: 'price', header: 'Close', align: 'end', renderCell: x => <Mono>{inr(x.price)}</Mono>},
            ...(replay ? [] : [{key: 'live', header: 'Live', align: 'end' as const, renderCell: (x: Holding) => <Mono>{x.live ? inr(x.live.ltp) : '—'}</Mono>}]),
            ...(replay ? [] : [{
              key: 'today',
              header: 'Today',
              align: 'end' as const,
              renderCell: (x: Holding) => {
                if (!x.live?.prev_close) return <Mono>—</Mono>;
                const move = (x.live.ltp / x.live.prev_close - 1) * 100;
                return <Mono><Signed value={move}>{signedPct(move)}</Signed></Mono>;
              },
            }]),
            {key: 'value', header: 'Value', align: 'end', renderCell: x => <Mono>{inr(x.value)}</Mono>},
            {key: 'weight', header: 'Weight', align: 'end', renderCell: x => <Mono>{num((x.value / total) * 100)}%</Mono>},
          ]}
          emptyState={<Empty title="All cash" description="Nothing is held yet." />}
        />
      </Panel>
      <Panel title="Fills" sub={`${d.fills_total} in all${d.fills_total > d.fills.length ? `, newest ${d.fills.length} shown` : ''}`}>
        <DataTable
          data={d.fills.map((x, i) => ({...x, key: `${x.date}-${x.asset}-${i}`}))}
          idKey="key"
          columns={[
            {key: 'date', header: 'Date', renderCell: x => <Mono>{x.date}</Mono>},
            {key: 'asset', header: 'Share', renderCell: x => <Share symbol={x.asset} />},
            {key: 'side', header: '', renderCell: x => <StateToken label={x.units > 0 ? 'buy' : 'sell'} />},
            {key: 'units', header: 'Units', align: 'end', renderCell: x => <Mono>{num(Math.abs(x.units))}</Mono>},
            {key: 'price', header: 'Price', align: 'end', renderCell: x => <Mono>{inr(x.price)}</Mono>},
            {key: 'cost', header: 'Cost', align: 'end', renderCell: x => <Mono>{inr(x.cost)}</Mono>},
            {key: 'reason', header: 'Reason', width: proportional(2, {minWidth: 200}), renderCell: x => <Note>{x.reason ?? ''}</Note>},
          ]}
          emptyState={<Empty title="No fills yet" />}
        />
      </Panel>
      <Grid columns={{minWidth: 340, max: 2}} gap={4}>
        <Panel title="Ledger notes">
          {d.notes.length ? <VStack gap={1}>{d.notes.map(n => <Text key={n}>{n}</Text>)}</VStack> : <Note>No notes.</Note>}
        </Panel>
        {replay ? null : <Panel title="Review decisions">
          <DataTable
            data={d.decisions}
            idKey="decided"
            density="compact"
            columns={[
              {key: 'decided', header: 'List of', renderCell: x => <Mono>{x.decided}</Mono>},
              {key: 'decision', header: '', renderCell: x => <StateToken label={x.decision} />},
              {key: 'by', header: 'By', renderCell: x => <Text>{x.by}</Text>},
              {key: 'at', header: 'When', renderCell: x => <Note>{when(x.at)}{x.late ? ', late' : ''}</Note>},
            ]}
            emptyState={<Empty title="No review decided yet" />}
          />
        </Panel>}
      </Grid>
      {!replay && d.settings != null && (
        <Panel title="Settings" sub="Read only.">
          <CodeBlock code={JSON.stringify(d.settings, null, 2)} language="json" hasLanguageLabel={false} width="100%" />
        </Panel>
      )}
    </VStack>
  );
}

// ── review day ──────────────────────────────────────────────────────────────

export function Reviews() {
  return (
    <Await
      load={async () => {
        const [data, approvals] = await Promise.all([get<ReviewsData>('/api/reviews'), get<Approval[]>('/api/agent/approvals').catch(() => [] as Approval[])]);
        return {data, approvals};
      }}
    >
      {({data, approvals}, reload) => <ReviewsView data={data} approvals={approvals} reload={reload} />}
    </Await>
  );
}

function ReviewsView({data, approvals, reload}: {data: ReviewsData; approvals: Approval[]; reload: () => void}) {
  const [dialog, ask] = useAsk();
  return (
    <VStack gap={6}>
      {dialog}
      <PageHead
        title="Review day"
        sub="On a review day each account proposes its new holdings. Nothing fills until you approve the list. Rejecting freezes the account. Both are written to the audit log."
      />
      {data.accounts.map(a => (a.waiting ? <ReviewList key={a.account} a={a} now={data.now} ask={ask} reload={reload} /> : <Quiet key={a.account} a={a} />))}
      <AgentRequests approvals={approvals} ask={ask} reload={reload} />
    </VStack>
  );
}

function Quiet({a}: {a: ReviewAccount}) {
  const last = a.decisions[0];
  return (
    <Panel title={nice(a.account)} padding={5}>
      <Note>
        Nothing waiting.{' '}
        {last ? `The last list (${date(last.decided)}) was ${last.decision} by ${last.by}, ${when(last.at)}${last.late ? ', late' : ''}.` : 'No list decided yet.'}
      </Note>
    </Panel>
  );
}

type AskFn = ReturnType<typeof useAsk>[1];

function ReviewList({a, now, ask, reload}: {a: ReviewAccount; now: string; ask: AskFn; reload: () => void}) {
  const toast = useToast();
  const w = a.waiting!;
  const late = a.deadline ? new Date(a.deadline) <= new Date(now) : false;
  const counts = w.orders.reduce<Record<string, number>>((m, o) => ({...m, [o.action]: (m[o.action] ?? 0) + 1}), {});

  const decide = async (approve: boolean) => {
    const answer = approve
      ? await ask({
          title: `Approve ${nice(a.account)}'s list?`,
          body: (
            <VStack gap={2}>
              <Text>{w.orders.length} orders fill at the open on {date(a.fill_day)}.</Text>
              {late && <Banner status="warning" title="The deadline has passed: this decision is recorded as late." />}
            </VStack>
          ),
          field: 'Note',
          required: false,
          confirm: `Approve ${w.orders.length} orders`,
        })
      : await ask({
          title: `Reject ${nice(a.account)}'s list?`,
          body: <Text>Nothing fills, and the account is frozen until you unfreeze it.</Text>,
          field: 'Why',
          confirm: 'Reject and freeze',
          danger: true,
        });
    if (answer === null) return;
    try {
      await post(`/api/reviews/${a.account}/${approve ? 'approve' : 'reject'}`, {decided: w.decided, note: answer === true ? '' : answer});
      toast({body: approve ? 'Approved. The orders fill at the next update.' : 'Rejected. The account is frozen.'});
      reload();
    } catch (e) {
      toast({body: e instanceof Error ? e.message : String(e), type: 'error'});
    }
  };

  return (
    <Panel
      title={`${nice(a.account)}: list of ${date(w.decided)}`}
      sub={`Fills at the open on ${date(a.fill_day)}. Decide before ${when(a.deadline)}.`}
      end={late ? <StateToken label="late" color="red" /> : <StateToken label="waiting" color="orange" />}
    >
      <VStack gap={4}>
        <HStack gap={3} wrap="wrap">
          <Stat label="Value now" value={inr(a.equity)} />
          <Stat label="Cash now" value={inr(a.cash)} />
          <Stat label="To buy" value={inr(a.buys)} />
          <Stat label="To sell" value={inr(a.sells)} />
          <Stat label="Cash after, before costs" value={inr((a.cash ?? 0) - (a.buys ?? 0) + (a.sells ?? 0))} />
        </HStack>
        <Note>
          {Object.entries(counts).map(([k, v]) => `${v} ${k}`).join(', ')}. Prices are the last close; orders fill at the next open, so amounts move a little.
        </Note>
        <DataTable
          data={w.orders}
          idKey="asset"
          density="compact"
          columns={[
            {key: 'asset', header: 'Share', renderCell: o => <Share symbol={o.asset} />},
            {key: 'action', header: '', renderCell: o => <StateToken label={o.action} />},
            {key: 'held', header: 'Held now', align: 'end', renderCell: o => <Mono>{inr(o.held_value)}</Mono>},
            {key: 'target', header: 'Target', align: 'end', renderCell: o => <Mono>{inr(o.target_value)}</Mono>},
            {key: 'change', header: 'Change', align: 'end', renderCell: o => <Mono><Signed value={o.change}>{inr(o.change)}</Signed></Mono>},
            {key: 'units', header: 'Units held', align: 'end', renderCell: o => <Mono>{num(o.held_units)}</Mono>},
            {key: 'est', header: 'Units to trade', align: 'end', renderCell: o => <Mono>{o.last_price ? num(Math.round(o.change / o.last_price)) : 'at the open'}</Mono>},
          ]}
        />
        <HStack gap={2} hAlign="end" wrap="wrap">
          <Button label="Reject and freeze" variant="destructive" onClick={() => decide(false)} />
          <Button label={`Approve ${w.orders.length} orders`} variant="primary" onClick={() => decide(true)} />
        </HStack>
      </VStack>
    </Panel>
  );
}

export function AgentRequests({approvals, ask, reload}: {approvals: Approval[]; ask: AskFn; reload: () => void}) {
  const toast = useToast();
  const decide = async (a: Approval, approve: boolean) => {
    const note = await ask({
      title: `${approve ? 'Approve' : 'Reject'} the agent's ${a.tool.replace(/_/g, ' ')}?`,
      body: <CodeBlock code={JSON.stringify(a.arguments, null, 2)} language="json" hasLanguageLabel={false} width="100%" hasCopyButton={false} />,
      field: 'Note',
      required: !approve,
      confirm: approve ? 'Approve and run' : 'Reject',
      danger: !approve,
    });
    if (note === null) return;
    try {
      const r = await post<{outcome: string; reason?: string}>(`/api/agent/approvals/${a.id}/${approve ? 'approve' : 'reject'}`, {note: note === true ? '' : note});
      toast({body: `${a.tool.replace(/_/g, ' ')}: ${r.outcome}${r.reason ? `, ${r.reason}` : ''}`});
      reload();
    } catch (e) {
      toast({body: e instanceof Error ? e.message : String(e), type: 'error'});
    }
  };

  return (
    <Panel title="Agent requests" sub="The agent asks before any action its policy keeps for you.">
      {approvals.length ? (
        <VStack gap={3}>
          {approvals.map(a => (
            <Card key={a.id} variant="muted" padding={4}>
              <VStack gap={2}>
                <HStack gap={2} wrap="wrap" hAlign="between" vAlign="center">
                  <Heading level={3}>{a.tool.replace(/_/g, ' ')}{a.account ? ` on ${nice(a.account)}` : ''}</Heading>
                  <Note>Expires {when(a.expires_at)}</Note>
                </HStack>
                <Text>{a.reason}</Text>
                <Mono color="secondary">{JSON.stringify(a.arguments)}</Mono>
                <HStack gap={2} hAlign="end">
                  <Button label="Reject" variant="destructive" size="sm" onClick={() => decide(a, false)} />
                  <Button label="Approve" variant="primary" size="sm" onClick={() => decide(a, true)} />
                </HStack>
              </VStack>
            </Card>
          ))}
        </VStack>
      ) : (
        <Note>The agent is not asking for anything.</Note>
      )}
    </Panel>
  );
}
