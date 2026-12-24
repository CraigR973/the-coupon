import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { FantasyMemberRow, FantasyWeekPage } from "../pages/FantasyWeekPage";
import { GameIntentContext } from "../hooks/useGameIntents";
import { GameIntents } from "../lib/gameIntents";
import { ApiError, NetworkError } from "../lib/api";
import {
  buildFantasyShareText,
  coveredFixture,
  reserveOutcome,
  reserveUpside,
  slipCount,
} from "../lib/fantasyReserve";
import type { SlotView } from "../lib/fantasySlip";
import {
  gamePath,
  type FantasyGame,
  type FantasyResultsCard,
  type FantasyResultsPick,
  type FantasySwap,
  type GameEntry,
  type GamePick,
} from "../lib/twoGameTypes";

/**
 * Batch 284 — the Fantasy reserve on the web.
 *
 * Slot 7 is the member's optional reserve. It shows only when the week read says
 * `reserve_available`; it saves like any slot (with the moved-price confirm); it trades
 * places with a starter from either tile before the lock; and after the lock it reads
 * "Came in for …", "Not needed" or "Waiting".
 */

const target = { league_id: "league-a", week_id: "week-a", game_kind: "fantasy" as const };
const resultsPath = "/api/v1/leagues/league-a/weeks/week-a/results";
const swapPath = `${gamePath(target)}/swap`;
const { api, clock } = vi.hoisted(() => ({ api: vi.fn(), clock: { locked: false } }));
vi.mock("../lib/api", async (original) => ({
  ...(await original<typeof import("../lib/api")>()),
  apiFetch: api,
}));
vi.mock("../contexts/AuthContext", () => ({
  useAuth: () => ({ player: { id: "alice" } }),
}));
vi.mock("../hooks/useGameRoute", () => ({ useGameRoute: () => target }));
vi.mock("../hooks/useExpiry", () => ({
  useExpiry: (value: string) => value === "opens" || (value === "locks" && clock.locked),
}));

const pick = (slot: number, fixture: number, extra: Partial<GamePick> = {}): GamePick => ({
  id: `pick-${fixture}`,
  fixture_id: `fixture-${fixture}`,
  player_id: "alice",
  market: "MATCH_ODDS",
  outcome: "HOME",
  runner_name: `Home ${fixture} to win`,
  revision: 1,
  operation_id: `op-${fixture}`,
  result: "pending",
  frozen_odds: "2.0000",
  points: 0,
  ...(slot === 7 ? { is_reserve: true, covers_slot: null, reserve_state: "pending" } : {}),
  ...extra,
});
const entry = (slot: number, held: GamePick | null = null): GameEntry => ({
  ...target,
  slot,
  game_id: "game-a",
  revision: held ? 1 : 0,
  operation_id: null,
  pick: held,
});

/** Slot → entry, as the slot reads answer. Starters on fixtures 1–6, the reserve on 7. */
let entries: Record<number, GameEntry>;
function fill(starters: number[], reserve: GamePick | null) {
  entries = {};
  for (let slot = 1; slot <= 7; slot++) entries[slot] = entry(slot);
  for (const slot of starters) entries[slot] = entry(slot, pick(slot, slot));
  if (reserve) entries[7] = entry(7, reserve);
}

