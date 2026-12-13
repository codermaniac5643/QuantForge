// What a person does about a part the paper did not give: write their own rule, use a variant,
// or leave it out; and copying the spec to their own AI and reading its answer back. Nothing is
// ever filled in for them, and what they add is labelled as theirs, never as the paper's.
// The backtest does not read these choices yet, so they are "chosen", not "applied".
'use strict';

/** A dialog that stays open until closed, so a refused save does not lose what was typed. */
function sheet(title, body, actions = [], onClose) {
  const dlg = h('dialog', {class: 'ask wide', 'aria-label': title});
  let done = false;
  const close = () => {
    if (done) return;
    done = true;
    dlg.close();
    dlg.remove();
    onClose && onClose();
  };
  dlg.append(h('form', {onsubmit: e => e.preventDefault()},
    h('button', {class: 'x', type: 'button', 'aria-label': 'Close', onclick: close}, '×'),
    h('h2', {}, title),
    h('div', {class: 'body'}, body),
    h('div', {class: 'row end'}, btn('Close', {onClick: close}), actions)));
  dlg.addEventListener('cancel', e => { e.preventDefault(); close(); });
  addEventListener('hashchange', close, {once: true});
  document.body.append(dlg);
  dlg.showModal();
  return {close};
}

/** Saves one decision. Answers whether it worked; a refusal is written into `problem`. */
async function saveGap(specId, pillar, body, problem, button) {
  problem.replaceChildren();
  try {
    await busy(button, () => api.post(`/api/specs/${q(specId)}/gaps/${q(pillar)}`, body));
    return true;
  } catch (e) {
    problem.replaceChildren(banner('error', errText(e)));
    return false;
  }
}

const RULE_FIELDS = [['description', 'What the rule does', 2000, 3], ['formula', 'Formula', 1000],
  ['timeframe', 'Timeframe', 200], ['data_inputs', 'Data it needs', 500], ['notes', 'Notes', 1000]];

/** The boxes for one rule. read() gives the rule with empty boxes left out. */
function ruleBoxes(rule = {}, title = '') {
  const boxes = RULE_FIELDS.map(([key, label, max, rows]) => {
    const input = h(rows ? 'textarea' : 'input', {class: 'input', maxlength: String(max), rows: rows ? String(rows) : null, 'aria-label': label});
    input.value = typeof rule[key] === 'string' ? rule[key] : '';
    return {key, input, node: field(label, input, {optional: key !== 'description'})};
  });
  return {
    node: h('fieldset', {class: 'rule'}, title && h('legend', {}, title), boxes[0].node,
      h('details', {open: boxes.slice(1).some(b => b.input.value) ? true : null},
        h('summary', {}, 'Formula, timeframe, data and notes'), h('div', {class: 'stack'}, boxes.slice(1).map(b => b.node)))),
    read: () => Object.fromEntries(boxes.map(b => [b.key, b.input.value.trim()]).filter(([, v]) => v)),
  };
}

const noteBox = () => {
  const input = h('textarea', {class: 'input', rows: '2', maxlength: '1000'});
  return {input, node: field('Why you chose this', input, {optional: true})};
};

function writeRule(specId, part, done) {
  const rules = [];
  const list = h('div', {class: 'stack'});
  const problem = h('div');
  const why = noteBox();
  const add = () => {
    if (rules.length >= 20) return;
    const r = ruleBoxes({}, `Rule ${rules.length + 1}`);
    rules.push(r);
    list.append(r.node);
    more.disabled = rules.length >= 20;
  };
  const more = btn('Add another rule', {size: 'sm', onClick: add});
  add();
  const save = btn('Save my rule', {kind: 'go', onClick: async () => {
    const written = rules.map(r => r.read()).filter(r => Object.keys(r).length);
    if (!written.length) return problem.replaceChildren(banner('error', 'Write at least one rule.'));
    const body = {choice: 'supply', rules: written, note: why.input.value.trim() || undefined};
    if (await saveGap(specId, part.pillar, body, problem, save)) { dlg.close(); done(); }
  }});
  const dlg = sheet(`Write my own: ${part.label}`, [
    h('p', {}, 'This is your rule, not the paper\'s. It is saved as a new variant marked "Added by you"; the paper\'s spec is not changed. The spec must be approved first.'),
    list, h('div', {}, more), why.node, problem,
  ], [save]);
}

