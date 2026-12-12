// Research: bring a paper in (PDF upload or arXiv), the library, one paper's
// journey from imported to approved, a spec's review sheet and decision, the
// pipeline board, and the jobs the server runs for these steps.
import {useEffect, useState} from 'react';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {CheckboxInput} from '@astryxdesign/core/CheckboxInput';
import {FileInput} from '@astryxdesign/core/FileInput';
import {Grid} from '@astryxdesign/core/Grid';
import {Heading} from '@astryxdesign/core/Heading';
import {HStack} from '@astryxdesign/core/HStack';
import {Link} from '@astryxdesign/core/Link';
import {Markdown} from '@astryxdesign/core/Markdown';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {Selector} from '@astryxdesign/core/Selector';
import {Stack, StackItem} from '@astryxdesign/core/Stack';
import {Token} from '@astryxdesign/core/Token';
import {pixel, proportional, type TableColumn} from '@astryxdesign/core/Table';
import {Text} from '@astryxdesign/core/Text';
import {TextArea} from '@astryxdesign/core/TextArea';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useToast} from '@astryxdesign/core/Toast';
import {VStack} from '@astryxdesign/core/VStack';
import {
  get,
  post,
  postFile,
  type Backtest,
  type Contract,
  type Job,
  type Overview,
  type PaperDetail,
  type PaperItem,
  type Spec,
} from '../api';
import {date, inr, pct, short, when} from '../format';
import {go, href, setQuery, type Route} from '../router';
import {Await, Empty, Mono, Note, PageHead, Panel, useNarrow, Signed, StateToken, Stat, Stats, useAsk, DataTable} from '../ui';

const JOURNEY = ['imported', 'downloaded', 'processed', 'extracted', 'under review', 'approved'];
const MAX_PDF = 50 * 1024 * 1024;

const sourceOf = (p: PaperItem) => (p.arxiv_id ? `arXiv ${p.arxiv_id}` : p.sources?.[0]?.source_name?.replace(/_/g, ' ') ?? '—');

// ── import ──────────────────────────────────────────────────────────────────

