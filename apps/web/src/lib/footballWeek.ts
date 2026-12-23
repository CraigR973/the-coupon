import { formatInTimeZone } from 'date-fns-tz';
import { formatCalendarDate } from './time';

/**
 * Which football week the Results tab opens on (Batch 275, owner decision 23 Dec 2026).
 *
 * A football week here is the API's (Batch 274): Monday to Sunday in London, named by its
 * Saturday. It is **not** the league's Wednesday-to-Tuesday scoring week.
 *
 * - Monday to Friday, the tab opens on last weekend's week — the one whose Saturday has
 *   just gone.
 * - Saturday and Sunday, it opens on this weekend's week.
 * - If that week holds no results, the page falls back to the newest week that does
 *   (that half lives in `FootballPage`, because it needs the API's answer).
 *
 * **Always on the London clock.** Which day it is decides the week, and a member's
 * browser may be in any zone — or in British Summer Time at 00:30 on a Saturday while UTC
 * still says Friday. So the date is taken in Europe/London from an instant, never from
 * the browser's `getDay()` or from UTC. Every function takes the instant as an argument,
 * so a test can name the moment instead of waiting for it.
 */

export const LONDON = 'Europe/London';

/** `YYYY-MM-DD` arithmetic on calendar dates, done in UTC so no zone can shift a day. */
function toUtcDate(day: string): Date {
  const [year, month, date] = day.split('-').map(Number);
  return new Date(Date.UTC(year, month - 1, date));
}

function fromUtcDate(at: Date): string {
  return at.toISOString().slice(0, 10);
}

/** The calendar date `days` after `day` (negative goes back). */
export function addDays(day: string, days: number): string {
  const at = toUtcDate(day);
  at.setUTCDate(at.getUTCDate() + days);
  return fromUtcDate(at);
}

/** Today's date in London at the instant `now`, as `YYYY-MM-DD`. */
export function londonToday(now: Date): string {
  return formatInTimeZone(now, LONDON, 'yyyy-MM-dd');
}

/**
 * The Saturday of the week the Results tab opens on, before any results are known.
 *
 * Saturday is this weekend's. Sunday is yesterday's Saturday — still this weekend.
 * Monday to Friday is the Saturday just gone: two days back on a Monday, six on a Friday.
 */
export function openingSaturday(now: Date): string {
  const today = londonToday(now);
  const weekday = toUtcDate(today).getUTCDay();
  const back = weekday === 6 ? 0 : weekday + 1;
  return addDays(today, -back);
}

/**
 * A `?week=` (or the older `?date=`) value the API can answer, or `undefined`.
 *
 * Only a real calendar date in the years the API names (1900–2999, Batch 274) passes: a
 * typed `banana`, `2026-02-30` or a year the API would refuse with a 422 falls back to the
 * opening rule instead of an error screen.
 */
export function parseWeekParam(value: string | null | undefined): string | undefined {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return undefined;
  const year = Number(value.slice(0, 4));
  if (year < 1900 || year > 2999) return undefined;
  if (fromUtcDate(toUtcDate(value)) !== value) return undefined;
  return value;
}

/** `Sat 19 Dec` — a week chip, where a season of them share one row. */
export function weekShort(saturday: string): string {
  return formatCalendarDate(saturday, 'EEE d MMM');
}

/** `Saturday 19 December 2026` — the week's whole name, for a screen reader. */
export function weekLong(saturday: string): string {
  return formatCalendarDate(saturday, 'EEEE d MMMM yyyy');
}

/** `Mon 14 – Sun 20 Dec 2026` — the days a week covers, written once. */
export function weekRange(startsOn: string, endsOn: string): string {
  const sameMonth = startsOn.slice(0, 7) === endsOn.slice(0, 7);
  const sameYear = startsOn.slice(0, 4) === endsOn.slice(0, 4);
  const start = formatCalendarDate(
    startsOn,
    sameMonth ? 'EEE d' : sameYear ? 'EEE d MMM' : 'EEE d MMM yyyy',
  );
  return `${start} – ${formatCalendarDate(endsOn, 'EEE d MMM yyyy')}`;
}
