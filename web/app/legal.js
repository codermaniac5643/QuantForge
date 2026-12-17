// Legal: the policies and notices a site owes its users, in plain words. The text is the same
// as the React app's pages/Legal.tsx; docs/spec/COMPLIANCE.md maps each check to where it is met.
'use strict';

const DISCLAIMER =
  'QuantForge uses simulated money. Backtests and paper results describe the past and are not a promise of future returns. Nothing here is investment advice.';

const LEGAL_DOCS = [
  {
    slug: 'privacy',
    title: 'Privacy policy',
    what: 'What is stored, why, and who else sees it',
    sections: [
      {
        title: 'What we keep',
        body: [
          'Only what the app needs to work: your username and a salted hash of your password (never the password), your sign-in and sign-out times, the papers you import, the strategies, backtests and paper accounts you create, your chart watchlists, and the requests you make to the agent. Your plan, the number of paid extractions you have used and the email address you give when you sign up are kept too.',
          'You can sign in with your email or your username. QuantForge sends no email today. We do not ask for your name, phone number, location or payment details.',
          'Your records are private to your account: other people who use this QuantForge cannot see them. The person who runs the server can.',
          'If you add your own model-provider API key, it is stored encrypted, shown back only as its last four characters, used only for your own paid runs, and you can remove it at any time.',
        ],
      },
      {
        title: 'Who else receives data',
        body: [
          'When you extract a strategy or chat with the agent, text from the paper or your message is sent to the model provider named in the configuration (config/llm.json) so it can answer. Do not import or type anything you are not allowed to share with that provider.',
          'Importing from arXiv contacts arXiv. Live prices come from the market data feed set in the configuration. No other third party receives anything, and nothing is sold or used for advertising.',
        ],
      },
      {
        title: 'Analytics',
        body: ['There is no analytics, tracking pixel, session recording or advertising code in QuantForge. We do not measure which pages you open.'],
      },
      {
        title: 'Keeping and deleting',
        body: [
          'Your records stay until the person who runs this QuantForge deletes them. The audit log of agent actions and sign-ins is kept unchanged on purpose, so it cannot be edited after the fact.',
          'To see or delete your data, ask whoever runs this QuantForge.',
        ],
      },
    ],
  },
  {
    slug: 'terms',
    title: 'Terms and conditions',
    what: 'The rules for using QuantForge',
    sections: [
      {
        title: 'What QuantForge is',
        body: ['A research tool. It reads papers, extracts the trading rules they state, tests them on past prices and runs simulated accounts. It does not place real orders, hold money or give advice.'],
      },
      {
        title: 'Your part',
        body: [
          'Keep your sign-in private. Only import papers you have the right to use. Do not use QuantForge to break the law or to interfere with the service or other users.',
          'You decide every proposed order on review day. The agent cannot approve its own requests.',
        ],
      },
      {
        title: 'No guarantee',
        body: [
          'Extractions can be wrong. Check every rule against the paper before you rely on it. Results depend on the data and the rules used, and the past does not predict the future. QuantForge is provided as it is, and its makers are not liable for decisions you take using it.',
        ],
      },
      {
        title: 'Changes',
        body: ['We may change these terms. A material change will be shown here before it applies to you.'],
      },
    ],
  },
  {
    slug: 'cookies',
    title: 'Cookie policy and consent',
    what: 'The two cookies we set, and why no banner is needed',
    sections: [
      {
        title: 'Cookies we set',
        body: [
          'qf_session keeps you signed in. It is HttpOnly and SameSite=Strict, so scripts and other sites cannot read or send it.',
          'qf_csrf protects changes you make from forged requests. Both are removed when you sign out.',
        ],
      },
      {
        title: 'Other storage in your browser',
        body: [
          'The chart page remembers your last view, recent symbols and chosen watchlist in local storage, and the strategies page remembers your picks for the current tab. This stays on your device and is never sent anywhere.',
        ],
      },
      {
        title: 'Consent',
        body: [
          'Every item above is strictly necessary to give you the service you asked for, so it needs no opt-in. We set no analytics, advertising or third-party cookies. If that ever changes, an opt-in choice will appear before the cookie is set, and this page will say so.',
        ],
      },
    ],
  },
  {
    slug: 'refunds',
    title: 'Refund policy',
    what: 'What happens if you pay',
    sections: [
      {
        title: 'Today',
        body: ['Nothing is charged and no payment details are asked for, so there is nothing to refund. There is no checkout yet: paid plans are set by the person who runs this QuantForge.'],
      },
      {
        title: 'When paid plans arrive',
        body: [
          'The plan page will show each plan\'s full price, what it includes and how to cancel, before you pay. The refund terms will be added here and shown at checkout. Any law that gives you a right to a refund or a cooling-off period still applies.',
        ],
      },
    ],
  },
  {
    slug: 'accessibility',
    title: 'Accessibility',
    what: 'How the app is built for everyone to use',
    sections: [
      {
        title: 'What we do',
        body: [
          'Every control can be reached and used with the keyboard. Controls and figures carry text labels for screen readers, and colour is never the only signal: statuses also say what they mean in words. Text follows your browser size, and the layout reflows on narrow screens.',
        ],
      },
      {
        title: 'Known gaps',
        body: [
          'The chart page is a canvas, so its candles are not readable by a screen reader; the same figures are available in the backtest and account tables. We have not yet had an outside accessibility audit.',
          'If something blocks you, tell whoever runs this QuantForge and it will be treated as a bug.',
        ],
      },
    ],
  },
  {
    slug: 'notices',
    title: 'Claims, credits and copyright',
    what: 'What we claim, what we use and who owns it',
    sections: [
      {
        title: 'What we claim',
        body: [
          DISCLAIMER,
          'We make only claims the app can show: a strategy\'s marks come from a backtest you can open, case by case. There are no testimonials or star ratings, and none are invented. Paid plan prices are shown as --- until they are announced; nothing is charged yet.',
        ],
      },
      {
        title: 'Papers and images',
        body: [
          'Papers belong to their authors and publishers. QuantForge stores the copy you import for your own research and shows short quotations as evidence. It does not republish papers. The app uses no stock photos; its figures are drawn by the app itself.',
        ],
      },
      {
        title: 'Software and fonts',
        body: [
          'Fonts are served from this server under their own licences (web/signin/fonts/LICENSES.txt). The chart page uses TradingView Lightweight Charts under its licence (web/charts/vendor/LICENSE-lightweight-charts.txt). Their licences require attribution, given here.',
        ],
      },
      {
        title: 'Third-party embeds',
        body: ['There are none. The chart page is shown in a frame, but it is served by this same server and loads nothing from elsewhere.'],
      },
    ],
  },
];

PAGES.legal = view => {
  view.replaceChildren(
    pageHead({title: 'Legal', sub: 'The policies and notices for using QuantForge. Plain language, kept short.'}),
    h('div', {class: 'grid reveal', style: {'--min': '17rem'}}, LEGAL_DOCS.map(d =>
      h('a', {class: 'card', href: `#/legal/${d.slug}`}, h('span', {class: 'name'}, d.title), h('span', {class: 'note'}, d.what)))),
    note(DISCLAIMER));
  reveal(view);
};

PAGES.legalDoc = (view, slug) => {
  const doc = LEGAL_DOCS.find(d => d.slug === slug);
  if (!doc) return PAGES.legal(view);
  view.replaceChildren(
    pageHead({title: doc.title, sub: doc.what}),
    panel({}, h('div', {class: 'prose'}, doc.sections.map(s => [h('h3', {}, s.title), s.body.map(p => h('p', {}, p))]))));
  reveal(view);
};
