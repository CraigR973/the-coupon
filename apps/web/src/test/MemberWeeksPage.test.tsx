import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { GroupCouponSection } from "../components/GroupCoupon";
import { ApiError } from "../lib/api";
import type { FantasyResultsPick, MemberWeek, MemberWeeks } from "../lib/twoGameTypes";
import { DashboardPage } from "../pages/DashboardPage";
import { FantasyMemberRow } from "../pages/FantasyWeekPage";
import { LeaderboardPage } from "../pages/LeaderboardPage";
import { MemberWeeksPage } from "../pages/MemberWeeksPage";

const league = { id: "d7c0e792-b944-4ea3-90fd-547501d59c06", slug: "2-1-hibs", name: "2-1 Hibs" };
const otherLeague = { id: "a1d1a5ee-8ed7-44b3-be8c-b4a51138da5c", slug: "other", name: "Other league" };
const { api, selectLeague } = vi.hoisted(() => ({ api: vi.fn(), selectLeague: vi.fn() }));
vi.mock("../lib/api", async (original) => ({
  ...await original<typeof import("../lib/api")>(),
  apiFetch: api,
}));
vi.mock("../contexts/LeagueContext", () => ({
  useLeague: () => ({ leagues: [otherLeague, league], activeSlug: otherLeague.slug, selectLeague }),
}));
vi.mock("../contexts/AuthContext", () => {
  const useAuth = () => ({ player: { id: "alice", displayName: "Alice", timezone: "Europe/London" } });
  return { useAuth, useOptionalAuth: useAuth };
});

const pick: FantasyResultsPick = {
  slot: 1, fixture_id: "fantasy-fixture", home: "Hearts", away: "Dundee",
  competition: "Scottish Premiership", kickoff_at: "2026-12-19T15:00:00Z",
  market: "MATCH_ODDS", outcome: "HOME", runner_name: "Hearts to win",
  price: "2.1560", result: "pending", points: 0,
};
const current: MemberWeek = {
  week_id: "current", week_label: "2026-12-19", week_number: "20", format: "two_game",
  destination: `/leagues/${league.id}/weeks/current/fantasy`, legacy: null,
  group: {
    game_id: "group", destination: `/leagues/${league.id}/weeks/current/group`,
    locks_at: "2026-12-19T14:30:00Z", status: "open", result: "pending", final: false,
    pick: { ...pick, fixture_id: "group-fixture", home: "Hibs", runner_name: "Hibs to win", price: null, points: null, slot: null },
  },
  fantasy: {
    game_id: "fantasy", destination: `/leagues/${league.id}/weeks/current/fantasy`,
    locks_at: "2026-12-19T12:00:00Z", status: "open", revealed: false, picks: null, totals: null, final: false,
  },
};
const totals = { entered: true, slots_filled: 1, entry_result: "scored", weekly_points: 22, pending: 0, won: 1, lost: 0, void: 0 };
const older: MemberWeek = {
  ...current, week_id: "older", week_label: "2026-12-12", week_number: "19", group: null,
  fantasy: { ...current.fantasy!, revealed: true, picks: [{ ...pick, result: "won", points: 22 }], totals, final: true },
};
const august: MemberWeek = {
  week_id: "august", week_label: "2026-08-08", week_number: "1", format: "legacy",
  destination: "/leagues/2-1-hibs/predictions?gw=august#coupon", group: null, fantasy: null,
  legacy: {
    locks_at: "2026-08-08T13:30:00Z", status: "settled",
    pick: { ...pick, home: "Celtic", runner_name: "Celtic to win", price: "1.80", points: 18, result: "won", slot: null },
  },
};
const bobHistory: MemberWeeks = {
  league_id: league.id, player_id: "bob", display_name: "Bob", season: 2026,
  server_now: "2026-12-19T11:55:00Z", weeks: [current, older, august],
};
const historyUrl = `/api/v1/leagues/${league.id}/players/bob/weeks`;
const contentUrl = `/leagues/${league.slug}/players/bob/weeks`;

function mount(path = contentUrl) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/leagues/:slug/players/:playerId/weeks" element={<MemberWeeksPage />} />
          <Route path="/leagues/by-id/:leagueId/players/:playerId/weeks" element={<MemberWeeksPage />} />
          <Route path="/leagues/:slug/leaderboard" element={<LeaderboardPage />} />
          <Route path="/" element={<DashboardPage />} />
          <Route path="/fantasy-members" element={
            <ul><FantasyMemberRow
              leagueId={league.id} locked
              member={{ player_id: "bob", display_name: "Bob", weekly_points: 22, entry_result: "scored", picks: [pick] }}
            /></ul>
          } />
          <Route path="/group-coupon" element={
            <GroupCouponSection
              leagueId={league.id} memberId="alice" picked={1} members={2}
              locked={false} final={false} resultStatus="pending" weekLabel="19 Dec"
              legs={[{
                player_id: "bob", display_name: "Bob", fixture_id: "group-fixture", home: "Hibs",
                away: "Dundee", competition: "Scottish Premiership", market: "MATCH_ODDS",
                outcome: "HOME", selection: "Hibs", context: "v Dundee", result: "pending",
              }]}
            />
          } />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  api.mockReset();
  selectLeague.mockClear();
});

