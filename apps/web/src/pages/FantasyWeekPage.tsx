import { useId, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, Copy } from "lucide-react";
import { toast } from "sonner";
import { useAuth } from "../contexts/AuthContext";
import { useGameRoute } from "../hooks/useGameRoute";
import { useGameNavigation, useStandingIntents } from "../hooks/useGameIntents";
import { useExpiry } from "../hooks/useExpiry";
import { useShortlist } from "../hooks/useShortlist";
import { useOnlineStatus } from "../hooks/useOnlineStatus";
import type { CountdownParts } from "../hooks/useCountdown";
import { apiFetch, ApiError, NetworkError } from "../lib/api";
import { intentKey } from "../lib/gameIntents";
import { fantasyResultLabel, movedPrice } from "../lib/fantasy";
import { memberWeeksPath } from "../lib/leagues";
import {
  SLOT_NUMBERS,
  destinationFor,
  heldFixture,
  heldSelection,
  slipSummary,
  type SlotView,
} from "../lib/fantasySlip";
import {
  RESERVE_SLOT,
  buildFantasyShareText,
  coveredFixture,
  reserveOutcome,
  reserveUpside,
  slipCount,
} from "../lib/fantasyReserve";
import { groupByCompetition, type FixtureGroup } from "../lib/gameFixtures";
import {
  gamePath,
  gameQueryKey,
  type GameTarget,
  type GameEntry,
  type FantasyGame,
  type FantasyFixture,
  type FantasyResultsCard,
  type FantasyResultsPick,
  type FantasySwap,
} from "../lib/twoGameTypes";
import type { OddsFormat } from "../lib/types";
import { formatOdds } from "../lib/coupon";
import { formatCalendarDate, formatInstant } from "../lib/time";
import { cn } from "../lib/utils";
import { WeekFeePanel } from "../components/WeekFeePanel";
import {
  CompetitionChips,
  SECTION_SCROLL_MARGIN,
  STICKY_HEADER,
} from "../components/FixtureRow";
import { GameHeader, GameRules } from "../components/GameHeader";
import { Countdown } from "../components/Countdown";
import {
  FantasyFixtureCard,
  type HeldOnCard,
  type MovedOnCard,
} from "../components/FantasyFixtureCard";
import {
  FantasySlotCard,
  ReserveSwapSheet,
  SlipBar,
  SwapSheet,
  type PendingSwap,
  type ReserveSwapAction,
  type SlotQueryState,
} from "../components/FantasySlip";
import { ShortlistSwitch, type FixtureView } from "../components/Shortlist";
import { Sheet } from "../components/ui/sheet";
import { Button } from "../components/ui/button";
import { ResultLateLine } from "../components/ResultLateLine";

function formatCountdown(p: CountdownParts): string {
  if (p.expired) return "now";
  if (p.days > 0) return `${p.days}d ${p.hours}h`;
  if (p.hours > 0) return `${p.hours}h ${p.minutes}m`;
  return `${p.minutes}m ${p.seconds}s`;
}

export function FantasyWeekPage() {
  const target = useGameRoute("fantasy");
  return (
    <FantasyWeek
      key={`${target.league_id}/${target.week_id}`}
      target={target}
    />
  );
}

/**
 * The fantasy week on the old coupon layout (Batch 232).
 *
 * The fixtures lead, in folded competition sections, and every price is a button: a tap
 * saves it straight into the slip — the slot already holding that fixture, otherwise the
 * first free one, and with six in, the member says which pick to swap. The slip sits
 * beside the fixtures at desktop width and below them on narrower screens, where a bar
 * keeps its count in view and opens it as a sheet.
 *
 * Saving is exactly the six-slot screen's: one addressed slot write at a time through the
 * shared intent engine, with its revision check, readback and named price confirmation.
 * Batch 235: there is no slot to aim at any more. A tap fills the held fixture's slot or the
 * first free one, a second tap on the member's own price removes that pick, and each slot
 * offers Remove; a full slip still asks which pick to swap.
 */