function useVariant(specId, part, done) {
  let chosen = part.choice && part.choice.variant_id;
  const problem = h('div');
  const why = noteBox();
  const save = btn('Use this variant', {kind: 'go', onClick: async () => {
    if (!chosen) return problem.replaceChildren(banner('error', 'Pick a variant.'));
    const body = {choice: 'variant', variant_id: chosen, note: why.input.value.trim() || undefined};
    if (await saveGap(specId, part.pillar, body, problem, save)) { dlg.close(); done(); }
  }});
  const dlg = sheet(`Use a variant: ${part.label}`, [
    h('p', {}, 'These variants add a rule for this part. The rules in them are not from the paper.'),
    part.variants.map(v => h('label', {class: 'variant'},
      h('input', {type: 'radio', name: 'variant', checked: v.id === chosen ? true : null, onchange: () => { chosen = v.id; }}),
      h('div', {}, h('b', {}, variantName(v.name)), ' ', tag(v.status),
        v.rules.map(r => h('p', {}, r.description, r.formula && h('span', {class: 'mono'}, ` ${r.formula}`)))))),
    why.node, problem,
  ], [save]);
}

function leaveOut(specId, part, done) {
  const problem = h('div');
  const why = noteBox();
  const save = btn('Leave it out', {kind: 'go', onClick: async () => {
    const body = {choice: 'skip', note: why.input.value.trim() || undefined};
    if (await saveGap(specId, part.pillar, body, problem, save)) { dlg.close(); done(); }
  }});
  const dlg = sheet(`Leave out: ${part.label}`, [
    h('p', {}, 'You are choosing to have no rule for this part. You can change this later.'), why.node, problem,
  ], [save]);
}

/** "my_exit v1" is a rule the person wrote: say so instead of showing the file's name. */
const variantName = name => (String(name).startsWith('my_') ? `Added by you: ${String(name).slice(3).replace(/_/g, ' ')}` : String(name).replace(/_/g, ' '));

/** The decision shown on a part, and the ways to make or change it. `specId` is null when read only. */
function gapChoice(part, specId, done) {
  const c = part.choice;
  if (!specId && !c) return part.can_fill ? h('p', {class: 'faint'}, 'Not decided yet.') : null;
  if (!part.can_fill && !c) return null;
  const ways = () => h('div', {class: 'row'},
    btn('Write my own', {size: 'sm', onClick: () => writeRule(specId, part, done)}),
    part.variants.length > 0 && btn('Use an existing variant', {size: 'sm', onClick: () => useVariant(specId, part, done)}),
    btn('Leave it out', {size: 'sm', onClick: () => leaveOut(specId, part, done)}));
  if (!c) return ways();
  const what = {supply: ['Chosen: a rule of your own', 'Chosen: a rule of their own'], variant: ['Chosen: a variant', 'Chosen: a variant'],
    skip: ['Chosen: leave it out', 'Chosen: leave it out']}[c.choice] || [`Chosen: ${c.choice}`, `Chosen: ${c.choice}`];
  const box = h('div', {class: 'chosen'},
    h('div', {class: 'row'}, h('b', {}, what[specId ? 0 : 1]), c.choice === 'supply' && tag(specId ? 'Added by you' : 'Added by them', 'purple')),
    c.variant_name && h('p', {}, variantName(c.variant_name)),
    c.note && h('p', {}, c.note),
    h('p', {class: 'faint'}, `${c.chosen_by}${c.chosen_at ? `, ${fmt.when(c.chosen_at)}` : ''}`));
  if (specId) {
    const change = btn('Change', {size: 'sm', onClick: () => change.replaceWith(h('div', {class: 'row'}, ways(),
      btn('Take back', {size: 'sm', kind: 'danger', onClick: async e => {
        const r = await api.send(`/api/specs/${q(specId)}/gaps/${q(part.pillar)}`, {method: 'DELETE'});
        if (!r.ok) return toast('Could not take it back.', true);
        done();
      }})))});
    box.append(h('div', {}, change));
  }
  return box;
}

