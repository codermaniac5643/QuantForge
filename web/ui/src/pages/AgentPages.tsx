// The agent (its daily note, a conversation, the requests it is waiting on,
// what it spent today), the audit log, and the system's state.
// The agent reads and asks; it never places orders, edits rules or approves
// its own requests. Audit rows are read only here.
import {useMemo, useState} from 'react';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Grid} from '@astryxdesign/core/Grid';
import {HStack} from '@astryxdesign/core/HStack';
import {Markdown} from '@astryxdesign/core/Markdown';
import {proportional} from '@astryxdesign/core/Table';
import {Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {VStack} from '@astryxdesign/core/VStack';
import {get, post, type AgentNote, type Approval, type Audit as AuditData, type ChatTurn, type Spend, type SystemFull} from '../api';
import {ago, date, when} from '../format';
import {Await, Empty, Mono, Note, PageHead, Panel, Stat, StateToken, Stats, useAsk, DataTable} from '../ui';
import {AgentRequests} from './Trading';

const money = (n: number, digits = 3) => `$${n.toFixed(digits)}`;

// ── agent ───────────────────────────────────────────────────────────────────

export function Agent() {
  return (
    <Await
      load={async () => {
        const [note, approvals, spend] = await Promise.all([
          get<AgentNote>('/api/agent/note'),
          get<Approval[]>('/api/agent/approvals').catch(() => [] as Approval[]),
          get<Spend>('/api/agent/spend').catch(() => null),
        ]);
        return {note, approvals, spend};
      }}
    >
      {(d, reload) => <AgentView {...d} reload={reload} />}
    </Await>
  );
}

type Line = {me: boolean; text: string; turn?: ChatTurn; failed?: boolean};

function AgentView({note, approvals, spend, reload}: {note: AgentNote; approvals: Approval[]; spend: Spend | null; reload: () => void}) {
  const [dialog, ask] = useAsk();
  const [lines, setLines] = useState<Line[]>([]);
  const [question, setQuestion] = useState('');
  const [busy, setBusy] = useState(false);

  const send = async () => {
    const message = question.trim();
    if (!message || busy) return;
    setBusy(true);
    setQuestion('');
    setLines(l => [...l, {me: true, text: message}]);
    try {
      const turn = await post<ChatTurn>('/api/agent/chat', {message});
      setLines(l => [...l, {me: false, text: turn.reply, turn}]);
      if (turn.calls.some(c => c.approval_id)) reload();
    } catch (e) {
      setLines(l => [...l, {me: false, text: e instanceof Error ? e.message : String(e), failed: true}]);
    }
    setBusy(false);
  };

  return (
    <VStack gap={6}>
      {dialog}
      <PageHead
        title="Agent"
        sub="It reads the accounts, writes a daily note and answers questions. Every action it takes is checked against its policy and written to the audit log. It cannot place orders, change rules or approve its own requests."
      />
      {spend && (
        <Stats>
          <Stat label="Model" value={<Mono>{spend.model}</Mono>} note={spend.enabled ? 'on' : 'off'} />
          <Stat label="Spent today" value={money(spend.spent_usd)} note={`of ${money(spend.limit_usd, 2)}`} />
          <Stat label="Left today" value={money(spend.remaining_usd)} />
          <Stat label="Calls today" value={spend.calls} />
        </Stats>
      )}
      <Grid columns={{minWidth: 380, max: 2}} gap={4}>
        <Panel title="Daily note" sub={note.day ? date(note.day) : undefined}>
          {note.text ? <Markdown headingLevelStart={3} contentWidth="100%">{note.text}</Markdown> : <Empty title="No note yet" description="The agent writes one after each daily update." />}
        </Panel>
        <Panel title="Ask the agent" sub="Answers come from the accounts and the audit log. A question costs a model call.">
          <VStack gap={3}>
            {lines.length === 0 && <Note>Try: why is the account in cash? What fills on the next review?</Note>}
            {lines.map((l, i) => (
              <Card key={i} variant={l.me ? 'muted' : 'default'} padding={3}>
                <VStack gap={1}>
                  <Text type="supporting" color="secondary">{l.me ? 'You' : l.failed ? 'Could not answer' : 'Agent'}</Text>
                  <Text display="block">{l.text}</Text>
                  {l.turn?.calls.length ? (
                    <Note>{l.turn.calls.map(c => `${c.decision}, ${c.outcome}`).join('; ')}</Note>
                  ) : null}
                </VStack>
              </Card>
            ))}
            <TextInput
              label="Message"
              value={question}
              onChange={setQuestion}
              onEnter={send}
              placeholder="What changed since yesterday?"
              isLoading={busy}
              enterKeyHint="send"
              size="lg"
            />
          </VStack>
        </Panel>
      </Grid>
      <AgentRequests approvals={approvals} ask={ask} reload={reload} />
    </VStack>
  );
}

// ── audit log ───────────────────────────────────────────────────────────────

const POLICY_COLOR = {allow: 'green', deny: 'red'} as const;

export function Audit() {
  return (
    <Await load={() => get<AuditData>('/api/audit?limit=500')}>
      {data => <AuditView data={data} />}
    </Await>
  );
}

function AuditView({data}: {data: AuditData}) {
  const [query, setQuery] = useState('');
  const q = query.trim().toLowerCase();
  const hit = (row: object) => !q || Object.values(row).some(v => String(v ?? '').toLowerCase().includes(q));
  const agent = useMemo(() => data.agent.filter(hit).map((r, i) => ({...r, key: `${r.at}-${i}`})), [data, q]);
  const signIn = useMemo(() => data.sign_in.filter(hit).map((r, i) => ({...r, key: `${r.at}-${i}`})), [data, q]);

  return (
    <VStack gap={6}>
      <PageHead title="Audit log" sub="Every agent action, every owner decision and every sign-in. Rows are never changed or deleted." />
      <TextInput label="Filter" value={query} onChange={setQuery} placeholder="Tool, account, person or outcome" type="search" />
      <Panel title="Agent and owner actions" sub={`${agent.length} of the newest ${data.agent.length}`}>
        <DataTable
          data={agent}
          idKey="key"
          density="compact"
          columns={[
            {key: 'at', header: 'When', renderCell: r => <Mono>{when(r.at)}</Mono>},
            {key: 'actor', header: 'Who', renderCell: r => <Text>{r.actor} ({r.role})</Text>},
            {key: 'tool', header: 'Tool', renderCell: r => <Mono>{r.tool}</Mono>},
            {key: 'account', header: 'Account', renderCell: r => <Text>{r.account ?? '—'}</Text>},
            {key: 'decision', header: 'Policy', renderCell: r => <StateToken label={r.decision} color={POLICY_COLOR[r.decision as keyof typeof POLICY_COLOR] ?? 'orange'} />},
            {key: 'outcome', header: 'Outcome', renderCell: r => <Text>{r.outcome}</Text>},
            {key: 'reason', header: 'Reason', width: proportional(2, {minWidth: 200}), renderCell: r => <Note>{r.reason}</Note>},
          ]}
          emptyState={<Empty title={q ? 'No matching rows' : 'No agent actions yet'} />}
        />
      </Panel>
      <Panel title="Sign-in events" sub={`${signIn.length} of the newest ${data.sign_in.length}`}>
        <DataTable
          data={signIn}
          idKey="key"
          density="compact"
          columns={[
            {key: 'at', header: 'When', renderCell: r => <Mono>{when(r.at)}</Mono>},
            {key: 'username', header: 'User', renderCell: r => <Text>{r.username}</Text>},
            {key: 'event', header: 'Event', renderCell: r => <StateToken label={r.event} color={/fail|lock|refused/.test(r.event) ? 'red' : undefined} />},
            {key: 'detail', header: 'Detail', width: proportional(2, {minWidth: 200}), renderCell: r => <Note>{r.detail ?? ''}</Note>},
          ]}
          emptyState={<Empty title={q ? 'No matching rows' : 'No sign-ins recorded'} />}
        />
      </Panel>
    </VStack>
  );
}

// ── system ──────────────────────────────────────────────────────────────────

async function connectUpstox() {
  const {url} = await post<{url: string}>('/api/prices/login', {});
  window.location.assign(url);
}

export function System() {
  return (
    <Await
      load={async () => {
        const [s, spend] = await Promise.all([get<SystemFull>('/api/system'), get<Spend>('/api/agent/spend').catch(() => null)]);
        return {s, spend};
      }}
    >
      {({s, spend}) => {
        const tokenHours = s.upstox_token_saved_at ? (Date.now() - new Date(s.upstox_token_saved_at).getTime()) / 3.6e6 : null;
        return (
          <VStack gap={6}>
            <PageHead title="System" sub={`Today on this server: ${date(s.today)}.`} />
            {tokenHours == null || tokenHours > 20 ? (
              <Banner
                status="warning"
                title={tokenHours == null ? 'No Upstox sign-in saved' : 'The Upstox sign-in is probably out of date'}
                description={s.upstox_web_login
                  ? 'Upstox tokens end every morning. Connect again to start the live prices.'
                  : 'Upstox tokens end every morning. Run quantforge prices login.'}
                endContent={s.upstox_web_login ? <Button label="Connect Upstox" onClick={connectUpstox} /> : undefined}
              />
            ) : null}
            <Stats>
              <Stat label="Daily prices through" value={date(s.prices_through)} />
              <Stat label="Chart data through" value={date(s.charts_through)} />
              <Stat label="Newest live price" value={s.live_newest ? ago(s.live_newest) : 'none'} note={`${s.live_prices} shares`} />
              <Stat label="Upstox sign-in saved" value={s.upstox_token_saved_at ? when(s.upstox_token_saved_at) : 'none'} />
            </Stats>
            <Grid columns={{minWidth: 320, max: 2}} gap={4}>
              <Panel title="Agent model">
                {spend ? (
                  <VStack gap={1}>
                    <HStack gap={2} vAlign="center">
                      <Mono>{spend.model}</Mono>
                      <StateToken label={spend.enabled ? 'on' : 'off'} color={spend.enabled ? 'green' : undefined} />
                    </HStack>
                    <Text>{money(spend.spent_usd, 4)} spent today of {money(spend.limit_usd, 2)}, {spend.calls} calls.</Text>
                  </VStack>
                ) : (
                  <Note>Spend is not available.</Note>
                )}
              </Panel>
              <Panel title="Trading calendar" sub="Weekday holidays in the next 60 days.">
                {s.calendar == null ? (
                  <Note>No calendar loaded.</Note>
                ) : s.calendar.next_holidays.length ? (
                  <VStack gap={1}>{s.calendar.next_holidays.map(d => <Text key={d}>{date(d)}</Text>)}</VStack>
                ) : (
                  <Note>None.</Note>
                )}
              </Panel>
            </Grid>
            <Panel title="Keeping it current">
              {s.scheduler ? (
                <VStack gap={2}>
                  <Text>The server does this itself, so no terminal is needed.</Text>
                  <Text>Daily prices and accounts: {s.scheduler.update_done ? 'done today' : `not done yet today (${s.scheduler.update_attempts} tries)`}.</Text>
                  <Text>
                    Live prices: {s.scheduler.feed_running ? 'running' : s.scheduler.feed_waiting_for_login ? 'waiting for you to connect Upstox' : 'not running now'}.
                  </Text>
                </VStack>
              ) : (
                <VStack gap={2}>
                  <Text>Sign in to Upstox each morning: <Mono>quantforge prices login</Mono></Text>
                  <Text>Add the day's prices and run the accounts: <Mono>quantforge backtest paper update</Mono></Text>
                </VStack>
              )}
            </Panel>
          </VStack>
        );
      }}
    </Await>
  );
}
