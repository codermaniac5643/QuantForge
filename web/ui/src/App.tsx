// The shell: a floating glass navbar over the Aurora wash. Each part of the
// work (research, strategies, paper trading, the agent) is a menu that opens on
// hover with its screens and a line figure that answers the pointer. One capped
// column of content below, and a hash router so every screen has its own address.
// Built for many signed-in users: the account menu shows who is signed in.
import {useState, type ComponentType, type ReactNode} from 'react';
import {AppShell} from '@astryxdesign/core/AppShell';
import {Card} from '@astryxdesign/core/Card';
import {Link} from '@astryxdesign/core/Link';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {HStack} from '@astryxdesign/core/HStack';
import {StatusDot} from '@astryxdesign/core/StatusDot';
import {Text} from '@astryxdesign/core/Text';
import {
  TopNav,
  TopNavHeading,
  TopNavItem,
  TopNavMegaMenu,
  TopNavMegaMenuFeaturedCard,
  TopNavMegaMenuItem,
  TopNavMenu,
} from '@astryxdesign/core/TopNav';
import {VStack} from '@astryxdesign/core/VStack';
import {Drawer, Plot, Terminal, Vault} from '@lucasmarkes/hairline/react';
import {get, send, useLoad, type SystemFacts} from './api';
import {Agent, Audit, System} from './pages/AgentPages';
import {BacktestPage, Backtests, ContractPage} from './pages/Backtests';
import {Overview} from './pages/Overview';
import {Charts} from './pages/Charts';
import {DISCLAIMER, DOCS, LegalDoc, LegalIndex} from './pages/Legal';
import {Plans} from './pages/Plans';
import {ImportPaper, Jobs, Paper, Papers, Pipeline, SpecPage} from './pages/Research';
import {Strategies, Strategy} from './pages/Strategies';
import {Account, Accounts, Replay, Replays, Reviews} from './pages/Trading';
import {useRoute, type Route} from './router';

type Page = {path: string; label: string; what: string};
type Group = {
  title: string;
  pages: Page[];
  figure: ComponentType<{intensity?: number; play?: boolean; label?: string}>;
  figureLabel: string;
  feature: {title: string; description: string; path: string; link: string};
};

/** The screens, grouped by the order work moves through QuantForge. */
const GROUPS: Group[] = [
  {
    title: 'Research',
    pages: [
      {path: 'papers/import', label: 'Import a paper', what: 'Upload a PDF or bring a paper in from arXiv'},
      {path: 'papers', label: 'Papers', what: 'Every paper, its scores and its place in the pipeline'},
      {path: 'pipeline', label: 'Pipeline', what: 'Papers moving from found to read to extracted'},
      {path: 'jobs', label: 'Jobs', what: 'Imports, reads and extractions running or done'},
    ],
    figure: Drawer,
    figureLabel: 'A cabinet of drawers that open as the pointer moves',
    feature: {
      title: 'Start with a paper',
      description: 'Drop in a PDF. QuantForge reads it and pulls out the trading rules it states, and only those.',
      path: 'papers/import',
      link: 'Import a paper',
    },
  },
  {
    title: 'Strategies',
    pages: [
      {path: 'strategies', label: 'Strategies', what: 'Each strategy, the evidence behind it and its marks'},
      {path: 'backtests', label: 'Backtests', what: 'Every run, case by case, with the final capital'},
      {path: 'charts', label: 'Charts', what: 'Any NSE share against Nifty 200, with the paper fills marked'},
    ],
    figure: Plot,
    figureLabel: 'A bar chart whose bars lift under the pointer',
    feature: {
      title: 'Four marks to pass',
      description: 'A strategy has to beat the benchmark on return, Sharpe and return per drawdown, and keep its worst fall within 35%.',
      path: 'strategies',
      link: 'See the strategies',
    },
  },
  {
    title: 'Paper trading',
    pages: [
      {path: 'accounts', label: 'Accounts', what: 'Simulated accounts, their holdings and fills'},
      {path: 'reviews', label: 'Reviews', what: 'Approve or reject proposed orders on review day'},
      {path: 'replays', label: 'Replays', what: 'Past days run through the rules as a rehearsal, not live trading'},
    ],
    figure: Vault,
    figureLabel: 'A vault door whose dial turns with the pointer',
    feature: {
      title: 'Nothing trades without you',
      description: 'On review day each account proposes its orders. They fill at the next open only after you approve them.',
      path: 'reviews',
      link: 'Open the review list',
    },
  },
  {
    title: 'Agent',
    pages: [
      {path: 'agent', label: 'Agent', what: 'The daily note, the chat and requests waiting for you'},
      {path: 'audit', label: 'Audit log', what: 'Every agent action and sign-in, kept unchanged'},
    ],
    figure: Terminal,
    figureLabel: 'A terminal whose history scrolls with the pointer',
    feature: {
      title: 'An agent on a short leash',
      description: 'It reads, explains and asks. It cannot place orders, edit rules or approve its own requests.',
      path: 'audit',
      link: 'Read the audit log',
    },
  },
];

