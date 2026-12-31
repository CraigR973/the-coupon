import { useEffect, useMemo, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { ChevronDown, Ticket } from 'lucide-react';
import { ApiError, apiFetch } from '../lib/api';
import { useAuth } from '../contexts/AuthContext';
import { useLeague } from '../contexts/LeagueContext';
import { type CountdownParts } from '../hooks/useCountdown';
import { useGameweekHistory, useSelectedGameweekId } from '../hooks/useGameweekHistory';
import { useOddsFormat } from '../hooks/useOddsFormat';
import { useRouteLeague } from '../hooks/useRouteLeague';
import {
  couponKey,
  gameweekKey,
  usePickEditor,
  type OutstandingPick,
} from '../hooks/usePickEditor';
import type {
  Coupon,
  FixtureSlate,
  GameweekSlate,
  GameweekStatus,
  OddsFormat,
  PickMarket,
  PickOutcome,
  SelectionOption,
} from '../lib/types';
import { competitionRank } from '../lib/competitions';
import { fixtureContext, outcomeLabel, roundName, roundPhase } from '../lib/coupon';
import {
  COUPON_SECTION_HASH,
  COUPON_SECTION_ID,
  NOT_STARTED_DETAIL,
  NOT_STARTED_TITLE,
  couponSectionPath,
  leagueSwitchPath,
  predictionsPath,
} from '../lib/leagues';
import { formatCalendarDate } from '../lib/time';
import { PageHeader } from '../components/PageHeader';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '../components/ui/dropdown-menu';
import { OddsGuide } from '../components/OddsGuide';
import { PickCard } from '../components/PickCard';
import { CouponSection } from '../components/CouponSection';
import { RoundStatus, type MyClaim } from '../components/RoundStatus';
import { OutstandingPickNotice } from '../components/OutstandingPickNotice';
import { CouponCompleteNotice } from '../components/CouponCompleteNotice';
import { PayPanel } from '../components/PayPanel';
import { GameweekNav } from '../components/GameweekNav';
import { EmptyState } from '../components/EmptyState';
import { QueryErrorState } from '../components/QueryErrorState';
import { entriesForRound } from '../components/PickRow';
import { Skeleton } from '../components/ui/skeleton';
import { cn } from '../lib/utils';
import { useExpiry } from '@/hooks/useExpiry';
import { Countdown } from '@/components/Countdown';

const FAR_PAST = new Date(0).toISOString();

/**
 * Put the reader in the round's copy section — the fold, the frozen price and the control
 * that copies them.
 *
 * Focus and not scroll alone: the section is what they asked for, so it should also be
 * where the keyboard is. `COUPON_SECTION_ID` is the one address it answers at, exported
 * from `lib/leagues` so the anchor, the redirect and every link into it agree.
 */
function focusCouponSection(): void {
  const target = document.getElementById(COUPON_SECTION_ID);
  if (!target) return;
  target.focus({ preventScroll: true });
  target.scrollIntoView?.({ block: 'start' });
}

/** The two states a round can still be claimed in — settlement has finished with the rest. */
const PICKABLE: ReadonlySet<GameweekStatus> = new Set(['scheduled', 'open']);

function formatCountdown(p: CountdownParts): string {
  if (p.expired) return 'Locked';
  if (p.days > 0) return `${p.days}d ${p.hours}h ${p.minutes}m`;
  if (p.hours > 0) return `${p.hours}h ${p.minutes}m ${p.seconds}s`;
  return `${p.minutes}m ${p.seconds}s`;
}

/** The current pick, derived from the slate's `mine` flags. */
function findMyPick(slate: GameweekSlate | undefined) {
  if (!slate) return null;
  for (const fixture of slate.fixtures) {
    const sel = fixture.selections.find((s: SelectionOption) => s.mine);
    if (sel) return { fixture, sel };
  }
  return null;
}

interface CompetitionGroup {
  competition_id: string;
  competition: string;
  fixtures: FixtureSlate[];
}

/**
 * The slate grouped by the provider's competition slug, each group ordered by kick-off.
 *
 * Display names can carry sponsor text and have changed before, so the group
 * identity and ordering use `fixtures.competition_id`.
 */
function groupByCompetition(fixtures: FixtureSlate[]): CompetitionGroup[] {
  const groups = new Map<string, FixtureSlate[]>();
  for (const fixture of fixtures) {
    const bucket = groups.get(fixture.competition_id) ?? [];
    bucket.push(fixture);
    groups.set(fixture.competition_id, bucket);
  }
  return [...groups.entries()]
    .map(([competition_id, groupFixtures]) => ({
      competition_id,
      competition: groupFixtures[0].competition,
      fixtures: [...groupFixtures].sort((a, b) => a.kickoff_utc.localeCompare(b.kickoff_utc)),
    }))
    .sort((a, b) => {
      const ar = competitionRank(a.competition_id);
      const br = competitionRank(b.competition_id);
      // The shared order, with one tiebreak only this screen can apply: among
      // competitions that rank equally the fuller card comes first, which is a
      // property of this slate rather than of the competition.
      return (
        ar[0] - br[0] ||
        ar[1] - br[1] ||
        b.fixtures.length - a.fixtures.length ||
        a.competition.localeCompare(b.competition) ||
        ar[2].localeCompare(br[2])
      );
    });
}

/** One 48px round context in place of the header, league card and section pills. */
function RoundContextRow({
  slug,
  leagueName,
  roundLabel,
  title,
  pathname,
  leagues,
  gameweekId,
}: {
  slug: string;
  leagueName: string | undefined;
  roundLabel: string;
  title: string;
  pathname: string;
  leagues: ReturnType<typeof useLeague>['leagues'];
  gameweekId: string | undefined;
}) {
  return (
    <div className="mb-3 flex h-12 min-w-0 items-center gap-2 border-b border-border" data-testid="round-context-row">
      <h1 className="sr-only">{title}</h1>
      <div className="flex min-w-0 items-center gap-1">
        <p className="max-w-[6rem] truncate text-label font-sans font-semibold text-text-primary sm:max-w-[14rem]">
          {leagueName ?? 'League'}
        </p>
        {leagues.length > 1 && (
          <DropdownMenu>
            <DropdownMenuTrigger
              type="button"
              aria-label="Switch league"
              data-testid="league-switch-strip"
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-text-secondary focus-visible:outline-hidden focus-visible:shadow-glow"
            >
              <ChevronDown className="h-4 w-4" aria-hidden />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" aria-label="Switch league">
              {leagues.map((league) => (
                <DropdownMenuItem key={league.slug} asChild>
                  <Link
                    to={leagueSwitchPath(league.slug, pathname)}
                    title={`Open ${league.name}`}
                    aria-current={league.slug === slug ? 'page' : undefined}
                  >
                    {league.name}
                  </Link>
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
      <span className="ml-auto min-w-0 truncate font-mono text-caption text-text-muted" data-testid="round-context-label">
        {roundLabel}
      </span>
      <nav className="flex shrink-0 items-center gap-1" aria-label="Coupon sections">
        <Link
          to={predictionsPath(slug)}
          aria-label="Current round"
          aria-current="page"
          className="flex h-8 items-center rounded-md px-1.5 text-caption font-semibold text-text-primary focus-visible:outline-hidden focus-visible:shadow-glow"
        >
          Round
        </Link>
        <Link
          to={predictionsPath(slug, '/results')}
          className="flex h-8 items-center rounded-md px-1.5 text-caption text-text-secondary focus-visible:outline-hidden focus-visible:shadow-glow"
        >
          Season
        </Link>
      </nav>
      <Link
        to={couponSectionPath(slug, gameweekId)}
        aria-label="Jump to coupon"
        className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-text-secondary focus-visible:outline-hidden focus-visible:shadow-glow"
      >
        <Ticket className="h-4 w-4" aria-hidden />
      </Link>
    </div>
  );
}

/**
 * The whole of this week's job, on one screen.
 *
 * Batch 105. `Your pick` and `Combined coupon` were two tabs over one round, and the split
 * was the product asking the member a question it should have answered itself: before the
 * deadline the slate matters, after it the coupon's result matters. Nobody wants to choose
 * between separate screens. This surface reads the round's phase (`roundPhase`) to label
 * the status and coupon. The slate leads at every
 * phase; the status and coupon sit below it on phones and beside it at desktop width.
 *
 * The old address still resolves: `/leagues/:slug/predictions/coupon` redirects here
 * carrying `?gw=` and landing on `#coupon`, which is where the fold, the frozen combined
 * price and the copy control now live.
 */
export function CurrentRoundPage() {
  const { player } = useAuth();
  const timezone = player?.timezone ?? 'UTC';
  const oddsFormat = useOddsFormat();
  const { slug, name: leagueName } = useRouteLeague();
  const { hasLeagues, isLoading: leaguesLoading, leagues } = useLeague();
  const gameweekId = useSelectedGameweekId();
  const { hash, pathname } = useLocation();
  // Closed on first paint, and owned here rather than inside the section because three
  // things outside it open it on arrival (Batch 117). A page-level `useState` survives
  // every re-render this screen does — the countdown ticks once a second — and resets only
  // when the member navigates to a different round, which is the right moment to re-fold.
  const [couponOpen, setCouponOpen] = useState(false);

  const {
    data: slate,
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery<GameweekSlate>({
    queryKey: gameweekKey(slug, gameweekId),
    queryFn: () =>
      apiFetch<GameweekSlate>(
        `/api/v1/leagues/${slug}/gameweek/current${gameweekId ? `?gameweek_id=${gameweekId}` : ''}`,
      ),
    staleTime: 30_000,
    enabled: hasLeagues,
  });

  // The combined coupon, read alongside the slate rather than on its own screen. A round
  // with no coupon yet answers 404 and simply leaves this undefined — the section below
  // then shows who is still to pick, which is the only news there is.
  const { data: couponResponse } = useQuery<Coupon>({
    queryKey: couponKey(slug, gameweekId),
    queryFn: () =>
      apiFetch<Coupon>(
        `/api/v1/leagues/${slug}/coupon${gameweekId ? `?gameweek_id=${gameweekId}` : ''}`,
      ),
    staleTime: 30_000,
    enabled: hasLeagues,
  });
  // The boundary where the API's shape becomes this screen's assumption, and therefore
  // where the shape is checked — the same guard `useGameweekHistory` puts on the season
  // list. Everything below indexes into `legs`, and a response without one is a round
  // with no coupon rather than a page that throws.
  const coupon = Array.isArray(couponResponse?.legs) ? couponResponse : undefined;
  // Batch 308: created with two games, and no first week set yet.
  const notStarted = leagues.some((league) => league.slug === slug && league.not_started);
  const slateNotPublished = error instanceof ApiError && error.status === 404;

  // Anchored on the round the slate actually came back with, which on the default view
  // is the API's choice rather than the newest date (see `useGameweekHistory`).
  const history = useGameweekHistory(slug, hasLeagues, slate?.gameweek_id);
  const navigate = useNavigate();

  // Batch 165. These two used to be `useCountdown`, which ticks every second — so this
  // whole screen, fixtures and roster and coupon included, re-rendered once a second to
  // learn two booleans that change exactly once each. `useExpiry` sets one timeout to the
  // boundary; the ticking text lives in a memoised `<Countdown>` below.
  const lockPassed = useExpiry(slate?.locks_at_utc ?? FAR_PAST);
  const openPassed = useExpiry(slate?.picks_open_at_utc ?? FAR_PAST);
  // Read before the editor because the editor needs it: only a member who did *not*
  // already hold a pick can have been the one who filled the coupon (Batch 108).
  const myPick = findMyPick(slate);
  const {
    submit,
    pendingKey,
    isSubmitting,
    outstanding,
    resolveOutstanding,
    discardOutstanding,
    completion,
    dismissCompletion,
  } = usePickEditor(slug, slate?.gameweek_id, { holdsPick: !!myPick });

  // Mirrors the API's own rule (`pick_refusal`): the stored instants decide both ends of
  // the claim period and `status` only rules out a round settlement has finished with.
  // Deriving "shut" from `status === 'open'` alone would hold members out of a round
  // whose opening has passed until the hourly job got round to relabelling it.
  //
  // Batch 73 made `pickRefusal` in `lib/coupon.ts` the written-down form of this rule, for
  // the surfaces that only *label* a round. This stays expressed through the countdowns
  // because it needs to flip live while a member watches, and because it decides whether a
  // pick can be submitted rather than what a badge says. Keep the two in step.
  const notOpenYet =
    !!slate?.picks_open_at_utc && !openPassed && PICKABLE.has(slate.status);
  // The deadline half of the same rule, kept apart from `notOpenYet` because the phase
  // needs to tell "too early" from "too late" and the selections do not.
  const claimingShut = !slate || !PICKABLE.has(slate.status) || lockPassed;
  const locked = claimingShut || notOpenYet;
  // Batch 209 (ADR 0009): in a league that charges a fee, a member who owes cannot pick —
  // the API refuses with 402 — so their cards take the same locked state a shut round's
  // do, rather than looking open until a tap is refused. Only while the round could
  // otherwise be picked: the round's own phase and clock still describe the round.
  const owesToPick = !!slate?.fee && slate.fee.owed_pence > 0 && !locked;
  const cardsLocked = locked || owesToPick;
  const groups = useMemo(() => groupByCompetition(slate?.fixtures ?? []), [slate?.fixtures]);

  const memberCount = slate?.members.length ?? 0;
  const missingCount = slate?.members_missing_picks ?? 0;
  const phase = roundPhase({
    settled: slate?.status === 'settled',
    claimingShut,
    notOpenYet,
    memberCount,
    missingCount,
    mine: !!myPick,
  });

  const roundLabel = slate
    ? roundName(
        slate.number,
        formatCalendarDate(slate.starts_on, 'EEE d MMM yyyy'),
        slate.season_week,
      )
    : 'This round';

  const entries = useMemo(
    () => entriesForRound(coupon, slate?.members ?? [], player?.id),
    [coupon, slate?.members, player?.id],
  );
  const settledLegsByFixture = useMemo(() => {
    const byFixture = new Map<string, Coupon['legs']>();
    if (phase !== 'settled' || !coupon) return byFixture;
    for (const leg of coupon.legs) {
      const legs = byFixture.get(leg.fixture_id) ?? [];
      legs.push(leg);
      byFixture.set(leg.fixture_id, legs);
    }
    return byFixture;
  }, [coupon, phase]);

  const mine: MyClaim | null = myPick
    ? {
        selection: outcomeLabel(
          myPick.sel.market,
          myPick.sel.outcome,
          myPick.fixture.home,
          myPick.fixture.away,
        ),
        context: fixtureContext(
          myPick.sel.market,
          myPick.sel.outcome,
          myPick.fixture.home,
          myPick.fixture.away,
        ),
        competition: myPick.fixture.competition,
        odds: myPick.sel.odds,
      }
    : null;

  // A notification tap or a legacy combined-coupon link arrives pointed at the copy
  // section. Focus rather than scroll alone: the section is what the reader asked for, so
  // it should also be where the keyboard is.
  useEffect(() => {
    if (hash !== COUPON_SECTION_HASH) return;
    // Opened as well as focused, since Batch 117 folded the legs away: all three ways in
    // exist to put a member in front of a finished coupon, and every one of them would
    // otherwise land them on a closed accordion. The section element itself always
    // renders, so focus and scroll are unaffected by the fold.
    setCouponOpen(true);
    focusCouponSection();
  }, [hash, coupon?.gameweek_id, slate?.gameweek_id]);

  // The completion hand-off (Batch 108). It navigates as well as focusing, so the address
  // bar names the round that was completed and the link is shareable — and it focuses
  // directly rather than leaving it to the effect above, because a member who arrived
  // from a notification is *already* at `#coupon`, and an unchanged hash fires nothing.
  //
  // It does not write to the clipboard. The copy control lives in the section this opens
  // and the member presses it themselves; a submission that silently replaced whatever
  // they had copied would be a worse surprise than the extra tap.
  const openCompletedCoupon = () => {
    if (!completion) return;
    dismissCompletion();
    setCouponOpen(true);
    navigate(couponSectionPath(slug, completion.gameweekId));
    focusCouponSection();
  };

  if (!leaguesLoading && !hasLeagues) {
    return (
      <div>
        <PageHeader title="This week's coupon" />
        <EmptyState
          title="You're not in a league yet"
          description={
            <>
              Join one to start picking.{' '}
              <Link to="/leagues/discover" className="text-primary underline underline-offset-2">
                Find a league
              </Link>
            </>
          }
        />
      </div>
    );
  }

  const clock = !slate
    ? ''
    : slate.status === 'settled'
      ? ''
      : notOpenYet
        ? <>Picks open in <Countdown target={slate.picks_open_at_utc!} format={formatCountdown} /></>
        : claimingShut
          ? 'Picks are locked'
          : <>Picks lock in <Countdown target={slate.locks_at_utc} format={formatCountdown} /></>;

  const couponBlock = slate ? (
    <CouponSection
      coupon={coupon}
      entries={entries}
      phase={phase}
      memberCount={memberCount}
      roundLabel={roundLabel}
      oddsFormat={oddsFormat}
      open={couponOpen}
      onToggle={() => setCouponOpen((v) => !v)}
    />
  ) : null;

  const slateBlock = slate ? (
    <section aria-labelledby="slate-heading" data-testid="slate-section">
      <h2
        id="slate-heading"
        className="mb-2 eyebrow text-text-primary"
      >
        {cardsLocked ? 'Slate and prices' : 'Pick your selection'}
      </h2>
      <OddsGuide compact />

      {slate.fixtures.length === 0 ? (
        <EmptyState
          title="No fixtures on the slate"
          description="There are no priced fixtures for this gameweek yet."
        />
      ) : (
        <div className="flex flex-col gap-4">
          {/* Ahead of everything else, deliberately: a member holding an unsent or
              unconfirmed claim has already picked, and telling them to pick is the wrong
              next instruction. */}
          {outstanding && (
            <OutstandingPickNotice
              outstanding={outstanding}
              onResolve={resolveOutstanding}
              onDiscard={discardOutstanding}
              disabled={cardsLocked}
            />
          )}
          {groups.map((group, index) => (
            <CompetitionSection
              key={group.competition_id}
              group={group}
              /* The slate is already ordered — pyramid rank, then the fuller card — so
                 the first group is the one the member is most likely to want, and the
                 round screen has to open showing a fixture and a price rather than a
                 list of headings and counts. Only the first: a hundred-fixture slate
                 still has to scan as competitions. */
              defaultOpen={index === 0}
              timezone={timezone}
              locked={cardsLocked}
              pendingKey={pendingKey}
              outstanding={outstanding}
              busy={isSubmitting}
              oddsFormat={oddsFormat}
              settledLegsByFixture={settledLegsByFixture}
              onGrab={submit}
            />
          ))}
        </div>
      )}
    </section>
  ) : null;

  return (
    <div>
      <RoundContextRow
        slug={slug}
        leagueName={leagueName}
        roundLabel={roundLabel}
        title={history.isLatest ? "This week's coupon" : 'Past coupon'}
        pathname={pathname}
        leagues={leagues}
        gameweekId={slate?.gameweek_id}
      />
      <GameweekNav history={history} compact />

      {/*
        Batch 48: the API served this card from a *failed* price refresh — last known
        odds, or none at all. Saying so is the difference between stale numbers and
        stale numbers presented as current. Optional field, so an API that predates it
        simply never sets this.
      */}
      {slate?.odds_degraded && (
        <div
          role="status"
          aria-live="polite"
          data-testid="odds-degraded-banner"
          className="mb-4 rounded-lg border border-warning/30 bg-warning/[0.08] dark:bg-warning/15 px-4 py-2.5 text-center text-xs font-sans text-text-primary"
        >
          Prices may be out of date — the odds source isn't responding right now.
        </div>
      )}

      {/*
        Batch 206 (ADR 0009). Above the fixtures, because in a league that charges a fee
        a member who owes cannot pick at all, and the slate is where they would find that
        out the hard way. Only while the round can still be claimed: what a shut round
        "costs to pick" is a question nobody is asking. A league without a fee sends no
        `fee`, so nothing here renders.
      */}
      {slate?.fee && !claimingShut && (
        <PayPanel gameweekId={slate.gameweek_id} fee={slate.fee} />
      )}

      {isLoading && (
        <div className="space-y-4" aria-label="Loading this week's coupon">
          <Skeleton className="h-[220px] w-full rounded-lg" />
          <Skeleton className="h-[220px] w-full rounded-lg" />
        </div>
      )}

      {isError && slateNotPublished && (
        <EmptyState
          title={notStarted ? NOT_STARTED_TITLE : 'No coupon this week yet'}
          description={
            notStarted
              ? NOT_STARTED_DETAIL
              : "This round's slate hasn't been published yet. Check back soon."
          }
        />
      )}

      {isError && !slateNotPublished && (
        <QueryErrorState
          title="Couldn't load this week's coupon"
          description="Check your connection, then try again."
          onRetry={() => void refetch()}
        />
      )}

      <div className="flex flex-col gap-6 lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(20rem,24rem)]">
        <div className="min-w-0">{slateBlock}</div>
        {slate && (
          <aside className="min-w-0" aria-label="Round status and coupon">
            <RoundStatus
              phase={phase}
              clock={clock}
              pickedCount={memberCount - missingCount}
              memberCount={memberCount}
              mine={mine}
              oddsFormat={oddsFormat}
              canSwitch={!cardsLocked}
              payToPick={owesToPick}
            />
            {completion && (
              <div className="mb-4">
                <CouponCompleteNotice
                  memberCount={completion.memberCount}
                  onOpen={openCompletedCoupon}
                  onDismiss={dismissCompletion}
                />
              </div>
            )}
            {couponBlock}
          </aside>
        )}
      </div>
    </div>
  );
}

/**
 * One competition's fixtures behind a collapsible header.
 *
 * Closed by default, *except the first*: a hundred-fixture slate should still scan
 * as league headers, with members opening only the competitions they care about —
 * but a round screen on which every fixture is hidden shows neither a game nor a
 * price, which is what the member came for (Batch 139).
 *
 * `defaultOpen` seeds the state and nothing more. A member who closes the first
 * group keeps it closed across a slate refetch, because reopening what somebody
 * just shut is worse than the defect this fixes.
 */
function CompetitionSection({
  group,
  defaultOpen = false,
  timezone,
  locked,
  pendingKey,
  outstanding,
  busy,
  oddsFormat,
  settledLegsByFixture,
  onGrab,
}: {
  group: CompetitionGroup;
  defaultOpen?: boolean;
  timezone: string;
  locked: boolean;
  pendingKey: string | null;
  outstanding: OutstandingPick | null;
  busy: boolean;
  oddsFormat: OddsFormat;
  settledLegsByFixture: ReadonlyMap<string, Coupon['legs']>;
  onGrab: (fixtureId: string, market: PickMarket, outcome: PickOutcome) => void;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const claimed = group.fixtures.filter((f) => f.taken_by_names.length > 0).length;

  return (
    <section data-testid={`competition-${group.competition_id}`}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="mb-1 flex w-full items-center justify-between gap-2 rounded-md border border-border bg-surface-elevated px-3 py-2 text-left tap-target focus-visible:outline-hidden focus-visible:shadow-glow"
      >
        <span className="min-w-0 truncate eyebrow text-text-primary">
          {group.competition}
        </span>
        <span className="flex shrink-0 items-center gap-2">
          <span className="font-mono text-caption tabular-nums text-text-muted">
            {claimed > 0 ? `${claimed}/${group.fixtures.length}` : group.fixtures.length}
          </span>
          <ChevronDown
            className={cn('h-4 w-4 text-text-muted transition-transform', open && 'rotate-180')}
            aria-hidden
          />
        </span>
      </button>

      {open && (
        <div className="flex flex-col gap-4">
          {group.fixtures.map((fixture) => (
            <PickCard
              key={fixture.fixture_id}
              fixture={fixture}
              timezone={timezone}
              locked={locked}
              pendingKey={pendingKey}
              outstanding={outstanding}
              busy={busy}
              oddsFormat={oddsFormat}
              settledLegs={settledLegsByFixture.get(fixture.fixture_id)}
              onGrab={onGrab}
            />
          ))}
        </div>
      )}
    </section>
  );
}
