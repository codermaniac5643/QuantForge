// Your own API keys (optional): run extractions on your own provider account.
'use strict';

PAGES.keys = view => screen(view, () => api.get('/api/me/keys'), (data, reload) => [
  pageHead({title: 'API keys', tags: tag('optional'), sub: 'Add your own key to run extractions on your own account. You do not need one.'}),
  h('div', {class: 'grid', style: {'--min': '20rem'}}, data.keys.map(k => {
    const input = h('input', {class: 'input', type: 'password', autocomplete: 'off', spellcheck: 'false', placeholder: k.saved ? 'Paste a new key to replace it' : 'Paste your key'});
    const save = btn(k.saved ? 'Replace key' : 'Save key', {kind: 'go', type: 'submit'});
    const submit = async e => {
      e.preventDefault();
      const key = input.value.trim();
      if (!key) return;
      try {
        await busy(save, async () => {
          const r = await api.send(`/api/me/keys/${q(k.provider)}`, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({key})});
          if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
        });
        input.value = '';
        toast(`${k.label} key saved.`);
        reload();
      } catch (err) { toast(errText(err), true); }
    };
    const remove = async e => {
      const button = e.currentTarget;
      if (!await ask({title: `Remove your ${k.label} key?`, body: h('p', {}, 'Later extractions use the key set up on this server instead.'), confirm: 'Remove', danger: true})) return;
      try {
        await busy(button, async () => {
          const r = await api.send(`/api/me/keys/${q(k.provider)}`, {method: 'DELETE'});
          if (!r.ok) throw new Error(r.statusText);
        });
        toast(`${k.label} key removed.`);
        reload();
      } catch (err) { toast(errText(err), true); }
    };
    return panel({title: k.label, end: k.saved ? tag(`Saved, ends ${k.last4}`, 'green') : tag('not added')},
      h('form', {class: 'stack', onsubmit: submit},
        field(`${k.label} key`, input, {hint: 'Stored encrypted. It is never shown again.'}),
        h('div', {class: 'row'}, save, k.saved && btn('Remove', {kind: 'danger', onClick: remove}))),
      k.saved && h('span', {class: 'faint'}, `Saved ${fmt.when(k.updated_at)}`));
  })),
]);
