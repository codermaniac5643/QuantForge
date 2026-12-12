// Building blocks every screen shares: the page head, a titled panel, figures,
// the loading / error / ready states of a region, a confirm dialog that
// resolves to the answer, and the line chart. Colours come from theme tokens.
import {useCallback, useEffect, useMemo, useRef, useState, type ReactNode} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {CheckboxInput} from '@astryxdesign/core/CheckboxInput';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Heading} from '@astryxdesign/core/Heading';
import {HStack} from '@astryxdesign/core/HStack';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {StackItem} from '@astryxdesign/core/Stack';
import {Text} from '@astryxdesign/core/Text';
import {TextArea} from '@astryxdesign/core/TextArea';
import {Token} from '@astryxdesign/core/Token';
import {Tooltip} from '@astryxdesign/core/Tooltip';
import {VisuallyHidden} from '@astryxdesign/core/VisuallyHidden';
import {VStack} from '@astryxdesign/core/VStack';
import {Table, useTableStickyColumns, type TableProps} from '@astryxdesign/core/Table';
import {useLoad} from './api';
import {count, date, dayMonth, inr} from './format';

// ── layout ──────────────────────────────────────────────────────────────────

export function PageHead({title, sub, actions, tokens}: {title: string; sub?: ReactNode; actions?: ReactNode; tokens?: ReactNode}) {
  return (
    <HStack gap={4} wrap="wrap" hAlign="between" vAlign="end">
      <VStack gap={1} style={{minWidth: 0, flex: '1 1 420px'}}>
        {tokens && <HStack gap={2} wrap="wrap">{tokens}</HStack>}
        <Heading level={1} textWrap="balance">{title}</Heading>
        {sub && <Text color="secondary">{sub}</Text>}
      </VStack>
      {actions && <HStack gap={2} wrap="wrap">{actions}</HStack>}
    </HStack>
  );
}

export function Panel({title, sub, end, children, padding = 6}: {
  title?: string;
  sub?: ReactNode;
  end?: ReactNode;
  children: ReactNode;
  padding?: 4 | 5 | 6;
}) {
  return (
    <Card padding={padding}>
      <VStack gap={4}>
        {(title || end) && (
          <HStack gap={3} wrap="wrap" hAlign="between" vAlign="center">
            <VStack gap={1} style={{minWidth: 0, flex: '1 1 300px'}}>
              {title && <Heading level={2} textWrap="balance">{title}</Heading>}
              {sub && <Text type="supporting" color="secondary">{sub}</Text>}
            </VStack>
            {end}
          </HStack>
        )}
        {children}
      </VStack>
    </Card>
  );
}

/** A tile with a label and one figure, for rows of headline numbers. */
export function Stat({label, value, note, tone}: {label: string; value: ReactNode; note?: string; tone?: number | null}) {
  return (
    <Card variant="muted" padding={3}>
      <VStack gap={0.5}>
        <Text type="supporting" color="secondary">{label}</Text>
        <Text size="xl" weight="bold" hasTabularNumbers>
          {tone != null ? <Signed value={tone}>{value}</Signed> : value}
        </Text>
        {note && <Text type="supporting" color="secondary">{note}</Text>}
      </VStack>
    </Card>
  );
}

export function Stats({children}: {children: ReactNode}) {
  return (
    <HStack gap={3} wrap="wrap">
      {Array.isArray(children)
        ? children.filter(Boolean).map((c, i) => <StackItem key={i} style={{flex: '1 1 150px'}}>{c}</StackItem>)
        : children}
    </HStack>
  );
}

/** A label over a figure, for small grids inside a card. */
export function Figure({label, value}: {label: string; value: ReactNode}) {
  return (
    <VStack gap={0.5}>
      <Text type="supporting" color="secondary">{label}</Text>
      <Text weight="semibold" hasTabularNumbers>{value}</Text>
    </VStack>
  );
}

/** Text coloured by the sign of a number: gains green, losses red, zero unchanged. */
export function Signed({value, children}: {value: number | null | undefined; children: ReactNode}) {
  const color = value == null || value === 0 ? undefined : value > 0 ? 'var(--color-text-success)' : 'var(--color-text-error)';
  return <Text type="inherit" style={color ? {color} : undefined}>{children}</Text>;
}

