import { formatOdds } from "./coupon";
import { fantasyResultLabel } from "./fantasy";
import { fantasyPoints, type SlotView } from "./fantasySlip";
import type { GamePick, ReserveState } from "./twoGameTypes";

/**
 * The Fantasy reserve on the web (Batch 284), apart from any screen.
 *
 * From the week `FANTASY_RESERVE_FROM` names, a member may hold a 7th pick in slot 7. It
 * comes in only if a starter's match is called off (settles void), and then scores its own
 * result in that starter's place. The API decides all of that; these helpers only word it.
 * Nothing here is shown unless the week read says `reserve_available`.
 */
export const RESERVE_SLOT = 7;

/** What a tile says before the lock. */
export const RESERVE_HINT = "Comes in if a starter's match is called off";

/** Batch 294: the owner's void rule, under the hint, so "called off" has a deadline. */
export const RESERVE_DEADLINE = "A match not played by Monday 00:00 counts as called off.";

/** The picks count the bar and the card show: "4 of 6", or "4 of 6 + reserve". */
export function slipCount(starters: number, hasReserve: boolean): string {
  return hasReserve ? `${starters} of 6 + reserve` : `${starters} of 6`;
}

/** After the lock: "Came in for Hibs v Hearts", "Not needed" or "Waiting". */
export function reserveOutcome(state: ReserveState | undefined, covered: string | null): string {
  if (state === "came_in") return covered ? `Came in for ${covered}` : "Came in";
  if (state === "not_needed") return "Not needed";
  return "Waiting";
}

/** The fixture a reserve came in for, from the same member's picks: "Home v Away". */
export function coveredFixture(
  picks: readonly { slot: number | null; home: string; away: string }[],
  coversSlot: number | null | undefined,
): string | null {
  if (!coversSlot) return null;
  const starter = picks.find((pick) => pick.slot === coversSlot);
  return starter ? `${starter.home} v ${starter.away}` : null;
}

/**
 * The most a reserve can still add to the starters' "up to N pts".
 *
 * It scores only in place of a void starter, so: a reserve already in use adds what it
 * scored; a pending reserve adds its win when a starter is already void, or — while a
 * starter is still to play — what it would beat that starter by if the cheapest one were
 * called off. Otherwise it adds nothing, even if it won.
 */
export function reserveUpside(starters: readonly SlotView[], reserve: GamePick | null): number {
  if (!reserve) return 0;
  if (reserve.covers_slot) return reserve.result === "won" ? (reserve.points ?? 0) : 0;
  if (reserve.result !== "pending" || !reserve.frozen_odds) return 0;
  const own = fantasyPoints(reserve.frozen_odds) ?? 0;
  const held = starters.flatMap((view) => (view.pick ? [view.pick] : []));
  if (held.some((pick) => pick.result === "void")) return own;
  const pending = held
    .filter((pick) => pick.result === "pending")
    .map((pick) => (pick.frozen_odds ? (fantasyPoints(pick.frozen_odds) ?? 0) : 0));
  return pending.length > 0 ? Math.max(0, own - Math.min(...pending)) : 0;
}

export interface SharePick {
  home: string;
  away: string;
  runner_name: string;
  price: string | null;
  result: string;
  is_reserve?: boolean;
}

/**
 * Copy for chat (Batch 284): the member's Fantasy picks for the group chat, starters in
 * slot order and the reserve last, marked "(reserve)". A settled pick adds its result.
 */
export function buildFantasyShareText(
  picks: readonly SharePick[],
  context: { weekLabel: string; oddsFormat?: Parameters<typeof formatOdds>[1] },
): string {
  const starters = picks.filter((pick) => !pick.is_reserve);
  const reserve = picks.find((pick) => pick.is_reserve);
  const line = (pick: SharePick) => {
    const price = pick.price ? ` @ ${formatOdds(Number(pick.price), context.oddsFormat)}` : "";
    const base = `${pick.home} v ${pick.away} — ${pick.runner_name}${price}`;
    return pick.result === "pending" ? base : `${base} — ${fantasyResultLabel(pick.result)}`;
  };
  return [
    `My Fantasy picks — ${context.weekLabel}`,
    "",
    ...starters.map((pick, index) => `${index + 1}. ${line(pick)}`),
    ...(reserve ? [`${line(reserve)} (reserve)`] : []),
  ].join("\n");
}
