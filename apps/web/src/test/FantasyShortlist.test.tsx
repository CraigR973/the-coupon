import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { FantasyWeekPage } from "../pages/FantasyWeekPage";
import { GameIntentContext } from "../hooks/useGameIntents";
import { GameIntents } from "../lib/gameIntents";
import { gamePath, type FantasyGame, type GameEntry } from "../lib/twoGameTypes";

/**
 * Batch 267 (owner, 14 Dec 2026): a shortlist on the phone for Fantasy. A star on each
 * fixture row puts it on the member's shortlist; the shortlist shows those rows alone with
 * their live prices, a tap there picks as anywhere else, and the list is forgotten once the
 * week locks.
 */
const target = { league_id: "league-a", week_id: "week-a", game_kind: "fantasy" as const };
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
  useExpiry: (value: string) => value === "opens" || (clock.locked && value === "locks"),
}));

const KEY = "coupon_shortlist.alice";
const entry = (slot: number, revision = 0): GameEntry => ({
  ...target,
  slot,
  game_id: "game-a",
  revision,
  operation_id: null,
  pick: null,
});
const game = (): FantasyGame => ({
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
  slots: Array.from({ length: 6 }, (_, i) => entry(i + 1)),
  progress: { filled_count: 0, slot_count: 6, partial: false },
  result: { status: "no_entry", points: 0, provisional: true },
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
  fixtures: [1, 2].map((i) => ({
    fixture_id: `fixture-${i}`,
    home: `Home ${i}`,
    away: `Away ${i}`,
    competition_id: "scotland-premiership",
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
});

function harness() {
  api.mockImplementation(async (path: string) =>
    path === gamePath(target)
      ? game()
      : path.endsWith("/results")
        ? { fantasy: null }
        : entry(Number(path.split("/").at(-1))),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const write = vi.fn(async () => entry(1, 1));
  const engine = new GameIntents("alice", {
    member: () => "alice",
    read: async (path) => entry(Number(path.split("/").at(-1))),
    write,
    changed: async () => {},
  });
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <GameIntentContext.Provider value={engine}>
          <FantasyWeekPage />
        </GameIntentContext.Provider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const done = () => {
    view.unmount();
    client.clear();
    engine.dispose();
  };
  return { write, engine, done };
}

beforeEach(() => {
  localStorage.clear();
  clock.locked = false;
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("the Fantasy shortlist on the phone (Batch 267)", () => {
  it("stars a fixture onto the shortlist and picks from it at the live price", async () => {
    const { write, engine, done } = harness();
    const star = await screen.findByRole("button", { name: "Shortlist Home 2 v Away 2" });
    expect(star).toHaveAttribute("aria-pressed", "false");
    expect(screen.queryByTestId("shortlist-switch")).toBeNull();
    fireEvent.click(star);
    expect(star).toHaveAttribute("aria-pressed", "true");
    expect(JSON.parse(localStorage.getItem(KEY)!).lists["league-a/week-a/fantasy"]).toEqual({
      locks_at: "locks",
      fixtures: ["fixture-2"],
    });
    fireEvent.click(screen.getByRole("button", { name: "Shortlist · 1" }));
    const chooser = screen.getByRole("region", { name: "Fantasy fixtures" });
    expect(within(chooser).getByRole("button", { name: "Shortlist · 1" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(within(chooser).getByText("Scottish Premiership")).toBeTruthy();
    expect(
      within(chooser).queryByRole("button", { name: "Choose Home 1 to win at 2.1500" }),
    ).toBeNull();
    fireEvent.click(
      within(chooser).getByRole("button", { name: "Choose Home 2 to win at 2.1500" }),
    );
    await waitFor(() => expect(write).toHaveBeenCalledTimes(1));
    expect(write.mock.calls[0]).toContainEqual(
      expect.objectContaining({ fixture_id: "fixture-2", outcome: "HOME" }),
    );
    await waitFor(() => expect(engine.getSnapshot()[0].phase).toBe("confirmed"));
    fireEvent.click(within(chooser).getByRole("button", { name: "Clear shortlist" }));
    expect(screen.queryByTestId("shortlist-switch")).toBeNull();
    expect(
      within(chooser).getByRole("button", { name: "Choose Home 1 to win at 2.1500" }),
    ).toBeTruthy();
    expect(localStorage.getItem(KEY)).toBeNull();
    done();
  });

  it("keeps the shortlist on this phone until the week locks, then forgets it", async () => {
    localStorage.setItem(
      KEY,
      JSON.stringify({
        lists: {
          "league-a/week-a/fantasy": {
            locks_at: "2999-01-01T12:00:00Z",
            fixtures: ["fixture-1"],
          },
        },
      }),
    );
    const open = harness();
    expect(
      await screen.findByRole("button", { name: "Shortlist Home 1 v Away 1" }),
    ).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Shortlist · 1" })).toBeTruthy();
    open.done();

    clock.locked = true;
    const locked = harness();
    await waitFor(() => expect(localStorage.getItem(KEY)).toBeNull());
    expect(screen.queryByRole("button", { name: /^Shortlist/ })).toBeNull();
    expect(screen.queryByTestId("shortlist-switch")).toBeNull();
    locked.done();
  });
});
