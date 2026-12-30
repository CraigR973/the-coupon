import { createContext, useContext, useSyncExternalStore } from "react";
import type { GameIntents } from "../lib/gameIntents";
import type { LeagueGames } from "../lib/twoGameTypes";
export const GameIntentContext = createContext<GameIntents | null>(null);
export const GameNavigationContext = createContext<LeagueGames[]>([]);
export const HomeGameStatusContext = createContext({
  isError: false,
  isLoading: false,
  error: null as Error | null,
  refetch: () => {},
});
export const useGameNavigation = () => useContext(GameNavigationContext);
export const useHomeGameStatus = () => useContext(HomeGameStatusContext);
/** The engine alone, for a component that only sends: nothing it holds redraws the caller. */
export function useGameEngine() {
  const engine = useContext(GameIntentContext);
  if (!engine) throw new Error("Game intents require the authenticated shell");
  return engine;
}
/** Batch 298: the choices short of confirmed, unchanged when a saved-pick notice leaves. */
export function useStandingIntents() {
  const engine = useGameEngine();
  const intents = useSyncExternalStore(
    engine.subscribe,
    engine.getStanding,
    engine.getStanding,
  );
  return { engine, intents };
}
/** Batch 298: one slot's choice, so only what shows it redraws when it changes. */
export function useGameIntent(key: string) {
  const engine = useGameEngine();
  const read = () => engine.get(key);
  return { engine, intent: useSyncExternalStore(engine.subscribe, read, read) };
}
export function useGameIntents() {
  const engine = useGameEngine();
  const intents = useSyncExternalStore(
    engine.subscribe,
    engine.getSnapshot,
    engine.getSnapshot,
  );
  return { engine, intents };
}
