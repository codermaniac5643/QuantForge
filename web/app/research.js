// Research: bring a paper in (PDF upload or arXiv), the library, one paper's journey from
// imported to approved, a spec's review sheet and decision, the pipeline board, and the jobs.
// Extraction costs money: it always asks first and names the cost.
'use strict';

const JOURNEY = ['imported', 'downloaded', 'processed', 'extracted', 'under review', 'approved'];
const MAX_PDF = 50 * 1024 * 1024;
const sourceOf = p => (p.arxiv_id ? `arXiv ${p.arxiv_id}` : (p.sources && p.sources[0] && p.sources[0].source_name || '—').replace(/_/g, ' '));

// ── import ──────────────────────────────────────────────────────────────────
PAGES.importPaper = view => {
  let file = null;
  const fileName = h('span', {class: 'file'});
  const picker = h('input', {type: 'file', accept: 'application/pdf,.pdf'});
  const choose = f => {
    file = f || null;
    fileName.textContent = file ? `${file.name}, ${(file.size / 1048576).toFixed(1)} MB` : '';
  };
  picker.addEventListener('change', () => choose(picker.files[0]));
  const drop = h('label', {class: 'drop'}, picker,
    h('b', {}, 'Drop a PDF here or choose one'), h('span', {}, 'Up to 50 MB'), fileName);
  ['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, () => drop.classList.remove('over')));
  drop.addEventListener('drop', e => { e.preventDefault(); choose(e.dataTransfer.files[0]); });

  const title = h('input', {class: 'input', placeholder: 'As printed on the paper', required: true});
  const abstract = h('textarea', {class: 'input', rows: '3'});
  const linkIn = h('input', {class: 'input', type: 'url', placeholder: 'https://'});
  const agreed = h('input', {type: 'checkbox'});
  const problem = h('div');
  const upload = btn('Upload and read', {kind: 'go', size: 'lg', onClick: async () => {
    problem.replaceChildren();
    const say = t => problem.replaceChildren(banner('error', t));
    if (!file) return say('Choose a PDF first.');
    if (file.size > MAX_PDF) return say('The PDF is larger than 50 MB.');
    if (title.value.trim().length < 3) return say('Give the title as printed on the paper.');
    if (!agreed.checked) return say('Confirm you may use this paper and agree to how it is processed.');
    const qs = new URLSearchParams({title: title.value.trim(), abstract: abstract.value.trim(), source: 'user_supplied'});
    if (linkIn.value.trim()) qs.set('source_url', linkIn.value.trim());
    try {
      const job = await busy(upload, () => api.postFile(`/api/papers/upload?${qs}`, file));
      toast(`Started: ${job.label}. It is split into sections next.`);
      go('jobs');
    } catch (e) { say(errText(e)); }
  }});

  const arxiv = h('input', {class: 'input', placeholder: '2412.14361'});
  const importArxiv = async () => {
    if (!arxiv.value.trim()) return;
    const job = await act('/api/papers/arxiv', {arxiv_id: arxiv.value.trim()}, j => `Started: ${j.label}. The PDF downloads next.`, fromArxiv);
    if (job) { arxiv.value = ''; go('jobs'); }
  };
  arxiv.addEventListener('keydown', e => { if (e.key === 'Enter') importArxiv(); });
  const fromArxiv = btn('Import', {size: 'lg', onClick: importArxiv});

  view.replaceChildren(
    pageHead({title: 'Import a paper', sub: 'Bring in a research paper. QuantForge reads it, splits it into sections and, when you ask, extracts the trading rules it states.'}),
    h('div', {class: 'split'},
      h('div', {class: 'stack'},
        panel({title: 'Upload a PDF', sub: 'Up to 50 MB. Importing and reading are free.'},
          drop,
          field('Title', title),
          field('Abstract', abstract, {optional: true, hint: 'Helps the screener decide whether the paper holds a strategy.'}),
          field('Link', linkIn, {optional: true}),
          h('label', {class: 'check'}, agreed, h('span', {}, 'I may use this paper, and I agree that its text is sent to the model provider to extract rules. ',
            h('a', {class: 'link', href: '#/legal/privacy'}, 'Privacy policy'))),
          problem,
          h('div', {class: 'row'}, upload)),
        panel({title: 'From arXiv', sub: 'Adds the paper and downloads its PDF. A paper already in the library is not added twice.'},
          field('arXiv id or link', arxiv),
          h('div', {class: 'row'}, fromArxiv))),
      h('aside', {}, panel({title: 'What happens next', sub: 'From PDF to rules you can backtest.', soft: true},
        h('div', {class: 'how'}, [
          ['Read', 'The PDF is split into sections. Free.'],
          ['Screen', 'A cheap model call checks the abstract for a strategy.'],
          ['Extract', 'Paid model calls pull out only the rules the paper states. You confirm first.'],
          ['Review', 'You compare the rules with the PDF, then approve or reject.'],
        ].map(([name, what], i) => h('div', {}, h('span', {class: 'num'}, String(i + 1)), h('div', {}, h('b', {}, name), h('span', {}, what)))))))));
  reveal(view);
};

// ── the library ─────────────────────────────────────────────────────────────
const STEPS = ['all', 'imported', 'downloaded', 'processed', 'extracted', 'under review', 'approved', 'rejected'];

PAGES.papers = (view, route) => screen(view, () => api.get('/api/papers'), (papers, reload) => {
  const step = route.query.get('step') || 'all';
  const shown = papers.filter(p => step === 'all' || p.step === step);
  const counts = Object.fromEntries(STEPS.map(s => [s, s === 'all' ? papers.length : papers.filter(p => p.step === s).length]));
  return [
    pageHead({title: 'Papers', sub: `${papers.length} in the library`, actions: btn('Import a paper', {kind: 'go', href: '#/papers/import'})}),
    stats([
      {label: 'In the library', count: {value: papers.length}},
      {label: 'Read', count: {value: papers.filter(p => !['imported', 'downloaded'].includes(p.step)).length}},
      {label: 'With a spec', count: {value: papers.filter(p => p.specs.length).length}},
      {label: 'Approved', count: {value: counts.approved}},
    ]),
    panel({title: 'Library', end: select({label: 'Step', value: step, size: 'sm', hideLabel: true,
      options: STEPS.map(s => ({value: s, label: `${s === 'all' ? 'Every step' : s} (${counts[s]})`})),
      onChange: v => go('papers', {step: v === 'all' ? null : v})})},
      table({rows: shown,
        empty: papers.length ? empty('No paper is at this step', 'Pick another step.')
          : empty('The library is empty', 'Import a paper to start.', btn('Import a paper', {kind: 'go', href: '#/papers/import'})),
        cols: [
          {head: 'Title', wrap: true, cell: p => link(p.title, href(`papers/${p.id}`))},
          {head: 'Source', cell: p => h('span', {class: 'note'}, sourceOf(p))},
          {head: 'Step', cell: p => h('span', {class: 'row'}, tag(p.step), p.job && tag(p.job.state))},
          {head: 'Specs', end: true, cell: p => mono(String(p.specs.length))},
          {head: 'Updated', end: true, cell: p => mono(fmt.date(p.updated_at))},
          {head: '', end: true, cell: p => btn('Delete', {size: 'sm', kind: 'danger', disabled: Boolean(p.job && (p.job.state === 'queued' || p.job.state === 'running')),
            onClick: e => deletePaper(p, e.currentTarget, reload)})},
        ]})),
  ];
});

// ── a running job, drawn in place ───────────────────────────────────────────
// The page is not redrawn while a job runs (that made it blink): this block asks for the job itself and changes its own
// text and bar. When the job ends the page is drawn once, to show the result.
const mins = secs => (secs < 60 ? `${secs} s` : `${Math.floor(secs / 60)} min ${String(secs % 60).padStart(2, '0')} s`);
function liveJob(first, onEnd) {
  let job = first;
  const title = h('b'), detail = h('span'), percent = h('span', {class: 'mono'}), clock = h('span', {class: 'faint'});
  const fill = h('i'), warning = h('span', {class: 'faint'});
  const bar = h('div', {class: 'job-bar', role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': '100'}, fill);
  const box = h('div', {class: 'live-job', role: 'status'},
    h('div', {class: 'row between'}, title, percent), bar, detail, h('div', {class: 'row between'}, clock, warning),
    h('span', {class: 'faint'}, 'You can leave this page; the job keeps going. Stopping or restarting the server ends it.'));
  const draw = () => {
    const pr = job.progress;
    const started = Date.parse(job.started_at || job.created_at);
    const secs = Math.max(0, Math.round((Date.now() - started) / 1000));
    title.textContent = job.state === 'queued' ? `Waiting: ${job.label}`
      : pr ? `Step ${pr.step} of ${pr.steps}: ${pr.label}` : `Running: ${job.label}`;
    detail.textContent = job.state === 'queued' ? 'Another job is running; this one starts when it ends.'
      : (pr && pr.detail) || (pr ? '' : 'Starting.');
    bar.hidden = !pr;
    percent.textContent = pr ? `${pr.percent}%` : '';
    bar.setAttribute('aria-valuenow', String(pr ? pr.percent : 0));
    fill.style.setProperty('--p', String(pr ? pr.percent / 100 : 0));
    clock.textContent = job.state === 'queued' ? '' : `Running for ${mins(secs)}`;
    const quiet = pr ? Math.round((Date.now() - Date.parse(pr.updated_at)) / 1000) : 0;
    warning.textContent = quiet > 180
      ? `No news for ${mins(quiet)}. A long model call can take several minutes; the job stops by itself after 30 minutes.` : '';
  };
  draw();
  const tick = setInterval(draw, 1000);
  const poll = setInterval(async () => {
    try {
      job = await api.get(`/api/jobs/${q(job.id)}`);
    } catch { return; }                                  // a missed poll is fine; the next one tries again
    if (job.state !== 'queued' && job.state !== 'running') { clearInterval(poll); clearInterval(tick); onEnd(); }
    else draw();
  }, 1500);
  onLeave(() => { clearInterval(tick); clearInterval(poll); });
  return box;
}

// ── deleting ────────────────────────────────────────────────────────────────
// Both ask first, say what goes with it, and let the server refuse when something still uses it (its message is shown).
async function deletePaper(p, button, after) {
  const ok = await ask({title: 'Delete this paper?', danger: true, confirm: 'Delete the paper',
    body: h('p', {}, `"${p.title}" leaves your library with its downloaded PDF, its sections and ${p.specs.length ? `its ${p.specs.length} spec${p.specs.length === 1 ? '' : 's'}` : 'no specs'}. This cannot be undone.`)});
  if (!ok) return;
  try {
    await busy(button, () => api.del(`/api/papers/${q(p.id)}?confirm=true`));
    toast('Paper deleted.');
    after();
  } catch (e) { toast(errText(e), true); }
}
async function deleteSpec(s, button, after) {
  const ok = await ask({title: 'Delete this spec?', danger: true, confirm: 'Delete the spec',
    body: h('p', {}, `Spec v${s.version} (${variantName(s.variant)}) is deleted${s.variant === 'base' ? ', with any variants built on it' : ''}. The paper stays and you can extract again. This cannot be undone.`)});
  if (!ok) return;
  try {
    await busy(button, () => api.del(`/api/specs/${q(s.id)}?confirm=true`));
    toast('Spec deleted.');
    after();
  } catch (e) { toast(errText(e), true); }
}

// ── one paper ───────────────────────────────────────────────────────────────
PAGES.paper = (view, id) => screen(view, () => api.get(`/api/papers/${q(id)}`), (p, reload) => {
  const running = p.jobs.find(j => j.state === 'queued' || j.state === 'running');
  const at = JOURNEY.indexOf(p.step);
  const latest = p.specs[p.specs.length - 1];
  const authors = (p.authors || []).map(a => (typeof a === 'string' ? a : a.name)).slice(0, 6).join(', ');
  const doAct = (path, message) => async e => { if (await act(path, {}, message, e.currentTarget)) setTimeout(reload, 600); };

  const extract = async e => {
    const button = e.currentTarget;
    Plan.forget();
    let me, keys;
    try { [me, keys] = await Promise.all([Plan.mine(), api.get('/api/me/keys')]); } catch (err) { return toast(errText(err), true); }
    const own = keys.keys.filter(k => k.saved).map(k => k.label);
    const x = me.extractions;
    const counted = !me.is_owner && x.limit != null;
    if (counted && x.left === 0 && !own.length)
      return upgradePrompt({code: 'limit_reached', feature: 'extractions', limit: x.limit, used: x.used, per: x.per, needed_plan: 'pro'});
    const paysMoney = me.is_owner || me.is_admin || own.length > 0;
    const ok = await ask({
      title: 'Start a paid extraction?',
      body: [
        h('p', {}, 'It runs the screener, then the routing, extraction and validation model calls, then the deterministic guards.'),
        counted && h('p', {}, h('b', {}, `This uses 1 of your ${x.left} remaining extractions`), ` (${x.limit} ${({day: 'a day', month: 'a month'})[x.per] || 'in total'}). A run that fails is not counted.`),
        own.length > 0 && h('p', {}, `You saved your own ${own.join(' and ')} key. If extraction runs on that provider, it is billed to your account and not counted.`),
        paysMoney && h('p', {}, h('b', {}, `Cost: ${p.extraction_cost}.`)),
        p.specs.length > 0 && banner('warn', `This paper already has ${p.specs.length} spec(s). A new run makes another version.`),
      ],
      check: paysMoney ? 'I understand this run costs money.' : 'Use one of my extractions.',
      confirm: 'Extract (paid)',
    });
    if (ok && await act(`/api/papers/${q(p.id)}/extract`, {confirm_paid: true}, 'Extraction started.', button)) { Plan.forget(); setTimeout(reload, 600); }
  };

  return [
    pageHead({title: p.title, tags: tag(p.step), sub: [p.arxiv_id ? `arXiv ${p.arxiv_id}` : sourceOf(p), p.doi, authors].filter(Boolean).join(', ')}),
    panel({title: 'Where it is', soft: true},
      h('ol', {class: 'steps', style: {'--n': JOURNEY.length}}, JOURNEY.map((s, i) =>
        h('li', {class: [i <= at ? 'done' : '', i === at ? 'now' : '', p.step === 'rejected' && i === at ? 'bad' : ''].join(' '), style: {'--i': i}},
          h('i', {}, i < at || (i === at && s === 'approved') ? '✓' : String(i + 1)), s))),
      p.step === 'rejected' && banner('error', 'The latest spec was rejected', 'Extract again to make a new version.'),
      running && liveJob(running, reload),
      h('div', {class: 'row'},
        latest && btn(p.specs.length > 1 ? 'View latest details' : 'View details', {kind: 'go', href: href(`specs/${latest.id}`)}),
        !p.has_pdf && p.arxiv_id && btn('Download the PDF', {disabled: Boolean(running), onClick: doAct(`/api/papers/${q(p.id)}/acquire`, 'Downloading the PDF.')}),
        p.has_pdf && p.state !== 'processed' && btn('Read the PDF', {disabled: Boolean(running), onClick: doAct(`/api/papers/${q(p.id)}/process`, 'Splitting the PDF into sections.')}),
        p.state === 'processed' && btn(p.specs.length ? 'Extract again (paid)' : 'Extract the strategy (paid)', {kind: latest ? 'ghost' : 'go', disabled: Boolean(running), onClick: extract}),
        btn('Delete paper', {kind: 'danger', disabled: Boolean(running), onClick: e => deletePaper(p, e.currentTarget, () => go('papers'))})),
      note('Importing, downloading and reading are free. Extraction makes paid model calls and asks first.')),
    panel({title: 'Specs', sub: 'Each extraction makes a version. Open one to review it against the PDF.'},
      table({rows: p.specs, empty: empty('No spec yet', 'Read the PDF, then extract the strategy.'), cols: [
        {head: 'Version', cell: s => link(`v${s.version}, ${variantName(s.variant)}`, href(`specs/${s.id}`))},
        {head: 'Status', cell: s => tag(s.status)},
        {head: 'Completeness', cell: s => h('span', {class: 'note'}, (s.completeness || '—').replace(/_/g, ' '))},
        {head: 'Reviewed by', cell: s => h('span', {class: 'note'}, s.reviewed_by || '—')},
        {head: 'Made', end: true, cell: s => mono(fmt.date(s.created_at))},
        {head: '', end: true, cell: s => btn('Delete', {size: 'sm', kind: 'danger', disabled: Boolean(running), onClick: e => deleteSpec(s, e.currentTarget, reload)})},
      ]})),
    p.abstract && panel({title: 'Abstract'}, h('p', {class: 'prose'}, p.abstract)),
    p.jobs.length > 0 && panel({title: 'Jobs for this paper'}, jobList(p.jobs, latest && latest.id, true)),
  ];
});

// ── a spec ──────────────────────────────────────────────────────────────────
PAGES.spec = (view, id) => screen(view, () => api.get(`/api/specs/${q(id)}`), (s, reload) => {
  const decidable = s.status === 'draft' || s.status === 'under_review';
  const approve = async e => {
    const button = e.currentTarget;
    const ok = await ask({title: 'Approve this spec?', body: h('p', {}, 'Approval lets this spec become a backtest contract.'),
      check: 'I compared every listed formula with the PDF.', confirm: 'Approve'});
    if (ok && await act(`/api/specs/${q(id)}/approve`, {formulas_checked: true}, 'Spec approved.', button)) reload();
  };
  const reject = async e => {
    const button = e.currentTarget;
    const notes = await ask({title: 'Reject this spec?', field: 'What needs correcting', confirm: 'Reject', danger: true});
    if (typeof notes === 'string' && await act(`/api/specs/${q(id)}/reject`, {notes}, 'Spec rejected.', button)) reload();
  };
  return [
    pageHead({title: `Spec v${s.version}, ${variantName(s.variant)}`, tags: tag(s.status), sub: link('Open the paper', href(`papers/${s.paper_id}`)),
      actions: [btn('Delete spec', {kind: 'danger', onClick: e => deleteSpec({id, version: s.version, variant: s.variant}, e.currentTarget, () => go(`papers/${s.paper_id}`))}),
      ...(decidable ? [btn('Reject', {kind: 'danger', onClick: reject}), btn('Approve', {kind: 'go', onClick: approve})] : [])]}),
    decidable && banner('', 'Compare every formula and parameter with the PDF pages the sheet cites before approving.'),
    specSections(s, href(`papers/${s.paper_id}`), {specId: id, done: reload}),
  ];
});

/** Everything below a spec's heading: what was found, the checklist and the review sheet. */
function specSections(s, paperHref, mine) {
  const passed = s.checklist.filter(c => c.passed).length;
  const share = s.checklist.length ? passed / s.checklist.length : 0;
  return [
    s.load_error && banner('error', 'The spec file could not be read', s.load_error),
    stats([
      {label: 'Checks passing', value: `${passed} of ${s.checklist.length}`, tone: s.checklist_passed ? 1 : -1},
      {label: 'Completeness', value: (s.completeness_class || '—').replace(/_/g, ' ')},
      {label: 'Extracted by', value: s.extracted_by || '—'},
      {label: 'Reviewed by', value: s.reviewed_by || '—'},
    ]),
    s.coverage && coveragePanel(s.coverage, paperHref, mine),
    panel({title: 'Checklist', sub: `${passed} of ${s.checklist.length} checks pass`,
      end: h('div', {style: {width: '10rem'}}, h('div', {class: `meter${share < 1 ? ' bad' : ''}`, style: {'--w': `${share * 100}%`}}))},
      table({rows: s.checklist, cols: [
        {head: 'Check', cell: c => mono(String(c.number))},
        {head: 'What it checks', wrap: true, cell: c => c.description},
        {head: 'Result', cell: c => tag(c.passed ? 'pass' : 'fail')},
        {head: 'Detail', wrap: true, cell: c => h('span', {class: 'note'}, c.detail)},
      ]})),
    panel({title: 'Review sheet', sub: 'The rules, formulas, evidence and flags, with the page each came from.'}, markdown(s.sheet)),
  ];
}

// ── what the paper gave and what it did not ─────────────────────────────────
const PART_STATE = {found: ['✓ Found', 'green'], partial: ['◐ Partial', 'orange'], not_found: ['✕ Not found', 'red']};

/** The server's account of the nine strategy parts, shown as it is: nothing here fills a gap. */
function coveragePanel(c, paperHref, mine) {
  const label = key => (c.parts.find(x => x.pillar === key) || {}).label || key.replace(/_/g, ' ');
  const call = (kind, title, keys) => keys.length > 0 && banner(kind, title, keys.map(label).join(', '));
  const part = x => {
    const [word, color] = PART_STATE[x.state] || [x.state, ''];
    const by = x.rules_by_source || {};
    return h('li', {class: `part ${x.state}`},
      h('div', {class: 'row between'},
        h('div', {class: 'row'}, h('h3', {}, x.label), tag(word, color),
          x.blocks_backtest && !x.choice && tag('Stops a backtest', 'red'), x.needs_your_decision && !x.choice && tag('Your choice needed', 'orange')),
        h('span', {class: 'faint'}, `${x.rules} ${x.rules === 1 ? 'rule' : 'rules'}${x.where_found ? ` · ${x.where_found}` : ''}`)),
      h('p', {class: 'note'}, x.meaning),
      x.component_status && x.component_status !== 'explicit' && h('p', {class: 'faint'}, `Recorded as: ${x.component_status.replace(/_/g, ' ')}`),
      x.state !== 'found' && x.what_is_missing && h('p', {}, h('b', {}, 'What is missing: '), x.what_is_missing),
      x.state !== 'found' && x.implication && h('p', {}, h('b', {}, 'What that means: '), x.implication),
      x.state !== 'found' && x.for_a_backtest && h('p', {}, h('b', {}, 'For a backtest: '), x.for_a_backtest),
      x.rules > 0 && h('details', {}, h('summary', {}, 'Where these rules came from'),
        h('ul', {}, h('li', {}, `The paper said it: ${by.explicit || 0}`),
          h('li', {}, `The extraction concluded it: ${by.inferred || 0}`),
          h('li', {}, `Added by you or QuantForge, not the paper: ${by.quantforge_added || 0}`))),
      gapChoice(x, mine && mine.specId, mine && mine.done));
  };
  const open = c.open || [];
  return panel({title: 'What was found in the paper', sub: c.headline, end: h('div', {class: 'row'},
      mine && btn('Copy to your AI', {size: 'sm', onClick: () => copyToAI(mine.specId)}),
      mine && open.length > 0 && btn("Paste your AI's answer", {size: 'sm', onClick: () => pasteAnswer(mine.specId, c, mine.done)}),
      btn('Open the paper', {size: 'sm', href: paperHref}))},
    h('p', {}, h('b', {}, open.length ? `${open.length} ${open.length === 1 ? 'part is' : 'parts are'} left to decide before a backtest.` : 'Nothing is left to decide.')),
    (c.decided || []).length > 0 && note('Your choices are saved as chosen. The backtest does not read them yet.'),
    call('error', 'These stop a backtest', c.blocks_backtest),
    call('warn', 'These need your decision: you must choose a value', c.needs_your_decision),
    h('ul', {class: 'parts'}, c.parts.map(part)),
    note('Found means the paper gave it, not that it is correct. Compare formulas with the PDF before approving.'));
}

// ── jobs ────────────────────────────────────────────────────────────────────
// A finished job says what comes next. The next step is a button on the paper's own page, so this links there.
const NEXT = {
  upload_pdf: 'Next step: extract the strategy',
  process: 'Next step: extract the strategy',
  acquire: 'Next step: read the PDF',
  import_arxiv: 'Next step: open the paper',
  extract: 'Next step: review the spec',
};
function nextStep(j, specId, onPaperPage = false) {
  if (j.state !== 'done' || !j.subject) return null;
  // After an extraction the next step is the new spec; with none yet there is nothing to open (the paper page is this page).
  if (j.kind === 'extract' && !specId && onPaperPage) return null;
  return h('div', {class: 'row'},
    btn(NEXT[j.kind] || 'Open the paper', {kind: 'go', size: 'sm', href: href(j.kind === 'extract' && specId ? `specs/${specId}` : `papers/${j.subject}`)}),
    j.kind === 'upload_pdf' || j.kind === 'process'
      ? h('span', {class: 'faint'}, 'The paper is read and split into sections. Extraction is the paid step, and it asks first.') : null);
}

function jobList(jobs, specId, onPaperPage = false) {
  let open = jobs[0] && jobs[0].id;
  const box = h('div', {class: 'stack'});
  const draw = () => box.replaceChildren(...jobs.map(j => h('div', {class: 'job'},
    h('div', {class: 'row between'},
      h('div', {class: 'row'}, tag(j.state), h('b', {}, j.label), h('span', {class: 'faint'}, `${fmt.when(j.started_at || j.created_at)}, by ${j.by}`)),
      btn(open === j.id ? 'Hide output' : 'Show output', {size: 'sm', onClick: () => { open = open === j.id ? null : j.id; draw(); }})),
    nextStep(j, specId, onPaperPage),
    open === j.id && codeBlock(j.output || 'No output yet.', {wrap: true, max: '24rem'}))));
  draw();
  return box;
}

PAGES.jobs = view => screen(view, () => api.get('/api/jobs'), (jobs, reload) => {
  const live = jobs.some(j => j.state === 'queued' || j.state === 'running');
  const running = jobs.filter(j => j.state === 'queued' || j.state === 'running');
  const finished = [...jobs].reverse().filter(j => j.state !== 'queued' && j.state !== 'running');
  let ended = false;
  const onEnd = () => { if (!ended) { ended = true; reload(); } };      // one redraw when any job ends, none while they run
  return [
    pageHead({title: 'Jobs', sub: 'Imports, downloads, reading and extractions run on the server one at a time. Their output shows here.'}),
    running.length > 0 && h('div', {class: 'stack'}, running.map(j => liveJob(j, onEnd))),
    panel({title: live ? 'Running now' : 'Recent jobs'},
      finished.length ? jobList(finished)
        : running.length ? note('Nothing has finished yet.')
        : empty('No jobs since the server started', 'Import a paper to start one.', btn('Import a paper', {kind: 'go', href: '#/papers/import'}))),
  ];
});

// ── the pipeline board ──────────────────────────────────────────────────────
PAGES.pipeline = view => screen(view, async () => {
  const [papers, contracts, runs, overview] = await Promise.all([
    api.get('/api/papers'), api.get('/api/contracts'), api.get('/api/backtests'), api.get('/api/overview')]);
  return {papers, contracts, runs, overview};
}, ({papers, contracts, runs, overview}) => {
  const withSpecs = papers.filter(p => p.specs.length);
  const waiting = overview.reviews_waiting.reduce((n, r) => n + r.orders, 0);
  const toReview = papers.filter(p => p.step === 'under review' || p.step === 'extracted');
  const column = (title, count, tiles, more) => h('div', {class: 'panel reveal'},
    h('div', {class: 'panel-head'}, h('div', {}, h('h2', {}, title)), h('span', {class: 'tag purple'}, String(count))),
    h('div', {class: 'stack'}, tiles.length ? tiles : note('Nothing yet.'), more));
  return [
    pageHead({title: 'Pipeline', sub: `From paper to spec to contract to backtest to paper trading. Prices recorded through ${fmt.date(overview.data_through)}.`}),
    stats([
      {label: 'Papers', count: {value: papers.length}, note: `${withSpecs.length} with a spec`},
      {label: 'Specs to review', count: {value: toReview.length}, warn: toReview.length > 0},
      {label: 'Contracts', count: {value: contracts.length}},
      {label: 'Backtest runs', count: {value: runs.length}},
      {label: 'Orders waiting for you', count: {value: waiting}, warn: waiting > 0},
    ]),
    h('div', {class: 'grid', style: {'--min': '15rem'}},
      column('Paper to spec', withSpecs.length, withSpecs.slice(0, 6).map(p => {
        const spec = p.specs[p.specs.length - 1];
        return h('a', {class: 'tile', href: href(`papers/${p.id}`)}, h('b', {}, fmt.short(p.title, 44)), h('span', {class: 'row'}, tag(p.step), `spec v${spec.version}`));
      }), papers.length > withSpecs.length && link(`${papers.length - withSpecs.length} more papers without a spec`, '#/papers')),
      column('Contract', contracts.length, contracts.slice(0, 7).map(c =>
        h('a', {class: 'tile', href: href(`contracts/${c.name}`)}, h('b', {}, fmt.short(c.title, 44)), h('span', {}, `${c.bar || 'daily'} bars`)))),
      column('Backtest', runs.length, runs.slice(0, 6).map(r =>
        h('a', {class: 'tile', href: href(`backtests/${r.id}`)}, h('b', {}, fmt.short(r.id.replace(/_[0-9a-f]{12}$/, '').replace(/_/g, ' '), 44)),
          h('span', {}, `${fmt.inr(r.starting_capital)} to `, signed(r.final_capital - r.starting_capital, fmt.inr(r.final_capital)), `, ${fmt.pct(r.cagr_pct)} a year`)))),
      column('Paper trading', overview.accounts.length, overview.accounts.map(a =>
        h('a', {class: 'tile', href: href(`accounts/${a.account}`)}, h('b', {}, fmt.nice(a.account)),
          h('span', {}, `${fmt.inr(a.value)}${a.exam_day != null ? `, exam day ${a.exam_day}` : ''}${a.frozen ? ', frozen' : ''}`))))),
  ];
});