// ── your own AI ─────────────────────────────────────────────────────────────
function copyToAI(specId) {
  const text = h('textarea', {class: 'input mono', rows: '10', readonly: true, 'aria-label': 'Text to copy'});
  const size = h('span', {class: 'faint'});
  let out = null;
  const load = async format => {
    out = null;
    text.value = 'Loading…';
    try {
      out = await api.get(`/api/specs/${q(specId)}/export?format=${format}`);
      text.value = out.text;
      size.textContent = `${fmt.count(out.characters)} characters`;
    } catch (e) { text.value = errText(e); size.textContent = ''; }
  };
  const copy = btn('Copy', {kind: 'go', onClick: async () => {
    if (!out) return;
    try { await navigator.clipboard.writeText(out.text); toast('Copied. Paste it into your AI.'); }
    catch { text.select(); toast('Press Ctrl+C or Cmd+C to copy the selected text.', true); }
  }});
  const download = btn('Download', {onClick: () => {
    if (!out) return;
    const url = URL.createObjectURL(new Blob([out.text], {type: 'text/plain'}));
    const a = h('a', {href: url, download: out.filename});
    document.body.append(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }});
  sheet('Copy to your AI', [
    h('p', {}, 'QuantForge sends nothing to any AI. You copy the text and paste it into yours.'),
    select({label: 'What to copy', value: 'prompt', onChange: load, options: [
      {value: 'prompt', label: 'Ready prompt, asking for the missing parts'},
      {value: 'markdown', label: 'Review sheet'},
      {value: 'json', label: 'Raw spec (JSON)'}]}),
    text, size,
  ], [download, copy]);
  load('prompt');
}

/** Paste the AI's answer, read what it proposes, and confirm part by part. Reading writes nothing. */
function pasteAnswer(specId, coverage, done) {
  const answer = h('textarea', {class: 'input', rows: '8', maxlength: '100000', 'aria-label': "The AI's answer"});
  const found = h('div', {class: 'stack'});
  let saved = 0;
  const partOf = pillar => coverage.parts.find(p => p.pillar === pillar) || {label: pillar};
  const proposal = (pillar, body, confirm) => {
    const part = partOf(pillar);
    const problem = h('div');
    const card = h('div', {class: 'proposal'});
    const yes = btn(confirm, {kind: 'go', size: 'sm', onClick: async () => {
      if (await saveGap(specId, pillar, body(), problem, yes)) {
        saved += 1;
        card.replaceChildren(h('b', {}, `${part.label}: chosen`));
      }
    }});
    card.append(h('h3', {}, part.label),
      part.choice ? h('p', {class: 'faint'}, 'Confirming replaces your earlier choice for this part.') : '',
      ...(body.nodes || []), problem, h('div', {}, yes));
    return card;
  };
  const read = btn('Read the answer', {kind: 'go', onClick: async () => {
    found.replaceChildren();
    let r;
    try {
      r = await busy(read, () => api.post(`/api/specs/${q(specId)}/import`, {text: answer.value}));
    } catch (e) {
      return found.replaceChildren(banner('error', errText(e), 'Ask your AI to answer in the shape the prompt asks for, then paste the whole answer.'));
    }
    const supplied = r.supplied.map(s => {
      const boxes = s.rules.map((rule, i) => ruleBoxes(rule, `Rule ${i + 1}`));
      const body = () => ({choice: 'supply', rules: boxes.map(b => b.read())});
      body.nodes = [h('p', {class: 'faint'}, 'Suggested by your AI, not the paper. Edit it if you like. Saved as "Added by you".'), ...boxes.map(b => b.node)];
      return proposal(s.pillar, body, 'Confirm my rule');
    });
    const skipped = r.skipped.map(pillar => {
      const body = () => ({choice: 'skip'});
      body.nodes = [h('p', {}, 'Your AI suggests leaving this part out.')];
      return proposal(pillar, body, 'Confirm leaving it out');
    });
    found.replaceChildren(...[
      r.problems.length > 0 && banner('warn', 'Some of the answer could not be used', r.problems.join('. ')),
      supplied.length + skipped.length === 0 && note('The answer proposes nothing that can be used.'),
      ...supplied, ...skipped,
    ].filter(Boolean));
  }});
  sheet("Paste your AI's answer", [
    h('p', {}, 'Reading the answer saves nothing. You confirm each part yourself.'),
    answer, h('div', {}, read), found,
  ], [], () => { if (saved) done(); });
}
