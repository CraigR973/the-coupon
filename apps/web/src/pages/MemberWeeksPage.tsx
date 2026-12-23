import { useEffect, type ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { endOfWeek, format, parseISO, startOfWeek } from "date-fns";
import { CalendarDays, ChevronRight } from "lucide-react";
import { EmptyState } from "../components/EmptyState";
import { PageHeader } from "../components/PageHeader";
import { QueryErrorState } from "../components/QueryErrorState";
import { Badge } from "../components/ui/badge";
import { Skeleton } from "../components/ui/skeleton";
import { useAuth } from "../contexts/AuthContext";
import { useLeague } from "../contexts/LeagueContext";
import { ApiError, apiFetch } from "../lib/api";
import { formatOdds } from "../lib/coupon";
import { fantasyResultLabel } from "../lib/fantasy";
import { coveredFixture, reserveOutcome } from "../lib/fantasyReserve";
import { groupResultLabel } from "../lib/groupCoupon";
import { keys } from "../lib/queryKeys";
import { formatCalendarDate, formatInstant, parseInstant } from "../lib/time";
import type { MemberWeek, MemberWeekPick, MemberWeeks } from "../lib/twoGameTypes";
import type { LeagueDetail } from "../lib/types";
import { cn } from "../lib/utils";

const LONDON = "Europe/London";

export function MemberWeeksPage() {
  const { slug: routeSlug = "", leagueId: routeLeagueId, playerId = "" } = useParams();
  const [params] = useSearchParams();
  const seasonParam = params.get("season");
  const requestedSeason = seasonParam && /^\d{1,4}$/.test(seasonParam) ? Number(seasonParam) : 0;
  const season = requestedSeason >= 1 && requestedSeason <= 9998 ? requestedSeason : null;
  const { player } = useAuth();
  const { leagues, selectLeague } = useLeague();
  const knownLeague = leagues.find((league) =>
    routeLeagueId ? league.id === routeLeagueId : league.slug === routeSlug,
  );
  const leagueQuery = useQuery({
    queryKey: keys.league.detail(routeSlug),
    queryFn: ({ signal }) => apiFetch<LeagueDetail>(`/api/v1/leagues/${encodeURIComponent(routeSlug)}`, { signal }),
    enabled: Boolean(routeSlug && !knownLeague?.id),
    staleTime: 60_000,
    retry: false,
  });
  const league = knownLeague?.id ? knownLeague : leagueQuery.data ?? knownLeague;
  const leagueId = routeLeagueId ?? league?.id ?? "";
  const slug = league?.slug ?? routeSlug;
  useEffect(() => {
    if (slug) selectLeague(slug);
  }, [slug, selectLeague]);

  const query = useQuery({
    queryKey: keys.memberWeeks(player?.id, leagueId, playerId, season),
    queryFn: ({ signal }) => apiFetch<MemberWeeks>(
      `/api/v1/leagues/${encodeURIComponent(leagueId)}/players/${encodeURIComponent(playerId)}/weeks${season === null ? "" : `?season=${season}`}`,
      { signal },
    ),
    enabled: Boolean(leagueId && playerId),
    retry: false,
  });

  const { data, dataUpdatedAt, refetch } = query;
  useEffect(() => {
    if (!data) return;
    const now = parseInstant(data.server_now).getTime();
    const nextLock = Math.min(
      ...data.weeks.flatMap(({ legacy, group, fantasy }) =>
        [legacy, group, fantasy].flatMap((game) => {
          if (!game || game.status === "cancelled" || game.status === "settled") return [];
          const at = parseInstant(game.locks_at).getTime();
          return at > now ? [at] : [];
        }),
      ),
    );
    if (!Number.isFinite(nextLock)) return;
    // The server clock schedules a new read. Only its new revealed flag can expose a pick.
    const delay = dataUpdatedAt + nextLock - now - Date.now();
    const timer = window.setTimeout(() => void refetch(), Math.min(Math.max(0, delay), 86_400_000));
    return () => window.clearTimeout(timer);
  }, [data, dataUpdatedAt, refetch]);

  const error = leagueQuery.error ?? query.error;
  return (
    <div className="space-y-6">
      <PageHeader
        title={data?.display_name ?? "Weekly picks"}
        eyebrow={league?.name ? `${league.name} · Weekly picks` : data && "Weekly picks"}
        back={slug
          ? { to: `/leagues/${encodeURIComponent(slug)}/players/${encodeURIComponent(playerId)}`, label: "Member profile" }
          : { to: "/leagues", label: "Leagues" }}
        wrapTitle
      />
      {error instanceof ApiError && error.status === 404 ? (
        <EmptyState title="Member history unavailable" description="This member’s history is unavailable in this league." />
      ) : error ? (
        <QueryErrorState
          title="Could not load weekly picks"
          description="Try again to see this member’s picks."
          onRetry={() => void (leagueQuery.isError ? leagueQuery.refetch() : refetch())}
        />
      ) : data ? (
        <WeekHistory history={data} timezone={player?.timezone ?? LONDON} />
      ) : (
        <div role="status" aria-label="Loading weekly picks">
          <Skeleton className="h-40 rounded-xl" />
        </div>
      )}
    </div>
  );
}

function WeekHistory({ history, timezone }: { history: MemberWeeks; timezone: string }) {
  if (history.weeks.length === 0) {
    return <EmptyState icon={<CalendarDays />} title="No weeks yet" description="Weeks appear here once picks open in this league." />;
  }

  const today = formatInstant(history.server_now, LONDON, "yyyy-MM-dd")!;
  const monday = format(startOfWeek(parseISO(today), { weekStartsOn: 1 }), "yyyy-MM-dd");
  const sunday = format(endOfWeek(parseISO(today), { weekStartsOn: 1 }), "yyyy-MM-dd");
  // The API orders each season newest first. A future week's Fantasy may already be open.
  const current = history.weeks.filter((week) => week.week_label >= monday && week.week_label <= sunday);
  const earlier = history.weeks.filter((week) => week.week_label < monday);
  const upcoming = history.weeks.filter((week) => week.week_label > sunday);
  const renderWeek = (week: MemberWeek, isCurrent = false) => (
    <WeekCard key={week.week_id} week={week} current={isCurrent} serverNow={history.server_now} timezone={timezone} />
  );

  return (
    <>
      {current.length > 0 && (
        <section className="space-y-3" aria-labelledby="member-current-week">
          <h2 id="member-current-week" className="font-sans text-lg font-semibold">This week</h2>
          {current.map((week) => renderWeek(week, true))}
        </section>
      )}
      {earlier.length > 0 && (
        <section className="space-y-3" aria-labelledby="member-earlier-weeks">
          <h2 id="member-earlier-weeks" className="font-sans text-lg font-semibold">Earlier weeks</h2>
          {earlier.map((week) => renderWeek(week))}
        </section>
      )}
      {upcoming.length > 0 && (
        <section className="space-y-3" aria-labelledby="member-upcoming-weeks">
          <h2 id="member-upcoming-weeks" className="font-sans text-lg font-semibold">Upcoming weeks</h2>
          {upcoming.map((week) => renderWeek(week))}
        </section>
      )}
    </>
  );
}

function WeekCard({
  week, current, serverNow, timezone,
}: {
  week: MemberWeek;
  current: boolean;
  serverNow: string;
  timezone: string;
}) {
  const { legacy, group, fantasy } = week;
  const lockTime = (at: string) => formatInstant(at, timezone, "EEE d MMM, HH:mm");
  const beforeLock = (at: string) => parseInstant(serverNow) < parseInstant(at);

  return (
    <article
      className={cn("min-w-0 rounded-xl border bg-surface", current ? "border-accent/60" : "border-border")}
      aria-labelledby={`member-week-${week.week_id}`}
    >
      <h3 id={`member-week-${week.week_id}`} className="border-b border-border px-4 py-3 font-sans font-semibold">
        <time dateTime={week.week_label}>{formatCalendarDate(week.week_label, "EEE d MMM yyyy")}</time>
      </h3>
      {week.format === "legacy" && legacy && (
        <GameSection title="Legacy round" to={week.destination}>
          {legacy.pick ? <PickRow pick={legacy.pick} scored /> : (
            <p className="text-sm text-text-muted">{beforeLock(legacy.locks_at) ? "No pick yet" : "No pick this round"}</p>
          )}
        </GameSection>
      )}
      {week.format === "two_game" && (
        <div className="divide-y divide-border">
          {group && (
            <GameSection title="Group pick" to={group.destination}>
              {group.pick ? <PickRow pick={group.pick} /> : (
                <p className="text-sm text-text-muted">
                  {group.status === "cancelled" ? "Cancelled" : beforeLock(group.locks_at) ? "No pick yet" : "No pick this week"}
                </p>
              )}
              {group.final && (
                <p className="text-xs text-text-secondary">Group coupon · {groupResultLabel(group.result)}</p>
              )}
            </GameSection>
          )}
          {fantasy && (
            <GameSection title="Fantasy picks" to={fantasy.destination}>
              {!fantasy.revealed ? (
                <p className="text-sm text-text-muted">
                  {fantasy.status === "cancelled" ? "Cancelled" : `Hidden until the Fantasy lock · ${lockTime(fantasy.locks_at)}`}
                </p>
              ) : (
                <>
                  {fantasy.totals?.entered && (
                    <p className="text-sm text-text-secondary">
                      {beforeLock(fantasy.locks_at)
                        ? `${fantasy.totals.slots_filled} of 6 picks saved${fantasy.totals.reserve ? " + reserve" : ""}`
                        : `${fantasy.totals.weekly_points} points · ${fantasyResultLabel(fantasy.totals.entry_result)}`}
                    </p>
                  )}
                  {fantasy.picks?.length ? (
                    <ol className="divide-y divide-border">
                      {fantasy.picks.map((pick) => (
                        <li key={pick.slot} className="py-2 first:pt-0 last:pb-0">
                          {/* Batch 284: the reserve, last, marked, with what became of it. */}
                          {pick.is_reserve && (
                            <p className="mb-1 text-xs text-text-secondary" data-testid="reserve-note">
                              <span className="eyebrow text-text-primary">Reserve</span> ·{" "}
                              {beforeLock(fantasy.locks_at)
                                ? "Comes in if a starter's match is called off"
                                : reserveOutcome(pick.reserve_state, coveredFixture(fantasy.picks ?? [], pick.covers_slot))}
                            </p>
                          )}
                          <PickRow pick={pick} scored />
                        </li>
                      ))}
                    </ol>
                  ) : (
                    <p className="text-sm text-text-muted">
                      {fantasy.status === "cancelled" ? "Cancelled" : beforeLock(fantasy.locks_at) ? "No picks yet" : "No picks this week"}
                    </p>
                  )}
                </>
              )}
            </GameSection>
          )}
        </div>
      )}
    </article>
  );
}

function GameSection({ title, to, children }: { title: string; to: string; children: ReactNode }) {
  return (
    <section className="space-y-2 px-4 pb-4">
      <h4 className="font-sans text-sm font-semibold">
        <Link to={to} className="flex min-h-11 items-center justify-between gap-2 underline-offset-2 hover:underline">
          {title}
          <ChevronRight className="h-4 w-4 shrink-0 text-text-muted" aria-hidden />
        </Link>
      </h4>
      {children}
    </section>
  );
}

function PickRow({ pick, scored = false }: { pick: MemberWeekPick; scored?: boolean }) {
  const variant = pick.result === "won" ? "success" : pick.result === "lost" ? "error" : "muted";
  return (
    <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
      <div className="min-w-0 flex-1 break-words">
        <p className="font-sans text-sm font-medium">{pick.home} v {pick.away}</p>
        <p className="text-sm text-text-secondary">
          {pick.runner_name}
          {scored && pick.price !== null && (
            <> · <span className="font-mono tabular-nums">{formatOdds(Number(pick.price))}</span></>
          )}
        </p>
      </div>
      <div className="shrink-0 space-y-1 text-right">
        <Badge variant={variant}>{fantasyResultLabel(pick.result)}</Badge>
        {scored && pick.points !== null && pick.result !== "pending" && (
          <p className="text-xs tabular-nums text-text-secondary">{pick.points} pts</p>
        )}
      </div>
    </div>
  );
}
