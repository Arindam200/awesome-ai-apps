// All times are shown in UTC, the same clock the routine schedules use.
// A fixed locale and time zone also keep server and browser output identical.

const LOCALE = "en-US";
const utc = (options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat(LOCALE, { timeZone: "UTC", ...options });

const DATE = utc({ month: "short", day: "numeric" });
const TIME = utc({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const WEEKDAY_DATE = utc({ weekday: "short", month: "short", day: "numeric" });
const INT = new Intl.NumberFormat(LOCALE);

export const fmtDate = (iso: string | number) => DATE.format(new Date(iso));
export const fmtTime = (iso: string | number) => TIME.format(new Date(iso));
export const fmtWeekdayDate = (iso: string | number) => WEEKDAY_DATE.format(new Date(iso));
export const fmtDateTime = (iso: string | number) => `${fmtDate(iso)}, ${fmtTime(iso)} UTC`;

export const fmtInt = (n: number) => INT.format(n);

/** Run costs are fractions of a cent, so small amounts keep four decimals. */
export function fmtUsd(n: number): string {
  if (n === 0) return "$0.00";
  return n < 1 ? `$${n.toFixed(4)}` : `$${n.toFixed(2)}`;
}

export function fmtDuration(seconds: number): string {
  if (seconds < 60) return `${Number(seconds.toFixed(1))}s`;
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds - m * 60);
  return s ? `${m}m ${s}s` : `${m}m`;
}

export function fmtTokens(n: number): string {
  if (n < 1000) return String(n);
  if (n < 1_000_000) return `${Number((n / 1000).toFixed(1))}k`;
  return `${Number((n / 1_000_000).toFixed(2))}M`;
}

export const plural = (n: number, one: string, many = `${one}s`) => `${fmtInt(n)} ${n === 1 ? one : many}`;

/** Only http(s) links from run records are ever rendered as links. */
export function safeUrl(url: string): string | null {
  try {
    const u = new URL(url);
    return u.protocol === "https:" || u.protocol === "http:" ? u.href : null;
  } catch {
    return null;
  }
}