describe("Member weekly history", () => {
  it("shows this week before older two-game and August legacy weeks, using the league in the link", async () => {
    const next = { ...current, week_id: "next", week_label: "2026-12-26" };
    api.mockResolvedValue({ ...bobHistory, weeks: [next, current, older, august] });
    mount();
    expect(await screen.findByRole("heading", { level: 1, name: "Bob" })).toBeVisible();
    expect(api.mock.calls.map(([path]) => path)).toEqual([historyUrl]);
    expect(screen.getAllByRole("article").map((card) => card.querySelector("time")?.dateTime)).toEqual([
      "2026-12-19", "2026-12-12", "2026-08-08", "2026-12-26",
    ]);
    const thisWeek = screen.getByRole("region", { name: "This week" });
    expect(within(thisWeek).getByRole("link", { name: "Group pick" })).toHaveAttribute("href", current.group!.destination);
    expect(within(thisWeek).getByText("Hibs to win")).toBeVisible();
    expect(thisWeek).not.toHaveTextContent(/pts|points|2\.16/);
    const round = screen.getByRole("article", { name: "Sat 8 Aug 2026" });
    expect(within(round).getByRole("link", { name: "Legacy round" })).toHaveAttribute("href", august.destination);
    expect(round).toHaveTextContent("Celtic to win · 1.80");
    expect(round).toHaveTextContent("18 pts");
    expect(within(round).queryByRole("link", { name: "Group pick" })).toBeNull();
    expect(within(round).queryByRole("link", { name: "Fantasy picks" })).toBeNull();
  });

  it("trusts the API’s before-lock visibility and keeps older revealed picks visible", async () => {
    api.mockResolvedValue({
      ...bobHistory,
      weeks: [{ ...current, fantasy: { ...current.fantasy!, picks: [pick], totals } }, older],
    });
    mount();
    const now = await screen.findByRole("region", { name: "This week" });
    expect(now).toHaveTextContent("Hidden until the Fantasy lock · Sat 19 Dec, 12:00");
    expect(now).not.toHaveTextContent("Hearts to win");
    expect(now).not.toHaveTextContent("22 points");
    expect(screen.getByRole("region", { name: "Earlier weeks" })).toHaveTextContent("Hearts to win · 2.16");
  });

  it("shows the member’s own picks before the lock", async () => {
    api.mockResolvedValue({
      ...bobHistory, player_id: "alice", display_name: "Alice",
      weeks: [{ ...current, fantasy: { ...current.fantasy!, revealed: true, picks: [pick], totals } }],
    });
    mount(`/leagues/by-id/${league.id}/players/alice/weeks`);
    expect(await screen.findByText("1 of 6 picks saved")).toBeVisible();
    expect(screen.getByText(/Hearts to win/)).toBeVisible();
    expect(screen.queryByText(/Hidden until/)).toBeNull();
  });

  it("shows another member’s saved prices, results and totals from the Fantasy lock", async () => {
    api.mockResolvedValue({
      ...bobHistory, server_now: current.fantasy!.locks_at,
      weeks: [{
        ...current,
        fantasy: {
          ...current.fantasy!, status: "locked", revealed: true, totals,
          picks: [{ ...pick, result: "won", points: 22 }, { ...pick, slot: 2, home: "Celtic", runner_name: "Celtic to win", price: "1.8000", result: "lost" }],
        },
      }],
    });
    mount();
    const now = await screen.findByRole("region", { name: "This week" });
    expect(now).toHaveTextContent("22 points · Scored");
    expect(now).toHaveTextContent("Hearts to win · 2.16");
    expect(now).toHaveTextContent("Celtic to win · 1.80");
    expect(now).toHaveTextContent("Won22 pts");
    expect(now).toHaveTextContent("Lost0 pts");
    expect(within(now).queryByText(/Hidden until/)).toBeNull();
  });

  it("resolves another route slug explicitly and reads only the selected season", async () => {
    const leagueId = "9c9a366a-b0c8-412c-8a5f-4a72a455b8d4";
    api.mockImplementation(async (path: string) => {
      if (path === "/api/v1/leagues/archived") return { slug: "archived", id: leagueId, name: "Archive league" };
      return { ...bobHistory, league_id: leagueId, season: 2025, weeks: [] };
    });
    mount("/leagues/archived/players/bob/weeks?season=2025");
    expect(await screen.findByText("No weeks yet")).toBeVisible();
    expect(api.mock.calls.map(([path]) => path)).toEqual([
      "/api/v1/leagues/archived", `/api/v1/leagues/${leagueId}/players/bob/weeks?season=2025`,
    ]);
  });

  it("shows a scoped unavailable state on an API refusal", async () => {
    api.mockRejectedValue(new ApiError(404, "Player is not in this league"));
    mount();
    expect(await screen.findByText("Member history unavailable")).toBeVisible();
    expect(api.mock.calls.map(([path]) => path)).toEqual([historyUrl]);
  });
});

