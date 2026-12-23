import { keys } from '@/lib/queryKeys';
import { useCallback, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { apiFetch } from '../lib/api';
import { useAuth } from '../contexts/AuthContext';
import type { CompetitionTable, ResultsWeek } from '../lib/types';
import { compareCompetitions } from '../lib/competitions';
import { groupResultDays, type ResultDay } from '../lib/footballResults';
import { LONDON, openingSaturday, parseWeekParam, weekRange } from '../lib/footballWeek';
import { PageHeader } from '../components/PageHeader';
import { LeagueTableCard } from '../components/LeagueTableCard';
import { ResultWeekCarousel } from '../components/ResultWeekCarousel';
import { EmptyState } from '../components/EmptyState';
import { QueryErrorState } from '../components/QueryErrorState';
import { Skeleton } from '../components/ui/skeleton';
import { Tabs } from '../components/ui/tabs';

type View = 'tables' | 'results';

const VIEWS = [
  { value: 'tables' as const, label: 'Tables' },
  { value: 'results' as const, label: 'Results' },
];

/**
 * League tables and previous results across every competition we hold data for.
 *
 * The standalone half of Batch 16 — the inline half is the position and form that
 * sit beside each game on the pick screen.
 *
 * **Not a coupon surface since Batch 51.** It used to live at
 * `/leagues/:slug/predictions/football` and show only the competitions that league
 * played, which is the subset of football the reader's own card happened to cover
 * rather than the football they opened the screen to read. Nothing about the data
 * was ever league-scoped — one shared pool, ingested once — so untying it took a
 * league off the address, the switcher off the page (it would have been a control
 * that changed nothing) and the sub-nav with it. A member of no league can read it
 * too, which is why neither query waits on the league context.
 *
 * Both queries are cheap and unchanging by the hour: the data behind them is
 * written by a daily ingestion job, not fetched live, so a long `staleTime` costs
 * nothing in freshness and saves a request on every tab switch.
 *
 * **Results go a football week at a time** (Batch 275): Monday to Sunday in London,
 * named by its Saturday, through every week of the season (Batch 274's read). Which week
 * opens is the owner's rule of 23 Dec 2026, in `lib/footballWeek`: last weekend's from
 * Monday to Friday, this weekend's on Saturday and Sunday, and the newest week with
 * results when that one has none.
 */
export function FootballPage() {
  const { player } = useAuth();
  const timezone = player?.timezone ?? 'UTC';
  const [params, setParams] = useSearchParams();
  // `?week=` names the week on screen by any date in it; `?date=` is the address Batch 109
  // gave a result day, still honoured so an old link opens the week that day was in.
  const requestedWeek = parseWeekParam(params.get('week') ?? params.get('date'));
  // The clock is read once, when the screen opens: a member reading across midnight on a
  // Friday keeps the week they opened on rather than having it change under them.
  const [openedAt] = useState(() => new Date());
  const targetWeek = requestedWeek ?? openingSaturday(openedAt);
  // Batch 111. Which division is expanded, and which season's table it shows, are both
  // in the address so that coming back from a club's season lands on the table the
  // member left — same division open, same season, and therefore the same page height
  // for the browser to restore their scroll against.
  // Absent or empty, every table starts folded (Batch 264); a named division opens.
  const openCompetition = params.get('competition');
  const seasonParam = Number(params.get('season'));
  const season = Number.isFinite(seasonParam) && seasonParam > 0 ? seasonParam : undefined;
  // A `?week=` or `?date=` link is a link to results, so it opens on the tab that has them.
  // Read once, at mount: after that the tabs are the member's to move between, and a
  // later selection must not throw them back across the page.
  const [view, setView] = useState<View>(() =>
    params.has('week') || params.has('date') ? 'results' : 'tables',
  );

  /**
   * Expand one division, or collapse the open one.
   *
   * Replaced rather than pushed: opening a table is a filter on this screen, not a
   * journey through it, so the back button should leave Football Stats rather than
   * close an accordion. The result week below is pushed for exactly the opposite reason.
   */
  const toggleCompetition = useCallback(
    (competitionId: string, isOpen: boolean) => {
      setParams(
        (previous) => {
          const next = new URLSearchParams(previous);
          if (isOpen) next.set('competition', '');
          else next.set('competition', competitionId);
          return next;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  /**
   * Put the chosen week in the URL — pushed, not replaced.
   *
   * `useGameweekHistory` replaces because its parameter is a filter on one screen.
   * This one is the screen: moving through the season is the navigation, so back has
   * to be the way out of it, as Batch 109 asked of the days. A week is named by its
   * Saturday, because "this week" is a different Saturday next week and a shared link
   * should not drift. An old `?date=` goes, so the address names one week, not two.
   */
  const selectWeek = useCallback(
    (saturday: string) => {
      setParams((previous) => {
        const next = new URLSearchParams(previous);
        next.delete('date');
        next.set('week', saturday);
        return next;
      });
    },
    [setParams],
  );

  const tables = useQuery<CompetitionTable[]>({
    queryKey: keys.football.tables(season),
    queryFn: () =>
      apiFetch<CompetitionTable[]>(
        season === undefined ? '/api/v1/football/tables' : `/api/v1/football/tables?season=${season}`,
      ),
    staleTime: 5 * 60_000,
  });
  // The week is always asked for by name — the API's own default (the newest week with
  // any result) is not the owner's rule, so it is only the fallback below.
  const chosen = useQuery<ResultsWeek>({
    queryKey: keys.football.resultsWeek(targetWeek),
    queryFn: () =>
      apiFetch<ResultsWeek>(`/api/v1/football/results/week?week=${encodeURIComponent(targetWeek)}`),
    staleTime: 5 * 60_000,
    // A step to another week keeps this one on screen until the next arrives, so the
    // strip under the member's finger stays put instead of flashing to a skeleton.
    placeholderData: keepPreviousData,
  });
  const chosenWeek = asResultsWeek(chosen.data);
  // The summer break, an international weekend, a week a link named with nothing in it:
  // open on the newest week with results instead of an empty screen.
  const chosenIsEmpty = chosenWeek !== undefined && !holdsResults(chosenWeek);
  const newest = useQuery<ResultsWeek>({
    queryKey: keys.football.resultsWeek('newest'),
    queryFn: () => apiFetch<ResultsWeek>('/api/v1/football/results/week'),
    enabled: chosenIsEmpty,
    staleTime: 5 * 60_000,
  });
  const results = chosenIsEmpty ? newest : chosen;

  const active = view === 'tables' ? tables : results;
  // `isPending` rather than `isLoading` for results: in the moment the fallback is switched
  // on it has no data and may not have started fetching, and that is still loading.
  const activeLoading = view === 'tables' ? tables.isLoading : results.isPending && !results.isError;
  // The API's shape becomes the UI's assumption here, so it is checked here.
  const tableList = Array.isArray(tables.data) ? tables.data : [];
  const shownWeek = asResultsWeek(results.data);

  return (
    <div>
      <PageHeader title="Football Stats" eyebrow="Tables & results" />

      <Tabs items={VIEWS} value={view} onChange={setView} className="mb-4" variant="segmented" />

      {activeLoading && (
        <div className="space-y-3" aria-label="Loading football data">
          <Skeleton className="h-[220px] w-full rounded-lg" />
          <Skeleton className="h-[220px] w-full rounded-lg" />
        </div>
      )}

      {active.isError && (
        <QueryErrorState
          title="Couldn't load the football data"
          description={
            active.error instanceof Error ? active.error.message : 'Please try again shortly.'
          }
          onRetry={() => void active.refetch()}
        />
      )}

      {view === 'tables' && !tables.isLoading && !tables.isError && (
        <TablesView
          tables={tableList}
          timezone={timezone}
          openCompetition={openCompetition}
          onToggleCompetition={toggleCompetition}
        />
      )}

      {view === 'results' && !activeLoading && !results.isError && (
        <ResultsView
          data={shownWeek}
          stepping={results.isPlaceholderData}
          onSelectWeek={selectWeek}
        />
      )}
    </div>
  );
}

interface TablesViewProps {
  tables: CompetitionTable[];
  timezone: string;
  /** `null` or `''` leaves every division folded; a named division opens. */
  openCompetition: string | null;
  onToggleCompetition: (competitionId: string, isOpen: boolean) => void;
}

function TablesView({
  tables,
  timezone,
  openCompetition,
  onToggleCompetition,
}: TablesViewProps) {
  // The pick screen's order, not the ingestion job's. These are the same divisions a
  // member has just been reading down the coupon, so arriving at them shuffled costs a
  // search every time — `lib/competitions` is the one order both screens read in.
  const ordered = useMemo(() => [...tables].sort(compareCompetitions), [tables]);

  if (tables.length === 0) {
    return (
      <EmptyState
        title="No tables yet"
        description="Tables appear once the football data has been pulled in. We cover every competition a coupon has drawn from — not every competition in Britain — and cup rounds never have a table."
      />
    );
  }
  return (
    <div className="flex flex-col gap-4" data-testid="football-tables">
      {ordered.map((table) => (
        <LeagueTableCard
          key={table.competition_id}
          table={table}
          timezone={timezone}
          // Every table starts folded on a bare URL (Batch 264), as both game screens'
          // competitions have since Batch 259: the Premier League opened itself here
          // because it sorts first. A `?competition=` link, such as the way back from a
          // club's season, opens the division it names.
          open={table.competition_id === openCompetition}
          onToggle={() => onToggleCompetition(table.competition_id, table.competition_id === openCompetition)}
        />
      ))}
    </div>
  );
}

/** The week's answer, if the API sent the shape this screen reads. */
function asResultsWeek(data: unknown): ResultsWeek | undefined {
  if (!data || typeof data !== 'object') return undefined;
  const week = data as Partial<ResultsWeek>;
  return Array.isArray(week.weeks) && Array.isArray(week.results) ? (week as ResultsWeek) : undefined;
}

function holdsResults(data: ResultsWeek): boolean {
  return data.week !== null && data.week.matches > 0 && data.results.length > 0;
}

interface ResultsViewProps {
  /** Undefined when the answer was not the shape expected: read as no results. */
  data: ResultsWeek | undefined;
  /** True while the week on screen is the last one, kept there as the next one loads. */
  stepping: boolean;
  onSelectWeek: (saturday: string) => void;
}

/**
 * One football week at a time, its days and competitions grouped beneath it (Batch 275).
 *
 * Batch 109 put one matchday on screen with a strip of the others, but the read behind it
 * held only the three newest days. Batch 274's read holds the whole season by week, so the
 * strip is now a season of Saturdays and the screen shows the whole week: a Saturday's
 * matches with the Sunday and midweek ones that belong to it.
 *
 * Days read newest first, as the API sends them, each under its own heading; within a day
 * the competitions keep `lib/competitions` order. Days are London days, the same clock the
 * week itself is cut on, so a match never sits under a day outside its week.
 */
function ResultsView({ data, stepping, onSelectWeek }: ResultsViewProps) {
  const rows = data?.results;
  const days = useMemo(() => groupResultDays(rows ?? [], LONDON), [rows]);
  const week = data?.week;

  if (!data || !week || week.matches === 0 || days.length === 0) {
    return (
      <EmptyState
        title="No results yet"
        description="Previous results appear once the football data has been pulled in. We cover every competition a coupon has drawn from — not every competition in Britain."
      />
    );
  }

  return (
    // Busy while a step is on its way: the week on screen is the one being left. The test
    // id names the week that was asked for, so it is only `football-results` once it is.
    <div
      aria-busy={stepping}
      data-testid={stepping ? 'football-results-stepping' : 'football-results'}
    >
      {/* With one week there is nothing to move between, and a strip offering one stop is
          a control that changes nothing — the rule `GameweekNav` and `SeasonStrip` keep. */}
      {data.weeks.length > 1 && (
        <ResultWeekCarousel
          weeks={data.weeks}
          selected={week.saturday}
          previous={data.previous_week}
          next={data.next_week}
          onSelect={onSelectWeek}
        />
      )}

      {/* The season and the days the week covers, written once: the chips are abbreviated
          to fit a row of them, so this is where the season is named. */}
      <p className="mb-3 text-xs text-text-secondary" data-testid="result-week-summary">
        {data.season_label} · {weekRange(week.starts_on, week.ends_on)} · {week.matches}{' '}
        {week.matches === 1 ? 'result' : 'results'}
      </p>
      {data.truncated && (
        <p className="mb-3 text-xs text-text-secondary" data-testid="result-week-truncated">
          Showing the first {data.results.length} of this week&rsquo;s {week.matches} results.
        </p>
      )}

      <div className="flex flex-col gap-6">
        {days.map((day) => (
          <DayResults key={day.date} day={day} />
        ))}
      </div>
    </div>
  );
}

/**
 * One day of the week: its heading, then its competitions.
 *
 * Competition grouping stays underneath the day. A Saturday can hold a hundred and
 * eighty matches across twenty competitions, and a flat list under one heading reads as
 * an undifferentiated column.
 */
function DayResults({ day }: { day: ResultDay }) {
  const { competitions } = day;
  return (
    <section data-testid={`result-day-${day.date}`}>
      {/* The full day, year included. Stronger than the competition headings under it:
          a week holds several days, and each is where a member's eye lands first. */}
      <h2 className="mb-2 font-sans text-sm font-semibold text-text-primary">{day.label}</h2>
      <div className="flex flex-col gap-3">
        {competitions.map((group) => (
          <div key={group.competition_id}>
            {competitions.length > 1 && (
              <h3 className="mb-1 truncate eyebrow text-text-muted">{group.competition}</h3>
            )}
            <ul className="overflow-hidden rounded-lg border border-border bg-surface">
              {group.results.map((result) => (
                <li
                  key={result.match_id}
                  className="flex items-center gap-3 border-b border-border/50 px-3 py-2.5 last:border-0"
                  data-testid={`result-${result.match_id}`}
                >
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-sans text-text-primary">
                      <span className="font-medium">{result.home}</span>
                      <span className="mx-1.5 text-text-muted">v</span>
                      <span className="font-medium">{result.away}</span>
                    </p>
                    {competitions.length === 1 && (
                      <p className="truncate eyebrow text-text-muted">{result.competition}</p>
                    )}
                  </div>
                  <span className="shrink-0 rounded-md border border-border bg-surface-elevated px-2 py-1 font-mono text-xs font-semibold tabular-nums text-text-primary">
                    <span className="sr-only">
                      {result.home} {result.home_goals}, {result.away} {result.away_goals}
                    </span>
                    <span aria-hidden>
                      {result.home_goals}–{result.away_goals}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </section>
  );
}
