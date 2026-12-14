import { useCallback, useEffect, useState } from "react";
import {
  forgetShortlist,
  shortlistOf,
  toggleShortlisted,
} from "../lib/shortlist";
import type { GameTarget } from "../lib/twoGameTypes";

export interface Shortlist {
  /** The starred fixture ids, in the order they were starred. */
  fixtures: readonly string[];
  has: (fixtureId: string) => boolean;
  toggle: (fixtureId: string) => void;
  clear: () => void;
}

/**
 * Batch 267: one game's shortlist for the signed-in member, kept in this browser.
 *
 * `active` is the page's own word that the week can still be shortlisted: its game is known
 * and has not locked. Once it is not, the list reads empty and is forgotten, so a starred
 * fixture never outlives its week.
 */
export function useShortlist(
  member: string | undefined,
  target: GameTarget,
  locksAt: string | undefined,
  active: boolean,
): Shortlist {
  // The route rebuilds its target object, so everything here keys off the three ids.
  const { league_id, week_id, game_kind } = target;
  const key = member ? `${member}|${league_id}/${week_id}/${game_kind}` : "";
  const [state, setState] = useState(() => ({
    key,
    fixtures: member ? shortlistOf(member, { league_id, week_id, game_kind }) : [],
  }));
  // The Group screen keeps its component as the week bar steps between weeks, so a new
  // week reads its own list before this render shows anything.
  let current = state;
  if (state.key !== key) {
    current = {
      key,
      fixtures: member ? shortlistOf(member, { league_id, week_id, game_kind }) : [],
    };
    setState(current);
  }
  useEffect(() => {
    if (member && locksAt && !active)
      forgetShortlist(member, { league_id, week_id, game_kind });
  }, [member, league_id, week_id, game_kind, locksAt, active]);
  const toggle = useCallback(
    (fixtureId: string) => {
      if (!member || !locksAt || !active) return;
      setState({
        key,
        fixtures: toggleShortlisted(
          member,
          { league_id, week_id, game_kind },
          locksAt,
          fixtureId,
        ),
      });
    },
    [member, key, league_id, week_id, game_kind, locksAt, active],
  );
  const clear = useCallback(() => {
    if (!member) return;
    forgetShortlist(member, { league_id, week_id, game_kind });
    setState({ key, fixtures: [] });
  }, [member, key, league_id, week_id, game_kind]);
  const fixtures = active ? current.fixtures : [];
  return {
    fixtures,
    has: (fixtureId: string) => fixtures.includes(fixtureId),
    toggle,
    clear,
  };
}