function FantasyWeek({ target }: { target: GameTarget }) {
  const { player } = useAuth();
  const oddsFormat: OddsFormat = player?.oddsFormat ?? "decimal";
  const leagues = useGameNavigation();
  const client = useQueryClient();
  // Batch 298: confirmed saves are left to their own notices, so one clearing after 3 s
  // does not redraw every fixture and price.
  const { engine, intents } = useStandingIntents();
  const online = useOnlineStatus();
  const [swap, setSwap] = useState<PendingSwap | null>(null);
  // Batch 259 (owner, 28 Nov 2026): every competition starts folded, as Batch 238 had them,
  // unless the week has only one. What the member opens or folds survives the 30-second
  // refresh, and a jump chip opens its competition.
  const [openSections, setOpenSections] = useState<Record<string, boolean>>({});
  const [slipOpen, setSlipOpen] = useState(false);
  // Batch 284: the reserve swap, which is one call outside the intent engine.
  const [swapBusy, setSwapBusy] = useState(false);
  const [swapError, setSwapError] = useState<string | null>(null);
  const [chooserOpen, setChooserOpen] = useState(false);
  const lastSwap = useRef<{ key: string; operation: string } | null>(null);
  const barRef = useRef<HTMLButtonElement | null>(null);
  const slateRef = useRef<HTMLElement | null>(null);
  const memberKey = gameQueryKey(player?.id ?? "", target);
  const query = useQuery({
    queryKey: [...memberKey, "view"],
    queryFn: async ({ signal }) => {
      try {
        return {
          game: await apiFetch<FantasyGame>(gamePath(target), { signal }),
          retained: null,
        };
      } catch (error) {
        if (!(error instanceof ApiError) || error.status !== 404) throw error;
        const history = await apiFetch<{ fantasy: FantasyResultsCard | null }>(
          `/api/v1/leagues/${target.league_id}/weeks/${target.week_id}/results`,
          { signal },
        );
        if (!history.fantasy) throw error;
        return { game: null, retained: history.fantasy };
      }
    },
    retry: false,
    refetchInterval: 30_000,
  });
  const game = query.data?.game,
    retained = query.data?.retained;
  const locked = useExpiry(
    game?.locks_at ?? retained?.locks_at ?? "1970-01-01T00:00:00Z",
  );
  const opened = useExpiry(
    game?.opens_at ?? retained?.opens_at ?? "1970-01-01T00:00:00Z",
  );
  // Batch 267 (owner, 14 Dec 2026): the member's shortlist for this week, kept on this
  // phone. Fixtures can be starred until the week locks, even before it opens; the list is
  // forgotten once it locks.
  const shortlistActive = !!game && !locked && game.entry_state !== "locked";
  const shortlist = useShortlist(player?.id, target, game?.locks_at, shortlistActive);
  const [fixtureView, setFixtureView] = useState<FixtureView>("all");
  const results = useQuery({
    queryKey: [...memberKey, "results"],
    queryFn: ({ signal }) =>
      apiFetch<{ fantasy: FantasyResultsCard | null }>(
        `/api/v1/leagues/${target.league_id}/weeks/${target.week_id}/results`,
        { signal },
      ),
    enabled: !!game && locked,
    retry: false,
    refetchInterval: 30_000,
  });
  // Each slot's own readback, which decides what the slot holds and whether it may be
  // written. Read only once the game is known, as the slot cards always did.
  const entries = useQueries({
    queries: SLOT_NUMBERS.map((slot) => ({
      queryKey: [...memberKey, "entry", slot],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        apiFetch<GameEntry>(`${gamePath(target)}/slots/${slot}`, { signal }),
      retry: false,
      refetchInterval: 30_000,
      enabled: !!game,
    })),
  });
  // Batch 284: slot 7, the reserve, read only in a week that takes one. Nothing about the
  // reserve shows anywhere unless the week read says `reserve_available`.
  const reserveOn = !!game?.reserve_available;
  const reserveEntry = useQuery({
    queryKey: [...memberKey, "entry", RESERVE_SLOT],
    queryFn: ({ signal }) =>
      apiFetch<GameEntry>(`${gamePath(target)}/slots/${RESERVE_SLOT}`, { signal }),
    retry: false,
    refetchInterval: 30_000,
    enabled: !!game && reserveOn,
  });
  const editable = !!game && game.entry_state === "open" && !locked && opened;
  const slotNumbers: readonly number[] = reserveOn
    ? [...SLOT_NUMBERS, RESERVE_SLOT]
    : SLOT_NUMBERS;
  const slotEntries = reserveOn ? [...entries, reserveEntry] : entries;
  const allViews: SlotView[] = slotNumbers.map((slot, index) => {
    const entry = slotEntries[index];
    const intent = intents.find(
      (value) => intentKey(value.target, value.slot) === intentKey(target, slot),
    );
    const knownOffline =
      !online &&
      !!entry.data &&
      (!entry.isError || entry.error instanceof NetworkError);
    const ready =
      editable &&
      !!entry.data &&
      (!entry.isFetching || knownOffline) &&
      (!entry.isError || knownOffline) &&
      !["checking", "sending"].includes(intent?.phase ?? "");
    const pick = entry.data
      ? entry.data.pick
      : slot === RESERVE_SLOT
        ? (game?.reserve?.pick ?? null)
        : (game?.slots.find((value) => value.slot === slot)?.pick ?? null);
    return {
      slot,
      pick,
      intent,
      movedPrice: movedPrice(intent, target, slot),
      ready,
    };
  });
  /** The six starters; `allViews` adds the reserve when the week takes one. */
  const views = allViews.slice(0, SLOT_NUMBERS.length);
  const reserveView = reserveOn ? allViews[SLOT_NUMBERS.length] : null;
  const viewOf = (slot: number) => allViews.find((value) => value.slot === slot);
  const slotQueries: SlotQueryState[] = slotEntries.map((entry) => ({
    revision: entry.data?.revision ?? null,
    isError: entry.isError,
    refetch: () => void entry.refetch(),
  }));
  const queryOf = (slot: number) => slotQueries[slotNumbers.indexOf(slot)];
  const fixtures = useMemo(
    () => new Map((game?.fixtures ?? []).map((value) => [value.fixture_id, value])),
    [game?.fixtures],
  );
  const groups = useMemo(
    () => groupByCompetition(game?.fixtures ?? []),
    [game?.fixtures],
  );
  const isOpen = (competition: string) => openSections[competition] ?? groups.length === 1;
  const upTo = slipSummary(views).upTo + reserveUpside(views, reserveView?.pick ?? null);
  const hasReserve = !!reserveView?.pick;
  /** A competition's count, as its header and jump chip show it: picks of fixtures, or fixtures. */
  const countLabel = (group: FixtureGroup<FantasyFixture>) => {
    const mine = group.fixtures.filter((fixture) =>
      allViews.some((view) => view.pick?.fixture_id === fixture.fixture_id),
    ).length;
    return mine > 0 ? `${mine}/${group.fixtures.length}` : `${group.fixtures.length}`;
  };
  const publicCard = retained ?? results.data?.fantasy;
  const shortlisted = (game?.fixtures ?? []).filter((fixture) =>
    shortlist.has(fixture.fixture_id),
  );
  // The shortlist view needs something on it; clearing or unstarring the last one shows all.
  const showing: FixtureView =
    fixtureView === "shortlist" && shortlisted.length > 0 ? "shortlist" : "all";
  const league = leagues.find((value) => value.league_id === target.league_id);
  const refresh = () => {
    void client.invalidateQueries({ queryKey: ["two-games", player?.id] });
  };

  /** What this fixture's card shows as the member's, and whether a tap may save now. */
  function forCard(fixture: FantasyFixture): {
    held: HeldOnCard | null;
    heldElsewhere: boolean;
    canChoose: boolean;
  } {
    const destination = destinationFor(fixture.fixture_id, allViews);
    if (destination.kind === "full")
      return { held: null, heldElsewhere: false, canChoose: editable && fixture.eligible };
    const view = viewOf(destination.slot)!;
    const selection = heldSelection(view);
    const held =
      selection && selection.fixture_id === fixture.fixture_id
        ? {
            selection,
            slot: view.slot,
            pick:
              view.pick &&
              view.pick.fixture_id === selection.fixture_id &&
              view.pick.market === selection.market &&
              view.pick.outcome === selection.outcome
                ? view.pick
                : null,
            phase:
              view.intent?.body.fixture_id === fixture.fixture_id
                ? view.intent.phase
                : undefined,
          }
        : null;
    return {
      held,
      heldElsewhere: false,
      canChoose: editable && fixture.eligible && view.ready,
    };
  }

  /**
   * Batch 251: a save of this fixture refused because its price moved, offered on the row
   * the member tapped. Confirming sends the API's new price into the same slot, exactly
   * as the picks card's "Confirm odds" does; Cancel dismisses the refusal, so the slot
   * keeps whatever it held before.
   */
  function movedFor(fixture: FantasyFixture): MovedOnCard | null {
    const view = allViews.find(
      (value) =>
        value.movedPrice !== null &&
        value.intent?.body.fixture_id === fixture.fixture_id,
    );
    if (!view || !view.intent || view.movedPrice === null) return null;
    const { intent, slot } = view;
    const price = view.movedPrice;
    const revision = queryOf(slot).revision;
    return {
      slot,
      outcome: intent.body.outcome,
      price,
      ready: view.ready && revision !== null,
      onConfirm: () => {
        if (revision === null) return;
        engine.choose(
          target,
          slot,
          {
            fixture_id: intent.body.fixture_id,
            market: intent.body.market,
            outcome: intent.body.outcome,
            odds: price,
          },
          revision,
        );
      },
      onCancel: () => engine.dismiss(intentKey(target, slot)),
    };
  }

  function choose(
    fixture: FantasyFixture,
    market: string,
    outcome: string,
    odds: string,
  ) {
    const destination = destinationFor(fixture.fixture_id, allViews);
    if (destination.kind === "full") {
      setSwap({ fixture, market, outcome, odds });
      return;
    }
    const revision = queryOf(destination.slot).revision;
    if (revision === null) return;
    engine.choose(
      target,
      destination.slot,
      { fixture_id: fixture.fixture_id, market, outcome, odds },
      revision,
    );
  }

  /** Withdraw a slot's own saved pick (Batch 235): its card's Remove, or a second tap. */
  function removeSlot(slot: number) {
    const view = viewOf(slot);
    const revision = queryOf(slot)?.revision ?? null;
    if (!editable || !view?.pick || !view.ready || revision === null) return;
    engine.remove(
      target,
      slot,
      {
        fixture_id: view.pick.fixture_id,
        market: view.pick.market,
        outcome: view.pick.outcome,
      },
      revision,
    );
  }

  /**
   * Batch 284: trade the reserve with one starter (`POST …/fantasy/swap`), before the lock.
   * Both picks keep their saved prices; either side may be empty, which moves the one pick.
   * A retry of the same swap reuses its operation id, so it can never happen twice.
   */
  async function swapReserve(starterSlot: number) {
    const starterRevision = queryOf(starterSlot)?.revision ?? null;
    const reserveRevision = queryOf(RESERVE_SLOT)?.revision ?? null;
    if (!editable || swapBusy || starterRevision === null || reserveRevision === null) return;
    const key = `${starterSlot}/${starterRevision}/${reserveRevision}`;
    const operation =
      lastSwap.current?.key === key ? lastSwap.current.operation : crypto.randomUUID();
    lastSwap.current = { key, operation };
    setSwapBusy(true);
    setSwapError(null);
    try {
      const result = await apiFetch<FantasySwap>(`${gamePath(target)}/swap`, {
        method: "POST",
        body: JSON.stringify({
          starter_slot: starterSlot,
          starter_revision: starterRevision,
          reserve_revision: reserveRevision,
          operation_id: operation,
        }),
        expectedMemberId: player?.id,
        timeoutMs: 10_000,
      });
      lastSwap.current = null;
      client.setQueryData([...memberKey, "entry", starterSlot], result.starter);
      client.setQueryData([...memberKey, "entry", RESERVE_SLOT], result.reserve);
      setChooserOpen(false);
      refresh();
    } catch (error) {
      if (error instanceof ApiError) {
        lastSwap.current = null;
        setSwapError(
          error.code === "LOCKED"
            ? "Fantasy has locked, so your picks can no longer change."
            : error.code === "ENTRY_CHANGED"
              ? "Your picks changed meanwhile. Check them and try again."
              : error.code === "NOTHING_TO_SWAP"
                ? "There was nothing to swap."
                : `The swap was refused: ${error.message}`,
        );
        setChooserOpen(false);
        refresh();
      } else {
        setSwapError("The swap could not be confirmed. Try again; it will not happen twice.");
      }
    } finally {
      setSwapBusy(false);
    }
  }

  /** Batch 284: "Make reserve" on a starter, "Make starter" on the reserve. */
  function swapActionFor(view: SlotView): ReserveSwapAction | null {
    if (!reserveView || !editable || !view.pick) return null;
    const blocked =
      swapBusy ||
      !view.ready ||
      !reserveView.ready ||
      queryOf(view.slot)?.revision == null ||
      queryOf(RESERVE_SLOT)?.revision == null;
    if (view.slot !== RESERVE_SLOT)
      return {
        label: "Make reserve",
        onClick: () => void swapReserve(view.slot),
        disabled: blocked,
      };
    const empty = views.find((value) => heldFixture(value) === null);
    return {
      label: "Make starter",
      onClick: () => (empty ? void swapReserve(empty.slot) : setChooserOpen(true)),
      disabled: blocked || (!!empty && !empty.ready),
    };
  }

  /** Copy for chat (Batch 284): the member's picks, the reserve last as "(reserve)". */
  async function copyPicks(weekLabel: string) {
    const picks = allViews.flatMap((view) => {
      const fixture = view.pick ? fixtures.get(view.pick.fixture_id) : undefined;
      return view.pick && fixture
        ? [
            {
              home: fixture.home,
              away: fixture.away,
              runner_name: view.pick.runner_name,
              price: view.pick.frozen_odds ?? null,
              result: view.pick.result,
              is_reserve: view.slot === RESERVE_SLOT,
            },
          ]
        : [];
    });
    try {
      await navigator.clipboard.writeText(
        buildFantasyShareText(picks, { weekLabel, oddsFormat }),
      );
      toast.success("Picks copied");
    } catch {
      toast.error("Could not copy picks");
    }
  }

  if (query.isPending) return <p role="status">Loading this Fantasy week…</p>;
  if (query.isError && (!query.data || !(query.error instanceof NetworkError)))
    return (
      <section className="space-y-3">
        <h1 className="text-2xl font-semibold">Fantasy week unavailable</h1>
        <p role="alert">{query.error.message}</p>
        <Button variant="outline" onClick={() => void query.refetch()}>
          Try again
        </Button>
        <Link to="/" className="underline">
          Home
        </Link>
      </section>
    );
  const shown = game ?? retained;
  if (!shown) return null;
  const points = game?.result.points ?? retained?.result.weekly_points ?? 0;
  const status =
    game?.result.status ?? retained?.result.entry_result ?? "no_entry";
  const provisional = game?.result.provisional ?? retained?.result.provisional;
  const late = !!(game?.result.late ?? retained?.result.late);
  // Batch 294: state the void rule only once the API applies it (the web ships first).
  const voidRule = !!(game?.void_rule ?? retained?.void_rule);
  const filledCount =
    game?.progress.filled_count ?? retained?.progress.slots_filled ?? 0;
  // Batch 284: retained history (the game read is gone) shows the reserve under the six.
  const retainedReserve = retained?.reserve_available ? (retained.reserve?.pick ?? null) : null;
  const retainedPicks =
    retained?.members?.find((member) => member.player_id === player?.id)?.picks ?? [];
  // Batch 246: an empty tile's "+ Pick" closes the slip and puts the member on the fixtures.
  const toFixtures = () => {
    setSlipOpen(false);
    window.setTimeout(() => {
      slateRef.current?.scrollIntoView?.({ block: "start" });
      slateRef.current?.focus({ preventScroll: true });
    }, 0);
  };
  const afterLock = locked || game?.entry_state === "locked";
  // Batch 284: after the lock, the starter the reserve came in for, by its fixture.
  const reserveNote = () => {
    const pick = reserveView?.pick;
    if (!afterLock || !pick) return null;
    const starter = pick.covers_slot ? viewOf(pick.covers_slot)?.pick : null;
    const fixture = starter ? fixtures.get(starter.fixture_id) : undefined;
    return reserveOutcome(
      pick.reserve_state,
      fixture ? `${fixture.home} v ${fixture.away}` : null,
    );
  };
  const tile = (view: SlotView) => (
    <FantasySlotCard
      key={view.slot}
      target={target}
      view={view}
      query={queryOf(view.slot)}
      fixture={view.pick ? fixtures.get(view.pick.fixture_id) : undefined}
      editable={editable}
      onRemove={() => removeSlot(view.slot)}
      onPick={toFixtures}
      oddsFormat={oddsFormat}
      reserve={view.slot === RESERVE_SLOT}
      swapAction={swapActionFor(view)}
      reserveNote={view.slot === RESERVE_SLOT ? reserveNote() : undefined}
      voidRule={voidRule}
    />
  );
  const slots = () => (
    <div className="space-y-2">
      <div className="grid grid-cols-2 gap-2">{views.map(tile)}</div>
      {reserveView && tile(reserveView)}
      {swapError && (
        <p role="alert" className="font-sans text-sm text-text-primary">
          {swapError}
        </p>
      )}
      {reserveOn && allViews.some((view) => view.pick) && (
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => void copyPicks(formatCalendarDate(shown.week_label, "EEE d MMM"))}
          className="w-full transition-none"
        >
          <Copy className="h-3.5 w-3.5" aria-hidden />
          Copy for chat
        </Button>
      )}
    </div>
  );
  const fixtureCard = (fixture: FantasyFixture, competition: string) => (
    <FantasyFixtureCard
      key={fixture.fixture_id}
      fixture={fixture}
      competition={competition}
      oddsFormat={oddsFormat}
      {...forCard(fixture)}
      onChoose={(market, outcome, odds) => choose(fixture, market, outcome, odds)}
      onRemove={(slot) => removeSlot(slot)}
      moved={movedFor(fixture)}
      star={
        shortlistActive
          ? {
              starred: shortlist.has(fixture.fixture_id),
              onToggle: () => shortlist.toggle(fixture.fixture_id),
            }
          : null
      }
    />
  );
  const slate = game && (
    <section
      ref={slateRef}
      tabIndex={-1}
      aria-label="Fantasy fixtures"
      data-testid="fantasy-slate"
      className="scroll-mt-20 focus-visible:outline-hidden"
    >
      <h2 className="mb-2 eyebrow text-text-primary">
        {editable ? "Tap a price to add it" : "Fixtures and prices"}
      </h2>
      {game.fixtures.length === 0 ? (
        <p className="font-sans text-sm text-text-secondary">
          Fixtures are pending; an empty response does not confirm a break.
        </p>
      ) : (
        <div className="flex flex-col gap-4">
          {shortlistActive && shortlisted.length > 0 && (
            <ShortlistSwitch
              count={shortlisted.length}
              view={showing}
              onView={setFixtureView}
              onClear={() => {
                shortlist.clear();
                setFixtureView("all");
              }}
            />
          )}
          {showing === "shortlist" ? (
            // Batch 267: only the starred fixtures, under plain competition headings, each the
            // same row with its live prices, so a tap here picks exactly as anywhere else.
            groupByCompetition(shortlisted).map((group) => (
              <div
                key={group.competition_id}
                className="flex flex-col gap-2"
                data-testid={`fantasy-shortlist-${group.competition_id}`}
              >
                <h3 className="eyebrow text-text-primary">{group.competition}</h3>
                {group.fixtures.map((fixture) => fixtureCard(fixture, group.competition))}
              </div>
            ))
          ) : (
            <>
              <CompetitionChips
                label="Fantasy competitions"
                chips={groups.map((group) => ({
                  id: group.competition_id,
                  anchor: `fantasy-competition-${group.competition_id}`,
                  name: group.competition,
                  count: countLabel(group),
                }))}
                onJump={(id) => setOpenSections((value) => ({ ...value, [id]: true }))}
              />
              {groups.map((group) => {
                // Batch 245: a fixture with no prices to tap waits in one row at the end of its
                // competition, unless the member already holds it.
                const shownNow = (fixture: FantasyFixture) =>
                  fixture.quote.prices.length > 0 ||
                  views.some((view) => view.pick?.fixture_id === fixture.fixture_id);
                const card = (fixture: FantasyFixture) => fixtureCard(fixture, group.competition);
                const unpriced = group.fixtures.filter((fixture) => !shownNow(fixture));
                return (
                  <CompetitionSection
                    key={group.competition_id}
                    group={group}
                    open={isOpen(group.competition_id)}
                    onToggle={() =>
                      setOpenSections((value) => ({
                        ...value,
                        [group.competition_id]: !isOpen(group.competition_id),
                      }))
                    }
                    count={countLabel(group)}
                  >
                    {group.fixtures.filter(shownNow).map(card)}
                    {unpriced.length > 0 && (
                      <UnpricedFold count={unpriced.length}>{unpriced.map(card)}</UnpricedFold>
                    )}
                  </CompetitionSection>
                );
              })}
            </>
          )}
        </div>
      )}
      {editable && (
        <SlipBar
          filled={views.filter((view) => view.pick).length}
          upTo={upTo}
          onOpen={() => setSlipOpen(true)}
          barRef={barRef}
          hasReserve={hasReserve}
        />
      )}
    </section>
  );
  const lockTime = formatInstant(shown.locks_at, "Europe/London", "EEE HH:mm");
  return (
    <div className="space-y-5" data-testid="fantasy-game">
      <GameHeader target={target} weekLabel={shown.week_label} />
      {/* Batch 244: the week bar names the week and the switch the game, so the heading is
          for assistive technology; one status line and one rules line replace the header's
          three paragraphs. */}
      <header className="space-y-1">
        <h1 className="sr-only">
          Fantasy · {formatCalendarDate(shown.week_label, "d MMM")}
        </h1>
        <p className="font-sans text-sm text-text-primary" data-testid="game-status">
          {editable ? (
            <>
              Fantasy locks in{" "}
              <span className="font-mono font-semibold tabular-nums">
                <Countdown target={shown.locks_at} format={formatCountdown} />
              </span>
              <span className="text-text-secondary"> · {lockTime}</span>
            </>
          ) : (
            <>
              <span role="status" className="font-medium">
                {retained
                  ? "Retained locked history"
                  : locked
                    ? "Fantasy locked"
                    : !opened
                      ? "Entry has not opened"
                      : "Entries suspended"}
              </span>
              <span className="text-text-secondary">
                {" "}
                ·{" "}
                {retained || locked
                  ? formatInstant(shown.locks_at, "Europe/London", "EEE d MMM HH:mm")
                  : !opened
                    ? `Opens ${formatInstant(shown.opens_at, "Europe/London", "EEE d MMM HH:mm")}`
                    : `Locks ${formatInstant(shown.locks_at, "Europe/London", "EEE d MMM HH:mm")}`}
              </span>
            </>
          )}
        </p>
        <GameRules summary="Up to six picks, one per fixture. A win scores its odds × 10.">
          <p>
            Up to six picks on different fixtures. Partial entries count. Members
            can share selections, including the Group game.
          </p>
          <p>
            A winning pick scores its frozen odds × 10; losses and voids score
            nothing. Group adds no points.
          </p>
          <p>
            Locks{" "}
            {formatInstant(shown.locks_at, "Europe/London", "EEE d MMM HH:mm")}{" "}
            London.
          </p>
        </GameRules>
      </header>
      <WeekFeePanel fee={shown.fee} onRefresh={refresh} />
      {query.isError && (
        <p role="alert" className="font-sans text-sm text-text-primary">
          The latest game could not be refreshed. Showing the last received
          view; saves will verify the current slot before sending.
        </p>
      )}
      <div className="flex flex-col gap-6 lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(20rem,24rem)]">
        <div className="min-w-0">{slate}</div>
        <aside
          aria-label="Your Fantasy picks"
          className="min-w-0 lg:sticky lg:top-20 lg:max-h-[calc(100vh-6rem)] lg:self-start lg:overflow-y-auto"
        >
          {/* Batch 246: one "Your picks" card, the week's score over six compact tiles. */}
          <section className="rounded-xl border border-border bg-surface">
            <div aria-label="Fantasy weekly result" role="group" className="space-y-0.5 p-4 pb-3">
              <div className="flex items-baseline justify-between gap-2">
                <h2 className="font-sans text-base font-semibold text-text-primary">
                  Your picks
                </h2>
                {game && upTo > points && (
                  <span className="font-mono text-sm tabular-nums text-text-secondary">
                    up to {upTo} pts
                  </span>
                )}
              </div>
              <p className="font-sans text-sm text-text-secondary">
                {filledCount} of 6 slots{hasReserve || retainedReserve ? " + reserve" : ""} ·{" "}
                {fantasyResultLabel(status)}
              </p>
              <p className="font-sans text-lg font-semibold text-text-primary">
                {points} weekly points · {provisional ? "Provisional" : "Final"}
              </p>
              {late && <ResultLateLine />}
            </div>
            <div className="px-4 pb-4">
              {game ? (
                slots()
              ) : (
                <div className="grid grid-cols-2 gap-2">
                  {retained?.slots?.map((entry) => (
                    <article
                      key={entry.slot}
                      aria-label={`Fantasy slot ${entry.slot}`}
                      className={cn(
                        "min-w-0 rounded-lg border px-2.5 py-2",
                        entry.pick ? "border-border bg-surface" : "border-dashed border-border-strong",
                      )}
                    >
                      <p className="break-words font-sans text-sm text-text-primary">
                        {entry.pick
                          ? // Batch 249: the price at 2 dp, and no points on a pick still to play.
                            `${entry.pick.runner_name} · ${formatOdds(Number(entry.pick.frozen_odds), oddsFormat)} · ${fantasyResultLabel(entry.pick.result)}${entry.pick.result === "pending" ? "" : ` · ${entry.pick.points ?? 0} points`}`
                          : "Empty slot"}
                      </p>
                    </article>
                  ))}
                  {retainedReserve && (
                    <article
                      aria-label="Fantasy reserve"
                      className="col-span-2 min-w-0 space-y-0.5 rounded-lg border border-border bg-surface px-2.5 py-2"
                    >
                      <p className="font-sans text-xs text-text-secondary">
                        <span className="eyebrow text-text-primary">Reserve</span>
                        <span data-testid="reserve-note">
                          {" "}
                          ·{" "}
                          {reserveOutcome(
                            retainedReserve.reserve_state,
                            coveredFixture(retainedPicks, retainedReserve.covers_slot),
                          )}
                        </span>
                      </p>
                      <p className="break-words font-sans text-sm text-text-primary">
                        {`${retainedReserve.runner_name} · ${formatOdds(Number(retainedReserve.frozen_odds), oddsFormat)} · ${fantasyResultLabel(retainedReserve.result)}${retainedReserve.result === "pending" ? "" : ` · ${retainedReserve.points ?? 0} points`}`}
                      </p>
                    </article>
                  )}
                </div>
              )}
            </div>
            {league && (
              <Link
                to={`/leagues/${league.slug}/leaderboard`}
                className="flex min-h-11 items-center justify-between gap-2 rounded-b-xl border-t border-border px-4 font-sans text-sm font-semibold text-text-primary hover:bg-surface-elevated focus-visible:outline-hidden focus-visible:shadow-glow"
              >
                Season table
                <ChevronRight className="h-4 w-4 text-text-muted" aria-hidden />
              </Link>
            )}
          </section>
        </aside>
      </div>
      {results.isError && (
        <div className="space-y-2">
          <p role="alert">Member totals could not be refreshed.</p>
          <Button variant="outline" onClick={() => void results.refetch()}>
            Retry member totals
          </Button>
        </div>
      )}
      {publicCard?.members && (
        <section
          aria-label="Member weekly totals"
          className="space-y-1 rounded-lg border border-border bg-surface p-4"
        >
          <h2 className="font-sans text-lg font-semibold">Member weekly totals</h2>
          <ul className="space-y-1">
            {publicCard.members.map((member) => (
              <FantasyMemberRow key={member.player_id} member={member} leagueId={target.league_id} locked={locked} />
            ))}
          </ul>
          {publicCard.result.final && (
            <p className="font-sans text-sm font-medium">
              {publicCard.winner_ids?.length
                ? `Weekly winners: ${publicCard.members
                    .filter((member) =>
                      publicCard.winner_ids?.includes(member.player_id),
                    )
                    .map((member) => member.display_name)
                    .join(", ")}`
                : "No weekly winner"}
            </p>
          )}
        </section>
      )}
      {game && (
        <Sheet
          open={slipOpen}
          onClose={() => setSlipOpen(false)}
          title={`Your picks · ${slipCount(views.filter((view) => view.pick).length, hasReserve)}`}
          triggerRef={barRef}
        >
          <div className="max-h-[70vh] space-y-3 overflow-y-auto pb-2">
            {upTo > 0 && (
              <p className="font-mono text-sm tabular-nums text-text-secondary">
                up to {upTo} pts
              </p>
            )}
            {slots()}
          </div>
        </Sheet>
      )}
      {game && (
        <SwapSheet
          pending={swap}
          views={allViews}
          fixtures={fixtures}
          revisions={allViews.map((view) => queryOf(view.slot).revision)}
          oddsFormat={oddsFormat}
          onSwap={(slot, revision) => {
            if (!swap) return;
            engine.choose(
              target,
              slot,
              {
                fixture_id: swap.fixture.fixture_id,
                market: swap.market,
                outcome: swap.outcome,
                odds: swap.odds,
              },
              revision,
            );
            setSwap(null);
          }}
          onClose={() => setSwap(null)}
        />
      )}
      {game && reserveView && (
        <ReserveSwapSheet
          open={chooserOpen}
          views={views}
          fixtures={fixtures}
          disabled={swapBusy}
          oddsFormat={oddsFormat}
          onChoose={(slot) => void swapReserve(slot)}
          onClose={() => setChooserOpen(false)}
        />
      )}
    </div>
  );
}