/**
 * A number that rolls up to its value when it first shows and glides to each
 * new value after. It eases out over about 0.8s and takes its value at once
 * when the person asks for reduced motion. Screen readers read the final value.
 */
export function CountUp({value, format}: {value: number; format: (n: number) => string}) {
  const [shown, setShown] = useState(() => (reducedMotion() ? value : 0));
  const from = useRef(shown);
  useEffect(() => {
    if (reducedMotion()) {
      from.current = value;
      setShown(value);
      return;
    }
    const start = performance.now();
    const begin = from.current;
    let frame = 0;
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / 800);
      const eased = 1 - Math.pow(1 - t, 3);
      const next = begin + (value - begin) * eased;
      from.current = next;
      setShown(t === 1 ? value : next);
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [value]);
  return (
    <>
      <Text type="inherit" aria-hidden="true">{format(shown)}</Text>
      <VisuallyHidden>{format(value)}</VisuallyHidden>
    </>
  );
}

const reducedMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

export function Mono({children, color}: {children: ReactNode; color?: 'secondary'}) {
  return <Text type="code" color={color}>{children}</Text>;
}

/** Starting money to final money, the second coloured by whether it grew. */
export function Became({from, to}: {from: number; to: number}) {
  return (
    <Text hasTabularNumbers>
      {inr(from)} to <Signed value={to - from}>{inr(to)}</Signed>
    </Text>
  );
}

export function Note({children}: {children: ReactNode}) {
  return <Text type="supporting" color="secondary">{children}</Text>;
}

// ── tokens for states ───────────────────────────────────────────────────────

type TokenColor = 'default' | 'red' | 'orange' | 'yellow' | 'green' | 'teal' | 'cyan' | 'blue' | 'purple' | 'pink' | 'gray';

const STEP_COLOR: Record<string, TokenColor> = {
  approved: 'green', rejected: 'red', 'under review': 'orange', under_review: 'orange', extracted: 'purple', draft: 'purple',
  done: 'green', failed: 'red', running: 'orange', queued: 'gray', allow: 'green', deny: 'red',
  buy: 'green', add: 'green', sell: 'red', trim: 'red', keep: 'gray', pass: 'green', fail: 'red',
};

export function StateToken({label, color}: {label: string; color?: TokenColor}) {
  return <Token label={label.replace(/_/g, ' ')} size="sm" color={color ?? STEP_COLOR[label] ?? 'gray'} />;
}

export function MarksToken({passed, outOf}: {passed: number; outOf: number}) {
  const color: TokenColor = passed === outOf ? 'green' : passed >= outOf - 1 ? 'purple' : 'orange';
  return <Token label={`${passed} of ${outOf}`} size="sm" color={color} description="backtest marks passed" />;
}

export const SimulatedToken = () => <Token label="Simulated money" size="sm" color="orange" />;
/** "Simulated, from 1 Dec", with what that means on hover. */
export function ReplayToken({from, through}: {from?: string | null; through?: string | null}) {
  const sameYear = from && new Date(from).getFullYear() === new Date().getFullYear();
  const label = from ? `Simulated, from ${sameYear ? dayMonth(from) : date(from)}` : 'Simulated';
  return (
    <Tooltip
      placement="below"
      content={
        <Text>
          {`Simulated${from ? ` from ${date(from)}` : ''}${through ? ` to ${date(through)}` : ''}. The strategy's real rules and Dhan costs were stepped through those past days one at a time, on each day's prices. No orders were placed and nobody approved the lists. It is not counted in the totals, the review list or the forward exam.`}
        </Text>
      }
    >
      <Token label={label} size="sm" color="purple" />
    </Tooltip>
  );
}

// ── the three states of a region that loads ─────────────────────────────────

/** Loads once and renders loading, error with a retry, or the data. */
export function Await<T>({load, deps = [], skeleton = 240, children}: {
  load: () => Promise<T>;
  deps?: unknown[];
  skeleton?: number;
  children: (data: T, reload: () => void) => ReactNode;
}) {
  const result = useLoad(load, deps);
  if (result.state === 'loading') return <Skeleton height={skeleton} radius={4} />;
  if (result.state === 'error') return <LoadError error={result.error} retry={result.retry} />;
  return <>{children(result.data, result.reload)}</>;
}