/** The screen for an address; null when nothing lives there. */
function screen(route: Route): ReactNode {
  const [first, id] = route.parts;
  if (route.parts.length > 2) return null;
  if (id != null) {
    if (first === 'papers' && id === 'import') return <ImportPaper />;
    if (first === 'papers') return <Paper key={id} id={id} />;
    if (first === 'specs') return <SpecPage key={id} id={id} />;
    if (first === 'strategies') return <Strategy key={id} id={id} route={route} />;
    if (first === 'backtests') return <BacktestPage key={id} id={id} />;
    if (first === 'contracts') return <ContractPage key={id} name={id} />;
    if (first === 'accounts') return <Account key={id} id={id} />;
    if (first === 'replays') return <Replay key={id} id={id} />;
    if (first === 'legal') return <LegalDoc key={id} slug={id} />;
    return null;
  }
  switch (first ?? '') {
    case '': return <Overview />;
    case 'papers': return <Papers route={route} />;
    case 'pipeline': return <Pipeline />;
    case 'jobs': return <Jobs />;
    case 'strategies': return <Strategies />;
    case 'backtests': return <Backtests />;
    case 'accounts': return <Accounts />;
    case 'replays': return <Replays />;
    case 'reviews': return <Reviews />;
    case 'agent': return <Agent />;
    case 'audit': return <Audit />;
    case 'system': return <System />;
    case 'plans': return <Plans />;
    case 'legal': return <LegalIndex />;
    case 'charts': return <Charts route={route} />;
    default: return null;
  }
}

function Column({children, isWide = false}: {children: ReactNode; isWide?: boolean}) {
  return (
    <HStack hAlign="center" paddingInline={6}>
      <VStack width="100%" maxWidth={isWide ? 1600 : 1200} style={{minWidth: 0}}>
        {children}
      </VStack>
    </HStack>
  );
}

function LivePrices() {
  const system = useLoad(() => get<SystemFacts>('/api/system'));
  if (system.state !== 'ready') return null;
  const {live_newest, feed_stale_after_seconds, live_prices} = system.data;
  const age = live_newest ? (Date.now() - new Date(live_newest).getTime()) / 1000 : Infinity;
  const isLive = live_prices > 0 && age <= feed_stale_after_seconds;
  const label = isLive ? 'Live prices on' : 'Live prices off';
  return (
    <HStack gap={2} vAlign="center" paddingInline={2}>
      <StatusDot variant={isLive ? 'success' : 'neutral'} label={label} />
      <Text type="supporting" color="secondary">{label}</Text>
    </HStack>
  );
}

/** Who is signed in, with their plan, the system page and sign-out behind a hover menu. */
function AccountMenu({onPick}: {onPick: () => void}) {
  const me = useLoad(() => get<{username: string}>('/api/auth/me'));
  const signOut = async () => {
    await send('/api/auth/logout', {method: 'POST'}).catch(() => undefined);
    location.href = '/signin/';
  };
  return (
    <TopNavMenu
      label={me.state === 'ready' ? me.data.username : 'Account'}
      items={[
        {title: 'Plans', description: 'Your plan and, later, payment', href: '#/plans', onClick: onPick},
        {title: 'System', description: 'Data freshness, the price feed and the calendar', href: '#/system', onClick: onPick},
        {title: 'Sign out', onClick: signOut},
      ]}
    />
  );
}

function GroupMenu({group, onPick}: {group: Group; onPick: () => void}) {
  const Figure = group.figure;
  return (
    <TopNavMegaMenu
      label={group.title}
      items={group.pages.map(p => (
        <TopNavMegaMenuItem key={p.path} title={p.label} description={p.what} href={`#/${p.path}`} onClick={onPick} />
      ))}
      featured={
        <TopNavMegaMenuFeaturedCard
          title={group.feature.title}
          description={group.feature.description}
          linkLabel={group.feature.link}
          linkHref={`#/${group.feature.path}`}
        >
          <Figure intensity={0.6} label={group.figureLabel} />
        </TopNavMegaMenuFeaturedCard>
      }
    />
  );
}

export function App() {
  const route = useRoute();
  const path = route.path;
  // A mouse pick leaves an Astryx menu open, so picking a page re-mounts the
  // navbar: every menu starts closed again. The route is part of the key, so
  // going to a new page closes them too; the counter covers picking the page
  // you are already on. It waits a tick so the link's own navigation runs first.
  const [picks, setPicks] = useState(0);
  const closeMenus = () => setTimeout(() => setPicks(n => n + 1), 0);

  const nav = (
    <Column>
      <TopNav
        key={`${path}#${picks}`}
        label="QuantForge"
        heading={<TopNavHeading heading="QuantForge" headingHref="#/" logo={<BrandMark />} />}
        startContent={
          <>
            <TopNavItem label="Overview" href="#/" isSelected={path === ''} />
            {GROUPS.map(g => (
              <GroupMenu key={g.title} group={g} onPick={closeMenus} />
            ))}
            <TopNavItem label="Charts" href="#/charts" isSelected={path === 'charts'} />
            <TopNavItem label="Plans" href="#/plans" isSelected={path === 'plans'} />
          </>
        }
        endContent={
          <>
            <LivePrices />
            <AccountMenu onPick={closeMenus} />
          </>
        }
      />
    </Column>
  );

  const body = screen(route) ?? (
    <Card padding={8}>
      <EmptyState title="No page lives at this address" description="Pick a page from the navbar." />
    </Card>
  );

  return (
    <AppShell topNav={nav} height="auto" variant="wash">
      <VStack paddingBlock={6}>
        <Column isWide={path === 'charts'}>{body}</Column>
        <Column isWide={path === 'charts'}><Footer /></Column>
      </VStack>
    </AppShell>
  );
}

/** On every screen: the simulated-money notice and the way to each policy. */
function Footer() {
  return (
    <VStack gap={2} paddingBlock={8}>
      <Text type="supporting" color="secondary">{DISCLAIMER}</Text>
      <HStack gap={4} wrap="wrap">
        {DOCS.map(d => <Link key={d.slug} href={`#/legal/${d.slug}`}>{d.title}</Link>)}
      </HStack>
    </VStack>
  );
}

/** The mark beside the name: a rounded square in the accent fill. */
function BrandMark() {
  return <Card variant="brand" padding={0} width={26} height={26} />;
}
