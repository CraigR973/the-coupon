import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { GameIntentContext } from "../hooks/useGameIntents";
import { ApiError } from "../lib/api";
import { GameIntents } from "../lib/gameIntents";
import {
  gamePath,
  type FantasyGame,
  type FantasyResultsCard,
  type FantasyResultsPick,
  type GameEntry,
} from "../lib/twoGameTypes";
import { FantasyWeekPage } from "../pages/FantasyWeekPage";

const route = { league_id: "league", week_id: "week", game_kind: "fantasy" } as const;
const resultsPath = "/api/v1/leagues/league/weeks/week/results";
const locksAt = "2026-12-19T12:00:00Z";
const { api, clock } = vi.hoisted(() => ({
  api: vi.fn(),
  clock: { locked: false },
}));
vi.mock("../lib/api", async (original) => ({
  ...(await original<typeof import("../lib/api")>()),
  apiFetch: api,
}));
vi.mock("../contexts/AuthContext", () => ({
  useAuth: () => ({ player: { id: "alice", oddsFormat: "fractional" } }),
}));
vi.mock("../hooks/useGameRoute", () => ({ useGameRoute: () => route }));
vi.mock("../hooks/useExpiry", () => ({
  useExpiry: (instant: string) => instant !== locksAt || clock.locked,
}));

const entry = (slot: number): GameEntry => ({
  ...route, game_id: "fantasy-week", slot, pick: null, revision: 0, operation_id: null,
});
const game: FantasyGame = {
  ...route,
  game_id: "fantasy-week",
  week_label: "2026-12-19",
  destination: gamePath(route),
  opens_at: "2026-12-14T12:00:00Z",
  locks_at: locksAt,
  window_start: "2026-12-19T12:30:00Z",
  window_end: "2026-12-21T00:00:00Z",
  entry_state: "open",
  coverage_state: "complete",
  fixtures: [],
  slots: Array.from({ length: 6 }, (_, index) => entry(index + 1)),
  progress: { filled_count: 0, slot_count: 6, partial: false },
  result: { status: "no_entry", points: 0, provisional: true },
  fee: {
    ...route,
    week_label: "2026-12-19",
    billing_starts_at: "2026-12-14T00:00:00Z",
    billing_ends_at: "2026-12-21T00:00:00Z",
    obligation_pence: 100,
    amount_owed_pence: 0,
    paid_through: true,
    pooled_credit_pence: 0,
    payment_url: null,
    destination: "/",
    obligations: [],
  },
};
const picks: FantasyResultsPick[] = (["won", "lost", "void", "pending", "pending", "won"] as const)
  .map((result, index) => ({
    slot: index + 1,
    fixture_id: `fixture-${index + 1}`,
    home: `Home ${index + 1}`,
    away: `Away ${index + 1}`,
    competition: "League Two",
    kickoff_at: "2026-12-19T15:00:00Z",
    market: "MATCH_ODDS",
    outcome: "HOME",
    runner_name: `Home ${index + 1} to win`,
    price: "2.1560",
    result,
    points: result === "won" ? 22 : 0,
  }));
const alice = { player_id: "alice", display_name: "Alice", weekly_points: 0, entry_result: "no_entry" };
const bob = { player_id: "bob", display_name: "Bob", weekly_points: 44, entry_result: "pending", picks };

function mockResults(members: FantasyResultsCard["members"], retained = false) {
  const fantasy: FantasyResultsCard = {
    ...game,
    week_number: "22",
    purpose: "regular",
    archived: retained,
    entry_state: "locked",
    result_version: 1,
    progress: {},
    result: { final: retained },
    members,
    winner_ids: retained ? ["bob"] : [],
  };
  api.mockImplementation(async (path: string) => {
    if (path === resultsPath) return { fantasy };
    if (path === gamePath(route)) {
      if (retained) throw new ApiError(404, "Not found");
      return game;
    }
    return entry(Number(path.split("/").at(-1)));
  });
}

function mount() {
  const client = new QueryClient();
  const engine = new GameIntents("alice", { member: () => "alice" });
  const tree = () => (
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <GameIntentContext.Provider value={engine}>
          <FantasyWeekPage />
        </GameIntentContext.Provider>
      </MemoryRouter>
    </QueryClientProvider>
  );
  const view = render(tree());
  return () => view.rerender(tree());
}

describe("Fantasy week member picks", () => {
  beforeEach(() => {
    clock.locked = false;
    api.mockReset();
  });

  it("starts the results read at the lock and opens all six picks in slot order", async () => {
    mockResults([{ ...alice, picks: [] }, bob]);
    const rerender = mount();
    expect(await screen.findByText(/Fantasy locks in/)).toBeVisible();
    expect(screen.queryByRole("region", { name: "Member weekly totals" })).toBeNull();
    expect(api.mock.calls.map(([path]) => path)).not.toContain(resultsPath);

    clock.locked = true;
    rerender();
    const totals = await screen.findByRole("region", { name: "Member weekly totals" });
    const summary = within(totals).getByText("Bob: 44 points · Waiting for results");
    const disclosure = summary.closest("details")!;
    expect(disclosure).not.toHaveAttribute("open");
    fireEvent.click(summary);
    expect(disclosure).toHaveAttribute("open");
    const rows = within(within(disclosure).getByRole("list", { name: "Picks" }))
      .getAllByRole("listitem");
    expect(rows.map((row) => row.textContent)).toEqual([
      "Home 1 v Away 1Home 1 to win · 2.16Won",
      "Home 2 v Away 2Home 2 to win · 2.16Lost",
      "Home 3 v Away 3Home 3 to win · 2.16Void",
      "Home 4 v Away 4Home 4 to win · 2.16Waiting for results",
      "Home 5 v Away 5Home 5 to win · 2.16Waiting for results",
      "Home 6 v Away 6Home 6 to win · 2.16Won",
    ]);
    fireEvent.click(summary);
    expect(disclosure).not.toHaveAttribute("open");
  });

  it("distinguishes a member who entered no picks from totals without a pick array", async () => {
    clock.locked = true;
    mockResults([{ ...alice, picks: [] }, { ...bob, picks: undefined }]);
    mount();
    const totals = await screen.findByRole("region", { name: "Member weekly totals" });
    const aliceTotal = within(totals).getByText("Alice: 0 points · No entry");
    fireEvent.click(aliceTotal);
    expect(aliceTotal.closest("details")).toHaveAttribute("open");
    expect(within(totals).getByText("No picks this week.")).toBeVisible();
    expect(within(totals).getByText("Bob: 44 points · Waiting for results").closest("details")).toBeNull();
  });

  it("opens member picks in retained history and keeps the weekly winner", async () => {
    clock.locked = true;
    mockResults([{ ...bob, picks: picks.slice(0, 1), entry_result: "scored" }], true);
    mount();
    expect(await screen.findByText("Retained locked history")).toBeVisible();
    const totals = screen.getByRole("region", { name: "Member weekly totals" });
    fireEvent.click(within(totals).getByText("Bob: 44 points · Scored"));
    expect(within(totals).getByText("Home 1 v Away 1")).toBeVisible();
    expect(within(totals).getByText("Weekly winners: Bob")).toBeVisible();
  });
});