export function FantasyMemberRow({
  member, leagueId, locked,
}: {
  member: NonNullable<FantasyResultsCard["members"]>[number];
  leagueId: string;
  locked: boolean;
}) {
  const totalId = useId();
  const total = `: ${member.weekly_points} points · ${fantasyResultLabel(member.entry_result)}`;
  return (
    <li className="flex items-start rounded-lg border border-border px-3 font-sans text-sm">
      {member.display_name === "Former member" ? (
        <span className="py-3 font-medium">{member.display_name}</span>
      ) : (
        <Link
          to={memberWeeksPath({ id: leagueId }, member.player_id)}
          className="inline-flex min-h-11 min-w-0 max-w-[40%] items-center break-words font-medium underline underline-offset-2"
        >
          <span className="min-w-0">{member.display_name}</span>
        </Link>
      )}
      {locked && member.picks ? (
        <details className="group min-w-0 flex-1">
          <summary
            aria-label={`Toggle picks for ${member.display_name}`}
            aria-describedby={totalId}
            className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 rounded-lg py-2 font-medium hover:bg-surface-elevated focus-visible:outline-hidden focus-visible:shadow-glow [&::-webkit-details-marker]:hidden"
          >
            <span id={totalId} className="min-w-0 break-words">{total}</span>
            <ChevronDown
              className="h-4 w-4 shrink-0 text-text-muted group-open:rotate-180"
              aria-hidden
            />
          </summary>
          <MemberPicks picks={member.picks} />
        </details>
      ) : (
        <p className="min-w-0 py-3">{total}</p>
      )}
    </li>
  );
}