export function LoadError({error, retry}: {error: string; retry: () => void}) {
  return (
    <Card padding={6}>
      <EmptyState
        title="This did not load"
        description={`The server answered: ${error}. Check that quantforge serve is running, then try again.`}
        actions={<Button label="Try again" variant="primary" onClick={retry} />}
      />
    </Card>
  );
}

export function Empty({title, description, action}: {title: string; description?: string; action?: ReactNode}) {
  return <EmptyState title={title} description={description} actions={action} isCompact />;
}

// ── confirm dialog ──────────────────────────────────────────────────────────

export type Ask = {
  title: string;
  body?: ReactNode;
  /** A box the user must tick before confirming (paid runs, approvals). */
  check?: string;
  /** A text field; the answer is its text. */
  field?: string;
  /** Whether the text field must be filled. Default true when a field is asked for. */
  required?: boolean;
  confirm: string;
  danger?: boolean;
};

/** `ask(options)` opens the dialog and resolves to null (cancelled), true (confirmed) or the typed text. */
export function useAsk(): [ReactNode, (options: Ask) => Promise<null | true | string>] {
  const [open, setOpen] = useState<Ask | null>(null);
  const [text, setText] = useState('');
  const [ticked, setTicked] = useState(false);
  const settle = useRef<(answer: null | true | string) => void>(() => undefined);

  const ask = useCallback((options: Ask) => {
    setText('');
    setTicked(false);
    setOpen(options);
    return new Promise<null | true | string>(resolve => {
      settle.current = resolve;
    });
  }, []);

  const close = (answer: null | true | string) => {
    setOpen(null);
    settle.current(answer);
  };

  const needsText = open?.field && (open.required ?? true);
  const blocked = (open?.check && !ticked) || (needsText && !text.trim());

  const dialog = (
    <Dialog isOpen={open !== null} onOpenChange={isOpen => !isOpen && close(null)} purpose="form" width={480}>
      {open && (
        <VStack gap={4} padding={5}>
          <DialogHeader title={open.title} onOpenChange={isOpen => !isOpen && close(null)} hasDivider={false} />
          {open.body}
          {open.field && <TextArea label={open.field} value={text} onChange={setText} rows={3} isOptional={!(open.required ?? true)} />}
          {open.check && <CheckboxInput label={open.check} value={ticked} onChange={setTicked} />}
          <HStack gap={2} hAlign="end">
            <Button label="Cancel" variant="ghost" onClick={() => close(null)} />
            <Button
              label={open.confirm}
              variant={open.danger ? 'destructive' : 'primary'}
              isDisabled={Boolean(blocked)}
              onClick={() => close(open.field ? text.trim() || true : true)}
            />
          </HStack>
        </VStack>
      )}
    </Dialog>
  );
  return [dialog, ask];
}

// ── responsive ──────────────────────────────────────────────────────────────

