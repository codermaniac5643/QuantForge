// Requests to the QuantForge server. Sign-in is a cookie; every change carries
// the CSRF token from the qf_csrf cookie. A 401 sends the browser to sign in.
import {useCallback, useEffect, useState} from 'react';

function csrfToken(): string {
  const match = document.cookie.match(/(?:^|;\s*)qf_csrf=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : '';
}

async function problem(r: Response): Promise<string> {
  const body = await r.json().catch(() => ({}));
  return typeof body.detail === 'string' ? body.detail : r.statusText || `error ${r.status}`;
}

export async function send(path: string, init: RequestInit = {}): Promise<Response> {
  const method = (init.method ?? 'GET').toUpperCase();
  const headers = new Headers(init.headers);
  if (method !== 'GET' && method !== 'HEAD') headers.set('X-CSRF-Token', csrfToken());
  const r = await fetch(path, {...init, method, headers, credentials: 'same-origin'});
  if (r.status === 401) {
    location.href = `/signin/?next=${encodeURIComponent(location.pathname + location.hash)}`;
    throw new Error('signed out');
  }
  return r;
}

export async function get<T>(path: string): Promise<T> {
  const r = await send(path);
  if (!r.ok) throw new Error(await problem(r));
  return r.json() as Promise<T>;
}

export async function post<T>(path: string, body: unknown): Promise<T> {
  const r = await send(path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(await problem(r));
  return r.json() as Promise<T>;
}

export type Loaded<T> =
  | {state: 'loading'}
  | {state: 'error'; error: string; retry: () => void}
  | {state: 'ready'; data: T; reload: () => void};

/** Loads once on mount; the result says which of the three states the region is in. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[] = []): Loaded<T> {
  const [result, setResult] = useState<Loaded<T>>({state: 'loading'});
  const [turn, setTurn] = useState(0);
  const again = useCallback(() => setTurn(t => t + 1), []);
  useEffect(() => {
    let live = true;
    setResult({state: 'loading'});
    load().then(
      data => live && setResult({state: 'ready', data, reload: again}),
      (e: unknown) => live && setResult({state: 'error', error: e instanceof Error ? e.message : String(e), retry: again}),
    );
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [turn, ...deps]);
  return result;
}

// ── the shapes the overview reads ───────────────────────────────────────────

export type AccountFacts = {
  account: string;
  /** Set on replays: past days stepped through on past prices, never live trading. */
  replay?: boolean;
  replay_from?: string | null;
  replay_through?: string | null;
  start: string;
  starting_capital: number;
  as_of: string | null;
  frozen: boolean;
  value: number;
  cash_share_pct: number;
  return_since_start_pct: number;
  worst_drawdown_pct: number;
  orders_waiting: number;
  benchmark_label: string;
  benchmark_return_since_start_pct: number | null;
  exam_day: number | null;
  exam_verdict_checkpoint: string | null;
  next_review: string | null;
  alerts_breached: {alert: string; value: number; limit: number}[];
  error?: string;
};

export type Overview = {
  accounts: AccountFacts[];
  money: number;
  reviews_waiting: {account: string; orders: number}[];
  approvals_waiting: number | null;
  alerts: number;
  frozen: string[];
  data_through: string | null;
  data_age_days: number | null;
  next_review: string | null;
};

export type StrategyRun = {
  id: string;
  first_day: string;
  last_day: string;
  cost_profile: string;
  starting_capital: number;
  final_capital: number;
};

export type StrategyItem = {id: string; title: string; kind: string; runs: StrategyRun[]; accounts: string[]};

export type Score = {
  passed: number;
  out_of: number;
  starting_capital: number;
  final_capital: number;
  benchmark_final_capital: number;
  strategy: {annual_return: number; max_drawdown: number; sharpe_ratio: number};
};

export type StrategyDetail = StrategyItem & {run: string | null; score: Score | null};

export type SystemFacts = {
  today: string;
  live_prices: number;
  live_newest: string | null;
  feed_stale_after_seconds: number;
};

export type AgentNote = {day: string | null; text: string | null};

/** Sends a file as the raw request body (the PDF upload). */
export async function postFile<T>(path: string, file: File): Promise<T> {
  const r = await send(path, {method: 'POST', headers: {'Content-Type': 'application/pdf'}, body: file});
  if (!r.ok) throw new Error(await problem(r));
  return r.json() as Promise<T>;
}

export async function getText(path: string): Promise<string> {
  const r = await send(path);
  if (!r.ok) throw new Error(await problem(r));
  return r.text();
}

// ── research ────────────────────────────────────────────────────────────────

export type Job = {
  id: string;
  kind: string;
  label: string;
  by: string;
  state: 'queued' | 'running' | 'done' | 'failed';
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  exit_code: number | null;
  output: string;
  subject: string | null;
};

export type SpecSummary = {
  id: string;
  version: number;
  variant: string;
  status: string;
  completeness: string | null;
  reviewed_by: string | null;
  created_at: string;
};

export type PaperItem = {
  id: string;
  title: string;
  arxiv_id: string | null;
  state: string;
  sources: {source_name?: string; source_url?: string}[];
  updated_at: string;
  has_pdf: boolean;
  specs: SpecSummary[];
  step: string;
  job: Job | null;
};

export type PaperDetail = PaperItem & {
  abstract: string | null;
  doi: string | null;
  authors: (string | {name: string})[];
  created_at: string;
  jobs: Job[];
  extraction_cost: string;
};

export type Spec = {
  strategy_id: string;
  paper_id: string;
  version: number;
  variant: string;
  status: string;
  completeness_class: string | null;
  extracted_by: string | null;
  reviewed_by: string | null;
  load_error: string | null;
  checklist: {number: number; description: string; passed: boolean; detail: string}[];
  checklist_passed: boolean;
  sheet: string;
};

// ── backtests ───────────────────────────────────────────────────────────────

export type BacktestCase = {
  case: string;
  starting_capital: number;
  final_capital: number;
  cagr_pct: number;
  max_drawdown_pct: number;
  first_day: string;
  last_day: string;
};

export type Backtest = BacktestCase & {id: string; cases: BacktestCase[]; created_at: string | null; has_report: boolean};

export type BacktestDetail = Backtest & {
  report: string | null;
  curve: {dates: string[]; series: {case: string; equity: (number | null)[]}[]};
};

export type Contract = {name: string; title: string; bar: string | null; spec: string | null};

export type FullScore = Score & {
  run: string;
  case: string;
  protocol: string;
  benchmark: string;
  benchmark_note: string;
  error?: string;
  held_benchmark: Record<string, number>;
  strategy: Record<string, number> & Score['strategy'];
  marks: {mark: string; passed: boolean | null}[];
  periods: string[];
  curve: {dates: string[]; strategy: number[]; benchmark: number[]} | null;
};

export type FullRun = StrategyRun & {
  experiment: string | null;
  case: string;
  currency: string;
  cagr_pct: number;
  max_drawdown_pct: number;
  sharpe: number;
  costs_paid: number;
  created_at: string;
};

export type StrategyListItem = {
  id: string;
  kind: string;
  file: string;
  title: string;
  variant: string | null;
  bar: string | null;
  spec_id: string | null;
  spec_note: string | null;
  paper_id: string | null;
  sources: string[];
  components: string[];
  runs: FullRun[];
  accounts: string[];
  paper: {id: string; title: string} | null;
};

export type StrategyPage = StrategyListItem & {
  rules: string;
  run: string | null;
  score: FullScore | null;
  account_facts: (AccountFacts & {exam_checkpoints?: Record<string, string>; gap_to_benchmark_pct?: number})[];
  exam: {checkpoint_months: number[] | null; verdict_months: number | null; benchmark: string | null; source: string | null};
};

// ── paper trading ───────────────────────────────────────────────────────────

export type Holding = {
  asset: string;
  units: number;
  price: number;
  value: number;
  live: {ltp: number; prev_close: number | null; updated_at: string | null} | null;
  live_value: number | null;
};

export type Fill = {date: string; asset: string; units: number; price: number; cost: number; reason?: string};

export type Decision = {decided: string; decision: 'approved' | 'rejected'; by: string; at: string; late?: boolean; note?: string};

export type ReviewOrder = {
  asset: string;
  action: string;
  held_value: number;
  target_value: number;
  change: number;
  held_units: number;
  last_price: number | null;
};

export type Waiting = {decided: string; through: string | null; orders: ReviewOrder[]};

export type AccountDetail = {
  facts: AccountFacts & {
    cash: number;
    frozen_reason: string | null;
    drawdown_from_peak_pct: number;
    gap_to_benchmark_pct?: number;
    holdings: number;
    costs_paid: number;
  };
  account: Record<string, unknown>;
  holdings: Holding[];
  fills: Fill[];
  fills_total: number;
  notes: string[];
  settings: unknown;
  review: Waiting | null;
  decisions: Decision[];
  curve: {dates: string[]; equity: number[]; benchmark: (number | null)[]; benchmark_name: string};
};

export type ReviewAccount = {
  account: string;
  waiting: Waiting | null;
  decisions: Decision[];
  fill_day?: string;
  deadline?: string;
  cash?: number | null;
  equity?: number | null;
  buys?: number;
  sells?: number;
};

export type Reviews = {accounts: ReviewAccount[]; now: string};

// ── the agent ───────────────────────────────────────────────────────────────

export type Approval = {
  id: string;
  tool: string;
  account: string | null;
  arguments: Record<string, unknown>;
  requested_by: string;
  reason: string;
  requested_at: string;
  expires_at: string;
};

export type Spend = {model: string; enabled: boolean; spent_usd: number; limit_usd: number; remaining_usd: number; calls: number};

export type ChatTurn = {
  reply: string;
  notes: string[];
  calls: {decision: string; outcome: string; reason: string; approval_id: string | null}[];
};

export type Audit = {
  agent: {at: string; actor: string; role: string; tool: string; event: string; decision: string; outcome: string; account: string | null; reason: string}[];
  sign_in: {at: string; username: string; event: string; detail: string | null}[];
};

export type SystemFull = SystemFacts & {
  prices_through: string | null;
  charts_through: string | null;
  upstox_token_saved_at: string | null;
  calendar: {next_holidays: string[]} | null;
  upstox_web_login?: boolean;
  scheduler?: {
    day: string;
    update_done: boolean;
    update_attempts: number;
    feed_running: boolean;
    feed_waiting_for_login: boolean;
  } | null;
};
