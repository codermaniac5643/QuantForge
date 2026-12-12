// Overview: what the simulated money is worth, how each paper account stands,
// where the strategies stood in their backtests, and what the agent last wrote.
import {useEffect, useState} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Divider} from '@astryxdesign/core/Divider';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Grid} from '@astryxdesign/core/Grid';
import {Heading} from '@astryxdesign/core/Heading';
import {HStack} from '@astryxdesign/core/HStack';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {StackItem} from '@astryxdesign/core/Stack';
import {proportional, Table, type TableColumn} from '@astryxdesign/core/Table';
import {Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {Token} from '@astryxdesign/core/Token';
import {VStack} from '@astryxdesign/core/VStack';
import {
  get,
  post,
  useLoad,
  type AccountFacts,
  type AgentNote,
  type Overview as OverviewData,
  type StrategyDetail,
  type StrategyItem,
} from '../api';
import {count, date, dayMonth, daysBetween, inr, pctOf, signedPct, strategyName, year} from '../format';
import {CountUp} from '../ui';

type Board = {overview: OverviewData; strategies: StrategyDetail[]};

async function loadBoard(): Promise<Board> {
  const [overview, list] = await Promise.all([get<OverviewData>('/api/overview'), get<StrategyItem[]>('/api/strategies')]);
  const traded = list.filter(s => s.accounts.length > 0);
  const strategies = await Promise.all(traded.map(s => get<StrategyDetail>(`/api/strategies/${encodeURIComponent(s.id)}`)));
  return {overview, strategies};
}

export function Overview() {
  const board = useLoad(loadBoard);

  if (board.state === 'loading') return <OverviewSkeleton />;
  if (board.state === 'error') {
    return (
      <Card padding={6}>
        <EmptyState
          title="The overview did not load"
          description={`The server answered: ${board.error}. Check that quantforge serve is running, then try again.`}
          actions={<Button label="Try again" variant="primary" onClick={board.retry} />}
        />
      </Card>
    );
  }

  const {overview, strategies} = board.data;
  const accounts = overview.accounts.filter(a => !a.error);
  if (accounts.length === 0) {
    return (
      <Card padding={6}>
        <EmptyState
          title="No paper accounts yet"
          description="Open one from a backtested strategy with: quantforge backtest paper open."
        />
      </Card>
    );
  }

  const titleOf = new Map(strategies.flatMap(s => s.accounts.map(a => [a, strategyName(s.title)] as const)));
  const passedOf = new Map(strategies.flatMap(s => s.accounts.map(a => [a, s.score] as const)));
  const lead = [...accounts].sort((a, b) => (passedOf.get(b.account)?.passed ?? 0) - (passedOf.get(a.account)?.passed ?? 0))[0];

  return (
    <VStack gap={6}>
      <Summary overview={overview} accounts={accounts} />
      <Grid columns={{minWidth: 280, max: 3}} gap={4}>
        {accounts.map(a => (
          <AccountCard
            key={a.account}
            facts={a}
            title={titleOf.get(a.account) ?? a.account}
            marks={passedOf.get(a.account) ?? null}
            isLead={a.account === lead.account}
          />
        ))}
      </Grid>
      <HStack gap={4} wrap="wrap" vAlign="stretch">
        {/* The table takes the room; the agent keeps 340px and drops below it when both do not fit. */}
        <StackItem style={{flex: '999 1 520px', minWidth: 0}}>
          <StrategiesCard strategies={strategies} exam={lead} />
        </StackItem>
        <StackItem style={{flex: '1 1 340px', minWidth: 0}}>
          <AgentCard overview={overview} />
        </StackItem>
      </HStack>
    </VStack>
  );
}

// ── the band at the top ─────────────────────────────────────────────────────

function Summary({overview, accounts}: {overview: OverviewData; accounts: AccountFacts[]}) {
  const examDay = accounts.find(a => a.exam_day != null)?.exam_day;
  const stale = overview.data_age_days;
  return (
    <Card padding={8} elevation="high">
      <HStack gap={6} wrap="wrap" hAlign="between" vAlign="end">
        <VStack gap={2}>
          <HStack>
            <Token label="Simulated money: experiments, not proven" color="orange" size="sm" />
          </HStack>
          <Text type="supporting" color="secondary">Paper accounts, total value</Text>
          <Heading level={1} type="display-1"><CountUp value={overview.money} format={inr} /></Heading>
          <Text color="secondary">
            {accounts.length} accounts, recorded through {date(overview.data_through)}
          </Text>
        </VStack>
        <HStack gap={3} wrap="wrap">
          <Stat label="Next review" value={dayMonth(overview.next_review)} />
          <Stat label="Forward exam" value={examDay != null ? `Day ${examDay}` : 'Not started'} />
          <Stat
            label="Alerts"
            value={overview.alerts === 0 ? 'None' : count(overview.alerts)}
            note={stale != null && stale > 0 ? `Prices ${stale} days old` : undefined}
          />
        </HStack>
      </HStack>
    </Card>
  );
}

function Stat({label, value, note}: {label: string; value: string; note?: string}) {
  return (
    <Card variant="muted" padding={3} width={132}>
      <VStack gap={0.5}>
        <Text type="supporting" color="secondary">{label}</Text>
        <Text size="xl" weight="bold" hasTabularNumbers>{value}</Text>
        {note && <Text type="supporting" color="secondary">{note}</Text>}
      </VStack>
    </Card>
  );
}

// ── one card per paper account ──────────────────────────────────────────────

function AccountCard({facts, title, marks, isLead}: {
  facts: AccountFacts;
  title: string;
  marks: StrategyDetail['score'];
  isLead: boolean;
}) {
  return (
    <Card variant={isLead ? 'purple' : 'default'} padding={5}>
      <VStack gap={3}>
        <HStack gap={2} hAlign="between" vAlign="start">
          <StackItem size="fill">
            <Text weight="semibold" maxLines={2}>{title}</Text>
          </StackItem>
          {facts.frozen ? (
            <Token label="Frozen" color="red" size="sm" />
          ) : marks ? (
            <StackItem style={{flexShrink: 0}}>
            <Token label={`${marks.passed} of ${marks.out_of}`} description="backtest marks passed" color={marks.passed === marks.out_of ? 'green' : 'purple'} size="sm" />
            </StackItem>
          ) : null}
        </HStack>
        <Text size="3xl" weight="bold" hasTabularNumbers>{inr(facts.value)}</Text>
        <VStack gap={0.5}>
          <Text type="code">{signedPct(facts.return_since_start_pct)} since {dayMonth(facts.start)}</Text>
          <Text type="supporting" color="secondary">
            {facts.benchmark_label}: {signedPct(facts.benchmark_return_since_start_pct)}
          </Text>
        </VStack>
        <Divider />
        <Grid columns={3} gap={2}>
          <Figure label="Worst fall" value={`${facts.worst_drawdown_pct.toFixed(1)}%`} />
          <Figure label="Cash" value={`${Math.round(facts.cash_share_pct)}%`} />
          <Figure label="Waiting" value={`${facts.orders_waiting} ${facts.orders_waiting === 1 ? 'order' : 'orders'}`} />
        </Grid>
      </VStack>
    </Card>
  );
}

function Figure({label, value}: {label: string; value: string}) {
  return (
    <VStack gap={0.5}>
      <Text type="supporting" color="secondary">{label}</Text>
      <Text weight="semibold" hasTabularNumbers>{value}</Text>
    </VStack>
  );
}

// ── where the strategies stood ──────────────────────────────────────────────

function StrategiesCard({strategies, exam}: {strategies: StrategyDetail[]; exam: AccountFacts}) {
  const rows = [...strategies].sort((a, b) => (b.score?.passed ?? -1) - (a.score?.passed ?? -1));
  const run = rows[0]?.runs.find(r => r.id === rows[0].run);
  const columns: TableColumn<StrategyDetail>[] = [
    {key: 'title', header: 'Strategy', width: proportional(2.2), renderCell: s => <Text weight="semibold">{strategyName(s.title)}</Text>},
    {key: 'yearly', header: 'Yearly', align: 'end', renderCell: s => <Text type="code">{pctOf(s.score?.strategy.annual_return)}</Text>},
    {key: 'fall', header: 'Worst fall', align: 'end', renderCell: s => <Text type="code">{pctOf(s.score?.strategy.max_drawdown)}</Text>},
    {
      key: 'marks',
      header: 'Marks',
      align: 'end',
      renderCell: s =>
        s.score ? (
          <Token
            label={`${s.score.passed} of ${s.score.out_of}`}
            size="sm"
            color={s.score.passed === s.score.out_of ? 'green' : s.score.passed >= s.score.out_of - 1 ? 'purple' : 'orange'}
          />
        ) : (
          <Text color="secondary">not scored</Text>
        ),
    },
    {
      key: 'became',
      header: `${lakh(s0(rows))} became`,
      align: 'end',
      renderCell: s => <Text type="code">{inr(s.score?.final_capital)}</Text>,
    },
  ];

  const isNarrow = useNarrow();
  const verdictDays = exam.exam_verdict_checkpoint ? daysBetween(exam.start, exam.exam_verdict_checkpoint) : null;

  return (
    <Card padding={6} height="100%">
      <VStack gap={4} height="100%" justify="between">
        <VStack gap={4}>
        <VStack gap={1}>
          <Heading level={2} textWrap="balance">Where the strategies stand</Heading>
          <Text type="supporting" color="secondary">
            {run
              ? `Backtest ${year(run.first_day)}–${year(run.last_day)} with dividends and Dhan costs, scored against Nifty 200 with dividends.`
              : 'Scored against Nifty 200 with dividends.'}
          </Text>
        </VStack>
        {isNarrow ? <StrategyRows rows={rows} /> : <Table data={rows} columns={columns} idKey="id" density="balanced" />}
        </VStack>
        {verdictDays != null && exam.exam_day != null && (
          <VStack gap={1.5}>
            <HStack hAlign="between" wrap="wrap" gap={2}>
              <Text weight="semibold">Forward exam</Text>
              <Text type="supporting" color="secondary">
                Day {exam.exam_day} of {count(verdictDays)}, verdict on {date(exam.exam_verdict_checkpoint)}
              </Text>
            </HStack>
            <ProgressBar label="Forward exam progress" isLabelHidden value={exam.exam_day} max={verdictDays} />
          </VStack>
        )}
      </VStack>
    </Card>
  );
}

/** True under 40rem, where the five-column table no longer fits; the rows stack instead. */
function useNarrow(): boolean {
  const query = '(max-width: 40rem)';
  const [narrow, setNarrow] = useState(() => matchMedia(query).matches);
  useEffect(() => {
    const list = matchMedia(query);
    const onChange = () => setNarrow(list.matches);
    list.addEventListener('change', onChange);
    return () => list.removeEventListener('change', onChange);
  }, []);
  return narrow;
}

function StrategyRows({rows}: {rows: StrategyDetail[]}) {
  return (
    <VStack gap={3} as="ul" role="list">
      {rows.map((s, i) => (
        <VStack key={s.id} gap={2} as="li">
          {i > 0 && <Divider />}
          <HStack gap={2} hAlign="between" vAlign="start">
            <StackItem size="fill">
              <Text weight="semibold">{strategyName(s.title)}</Text>
            </StackItem>
            {s.score && (
              <StackItem style={{flexShrink: 0}}>
                <Token
                  label={`${s.score.passed} of ${s.score.out_of}`}
                  size="sm"
                  color={s.score.passed === s.score.out_of ? 'green' : s.score.passed >= s.score.out_of - 1 ? 'purple' : 'orange'}
                />
              </StackItem>
            )}
          </HStack>
          <Grid columns={3} gap={2}>
            <Figure label="Yearly" value={pctOf(s.score?.strategy.annual_return)} />
            <Figure label="Worst fall" value={pctOf(s.score?.strategy.max_drawdown)} />
            <Figure label={`${lakh(s.score?.starting_capital ?? null)} became`} value={inr(s.score?.final_capital)} />
          </Grid>
        </VStack>
      ))}
    </VStack>
  );
}

const lakh = (n: number | null) => (n != null && n % 100_000 === 0 ? `₹${count(n / 100_000)} lakh` : inr(n));
const s0 = (rows: StrategyDetail[]) => rows.find(r => r.score)?.score?.starting_capital ?? null;

// ── the agent ───────────────────────────────────────────────────────────────

function plainWords(text: string | null): string | null {
  if (!text) return null;
  const match = text.match(/## In plain words\s+([\s\S]*?)(?:\n## |$)/);
  if (!match) return null;
  // The first two sentences; the whole note is on the Agent page.
  // A sentence ends at . ! or ? followed by a space and a capital, so "0.0" and "(0.0)." stay inside one.
  const sentences = match[1].trim().split(/(?<=[.!?])\s+(?=[A-Z])/);
  return sentences.slice(0, 2).join(' ');
}

function AgentCard({overview}: {overview: OverviewData}) {
  const note = useLoad(() => get<AgentNote>('/api/agent/note'));
  const [question, setQuestion] = useState('');
  const [answer, setAnswer] = useState<{state: 'idle' | 'asking' | 'done' | 'failed'; text?: string}>({state: 'idle'});
  const waiting = overview.reviews_waiting.reduce((n, r) => n + r.orders, 0);

  const ask = async () => {
    const message = question.trim();
    if (!message || answer.state === 'asking') return;
    setAnswer({state: 'asking'});
    try {
      const r = await post<{reply: string}>('/api/agent/chat', {message});
      setAnswer({state: 'done', text: r.reply});
      setQuestion('');
    } catch (e) {
      setAnswer({state: 'failed', text: e instanceof Error ? e.message : String(e)});
    }
  };

  return (
    <Card padding={6} height="100%">
      <VStack gap={4} height="100%">
        <Heading level={2}>Agent</Heading>
        {note.state === 'loading' && <Skeleton height={96} />}
        {note.state === 'error' && <Text color="secondary">The daily note did not load: {note.error}</Text>}
        {note.state === 'ready' && (
          <StackItem style={{flexShrink: 0}}>
          <Card variant="muted" padding={3}>
            <VStack gap={1}>
              <Text type="supporting" color="secondary">Daily note, {date(note.data.day)}</Text>
              <Text display="block">{plainWords(note.data.text) ?? 'No note has been written yet.'}</Text>
            </VStack>
          </Card>
          </StackItem>
        )}
        <StackItem style={{flexShrink: 0}}>
        <Card variant="pink" padding={4}>
          <VStack gap={2}>
            <Text weight="semibold">
              {waiting > 0 ? `${waiting} orders wait for you` : `Needs you on ${dayMonth(overview.next_review)}`}
            </Text>
            <Text type="supporting" color="secondary">
              {waiting > 0
                ? 'Approve or reject each account’s list before the next open.'
                : 'On review day, check each account’s proposed buys before they fill at the next open.'}
            </Text>
            <HStack>
              <Button label="Review list" variant="primary" size="lg" href="#/reviews" />
            </HStack>
          </VStack>
        </Card>
        </StackItem>
        <StackItem size="fill">
          <VStack gap={2} height="100%" vAlign="end">
            {answer.state === 'done' && <Text>{answer.text}</Text>}
            {answer.state === 'failed' && <Text color="secondary">The agent could not answer: {answer.text}</Text>}
            <TextInput
              label="Ask the agent"
              value={question}
              onChange={setQuestion}
              onEnter={ask}
              placeholder="Why is the mix still in cash?"
              isLoading={answer.state === 'asking'}
              enterKeyHint="send"
              size="lg"
            />
          </VStack>
        </StackItem>
      </VStack>
    </Card>
  );
}

// ── loading ─────────────────────────────────────────────────────────────────

function OverviewSkeleton() {
  return (
    <VStack gap={6} aria-busy="true">
      <Skeleton height={176} radius={4} />
      <Grid columns={{minWidth: 280, max: 3}} gap={4}>
        <Skeleton height={208} radius={4} index={1} />
        <Skeleton height={208} radius={4} index={2} />
        <Skeleton height={208} radius={4} index={3} />
      </Grid>
      <Skeleton height={320} radius={4} index={4} />
    </VStack>
  );
}