/** True under 40rem, where wide tables no longer fit and rows stack instead. */
export function useNarrow(): boolean {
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

/** A table whose first column, the one that names the row, stays in view on a
 *  phone while the other columns scroll sideways. */
export function DataTable<T extends Record<string, unknown>>(props: TableProps<T>) {
  const narrow = useNarrow();
  const first = props.columns?.[0]?.key;
  const pin = useTableStickyColumns<T>({startKeys: narrow && first ? [String(first)] : undefined});
  return <Table {...props} plugins={{...props.plugins, sticky: pin}} />;
}

// ── the line chart ──────────────────────────────────────────────────────────

export type Series = {name: string; values: (number | null)[]; isBenchmark?: boolean};

const SERIES_COLORS = [
  'var(--color-accent)',
  'var(--color-text-pink)',
  'var(--color-text-teal)',
  'var(--color-text-orange)',
  'var(--color-text-blue)',
  'var(--color-text-cyan)',
];

/**
 * Lines over shared dates. The benchmark is dashed and grey; the others take
 * the accent colours in order. A pointer over the plot reads every line on that day.
 */
export function LineChart({dates, series, money = true, height = 280}: {
  dates: string[];
  series: Series[];
  money?: boolean;
  height?: number;
}) {
  const [at, setAt] = useState<number | null>(null);
  const width = 960;
  const pad = {top: 12, right: 16, bottom: 28, left: money ? 92 : 52};
  const drawn = series.filter(s => s.values.some(v => v != null));

  const {lo, hi} = useMemo(() => {
    const all = drawn.flatMap(s => s.values.filter((v): v is number => v != null));
    const min = Math.min(...all);
    const max = Math.max(...all);
    const spread = max - min || Math.abs(max) * 0.02 || 1;
    return {lo: min - spread * 0.05, hi: max + spread * 0.05};
  }, [drawn]);

  if (dates.length < 2 || drawn.length === 0) {
    return <Note>Not enough days recorded to draw a line yet.</Note>;
  }

  const x = (i: number) => pad.left + (i / (dates.length - 1)) * (width - pad.left - pad.right);
  const y = (v: number) => pad.top + (1 - (v - lo) / (hi - lo)) * (height - pad.top - pad.bottom);
  const label = (v: number) => (money ? inr(v) : count(Math.round(v)));
  const ticks = [0, 0.25, 0.5, 0.75, 1].map(t => lo + t * (hi - lo));
  const dateTicks = [0, Math.floor((dates.length - 1) / 2), dates.length - 1];
  let colour = 0;
  const colours = drawn.map(s => (s.isBenchmark ? 'var(--color-text-secondary)' : SERIES_COLORS[colour++ % SERIES_COLORS.length]));

  const path = (values: (number | null)[]) => {
    let d = '';
    let pen = false;
    values.forEach((v, i) => {
      if (v == null) {
        pen = false;
        return;
      }
      d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      pen = true;
    });
    return d;
  };

  const onMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - box.left) / box.width) * width;
    const i = Math.round(((px - pad.left) / (width - pad.left - pad.right)) * (dates.length - 1));
    setAt(Math.max(0, Math.min(dates.length - 1, i)));
  };

  return (
    <VStack gap={2}>
      <HStack gap={4} wrap="wrap">
        {drawn.map((s, i) => (
          <HStack key={s.name} gap={1.5} vAlign="center">
            <svg width="18" height="8" aria-hidden="true">
              <line x1="0" y1="4" x2="18" y2="4" style={{stroke: colours[i], strokeWidth: 2.5}} strokeDasharray={s.isBenchmark ? '4 3' : undefined} />
            </svg>
            <Text type="supporting" color="secondary">
              {s.name}
              {at != null && s.values[at] != null ? `: ${label(s.values[at] as number)}` : ''}
            </Text>
          </HStack>
        ))}
        {at != null && <Text type="supporting" weight="semibold">{dayMonth(dates[at])} {dates[at].slice(0, 4)}</Text>}
      </HStack>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        width="100%"
        role="img"
        aria-label={`${drawn.map(s => s.name).join(', ')} from ${dates[0]} to ${dates[dates.length - 1]}`}
        onPointerMove={onMove}
        onPointerLeave={() => setAt(null)}
        style={{display: 'block', touchAction: 'pan-y'}}
      >
        {ticks.map(t => (
          <g key={t}>
            <line x1={pad.left} x2={width - pad.right} y1={y(t)} y2={y(t)} style={{stroke: 'var(--color-border)'}} />
            <text x={pad.left - 8} y={y(t) + 4} textAnchor="end" style={{fill: 'var(--color-text-secondary)', fontSize: 12, fontFamily: 'var(--font-family-code)'}}>
              {label(t)}
            </text>
          </g>
        ))}
        {dateTicks.map(i => (
          <text key={i} x={x(i)} y={height - 8} textAnchor={i === 0 ? 'start' : i === dates.length - 1 ? 'end' : 'middle'}
            style={{fill: 'var(--color-text-secondary)', fontSize: 12, fontFamily: 'var(--font-family-code)'}}>
            {dates[i]}
          </text>
        ))}
        {drawn.map((s, i) => (
          <path key={s.name} d={path(s.values)} fill="none" strokeLinejoin="round"
            strokeDasharray={s.isBenchmark ? '6 4' : undefined}
            style={{stroke: colours[i], strokeWidth: s.isBenchmark ? 1.5 : 2.2}} />
        ))}
        {at != null && (
          <line x1={x(at)} x2={x(at)} y1={pad.top} y2={height - pad.bottom} style={{stroke: 'var(--color-border-emphasized)'}} />
        )}
      </svg>
    </VStack>
  );
}