export function ImportPaper() {
  const toast = useToast();
  const [arxiv, setArxiv] = useState('');
  const [arxivBusy, setArxivBusy] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [abstract, setAbstract] = useState('');
  const [link, setLink] = useState('');
  const [busy, setBusy] = useState(false);
  const [agreed, setAgreed] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const narrow = useNarrow();

  const importArxiv = async () => {
    if (!arxiv.trim()) return;
    setArxivBusy(true);
    try {
      const job = await post<Job>('/api/papers/arxiv', {arxiv_id: arxiv.trim()});
      toast({body: `Started: ${job.label}. The PDF downloads next.`});
      setArxiv('');
      go('jobs');
    } catch (e) {
      toast({body: e instanceof Error ? e.message : String(e), type: 'error'});
    } finally {
      setArxivBusy(false);
    }
  };

  const upload = async () => {
    setProblem(null);
    if (!file) return setProblem('Choose a PDF first.');
    if (file.size > MAX_PDF) return setProblem('The PDF is larger than 50 MB.');
    if (title.trim().length < 3) return setProblem('Give the title as printed on the paper.');
    if (!agreed) return setProblem('Confirm you may use this paper and agree to how it is processed.');
    const q = new URLSearchParams({title: title.trim(), abstract: abstract.trim(), source: 'user_supplied'});
    if (link.trim()) q.set('source_url', link.trim());
    setBusy(true);
    try {
      const job = await postFile<Job>(`/api/papers/upload?${q}`, file);
      toast({body: `Started: ${job.label}. It is split into sections next.`});
      go('jobs');
    } catch (e) {
      setProblem(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <VStack gap={6}>
      <PageHead
        title="Import a paper"
        sub="Bring in a research paper. QuantForge reads it, splits it into sections and, when you ask, extracts the trading rules it states."
      />
      <Stack direction={narrow ? 'vertical' : 'horizontal'} gap={4} vAlign="start" style={narrow ? {flexDirection: 'column-reverse'} : undefined}>
        <StackItem size="fill">
          <VStack gap={4}>
          <Panel title="Upload a PDF" sub="Up to 50 MB. Importing and reading are free.">
            <VStack gap={3}>
              <FileInput label="PDF" value={file} onChange={f => setFile(Array.isArray(f) ? f[0] ?? null : f)} accept="application/pdf,.pdf" mode="dropzone" maxSize={MAX_PDF} placeholder="Drop a PDF here or choose one" />
              <TextInput label="Title" value={title} onChange={setTitle} placeholder="As printed on the paper" isRequired />
              <TextArea label="Abstract" value={abstract} onChange={setAbstract} rows={3} isOptional description="Helps the screener decide whether the paper holds a strategy." />
              <TextInput label="Link" type="url" value={link} onChange={setLink} placeholder="https://" isOptional />
              <CheckboxInput
                label="I may use this paper, and I agree that its text is sent to the model provider to extract rules."
                value={agreed}
                onChange={setAgreed}
                description="See the privacy policy under Legal."
              />
              {problem && <Banner status="error" title={problem} />}
              <HStack>
                <Button label="Upload and read" variant="primary" size="lg" isLoading={busy} onClick={upload} />
              </HStack>
            </VStack>
          </Panel>
          <Panel title="From arXiv" sub="Adds the paper and downloads its PDF. A paper already in the library is not added twice.">
            <VStack gap={3}>
              <TextInput label="arXiv id or link" value={arxiv} onChange={setArxiv} placeholder="2412.14361" onEnter={importArxiv} />
              <HStack>
                <Button label="Import" variant="secondary" size="lg" isLoading={arxivBusy} onClick={importArxiv} />
              </HStack>
            </VStack>
          </Panel>
          </VStack>
        </StackItem>
        <StackItem style={narrow ? undefined : {width: '22rem', flexShrink: 0, position: 'sticky', top: 'calc(var(--spacing-12) + var(--spacing-8))'}}>
          <Panel title="What happens next" sub="From PDF to rules you can backtest.">
            <VStack gap={4}>
              {[
                ['Read', 'The PDF is split into sections. Free.'],
                ['Screen', 'A cheap model call checks the abstract for a strategy.'],
                ['Extract', 'Paid model calls pull out only the rules the paper states. You confirm first.'],
                ['Review', 'You compare the rules with the PDF, then approve or reject.'],
              ].map(([name, what], i) => (
                <HStack key={name} gap={3} vAlign="start">
                  <Token label={String(i + 1)} size="sm" color="purple" />
                  <VStack gap={0.5}>
                    <Text weight="semibold">{name}</Text>
                    <Text type="supporting" color="secondary">{what}</Text>
                  </VStack>
                </HStack>
              ))}
            </VStack>
          </Panel>
        </StackItem>
      </Stack>
    </VStack>
  );
}

// ── the library ─────────────────────────────────────────────────────────────

const STEPS = ['all', 'imported', 'downloaded', 'processed', 'extracted', 'under review', 'approved', 'rejected'];

export function Papers({route}: {route: Route}) {
  const step = route.query.get('step') ?? 'all';
  return (
    <Await load={() => get<PaperItem[]>('/api/papers')}>
      {papers => {
        const shown = papers.filter(p => step === 'all' || p.step === step);
        const columns: TableColumn<PaperItem>[] = [
          {key: 'title', header: 'Title', width: proportional(3, {minWidth: 220}), renderCell: p => <Link href={href(`papers/${p.id}`)}>{p.title}</Link>},
          {key: 'source', header: 'Source', renderCell: p => <Text color="secondary">{sourceOf(p)}</Text>},
          {
            key: 'step',
            header: 'Step',
            renderCell: p => (
              <HStack gap={1} wrap="wrap">
                <StateToken label={p.step} />
                {p.job && <StateToken label={p.job.state} />}
              </HStack>
            ),
          },
          {key: 'specs', header: 'Specs', align: 'end', renderCell: p => <Text hasTabularNumbers>{p.specs.length}</Text>},
          {key: 'updated', header: 'Updated', align: 'end', renderCell: p => <Text hasTabularNumbers>{date(p.updated_at)}</Text>},
        ];
        return (
          <VStack gap={6}>
            <PageHead
              title="Papers"
              sub={`${papers.length} in the library`}
              actions={<Button label="Import a paper" variant="primary" href={href('papers/import')} />}
            />
            <Panel
              title="Library"
              end={
                <Selector
                  label="Step"
                  value={step}
                  onChange={v => setQuery({step: v && v !== 'all' ? v : undefined})}
                  options={STEPS.map(s => ({value: s, label: s === 'all' ? 'Every step' : s}))}
                  width={200}
                  size="sm"
                />
              }
            >
              <DataTable
                data={shown}
                columns={columns}
                idKey="id"
                hasHover
                emptyState={
                  <Empty
                    title={papers.length ? 'No paper is at this step' : 'The library is empty'}
                    description={papers.length ? 'Pick another step.' : 'Import a paper to start.'}
                    action={papers.length ? undefined : <Button label="Import a paper" variant="primary" href={href('papers/import')} />}
                  />
                }
              />
            </Panel>
          </VStack>
        );
      }}
    </Await>
  );
}

// ── one paper ───────────────────────────────────────────────────────────────

export function Paper({id}: {id: string}) {
  return (
    <Await load={() => get<PaperDetail>(`/api/papers/${id}`)} deps={[id]}>
      {(p, reload) => <PaperView p={p} reload={reload} />}
    </Await>
  );
}

function PaperView({p, reload}: {p: PaperDetail; reload: () => void}) {
  const toast = useToast();
  const [dialog, ask] = useAsk();
  const running = p.jobs.find(j => j.state === 'queued' || j.state === 'running');
  const at = JOURNEY.indexOf(p.step);

  useEffect(() => {
    if (!running) return;
    const timer = setInterval(reload, 4000);
    return () => clearInterval(timer);
  }, [running, reload]);

  const act = async (path: string, body: unknown, message: string) => {
    try {
      await post(path, body);
      toast({body: message});
      setTimeout(reload, 600);
    } catch (e) {
      toast({body: e instanceof Error ? e.message : String(e), type: 'error'});
    }
  };

  const extract = async () => {
    const ok = await ask({
      title: 'Start a paid extraction?',
      body: (
        <VStack gap={2}>
          <Text>It runs the screener, then the routing, extraction and validation model calls, then the deterministic guards.</Text>
          <Text weight="semibold">Cost: {p.extraction_cost}.</Text>
          <Text color="secondary">It counts against the extraction budget. If the budget is used up, it stops and does not retry.</Text>
          {p.specs.length > 0 && <Banner status="warning" title={`This paper already has ${p.specs.length} spec(s). A new run makes another version.`} />}
        </VStack>
      ),
      check: 'I understand this run costs money.',
      confirm: 'Extract (paid)',
    });
    if (ok) act(`/api/papers/${p.id}/extract`, {confirm_paid: true}, 'Extraction started.');
  };

  const authors = (p.authors || []).map(a => (typeof a === 'string' ? a : a.name)).slice(0, 6).join(', ');

  return (
    <VStack gap={6}>
      {dialog}
      <PageHead
        title={p.title}
        sub={[p.arxiv_id ? `arXiv ${p.arxiv_id}` : sourceOf(p), p.doi, authors].filter(Boolean).join(', ')}
        tokens={<StateToken label={p.step} />}
      />
      <Panel title="Where it is">
        <VStack gap={3}>
          <ProgressBar
            label="Steps done"
            value={Math.max(0, at) + 1}
            max={JOURNEY.length}
            variant={p.step === 'rejected' ? 'error' : 'accent'}
            hasValueLabel
            formatValueLabel={(v, m) => `${v} of ${m}`}
          />
          <HStack gap={2} wrap="wrap">
            {JOURNEY.map((s, i) => (
              <Text key={s} type="supporting" weight={i === at ? 'semibold' : 'normal'} color={i <= at ? 'primary' : 'secondary'}>
                {i + 1}. {s}
              </Text>
            ))}
          </HStack>
          {running && <Banner status="info" title={`Running: ${running.label}`} description="This page refreshes on its own until it ends." />}
          <HStack gap={2} wrap="wrap">
            {!p.has_pdf && p.arxiv_id && (
              <Button label="Download the PDF" isDisabled={Boolean(running)} onClick={() => act(`/api/papers/${p.id}/acquire`, {}, 'Downloading the PDF.')} />
            )}
            {p.has_pdf && p.state !== 'processed' && (
              <Button label="Read the PDF" isDisabled={Boolean(running)} onClick={() => act(`/api/papers/${p.id}/process`, {}, 'Splitting the PDF into sections.')} />
            )}
            {p.state === 'processed' && (
              <Button label={p.specs.length ? 'Extract again (paid)' : 'Extract the strategy (paid)'} variant="primary" isDisabled={Boolean(running)} onClick={extract} />
            )}
          </HStack>
          <Note>Importing, downloading and reading are free. Extraction makes paid model calls and asks first.</Note>
        </VStack>
      </Panel>
      <Panel title="Specs" sub="Each extraction makes a version. Open one to review it against the PDF.">
        <DataTable
          data={p.specs}
          idKey="id"
          columns={[
            {key: 'version', header: 'Version', renderCell: s => <Link href={href(`specs/${s.id}`)}>v{s.version}, {s.variant}</Link>},
            {key: 'status', header: 'Status', renderCell: s => <StateToken label={s.status} />},
            {key: 'completeness', header: 'Completeness', renderCell: s => <Text color="secondary">{(s.completeness ?? '—').replace(/_/g, ' ')}</Text>},
            {key: 'reviewed', header: 'Reviewed by', renderCell: s => <Text color="secondary">{s.reviewed_by ?? '—'}</Text>},
            {key: 'made', header: 'Made', align: 'end', renderCell: s => <Text hasTabularNumbers>{date(s.created_at)}</Text>},
          ]}
          emptyState={<Empty title="No spec yet" description="Read the PDF, then extract the strategy." />}
        />
      </Panel>
      {p.abstract && (
        <Panel title="Abstract">
          <Text>{p.abstract}</Text>
        </Panel>
      )}
      {p.jobs.length > 0 && (
        <Panel title="Jobs for this paper">
          <JobList jobs={p.jobs} />
        </Panel>
      )}
    </VStack>
  );
}

// ── a spec ──────────────────────────────────────────────────────────────────

export function SpecPage({id}: {id: string}) {
  return (
    <Await load={() => get<Spec>(`/api/specs/${id}`)} deps={[id]}>
      {(s, reload) => <SpecView s={s} id={id} reload={reload} />}
    </Await>
  );
}

function SpecView({s, id, reload}: {s: Spec; id: string; reload: () => void}) {
  const toast = useToast();
  const [dialog, ask] = useAsk();
  const decidable = s.status === 'draft' || s.status === 'under_review';
  const passed = s.checklist.filter(c => c.passed).length;

  const approve = async () => {
    const ok = await ask({
      title: 'Approve this spec?',
      body: <Text>Approval lets this spec become a backtest contract.</Text>,
      check: 'I compared every listed formula with the PDF.',
      confirm: 'Approve',
    });
    if (!ok) return;
    try {
      await post(`/api/specs/${id}/approve`, {formulas_checked: true});
      toast({body: 'Spec approved.'});
      reload();
    } catch (e) {
      toast({body: e instanceof Error ? e.message : String(e), type: 'error'});
    }
  };

  const reject = async () => {
    const notes = await ask({title: 'Reject this spec?', field: 'What needs correcting', confirm: 'Reject', danger: true});
    if (typeof notes !== 'string') return;
    try {
      await post(`/api/specs/${id}/reject`, {notes});
      toast({body: 'Spec rejected.'});
      reload();
    } catch (e) {
      toast({body: e instanceof Error ? e.message : String(e), type: 'error'});
    }
  };

  return (
    <VStack gap={6}>
      {dialog}
      <PageHead
        title={`Spec v${s.version}, ${s.variant}`}
        sub={<Link href={href(`papers/${s.paper_id}`)}>Open the paper</Link>}
        tokens={<StateToken label={s.status} />}
        actions={
          decidable && (
            <>
              <Button label="Reject" variant="destructive" onClick={reject} />
              <Button label="Approve" variant="primary" onClick={approve} />
            </>
          )
        }
      />
      {s.load_error && <Banner status="error" title="The spec file could not be read" description={s.load_error} />}
      {decidable && <Banner status="info" title="Compare every formula and parameter with the PDF pages the sheet cites before approving." />}
      <Panel title="Checklist" sub={`${passed} of ${s.checklist.length} checks pass`}>
        <DataTable
          data={s.checklist}
          idKey="number"
          columns={[
            {key: 'number', header: 'Check', width: pixel(72), renderCell: c => <Text hasTabularNumbers>{c.number}</Text>},
            {key: 'description', header: 'What it checks', width: proportional(3), renderCell: c => <Text>{c.description}</Text>},
            {key: 'passed', header: 'Result', renderCell: c => <StateToken label={c.passed ? 'pass' : 'fail'} />},
            {key: 'detail', header: 'Detail', width: proportional(2, {minWidth: 200}), renderCell: c => <Text color="secondary">{c.detail}</Text>},
          ]}
        />
      </Panel>
      <Panel title="Review sheet" sub="The rules, formulas, evidence and flags, with the page each came from.">
        <Markdown headingLevelStart={3} contentWidth="100%">{s.sheet}</Markdown>
      </Panel>
    </VStack>
  );
}

// ── jobs ────────────────────────────────────────────────────────────────────

export function JobList({jobs}: {jobs: Job[]}) {
  const [openId, setOpenId] = useState<string | null>(jobs[0]?.id ?? null);
  return (
    <VStack gap={2}>
      {jobs.map(j => (
        <Card key={j.id} variant="muted" padding={3}>
          <VStack gap={2}>
            <HStack gap={2} wrap="wrap" hAlign="between" vAlign="center">
              <HStack gap={2} vAlign="center" wrap="wrap">
                <StateToken label={j.state} />
                <Text weight="semibold">{j.label}</Text>
                <Text type="supporting" color="secondary">{when(j.started_at ?? j.created_at)}, by {j.by}</Text>
              </HStack>
              <Button
                label={openId === j.id ? 'Hide output' : 'Show output'}
                variant="ghost"
                size="sm"
                onClick={() => setOpenId(openId === j.id ? null : j.id)}
              />
            </HStack>
            {openId === j.id && (
              <Mono>
                <Text type="code" display="block" style={{whiteSpace: 'pre-wrap', overflowWrap: 'anywhere'}}>
                  {j.output || 'No output yet.'}
                </Text>
              </Mono>
            )}
          </VStack>
        </Card>
      ))}
    </VStack>
  );
}

export function Jobs() {
  const [tick, setTick] = useState(0);
  return (
    <Await load={() => get<Job[]>('/api/jobs')} deps={[tick]} skeleton={160}>
      {jobs => {
        const live = jobs.some(j => j.state === 'queued' || j.state === 'running');
        return (
          <VStack gap={6}>
            <Poll when={live} every={3000} onTick={() => setTick(t => t + 1)} />
            <PageHead
              title="Jobs"
              sub="Imports, downloads, reading and extractions run on the server one at a time. Their output shows here."
            />
            <Panel title={live ? 'Running now' : 'Recent jobs'}>
              {jobs.length ? (
                <JobList jobs={[...jobs].reverse()} />
              ) : (
                <Empty
                  title="No jobs since the server started"
                  description="Import a paper to start one."
                  action={<Button label="Import a paper" variant="primary" href={href('papers/import')} />}
                />
              )}
            </Panel>
          </VStack>
        );
      }}
    </Await>
  );
}

function Poll({when: active, every, onTick}: {when: boolean; every: number; onTick: () => void}) {
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(onTick, every);
    return () => clearInterval(timer);
  }, [active, every, onTick]);
  return null;
}