function game(reserveAvailable = true, extra: Partial<FantasyGame> = {}): FantasyGame {
  return {
    ...target,
    game_id: "game-a",
    week_label: "2026-11-21",
    destination: "/",
    opens_at: "opens",
    locks_at: "locks",
    window_start: "2026-11-21T12:30:00Z",
    window_end: "2026-11-23T00:00:00Z",
    entry_state: "open",
    coverage_state: "complete",
    slots: [1, 2, 3, 4, 5, 6].map((slot) => entries[slot]),
    progress: { filled_count: 6, slot_count: 6, partial: false },
    result: { status: "pending", points: 0, provisional: true },
    fee: {
      league_id: "league-a",
      week_id: "week-a",
      week_label: "2026-11-21",
      billing_starts_at: "2026-11-16T00:00:00Z",
      billing_ends_at: "2026-11-23T00:00:00Z",
      obligation_pence: 100,
      amount_owed_pence: 0,
      paid_through: true,
      pooled_credit_pence: 0,
      payment_url: null,
      destination: "/",
      obligations: [],
    },
    fixtures: [1, 2, 3, 4, 5, 6, 7, 8].map((i) => ({
      fixture_id: `fixture-${i}`,
      home: `Home ${i}`,
      away: `Away ${i}`,
      competition_id: "synthetic",
      kickoff_at: "2026-11-21T15:00:00Z",
      status: "pending",
      eligible: true,
      quote: {
        prices: [{ market: "MATCH_ODDS", outcome: "HOME", odds: "2.1500" }],
        provider: "synthetic",
        bookmaker: "Bet365",
        observed_at: "2026-11-21T11:50:00Z",
        age_seconds: 0,
        availability: "available",
        degraded: false,
      },
    })),
    reserve_available: reserveAvailable,
    reserve: reserveAvailable ? entries[7] : null,
    ...extra,
  };
}

let swap: (body: Record<string, unknown>) => Promise<FantasySwap>;
function serve(current: () => FantasyGame) {
  api.mockImplementation(async (path: string, options?: { body?: string }) => {
    if (path === gamePath(target)) return current();
    if (path === swapPath) return swap(JSON.parse(options?.body ?? "{}"));
    if (path === resultsPath) return { fantasy: null };
    const slot = Number(path.split("/").at(-1));
    return entries[slot];
  });
}

function mount(
  write = vi.fn<(path: string, body: unknown) => Promise<GameEntry>>(
    async (path) => entries[Number(path.split("/").at(-1))],
  ),
) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const engine = new GameIntents("alice", {
    member: () => "alice",
    read: async (path) => entries[Number(path.split("/").at(-1))],
    write,
    changed: async () => {},
  });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <GameIntentContext.Provider value={engine}>
          <FantasyWeekPage />
        </GameIntentContext.Provider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { write, engine };
}

const reserveTile = () => screen.getByRole("article", { name: "Fantasy reserve" });
const slotTile = (n: number) => screen.getByRole("article", { name: `Fantasy slot ${n}` });

beforeEach(() => {
  api.mockReset();
  clock.locked = false;
  swap = async () => {
    throw new Error("unexpected swap");
  };
});
afterEach(() => {
  vi.restoreAllMocks();
});

