import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { GroupGamePage } from "../pages/GroupGamePage";
import { GameIntentContext } from "../hooks/useGameIntents";
import { GameIntents, type GameIntent } from "../lib/gameIntents";
import {
  gamePath,
  type GameEntry,
  type GamePick,
  type GroupFixture,
  type GroupGame,
} from "../lib/twoGameTypes";

/**
 * Batch 267 (owner, 14 Dec 2026): a shortlist on the phone for the Saturday group. A star
 * reserves nothing, so another member's pick reads "Picked by" on the shortlist as it does
 * anywhere; a fixture already taken shows no star unless the member had starred it, to take
 * it off. A tap on the shortlist picks, and the list is forgotten once picks lock.
 */
const target = { league_id: "league-a", week_id: "week-a", game_kind: "group" as const };
const { api, clock } = vi.hoisted(() => ({ api: vi.fn(), clock: { locked: false } }));
vi.mock("../lib/api", async (original) => ({
  ...(await original<typeof import("../lib/api")>()),
  apiFetch: api,
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("../contexts/AuthContext", () => ({
  useAuth: () => ({ player: { id: "alice" } }),
}));
vi.mock("../hooks/useGameRoute", () => ({ useGameRoute: () => target }));
vi.mock("../hooks/useExpiry", () => ({
  useExpiry: (value: string) =>
    value.includes("opens") || (clock.locked && value === "locks"),
}));

type Claim = NonNullable<GroupFixture["claim"]>;
const KEY = "coupon_shortlist.alice";
const claimOf = (player: string, fixture: number): Claim => ({
  player_id: player,
  display_name: player === "alice" ? "Alice" : "Bob Smith",
  market: "MATCH_ODDS",
  outcome: "HOME",
  runner_name: `Home ${fixture}`,
  result: "pending",
});
const starred = (...fixtures: string[]) =>
  localStorage.setItem(
    KEY,
    JSON.stringify({
      lists: {
        "league-a/week-a/group": { locks_at: "2999-01-01T12:00:00Z", fixtures },
      },
    }),
  );

function harness(initial: Record<number, Claim>) {
  const claims: Record<number, Claim | null> = { ...initial };
  let revision = 0;
  const myPick = (): GamePick | null => {
    const held = Object.entries(claims).find(([, value]) => value?.player_id === "alice");
    if (!held || !held[1]) return null;
    return {
      id: "pick-alice",
      fixture_id: `fixture-${held[0]}`,
      player_id: "alice",
      market: held[1].market,
      outcome: held[1].outcome,
      runner_name: held[1].runner_name,
      revision,
      operation_id: "operation",
      result: "pending",
    };
  };
  const entry = (): GameEntry => ({
    ...target,
    game_id: "game-a",
    revision,
    operation_id: null,
    pick: myPick(),
  });
  const game = (): GroupGame => {
    const picked = Object.values(claims).filter(Boolean).length;
    const pick = myPick();
    return {
      ...target,
      game_id: "game-a",
      week_label: "2026-11-28",
      week_number: "1",
      destination: "/",
      opens_at: "opens",
      locks_at: "locks",
      entry_state: "open",
      coverage_state: "complete",
      my_entries: pick ? [pick] : [],
      progress: { picked_count: picked, member_count: 4, all_picked: picked === 4 },
      result: { status: "pending", final: false },
      fee: {
        league_id: "league-a",
        week_id: "week-a",
        week_label: "2026-11-28",
        billing_starts_at: "2026-11-23T00:00:00Z",
        billing_ends_at: "2026-11-30T00:00:00Z",
        obligation_pence: 100,
        amount_owed_pence: 0,
        paid_through: true,
        pooled_credit_pence: 0,
        payment_url: null,
        destination: "/",
        obligations: [],
      },
      fixtures: [1, 2, 3, 4].map((number) => ({
        fixture_id: `fixture-${number}`,
        home: `Home ${number}`,
        away: `Away ${number}`,
        competition_id: number === 4 ? "scotland-championship" : "scotland-premiership",
        kickoff_at: "2026-11-28T15:00:00Z",
        status: "pending",
        eligible: true,
        claim: claims[number] ?? null,
        allowed_markets: [{ market: "MATCH_ODDS", outcomes: ["HOME", "DRAW", "AWAY"] }],
      })),
    };
  };
  api.mockImplementation(async (path: string) =>
    path === gamePath(target) ? game() : entry(),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const write = vi.fn(async (_path: string, body: GameIntent["body"]) => {
    for (const [number, value] of Object.entries(claims))
      if (value?.player_id === "alice") claims[Number(number)] = null;
    const number = Number(body.fixture_id.split("-").at(-1));
    claims[number] = claimOf("alice", number);
    revision += 1;
    return { ...entry(), operation_id: body.operation_id };
  });
  const engine = new GameIntents("alice", {
    member: () => "alice",
    read: async () => entry(),
    write,
    changed: () =>
      client.invalidateQueries({ queryKey: ["two-games"] }, { throwOnError: true }),
  });
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <GameIntentContext.Provider value={engine}>
          <GroupGamePage />
        </GameIntentContext.Provider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const done = () => {
    view.unmount();
    client.clear();
    engine.dispose();
  };
  return { write, done };
}

const card = (number: number) => screen.getByTestId(`group-card-fixture-${number}`);
const star = (number: number) =>
  within(card(number)).queryByRole("button", {
    name: `Shortlist Home ${number} v Away ${number}`,
  });
const choice = (name: string) => screen.getByRole("button", { name });
const status = () => screen.getByRole("region", { name: "Group progress and result" });

beforeEach(() => {
  localStorage.clear();
  clock.locked = false;
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("the Group shortlist on the phone (Batch 267)", () => {
  it("stars every fixture still open, and keeps another member's starred one to take off", async () => {
    starred("fixture-1");
    const { done } = harness({ 1: claimOf("bob", 1), 3: claimOf("bob", 3) });
    const premiership = await screen.findByRole("button", { name: /Scottish Premiership/ });
    fireEvent.click(premiership);
    await waitFor(() => expect(choice("Choose Home 2 to win")).toBeEnabled());
    expect(within(card(1)).getByText("Picked by Bob")).toBeTruthy();
    expect(star(1)).toHaveAttribute("aria-pressed", "true");
    expect(star(1)).toBeEnabled();
    expect(star(2)).toHaveAttribute("aria-pressed", "false");
    expect(star(3)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Shortlist · 1" }));
    expect(within(card(1)).getByText("Picked by Bob")).toBeTruthy();
    expect(screen.queryByTestId("group-card-fixture-2")).toBeNull();
    fireEvent.click(star(1)!);
    expect(screen.queryByTestId("shortlist-switch")).toBeNull();
    expect(choice("Choose Home 2 to win")).toBeEnabled();
    expect(star(1)).toBeNull();
    expect(localStorage.getItem(KEY)).toBeNull();
    done();
  });

  it("picks from the shortlist, and Change goes back to every fixture with the pick in focus", async () => {
    starred("fixture-3", "fixture-4");
    const { write, done } = harness({});
    fireEvent.click(await screen.findByRole("button", { name: "Shortlist · 2" }));
    expect(screen.getByTestId("group-shortlist-scotland-premiership")).toHaveTextContent(
      "Scottish Premiership",
    );
    expect(screen.getByTestId("group-shortlist-scotland-championship")).toHaveTextContent(
      "Scottish Championship",
    );
    expect(screen.queryByTestId("group-card-fixture-1")).toBeNull();
    await waitFor(() => expect(choice("Choose Home 4 to win")).toBeEnabled());
    fireEvent.click(choice("Choose Home 4 to win"));
    await waitFor(() => expect(write).toHaveBeenCalledTimes(1));
    expect(write.mock.calls[0][1]).toMatchObject({ fixture_id: "fixture-4", outcome: "HOME" });
    await waitFor(() => expect(within(card(4)).getByText("Your game")).toBeTruthy());
    expect(star(4)).toHaveAttribute("aria-pressed", "true");

    fireEvent.click(
      within(within(status()).getByTestId("group-my-pick")).getByRole("button", {
        name: "Change",
      }),
    );
    expect(screen.getByRole("button", { name: "All fixtures" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("button", { name: /Scottish Championship/ })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    await waitFor(() =>
      expect(document.activeElement).toBe(choice("Choose Home 4 to win")),
    );
    done();
  });

  it("forgets the week's shortlist once picks lock", async () => {
    clock.locked = true;
    starred("fixture-2");
    const { done } = harness({});
    await waitFor(() => expect(localStorage.getItem(KEY)).toBeNull());
    expect(screen.queryByRole("button", { name: /^Shortlist/ })).toBeNull();
    expect(screen.queryByTestId("shortlist-switch")).toBeNull();
    done();
  });
});
