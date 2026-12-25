// Admin: the people, and a read-only look at one person's papers and specs.
// The server refuses anyone who is not an admin; these screens have no extract, approve or
// reject, and nothing of anyone's accounts, keys, chats or agent records.
'use strict';

function adminScreen(view, load, draw) {
  return screen(view, async () => {
    const me = await api.get('/api/auth/me');
    return me.is_admin ? {admin: true, data: await load()} : {admin: false};
  }, ({admin, data}, reload) => (admin ? draw(data, reload)
    : [pageHead({title: 'This is for admins', sub: 'Your account does not have the admin role.'}),
      h('div', {}, btn('Go to the dashboard', {kind: 'go', href: '/'}))]));
}

/** A change to an account: says how it went, and answers whether it worked. */
async function adminChange(method, path, body, message) {
  try {
    const r = await api.send(path, {method, headers: {'Content-Type': 'application/json'}, body: body && JSON.stringify(body)});
    if (!r.ok) {
      const {detail} = await r.json().catch(() => ({}));
      throw new Error((detail && detail.message) || (typeof detail === 'string' ? detail : r.statusText));
    }
    toast(message);
    return true;
  } catch (e) {
    toast(errText(e), true);
    return false;
  }
}


PAGES.admin = view => adminScreen(view, async () => {
  const [users, account] = await Promise.all([api.get('/api/admin/users'), api.get('/api/auth/me')]);
  return {users, account};
}, ({users, account}, reload) => {
  const path = (u, rest) => `/api/admin/users/${q(u.username)}/${rest}`;

  const disable = async u => {
    const ok = await ask({title: `Disable ${u.username}?`, body: h('p', {}, 'They cannot use QuantForge until you enable the account again. Their data is kept.'), confirm: 'Disable', danger: true});
    if (ok && await adminChange('POST', path(u, 'disable'), null, `${u.username} is disabled.`)) reload();
  };
  const enable = async u => { if (await adminChange('POST', path(u, 'enable'), null, `${u.username} is enabled.`)) reload(); };

  return [
    pageHead({title: 'People', tags: tag('admin', 'purple'), sub: 'Everyone with an account and their library. You cannot see anyone\'s paper accounts, API keys, chats or agent records.'}),
    stats([
      {label: 'People', count: {value: users.length}},
      {label: 'Admins', count: {value: users.filter(u => u.is_admin).length}},
      {label: 'Disabled', count: {value: users.filter(u => u.disabled).length}},
    ]),
    panel({title: 'Accounts', sub: 'Open a name to read their papers and specs.'}, table({rows: users, cols: [
      {head: 'Person', wrap: true, cell: u => h('div', {}, link(u.username, href(`admin/${u.username}`)), h('div', {class: 'faint'}, u.email || 'no email'))},
      {head: 'Status', cell: u => tag(u.disabled ? 'disabled' : 'active', u.disabled ? 'red' : 'green')},
      {head: 'Last sign-in', cell: u => h('span', {class: 'note'}, u.last_login_at ? fmt.when(u.last_login_at) : 'never')},
      {head: 'Actions', end: true, cell: u => h('div', {class: 'row end'},
        u.username !== account.username && (u.disabled ? btn('Enable', {size: 'sm', onClick: () => enable(u)})
          : btn('Disable', {size: 'sm', kind: 'danger', onClick: () => disable(u)})))},
    ]})),
  ];
});

PAGES.adminUser = (view, username) => adminScreen(view, () => api.get(`/api/admin/users/${q(username)}/papers`), d => [
  pageHead({title: `${d.username}'s library`, tags: tag('read only'), sub: `${d.papers.length} papers. Extracting and approving stay with them.`}),
  panel({title: 'Papers'}, table({rows: d.papers, empty: empty('No papers yet', 'This person has imported nothing.'), cols: [
    {head: 'Title', wrap: true, cell: p => link(p.title, href(`admin-paper/${p.id}`))},
    {head: 'Source', cell: p => h('span', {class: 'note'}, sourceOf(p))},
    {head: 'Step', cell: p => tag(p.step)},
    {head: 'Specs', end: true, cell: p => mono(String(p.specs.length))},
    {head: 'Updated', end: true, cell: p => mono(fmt.date(p.updated_at))},
  ]})),
]);

PAGES.adminPaper = (view, id) => adminScreen(view, () => api.get(`/api/admin/papers/${q(id)}`), p => [
  pageHead({title: p.title, tags: [tag('read only'), tag(p.step)],
    sub: [link(`${p.owner}'s library`, href(`admin/${p.owner}`)), p.arxiv_id && ` · arXiv ${p.arxiv_id}`, p.doi && ` · ${p.doi}`]}),
  panel({title: 'Specs'}, table({rows: p.specs, empty: empty('No spec yet'), cols: [
    {head: 'Version', cell: s => h('div', {class: 'row'}, link(`v${s.version}, ${s.variant}`, href(`admin-spec/${s.id}`)),
      btn('View details', {size: 'sm', href: href(`admin-spec/${s.id}`)}))},
    {head: 'Status', cell: s => tag(s.status)},
    {head: 'Completeness', cell: s => h('span', {class: 'note'}, (s.completeness || '—').replace(/_/g, ' '))},
    {head: 'Made', end: true, cell: s => mono(fmt.date(s.created_at))},
  ]})),
  p.abstract && panel({title: 'Abstract'}, h('p', {class: 'prose'}, p.abstract)),
]);

PAGES.adminSpec = (view, id) => adminScreen(view, () => api.get(`/api/admin/specs/${q(id)}`), s => {
  const paper = href(`admin-paper/${s.paper_id}`);
  return [
    pageHead({title: `Spec v${s.version}, ${s.variant}`, tags: [tag('read only'), tag(s.status)], sub: link('Open the paper', paper)}),
    specSections(s, paper),
  ];
});