describe("Fantasy reserve on the week screen", () => {
  it("shows nothing new until the week read says reserve_available", async () => {
    fill([1, 2, 3, 4, 5, 6], null);
    serve(() => game(false));
    mount();
    await waitFor(() => expect(within(slotTile(6)).getByText("Home 6 to win")).toBeTruthy());
    expect(screen.queryByRole("article", { name: "Fantasy reserve" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Make reserve/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Copy for chat/ })).toBeNull();
    expect(api.mock.calls.some(([path]) => String(path).endsWith("/slots/7"))).toBe(false);
    expect(screen.getByText("6 of 6 slots · Waiting for results")).toBeTruthy();
    // With six in and no reserve, a seventh price still asks which pick to swap.
    fireEvent.click(screen.getByRole("button", { name: "Choose Home 7 to win at 2.1500" }));
    expect(await screen.findByText(/Your six picks are in\./)).toBeTruthy();
  });

  it("adds a 7th tile marked Reserve, and a price tapped with six in saves to it", async () => {
    fill([1, 2, 3, 4, 5, 6], null);
    serve(() => game());
    const { write } = mount();
    const tile = await waitFor(() => reserveTile());
    expect(tile).toHaveTextContent("Reserve · Comes in if a starter's match is called off");
    await waitFor(() => expect(within(tile).getByRole("button", { name: /Pick/ })).toBeTruthy());
    expect(screen.getByRole("button", { name: /Your picks 6 of 6/ })).not.toHaveTextContent("reserve");
    fireEvent.click(screen.getByRole("button", { name: "Choose Home 7 to win at 2.1500" }));
    await waitFor(() => expect(write).toHaveBeenCalledTimes(1));
    expect(write.mock.calls[0][0]).toBe(`${gamePath(target)}/slots/7`);
    expect(write.mock.calls[0][1]).toMatchObject({ fixture_id: "fixture-7", odds: "2.1500" });
  });

  it("asks again before saving the reserve at a moved price", async () => {
    fill([1, 2, 3, 4, 5, 6], null);
    serve(() => game());
    const write = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiError(409, "Confirm price", {
          code: "PRICE_MOVED",
          ...target,
          slot: 7,
          current_odds: "3.2500",
        }),
      )
      .mockResolvedValue(entry(7, pick(7, 7)));
    mount(write);
    await waitFor(() => reserveTile());
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Choose Home 7 to win at 2.1500" })).toBeEnabled(),
    );
    fireEvent.click(screen.getByRole("button", { name: "Choose Home 7 to win at 2.1500" }));
    const confirm = await screen.findByRole("button", { name: "Confirm odds 3.25 for reserve" });
    expect(
      screen.getByRole("group", { name: "Price confirmation for reserve" }),
    ).toHaveTextContent("The price changed to 3.25.");
    await waitFor(() => expect(confirm).toBeEnabled());
    fireEvent.click(confirm);
    await waitFor(() => expect(write).toHaveBeenCalledTimes(2));
    expect(write.mock.calls[1][0]).toBe(`${gamePath(target)}/slots/7`);
    expect(write.mock.calls[1][1]).toMatchObject({ fixture_id: "fixture-7", odds: "3.2500" });
  });

  it("reads n of 6 + reserve once a reserve is saved", async () => {
    fill([1, 2, 3, 4, 5, 6], pick(7, 7));
    serve(() => game());
    mount();
    await waitFor(() => expect(within(reserveTile()).getByText("Home 7 to win")).toBeTruthy());
    expect(screen.getByRole("button", { name: /Your picks 6 of 6 \+ reserve/ })).toBeTruthy();
    expect(screen.getByText(/6 of 6 slots \+ reserve/)).toBeTruthy();
  });

  it("swaps a starter into the reserve from its tile, keeping both picks", async () => {
    fill([1, 2, 3, 4, 5, 6], pick(7, 7));
    serve(() => game());
    const bodies: Record<string, unknown>[] = [];
    swap = async (body) => {
      bodies.push(body);
      const starter = entry(2, { ...pick(2, 7), is_reserve: undefined, reserve_state: undefined });
      const reserve = entry(7, pick(7, 2));
      entries[2] = { ...starter, revision: 2 };
      entries[7] = { ...reserve, revision: 2 };
      return { starter: entries[2], reserve: entries[7], revision: 2, operation_id: String(body.operation_id) };
    };
    mount();
    const make = await screen.findByRole("button", { name: "Make reserve from slot 2" });
    await waitFor(() => expect(make).toBeEnabled());
    fireEvent.click(make);
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({ starter_slot: 2, starter_revision: 1, reserve_revision: 1 });
    expect(bodies[0].operation_id).toMatch(/^[0-9a-f-]{36}$/);
    await waitFor(() => expect(within(reserveTile()).getByText("Home 2 to win")).toBeTruthy());
    expect(within(slotTile(2)).getByText("Home 7 to win")).toBeTruthy();
  });

  it("asks which starter the reserve replaces when all six are in", async () => {
    fill([1, 2, 3, 4, 5, 6], pick(7, 7));
    serve(() => game());
    const bodies: Record<string, unknown>[] = [];
    swap = async (body) => {
      bodies.push(body);
      return { starter: entries[3], reserve: entries[7], revision: 2, operation_id: String(body.operation_id) };
    };
    mount();
    const make = await within(await waitFor(() => reserveTile())).findByRole("button", { name: "Make starter" });
    await waitFor(() => expect(make).toBeEnabled());
    fireEvent.click(make);
    const sheet = await screen.findByRole("dialog", { name: "Make the reserve a starter" });
    expect(bodies).toHaveLength(0);
    fireEvent.click(within(sheet).getByRole("button", { name: "Swap the reserve with slot 3" }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({ starter_slot: 3, starter_revision: 1, reserve_revision: 1 });
  });

  it("moves the reserve straight into an empty starter slot", async () => {
    fill([1, 2, 3, 5, 6], pick(7, 7));
    serve(() => game());
    const bodies: Record<string, unknown>[] = [];
    swap = async (body) => {
      bodies.push(body);
      return { starter: entries[4], reserve: entries[7], revision: 2, operation_id: String(body.operation_id) };
    };
    mount();
    const make = await within(await waitFor(() => reserveTile())).findByRole("button", { name: "Make starter" });
    await waitFor(() => expect(make).toBeEnabled());
    fireEvent.click(make);
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({ starter_slot: 4, starter_revision: 0, reserve_revision: 1 });
    expect(screen.queryByRole("dialog", { name: "Make the reserve a starter" })).toBeNull();
  });

  it("says why a swap was refused", async () => {
    fill([1, 2, 3, 4, 5, 6], pick(7, 7));
    serve(() => game());
    swap = async () => {
      throw new ApiError(409, "Entry changed", { code: "ENTRY_CHANGED" });
    };
    mount();
    const make = await screen.findByRole("button", { name: "Make reserve from slot 1" });
    await waitFor(() => expect(make).toBeEnabled());
    fireEvent.click(make);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Your picks changed meanwhile. Check them and try again.",
    );
  });

  it("retries an unconfirmed swap under the same operation id", async () => {
    fill([1, 2, 3, 4, 5, 6], pick(7, 7));
    serve(() => game());
    const bodies: Record<string, unknown>[] = [];
    swap = async (body) => {
      bodies.push(body);
      if (bodies.length === 1) throw new NetworkError("offline", true);
      return { starter: entries[1], reserve: entries[7], revision: 2, operation_id: String(body.operation_id) };
    };
    mount();
    const make = await screen.findByRole("button", { name: "Make reserve from slot 1" });
    await waitFor(() => expect(make).toBeEnabled());
    fireEvent.click(make);
    expect(await screen.findByRole("alert")).toHaveTextContent("The swap could not be confirmed.");
    await waitFor(() => expect(make).toBeEnabled());
    fireEvent.click(make);
    await waitFor(() => expect(bodies).toHaveLength(2));
    expect(bodies[1].operation_id).toBe(bodies[0].operation_id);
  });

  it.each([
    [{ result: "won", points: 30, covers_slot: 2, reserve_state: "came_in" }, "Came in for Home 2 v Away 2"],
    [{ result: "won", points: 0, covers_slot: null, reserve_state: "not_needed" }, "Not needed"],
    [{ result: "pending", covers_slot: null, reserve_state: "pending" }, "Waiting"],
  ] as const)("after the lock no tile changes and the reserve reads %j", async (state, words) => {
    clock.locked = true;
    fill([1, 2, 3, 4, 5, 6], pick(7, 7, state as Partial<GamePick>));
    serve(() => game(true, { entry_state: "locked" }));
    mount();
    await waitFor(() => expect(within(reserveTile()).getByText("Home 7 to win")).toBeTruthy());
    expect(within(reserveTile()).getByTestId("reserve-note")).toHaveTextContent(words);
    expect(screen.queryByRole("button", { name: /Make reserve|Make starter|Remove/ })).toBeNull();
    for (const price of screen.queryAllByRole("button", { name: /^Choose / }))
      expect(price.matches(":disabled") || price.getAttribute("aria-disabled") === "true").toBe(true);
  });

  it("copies the picks for the chat with the reserve last, marked (reserve)", async () => {
    fill([1, 2], pick(7, 7, { frozen_odds: "3.4000" }));
    serve(() => game());
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Copy for chat" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledTimes(1));
    expect(writeText).toHaveBeenCalledWith(
      [
        "My Fantasy picks — Sat 21 Nov",
        "",
        "1. Home 1 v Away 1 — Home 1 to win @ 2.00",
        "2. Home 2 v Away 2 — Home 2 to win @ 2.00",
        "Home 7 v Away 7 — Home 7 to win @ 3.40 (reserve)",
      ].join("\n"),
    );
  });

  it("shows the reserve under the six in a retained finished week", async () => {
    const reserve = pick(7, 7, { result: "won", points: 30, covers_slot: 1, reserve_state: "came_in" });
    api.mockImplementation(async (path: string) => {
      if (path === gamePath(target)) throw new ApiError(404, "Gone");
      if (path === resultsPath) {
        const own: FantasyResultsPick = {
          slot: 1, fixture_id: "fixture-1", home: "Hibs", away: "Hearts", competition: "SPFL",
          kickoff_at: "2026-11-21T15:00:00Z", market: "MATCH_ODDS", outcome: "HOME",
          runner_name: "Hibs to win", price: "2.00", result: "void", points: 0,
        };
        const card = {
          ...game(true),
          week_number: "12",
          purpose: "results",
          archived: true,
          result_version: 1,
          progress: { slots_filled: 1 },
          result: { entry_result: "scored", weekly_points: 30, final: true },
          slots: [entry(1, pick(1, 1, { result: "void" }))],
          reserve: entry(7, reserve),
          members: [{
            player_id: "alice", display_name: "Alice", weekly_points: 30, entry_result: "scored",
            picks: [own],
          }],
          winner_ids: [],
        } as unknown as FantasyResultsCard;
        return { fantasy: card };
      }
      throw new Error(path);
    });
    fill([], null);
    mount();
    const tile = await waitFor(() => reserveTile());
    expect(within(tile).getByTestId("reserve-note")).toHaveTextContent("Came in for Hibs v Hearts");
    expect(tile).toHaveTextContent("Home 7 to win · 2.00 · Won · 30 points");
  });
});

