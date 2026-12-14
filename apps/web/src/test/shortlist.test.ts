import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  forgetShortlist,
  shortlistOf,
  toggleShortlisted,
} from "../lib/shortlist";
import { clearTokens } from "../lib/tokens";

/**
 * Batch 267 (owner, 14 Dec 2026): the shortlist kept on the phone. One list per member,
 * league, week and game, gone once its week locks and for every member at sign-out.
 *
 * Lock times sit in 2000 and 2999 so the date-trap sweep's pretend clocks cannot move a
 * week from one side of its lock to the other.
 */
const OPEN = "2999-01-01T12:00:00Z";
const LOCKED = "2000-01-01T12:00:00Z";
const fantasy = { league_id: "league-a", week_id: "week-a", game_kind: "fantasy" as const };
const group = { ...fantasy, game_kind: "group" as const };
const stored = (member: string) => {
  const raw = localStorage.getItem(`coupon_shortlist.${member}`);
  return raw === null ? null : JSON.parse(raw);
};

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("the shortlist kept on the phone (Batch 267)", () => {
  it("keeps one list per member, league, week and game, in the order starred", () => {
    toggleShortlisted("alice", fantasy, OPEN, "fixture-2");
    expect(toggleShortlisted("alice", fantasy, OPEN, "fixture-1")).toEqual([
      "fixture-2",
      "fixture-1",
    ]);
    toggleShortlisted("alice", group, OPEN, "fixture-3");
    expect(shortlistOf("alice", fantasy)).toEqual(["fixture-2", "fixture-1"]);
    expect(shortlistOf("alice", group)).toEqual(["fixture-3"]);
    expect(shortlistOf("bob", fantasy)).toEqual([]);
    expect(shortlistOf("alice", { ...fantasy, week_id: "week-b" })).toEqual([]);
    expect(shortlistOf("alice", { ...fantasy, league_id: "league-b" })).toEqual([]);
    expect(stored("alice").lists["league-a/week-a/fantasy"]).toEqual({
      locks_at: OPEN,
      fixtures: ["fixture-2", "fixture-1"],
    });
  });

  it("takes a star off with a second tap, leaving nothing stored once the list is empty", () => {
    toggleShortlisted("alice", fantasy, OPEN, "fixture-1");
    expect(toggleShortlisted("alice", fantasy, OPEN, "fixture-1")).toEqual([]);
    expect(shortlistOf("alice", fantasy)).toEqual([]);
    expect(stored("alice")).toBeNull();
  });

  it("forgets a week once it has locked, at the next read", () => {
    localStorage.setItem(
      "coupon_shortlist.alice",
      JSON.stringify({
        lists: {
          "league-a/week-a/fantasy": { locks_at: LOCKED, fixtures: ["fixture-1"] },
          "league-a/week-a/group": { locks_at: OPEN, fixtures: ["fixture-3"] },
        },
      }),
    );
    expect(shortlistOf("alice", fantasy)).toEqual([]);
    expect(Object.keys(stored("alice").lists)).toEqual(["league-a/week-a/group"]);
    expect(shortlistOf("alice", group)).toEqual(["fixture-3"]);
  });

  it("reads damaged storage as an empty list and starts again at the next star", () => {
    localStorage.setItem("coupon_shortlist.alice", "{not json");
    expect(shortlistOf("alice", fantasy)).toEqual([]);
    expect(toggleShortlisted("alice", fantasy, OPEN, "fixture-1")).toEqual(["fixture-1"]);
    localStorage.setItem(
      "coupon_shortlist.bob",
      JSON.stringify({
        lists: {
          "league-a/week-a/fantasy": { locks_at: OPEN, fixtures: ["fixture-1", 7, null] },
          "league-a/week-a/group": { fixtures: ["fixture-3"] },
        },
      }),
    );
    expect(shortlistOf("bob", fantasy)).toEqual(["fixture-1"]);
    expect(shortlistOf("bob", group)).toEqual([]);
  });

  it("still answers a star when the phone refuses to store it", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full", "QuotaExceededError");
    });
    expect(toggleShortlisted("alice", fantasy, OPEN, "fixture-1")).toEqual(["fixture-1"]);
    expect(shortlistOf("alice", fantasy)).toEqual([]);
  });

  it("clears one game's list and leaves the member's others", () => {
    toggleShortlisted("alice", fantasy, OPEN, "fixture-1");
    toggleShortlisted("alice", group, OPEN, "fixture-3");
    forgetShortlist("alice", fantasy);
    expect(shortlistOf("alice", fantasy)).toEqual([]);
    expect(shortlistOf("alice", group)).toEqual(["fixture-3"]);
    forgetShortlist("alice", group);
    expect(stored("alice")).toBeNull();
  });

  it("forgets every member's shortlists at sign-out and keeps the phone's other settings", async () => {
    vi.stubGlobal("caches", {
      delete: vi.fn().mockResolvedValue(true),
      has: vi.fn().mockResolvedValue(false),
    });
    toggleShortlisted("alice", fantasy, OPEN, "fixture-1");
    toggleShortlisted("bob", group, OPEN, "fixture-3");
    localStorage.setItem("coupon_theme", "dark");
    await clearTokens();
    expect(stored("alice")).toBeNull();
    expect(stored("bob")).toBeNull();
    expect(localStorage.getItem("coupon_theme")).toBe("dark");
  });
});
