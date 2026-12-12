// Figures as the app shows them: rupees in the Indian grouping, dates as "4 Dec 2026".
const rupees = new Intl.NumberFormat('en-IN', {style: 'currency', currency: 'INR', maximumFractionDigits: 0});
const day = new Intl.DateTimeFormat('en-GB', {day: 'numeric', month: 'short', year: 'numeric'});
const shortDay = new Intl.DateTimeFormat('en-GB', {day: 'numeric', month: 'short'});
const whole = new Intl.NumberFormat('en-IN');

export const inr = (n: number | null | undefined) => (n == null ? '—' : rupees.format(n));
export const count = (n: number) => whole.format(n);

/** A signed percentage from a value already in percent: 1.234 → "+1.2%". */
export const signedPct = (n: number | null | undefined) =>
  n == null ? '—' : `${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(n).toFixed(1)}%`;

/** A percentage from a fraction: 0.1399 → "14.0%". */
export const pctOf = (f: number | null | undefined) => (f == null ? '—' : `${(f * 100).toFixed(1)}%`);

const asDate = (iso: string) => new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
export const date = (iso: string | null | undefined) => (iso ? day.format(asDate(iso)) : '—');
export const dayMonth = (iso: string | null | undefined) => (iso ? shortDay.format(asDate(iso)) : '—');
export const year = (iso: string) => iso.slice(0, 4);

export const daysBetween = (from: string, to: string) =>
  Math.round((asDate(to).getTime() - asDate(from).getTime()) / 86_400_000);

/** "Half Momentum 30 rebuild, half Low Volatility 30 rebuild" → "Half Momentum 30, half Low Volatility 30". */
export const strategyName = (title: string) =>
  title.replace(/ rebuild\b/g, '').replace(/ on the .*$/, '').trim();

const moment = new Intl.DateTimeFormat('en-GB', {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
/** "11 Dec, 14:05" in the viewer's time zone. */
export const when = (iso: string | null | undefined) => (iso ? moment.format(new Date(iso)) : '—');

/** "3 minutes ago", "2 hours ago", "4 days ago". */
export function ago(iso: string | null | undefined): string {
  if (!iso) return '—';
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 90) return 'just now';
  if (s < 5400) return `${Math.round(s / 60)} minutes ago`;
  if (s < 129600) return `${Math.round(s / 3600)} hours ago`;
  return `${Math.round(s / 86400)} days ago`;
}

const decimal = new Intl.NumberFormat('en-IN', {maximumFractionDigits: 2});
export const num = (n: number | null | undefined) => (n == null ? '—' : decimal.format(n));
/** A percentage already in percent, unsigned: 13.74 → "13.7%". */
export const pct = (n: number | null | undefined) => (n == null ? '—' : `${n.toFixed(1)}%`);
export const short = (text: string, n = 60) => (text.length > n ? `${text.slice(0, n - 1)}…` : text);
