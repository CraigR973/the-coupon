import type {
  FixtureContext,
  PickMarket,
  PickOutcome,
  PickStatus,
  RoundFeeStatus,
} from "./types";

export type GameKind = "group" | "fantasy";
/** Batch 284: how a Fantasy reserve (slot 7) stands — still undecided, in use, or not. */
export type ReserveState = "pending" | "came_in" | "not_needed";
/** A member's reserve as their week's totals give it, only when they hold one. */
export interface ReserveTotals {
  state: ReserveState;
  covers_slot: number | null;
  result: string;
}
export interface GameTarget {
  league_id: string;
  week_id: string;
  game_kind: GameKind;
}
export interface WeekFee {
  league_id: string;
  week_id: string;
  week_label: string;
  billing_starts_at: string;
  billing_ends_at: string;
  obligation_pence: number;
  amount_owed_pence: number;
  paid_through: boolean;
  pooled_credit_pence: number;
  payment_url: string | null;
  destination: string;
  obligations: {
    week_id: string | null;
    week_label: string | null;
    remaining_pence: number;
  }[];
  /**
   * The league's Monzo link is failing, so a link payment may show late (Batch 293).
   * Absent from an older API.
   */
  payments_delayed?: boolean;
}
export interface GamePick {
  id: string;
  fixture_id: string;
  player_id: string;
  market: string;
  outcome: string;
  runner_name: string;
  revision: number;
  operation_id: string;
  result: string;
  frozen_odds?: string;
  quoted_at?: string;
  provider?: string;
  bookmaker?: string;
  points?: number;
  is_reserve?: boolean;
  covers_slot?: number | null;
  reserve_state?: ReserveState;
}
export interface GameEntry {
  league_id: string;
  week_id: string;
  game_id: string;
  game_kind: GameKind;
  revision: number;
  operation_id: string | null;
  pick: GamePick | null;
  slot?: number;
}
export interface GameCard extends GameTarget {
  game_id: string;
  week_label: string;
  week_number: string;
  destination: string;
  opens_at: string;
  locks_at: string;
  entry_state: string;
  purpose: string;
  archived: boolean;
  fee: WeekFee;
  coverage_state: string;
  result_version: number;
  progress: {
    picked_count?: number;
    member_count?: number;
    missing_contributors?: number;
    slots_filled?: number;
  };
  result: {
    status?: string;
    entry_result?: string;
    final: boolean;
    provisional?: boolean;
    /** Batch 294: a pick has waited 4 h past kick-off for its result. Sent only when true. */
    late?: boolean;
    weekly_points?: number;
    /** Fantasy: how many of the member's picks won, of `slots_filled` (Batch 239 reads it). */
    won?: number;
    slots_filled?: number;
  };
  members?: GameCardMember[];
  winner_ids?: string[];
  my_entry?: GameEntry;
  slots?: GameEntry[];
  /** Batch 283: whether this Fantasy week takes a reserve, and the caller's slot 7. */
  reserve_available?: boolean;
  /** Batch 294: the API applies the Monday 00:00 void rule. Absent from an older API. */
  void_rule?: boolean;
  reserve?: GameEntry | null;
}
interface GameCardMember {
  player_id: string;
  display_name: string;
  weekly_points: number;
  entry_result: string;
  reserve?: ReserveTotals;
}
export interface FantasyResultsPick {
  slot: number;
  fixture_id: string;
  home: string;
  away: string;
  competition: string;
  kickoff_at: string;
  market: PickMarket;
  outcome: PickOutcome;
  runner_name: string;
  price: string;
  result: PickStatus;
  points: number;
  is_reserve?: boolean;
  covers_slot?: number | null;
  reserve_state?: ReserveState;
}
/** The week results read adds picks in slot order from the Fantasy lock. */
export interface FantasyResultsCard extends GameCard {
  members?: (GameCardMember & { picks?: FantasyResultsPick[] })[];
}

export interface MemberWeekPick extends Omit<FantasyResultsPick, "slot" | "price" | "points"> {
  slot: number | null;
  price: string | null;
  points: number | null;
}

interface MemberWeekGame {
  status: string;
  locks_at: string;
}

export interface MemberWeek {
  week_id: string;
  week_label: string;
  week_number: string;
  format: "legacy" | "two_game";
  destination: string;
  legacy: (MemberWeekGame & { pick: MemberWeekPick | null }) | null;
  group: (MemberWeekGame & {
    game_id: string;
    destination: string;
    pick: MemberWeekPick | null;
    result: string;
    final: boolean;
  }) | null;
  fantasy: (MemberWeekGame & {
    game_id: string;
    destination: string;
    revealed: boolean;
    picks: FantasyResultsPick[] | null;
    totals: {
      entered: boolean;
      slots_filled: number;
      entry_result: string;
      weekly_points: number;
      pending: number;
      won: number;
      lost: number;
      void: number;
      reserve?: ReserveTotals;
    } | null;
    final: boolean;
  }) | null;
}