// ── the pipeline board ──────────────────────────────────────────────────────

type Board = {papers: PaperItem[]; contracts: Contract[]; runs: Backtest[]; overview: Overview};

export function Pipeline() {
  return (
    <Await
      load={async (): Promise<Board> => {
        const [papers, contracts, runs, overview] = await Promise.all([
          get<PaperItem[]>('/api/papers'),
          get<Contract[]>('/api/contracts'),
          get<Backtest[]>('/api/backtests'),
          get<Overview>('/api/overview'),
        ]);
        return {papers, contracts, runs, overview};
      }}
    >
      {({papers, contracts, runs, overview}) => {
        const withSpecs = papers.filter(p => p.specs.length);
        const waiting = overview.reviews_waiting.reduce((n, r) => n + r.orders, 0);
        const toReview = papers.filter(p => p.step === 'under review' || p.step === 'extracted');
        return (
          <VStack gap={6}>
            <PageHead
              title="Pipeline"
              sub={`From paper to spec to contract to backtest to paper trading. Prices recorded through ${date(overview.data_through)}.`}
            />
            <Stats>
              <Stat label="Papers" value={String(papers.length)} note={`${withSpecs.length} with a spec`} />
              <Stat label="Specs to review" value={String(toReview.length)} />
              <Stat label="Contracts" value={String(contracts.length)} />
              <Stat label="Backtest runs" value={String(runs.length)} />
              <Stat label="Orders waiting for you" value={String(waiting)} />
            </Stats>
            <Grid columns={{minWidth: 250, max: 4}} gap={4}>
              <Column title="Paper to spec" count={withSpecs.length}>
                {withSpecs.slice(0, 6).map(p => {
                  const spec = p.specs[p.specs.length - 1];
                  return (
                    <Tile key={p.id} to={`papers/${p.id}`} title={short(p.title, 44)}>
                      <HStack gap={1.5} vAlign="center">
                        <StateToken label={p.step} />
                        <Text type="supporting" color="secondary">spec v{spec.version}</Text>
                      </HStack>
                    </Tile>
                  );
                })}
                {papers.length > withSpecs.length && (
                  <Link href={href('papers')}>{papers.length - withSpecs.length} more papers without a spec</Link>
                )}
              </Column>
              <Column title="Contract" count={contracts.length}>
                {contracts.slice(0, 7).map(c => (
                  <Tile key={c.name} to={`contracts/${c.name}`} title={short(c.title, 44)}>
                    <Text type="supporting" color="secondary">{c.bar ?? 'daily'} bars</Text>
                  </Tile>
                ))}
              </Column>
              <Column title="Backtest" count={runs.length}>
                {runs.slice(0, 6).map(r => (
                  <Tile key={r.id} to={`backtests/${r.id}`} title={short(r.id.replace(/_[0-9a-f]{12}$/, '').replace(/_/g, ' '), 44)}>
                    <Text type="supporting" hasTabularNumbers>
                      {inr(r.starting_capital)} to <Signed value={r.final_capital - r.starting_capital}>{inr(r.final_capital)}</Signed>, {pct(r.cagr_pct)} a year
                    </Text>
                  </Tile>
                ))}
              </Column>
              <Column title="Paper trading" count={overview.accounts.length}>
                {overview.accounts.map(a => (
                  <Tile key={a.account} to={`accounts/${a.account}`} title={a.account.replace(/_/g, ' ')}>
                    <Text type="supporting" hasTabularNumbers>
                      {inr(a.value)}
                      {a.exam_day != null ? `, exam day ${a.exam_day}` : ''}
                      {a.frozen ? ', frozen' : ''}
                    </Text>
                  </Tile>
                ))}
              </Column>
            </Grid>
          </VStack>
        );
      }}
    </Await>
  );
}

function Column({title, count, children}: {title: string; count: number; children: React.ReactNode}) {
  return (
    <Card padding={4}>
      <VStack gap={3}>
        <HStack hAlign="between" vAlign="center">
          <Heading level={3}>{title}</Heading>
          <Text type="supporting" color="secondary" hasTabularNumbers>{count}</Text>
        </HStack>
        {children}
      </VStack>
    </Card>
  );
}

function Tile({to, title, children}: {to: string; title: string; children: React.ReactNode}) {
  return (
    <Card variant="muted" padding={3}>
      <VStack gap={1}>
        <Link href={href(to)}>{title}</Link>
        {children}
      </VStack>
    </Card>
  );
}