function MemberPicks({ picks }: { picks: FantasyResultsPick[] }) {
  if (picks.length === 0) {
    return <p className="border-t border-border px-3 py-2 text-text-secondary">No picks this week.</p>;
  }
  return (
    <ul aria-label="Picks" className="divide-y divide-border border-t border-border">
      {picks.map((pick) => (
        <li key={pick.slot} className="space-y-0.5 break-words px-3 py-2">
          {/* Batch 284: the reserve comes last (slot 7), marked, with what became of it. */}
          {pick.is_reserve && (
            <p className="text-xs text-text-secondary" data-testid="reserve-note">
              <span className="eyebrow text-text-primary">Reserve</span> ·{" "}
              {reserveOutcome(pick.reserve_state, coveredFixture(picks, pick.covers_slot))}
            </p>
          )}
          <p className="font-medium text-text-primary">{pick.home} v {pick.away}</p>
          <p className="text-text-secondary">
            {pick.runner_name} ·{" "}
            <span className="font-mono tabular-nums">{formatOdds(Number(pick.price))}</span>
          </p>
          <p className={cn(
            "text-xs",
            pick.result === "won" ? "text-success" :
              pick.result === "lost" ? "text-error" : "text-text-muted",
          )}>
            {fantasyResultLabel(pick.result)}
          </p>
        </li>
      ))}
    </ul>
  );
}

