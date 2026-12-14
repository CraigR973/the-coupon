import type { GameTarget } from "./twoGameTypes";

/**
 * Batch 267 (owner, 14 Dec 2026): a shortlist kept on the phone, for both games.
 *
 * A member stars fixtures on the Fantasy or Group screen to come back to, then picks from
 * the shortlist. Nothing is sent to the API. The list lives in this browser's local storage,
 * one per member, league, week and game, beside the week's lock time, so it is never shared
 * between devices: Safari and an installed app keep separate lists. A star reserves
 * nothing. Another member can still take a shortlisted Group fixture, and a Fantasy price is
 * checked only when a pick is saved.
 *
 * A list goes when its week locks, and every member's lists go at sign-out (`clearTokens`).
 */

const PREFIX = "coupon_shortlist.";
/** Far more than a week's card needs; only a damaged or hostile value ever reaches it. */
const MAX_FIXTURES = 200;
/** The newest lists by lock time are kept; a member has a handful of open weeks at most. */
const MAX_LISTS = 24;

interface StoredList {
  locks_at: string;
  fixtures: string[];
}
type Lists = Record<string, StoredList>;

const storageKey = (member: string) => `${PREFIX}${member}`;

/** One game of one league's week. */
export const shortlistKey = (target: GameTarget) =>
  `${target.league_id}/${target.week_id}/${target.game_kind}`;

function storage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

/**
 * Is this list's week still open? A lock time that cannot be read never deletes a list: the
 * page itself stops offering the shortlist once its own clock says the week has locked.
 */
function open(list: StoredList, now: number): boolean {
  const lock = Date.parse(list.locks_at);
  return !Number.isFinite(lock) || lock > now;
}

function parse(raw: string | null): Lists {
  if (!raw) return {};
  try {
    const value: unknown = JSON.parse(raw);
    const lists =
      value && typeof value === "object" ? (value as { lists?: unknown }).lists : undefined;
    if (!lists || typeof lists !== "object") return {};
    const parsed: Lists = {};
    for (const [key, list] of Object.entries(lists)) {
      const candidate = list as Partial<StoredList> | null;
      if (
        !candidate ||
        typeof candidate.locks_at !== "string" ||
        !Array.isArray(candidate.fixtures)
      )
        continue;
      parsed[key] = {
        locks_at: candidate.locks_at,
        fixtures: candidate.fixtures
          .filter((id): id is string => typeof id === "string")
          .slice(0, MAX_FIXTURES),
      };
    }
    return parsed;
  } catch {
    return {};
  }
}

function save(member: string, lists: Lists): void {
  const store = storage();
  if (!store) return;
  const kept = Object.entries(lists)
    .filter(([, list]) => list.fixtures.length > 0)
    .sort(([, a], [, b]) => (Date.parse(b.locks_at) || 0) - (Date.parse(a.locks_at) || 0))
    .slice(0, MAX_LISTS);
  try {
    if (kept.length === 0) store.removeItem(storageKey(member));
    else store.setItem(storageKey(member), JSON.stringify({ lists: Object.fromEntries(kept) }));
  } catch {
    // Storage full or refused: the shortlist is a convenience, and picking never needs it.
  }
}

/** The member's lists with every locked week's dropped, persisting the drop. */
function load(member: string, now = Date.now()): Lists {
  const raw = storage()?.getItem(storageKey(member)) ?? null;
  const lists = parse(raw);
  const live = Object.fromEntries(
    Object.entries(lists).filter(([, list]) => open(list, now)),
  );
  if (raw !== null && Object.keys(live).length !== Object.keys(lists).length)
    save(member, live);
  return live;
}

/** The fixtures this member has starred for this game, in the order they were starred. */
export function shortlistOf(member: string, target: GameTarget): string[] {
  return load(member)[shortlistKey(target)]?.fixtures ?? [];
}

/** Star a fixture, or take its star off; returns the list as it now stands. */
export function toggleShortlisted(
  member: string,
  target: GameTarget,
  locksAt: string,
  fixtureId: string,
): string[] {
  const lists = load(member);
  const key = shortlistKey(target);
  const current = lists[key]?.fixtures ?? [];
  const fixtures = current.includes(fixtureId)
    ? current.filter((id) => id !== fixtureId)
    : [...current, fixtureId].slice(0, MAX_FIXTURES);
  lists[key] = { locks_at: locksAt, fixtures };
  save(member, lists);
  return fixtures;
}

/** Forget one game's list: "Clear shortlist", or its week locking. */
export function forgetShortlist(member: string, target: GameTarget): void {
  const lists = load(member);
  if (!(shortlistKey(target) in lists)) return;
  delete lists[shortlistKey(target)];
  save(member, lists);
}

/** Sign-out: every member's shortlists on this browser go with the tokens. */
export function forgetShortlists(): void {
  const store = storage();
  if (!store) return;
  try {
    const keys: string[] = [];
    for (let index = 0; index < store.length; index += 1) {
      const key = store.key(index);
      if (key?.startsWith(PREFIX)) keys.push(key);
    }
    keys.forEach((key) => store.removeItem(key));
  } catch {
    /* storage unavailable — nothing to forget */
  }
}