describe("Fantasy reserve in the member list", () => {
  it("lists the reserve last, marked, with the starter it came in for", () => {
    const base: FantasyResultsPick = {
      slot: 1, fixture_id: "f1", home: "Hearts", away: "Dundee", competition: "SPFL",
      kickoff_at: "2026-11-21T15:00:00Z", market: "MATCH_ODDS", outcome: "HOME",
      runner_name: "Hearts to win", price: "2.10", result: "void", points: 0,
    };
    const reserve: FantasyResultsPick = {
      ...base, slot: 7, fixture_id: "f7", home: "Hibs", away: "Ross County",
      runner_name: "Hibs to win", price: "1.80", result: "won", points: 18,
      is_reserve: true, covers_slot: 1, reserve_state: "came_in",
    };
    render(
      <MemoryRouter>
        <ul>
          <FantasyMemberRow
            leagueId="league-a"
            locked
            member={{
              player_id: "bob", display_name: "Bob", weekly_points: 18, entry_result: "scored",
              picks: [base, reserve],
            }}
          />
        </ul>
      </MemoryRouter>,
    );
    const items = within(screen.getByRole("list", { name: "Picks" })).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).not.toHaveTextContent("Reserve");
    expect(items[1]).toHaveTextContent("Reserve · Came in for Hearts v Dundee");
    expect(items[1]).toHaveTextContent("Hibs v Ross County");
  });
});