/**
 * One competition's fixtures behind a header that folds them away (Batch 232). Batch 245:
 * its header stays in view under the top bar while its fixtures scroll, and the page holds
 * the fold state, so a jump chip can open a folded section and the member's choice survives
 * the 30-second refresh. Batch 259: every section starts folded unless it is the week's only
 * one.
 */
function CompetitionSection({
  group,
  open,
  onToggle,
  count,
  children,
}: {
  group: FixtureGroup<FantasyFixture>;
  open: boolean;
  onToggle: () => void;
  count: string;
  children: ReactNode;
}) {
  return (
    <section
      id={`fantasy-competition-${group.competition_id}`}
      data-testid={`fantasy-competition-${group.competition_id}`}
      className={SECTION_SCROLL_MARGIN}
    >
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className={cn(
          STICKY_HEADER,
          "mb-1 flex w-full items-center justify-between gap-2 rounded-md border border-border bg-surface-elevated px-3 py-2 text-left tap-target focus-visible:outline-hidden focus-visible:shadow-glow",
        )}
      >
        <span className="min-w-0 truncate eyebrow text-text-primary">
          {group.competition}
        </span>
        <span className="flex shrink-0 items-center gap-2">
          <span className="font-mono text-caption tabular-nums text-text-muted">{count}</span>
          <ChevronDown
            className={cn(
              "h-4 w-4 text-text-muted transition-transform",
              open && "rotate-180",
            )}
            aria-hidden
          />
        </span>
      </button>
      {open && <div className="flex flex-col gap-2">{children}</div>}
    </section>
  );
}

/** The fixtures in a competition with no prices to tap yet, folded into one row (Batch 245). */
function UnpricedFold({ count, children }: { count: number; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        className="flex min-h-11 w-full items-center justify-between gap-2 rounded-lg border border-dashed border-border px-3 font-sans text-sm text-text-secondary hover:bg-surface-elevated focus-visible:outline-hidden focus-visible:shadow-glow"
      >
        {count === 1 ? "1 fixture without prices yet" : `${count} fixtures without prices yet`}
        <ChevronDown
          className={cn("h-4 w-4 shrink-0 text-text-muted transition-transform", open && "rotate-180")}
          aria-hidden
        />
      </button>
      {open && <div className="mt-2 flex flex-col gap-2">{children}</div>}
    </div>
  );
}