describe("Member history entry points", () => {
  it("opens the member in the standings’ league and selected season", async () => {
    api.mockImplementation(async (path: string) => {
      if (path.endsWith("/standings?season=2025")) {
        return [{ player_id: "bob", display_name: "Bob", rank: 1, total_points: 22, picks_played: 1, picks_won: 1 }];
      }
      if (path.endsWith("/seasons")) return [];
      if (path === `${historyUrl}?season=2025`) return bobHistory;
      return league;
    });
    mount("/leagues/2-1-hibs/leaderboard?season=2025");
    fireEvent.click(await screen.findByRole("link", { name: /Bob/ }));
    expect(await screen.findByRole("heading", { level: 1, name: "Bob" })).toBeVisible();
    expect(api.mock.calls.map(([path]) => path)).toContain(`${historyUrl}?season=2025`);
  });

  it("opens the Group contributor in the coupon’s league", async () => {
    api.mockResolvedValue(bobHistory);
    mount("/group-coupon");
    fireEvent.click(screen.getByRole("link", { name: "Bob" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Bob" })).toBeVisible();
    expect(api.mock.calls.map(([path]) => path)).toEqual([historyUrl]);
  });

  it("keeps the Fantasy name link separate from opening that week’s picks", async () => {
    api.mockResolvedValue(bobHistory);
    mount("/fantasy-members");
    const link = screen.getByRole("link", { name: "Bob" });
    const disclosure = screen.getByLabelText("Toggle picks for Bob");
    expect(link.closest("details")).toBeNull();
    expect(disclosure.closest("details")).not.toHaveAttribute("open");
    fireEvent.click(disclosure);
    expect(screen.getByRole("list", { name: "Picks" })).toBeVisible();
    expect(api).not.toHaveBeenCalled();
    fireEvent.click(link);
    expect(await screen.findByRole("heading", { level: 1, name: "Bob" })).toBeVisible();
    expect(api.mock.calls.map(([path]) => path)).toEqual([historyUrl]);
  });

  it("opens the signed-in member from Home’s legacy Last result inside that league", async () => {
    api.mockImplementation(async (path: string) => {
      if (path === "/api/v1/me/cross-league-summary") {
        return {
          total_points: 0, picks_played: 0, picks_won: 0, per_league: [{
            ...league, member_count: 2, rank: 1, total_points: 0, picks_played: 0, picks_won: 0,
            current_round: {
              gameweek_id: "legacy", starts_on: "2026-08-08", status: "settled",
              leg_count: 1, combined_odds: 1.8, my_pick: null,
            },
          }],
        };
      }
      return { ...bobHistory, player_id: "alice", display_name: "Alice" };
    });
    mount("/");
    const last = await screen.findByTestId("last-result");
    fireEvent.click(within(last).getByRole("link", { name: "Alice" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Alice" })).toBeVisible();
    expect(api.mock.calls.map(([path]) => path)).toContain(`/api/v1/leagues/${league.id}/players/alice/weeks`);
  });
});

describe("Member weekly history — the Fantasy reserve (Batch 284)", () => {
  it("lists the reserve last, marked, with the starter it came in for", async () => {
    const reserve: FantasyResultsPick = {
      ...pick, slot: 7, fixture_id: "reserve-fixture", home: "Hibs", away: "Ross County",
      runner_name: "Hibs to win", result: "won", points: 18, price: "1.80",
      is_reserve: true, covers_slot: 1, reserve_state: "came_in",
    };
    const week: MemberWeek = {
      ...older,
      fantasy: {
        ...older.fantasy!,
        locks_at: "2026-12-12T12:00:00Z",
        picks: [{ ...pick, result: "void", points: 0 }, reserve],
        totals: { ...totals, reserve: { state: "came_in", covers_slot: 1, result: "won" } },
      },
    };
    api.mockResolvedValue({ ...bobHistory, weeks: [week] });
    mount();
    const earlier = await screen.findByRole("region", { name: "Earlier weeks" });
    const rows = within(earlier).getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(rows[0]).not.toHaveTextContent("Reserve");
    expect(rows[1]).toHaveTextContent("Reserve · Came in for Hearts v Dundee");
    expect(rows[1]).toHaveTextContent("Hibs to win · 1.80");
  });

  it("says Not needed for a reserve the week did not use", async () => {
    const reserve: FantasyResultsPick = {
      ...pick, slot: 7, fixture_id: "reserve-fixture", home: "Hibs", away: "Ross County",
      runner_name: "Hibs to win", result: "won", points: 0, price: "1.80",
      is_reserve: true, covers_slot: null, reserve_state: "not_needed",
    };
    const week: MemberWeek = {
      ...older,
      fantasy: {
        ...older.fantasy!,
        locks_at: "2026-12-12T12:00:00Z",
        picks: [{ ...pick, result: "won", points: 22 }, reserve],
      },
    };
    api.mockResolvedValue({ ...bobHistory, weeks: [week] });
    mount();
    const earlier = await screen.findByRole("region", { name: "Earlier weeks" });
    expect(within(earlier).getAllByRole("listitem")[1]).toHaveTextContent("Reserve · Not needed");
  });
});