describe("Fantasy reserve wording", () => {
  const view = (slot: number, result: string | null, odds = "2.0000"): SlotView => ({
    slot,
    pick: result === null ? null : { ...pick(slot, slot), result, frozen_odds: odds },
    movedPrice: null,
    ready: true,
  });

  it("counts picks, words the outcome and names the covered fixture", () => {
    expect(slipCount(4, false)).toBe("4 of 6");
    expect(slipCount(6, true)).toBe("6 of 6 + reserve");
    expect(reserveOutcome("came_in", "Hibs v Hearts")).toBe("Came in for Hibs v Hearts");
    expect(reserveOutcome("not_needed", null)).toBe("Not needed");
    expect(reserveOutcome("pending", null)).toBe("Waiting");
    expect(coveredFixture([{ slot: 2, home: "A", away: "B" }], 2)).toBe("A v B");
    expect(coveredFixture([{ slot: 2, home: "A", away: "B" }], null)).toBeNull();
  });

  it("adds to up-to points only what the reserve could still score in a void starter's place", () => {
    const reserve = (extra: Partial<GamePick>) => ({ ...pick(7, 7), frozen_odds: "5.0000", ...extra });
    // A starter already void: the reserve's whole win.
    expect(reserveUpside([view(1, "void"), view(2, "won")], reserve({}))).toBe(50);
    // Starters still to play: what it beats the cheapest by, if that one were called off.
    expect(reserveUpside([view(1, "pending", "2.0000"), view(2, "pending", "3.0000")], reserve({}))).toBe(30);
    // Every starter played and none void: nothing, even before its own result.
    expect(reserveUpside([view(1, "won"), view(2, "lost")], reserve({}))).toBe(0);
    // Already in: what it scored.
    expect(reserveUpside([view(1, "void")], reserve({ result: "won", points: 50, covers_slot: 1 }))).toBe(50);
    // Settled and not in use.
    expect(reserveUpside([view(1, "won")], reserve({ result: "won", points: 0 }))).toBe(0);
    expect(reserveUpside([view(1, "pending")], null)).toBe(0);
  });

  it("adds a settled pick's result to the chat lines", () => {
    expect(
      buildFantasyShareText(
        [
          { home: "A", away: "B", runner_name: "A to win", price: "2.0000", result: "void" },
          { home: "C", away: "D", runner_name: "Draw", price: "3.5000", result: "won", is_reserve: true },
        ],
        { weekLabel: "Sat 9 Jan" },
      ),
    ).toBe(
      ["My Fantasy picks — Sat 9 Jan", "", "1. A v B — A to win @ 2.00 — Void", "C v D — Draw @ 3.50 — Won (reserve)"].join("\n"),
    );
  });
});