export interface MemberWeeks {
  league_id: string;
  player_id: string;
  display_name: string;
  season: number;
  server_now: string;
  weeks: MemberWeek[];
}
export interface LegacyGameCard {
  format: "legacy";
  league_id: string;
  week_id: string;
  destination: string;
  starts_on: string;
  week_number: string;
  status: string;
  locks_at: string;
  can_pick: boolean;
  archived: boolean;
  picks_open_at: string | null;
  picked_count: number;
  my_pick: {
    id: string;
    player_id: string;
    fixture_id: string;
    runner_name: string;
    market: PickMarket;
    outcome: PickOutcome;
    odds: string;
    result: PickStatus;
    points: number | null;
  } | null;
  fee: RoundFeeStatus | null;
}
export interface LeagueGames {
  league_id: string;
  slug: string;
  name: string;
  two_games_enabled: boolean;
  suspended: boolean;
  server_now: string;
  games: GameCard[];
  legacy_rounds: LegacyGameCard[];
  next_cursor: string | null;
  next_game_state: "known" | "pending";
  next_game_opens_at: string | null;
  season_stats: { total_points: number; rank: number } | null;
  weekly_form: {
    week_id: string;
    week_label: string;
    format: string;
    destination: string;
    status: string;
    weekly_points: number;
  }[];
}
export interface GroupFixture {
  fixture_id: string;
  home: string;
  away: string;
  competition_id: string;
  /** Batch 234: the competition's display name, as the legacy slate gives it. */
  competition?: string;
  /** Batch 234: both clubs' table position and recent form, or null. */
  context?: FixtureContext | null;
  kickoff_at: string;
  status: string;
  eligible: boolean;
  allowed_markets: { market: string; outcomes: string[] }[];
  claim: {
    player_id: string;
    display_name: string;
    market: string;
    outcome: string;
    runner_name: string;
    result: string;
  } | null;
}
export interface GroupGame extends GameTarget {
  game_id: string;
  week_label: string;
  week_number: string;
  destination: string;
  opens_at: string;
  locks_at: string;
  entry_state: string;
  coverage_state: string;
  fixtures: GroupFixture[];
  my_entries: GamePick[];
  progress: { picked_count: number; member_count: number; all_picked: boolean };
  /** Batch 234: the members still to pick, named, on the progress count's audience. */
  still_to_pick?: { player_id: string; display_name: string }[];
  /** Batch 294: `late` is sent, as true, only once a pick waits 4 h past kick-off. */
  result: { status: string; final: boolean; late?: boolean };
  fee: WeekFee;
}
export const gamePath = (target: GameTarget) =>
  `/api/v1/leagues/${target.league_id}/weeks/${target.week_id}/games/${target.game_kind}`;
export const gameQueryKey = (member: string, target: GameTarget) =>
  [
    "two-games",
    member,
    target.league_id,
    target.week_id,
    target.game_kind,
  ] as const;
export interface FantasyFixture {
  fixture_id: string;
  home: string;
  away: string;
  competition_id: string;
  /** Batch 234: the competition's display name, as the legacy slate gives it. */
  competition?: string;
  /** Batch 234: both clubs' table position and recent form, or null. */
  context?: FixtureContext | null;
  kickoff_at: string;
  status: string;
  eligible: boolean;
  quote: {
    prices: { market: string; outcome: string; odds: string }[];
    provider: string;
    bookmaker: string;
    observed_at: string | null;
    age_seconds: number | null;
    availability: string;
    degraded: boolean;
  };
}
export interface FantasyGame extends GameTarget {
  game_id: string;
  week_label: string;
  destination: string;
  opens_at: string;
  locks_at: string;
  window_start: string;
  window_end: string;
  entry_state: string;
  coverage_state: string;
  fixtures: FantasyFixture[];
  slots: GameEntry[];
  progress: { filled_count: number; slot_count: number; partial: boolean };
  /** Batch 294: `late` is sent, as true, only once a pick waits 4 h past kick-off. */
  result: { status: string; points: number; provisional: boolean; late?: boolean };
  fee: WeekFee;
  /** Batch 283: whether this week takes a reserve; `slots` stays the six starters. */
  reserve_available?: boolean;
  /** Batch 294: the API applies the Monday 00:00 void rule. Absent from an older API. */
  void_rule?: boolean;
  /** The reserve slot (7), when the week takes one. */
  reserve?: GameEntry | null;
}
/** Both slots after a reserve swap (Batch 283); `revision` is the reserve's. */
export interface FantasySwap {
  starter: GameEntry;
  reserve: GameEntry;
  revision: number;
  operation_id: string;
}