describe("Batch 294: the void rule on the reserve tile", () => {
  it("says before the lock when an unplayed match counts as called off", async () => {
    fill([1, 2, 3, 4, 5, 6], null);
    serve(() => game(true, { void_rule: true }));
    mount();
    const tile = await waitFor(() => reserveTile());
    expect(within(tile).getByTestId("reserve-deadline").textContent).toBe(
      "A match not played by Monday 00:00 counts as called off.",
    );
  });

  it("keeps today's tile until the API says it applies the rule", async () => {
    fill([1, 2, 3, 4, 5, 6], null);
    serve(() => game());
    mount();
    const tile = await waitFor(() => reserveTile());
    expect(tile).toHaveTextContent("Reserve · Comes in if a starter's match is called off");
    expect(within(tile).queryByTestId("reserve-deadline")).toBeNull();
  });

  it("gives way to the reserve's outcome after the lock", async () => {
    clock.locked = true;
    fill(
      [1, 2, 3, 4, 5, 6],
      pick(7, 7, { result: "pending", covers_slot: null, reserve_state: "pending" } as Partial<GamePick>),
    );
    serve(() => game(true, { entry_state: "locked", void_rule: true }));
    mount();
    await waitFor(() => expect(within(reserveTile()).getByText("Home 7 to win")).toBeTruthy());
    expect(within(reserveTile()).getByTestId("reserve-note")).toHaveTextContent("Waiting");
    expect(within(reserveTile()).queryByTestId("reserve-deadline")).toBeNull();
  });
});
