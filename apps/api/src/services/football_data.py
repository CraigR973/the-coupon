"""Ingest and serve football data — league tables, previous results, and recent form.

Batch 16. Two halves that never meet a provider at the same time:

**Ingestion** (:func:`sync_football_data`, :func:`backfill_season`) runs on the scheduler,
pulls each competition's table and results, reconciles club names, and writes ``teams`` /
``matches`` / ``standings``.

**Reads** (:func:`league_tables`, :func:`recent_results`, :func:`fixture_context`) touch
only those tables. No screen, inline or otherwise, can cause an upstream request. That is
not a nicety: API-Football's free plan allows 100 requests a *day* and 10 a minute, so a
single member refreshing the pick screen could exhaust it before lunch.

What gets ingested is decided by what is already on the card. The competitions are the
distinct ``fixtures.competition_id`` values in the pool, which means the football data
follows the slate automatically — a league that adds a division gets its table on the next
run, and a division nobody plays costs nothing. They are synced least-recently-first, so
when there are more competitions than a run's budget the tail rotates in rather than
starving.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta

import structlog
from pydantic import BaseModel
from sqlalchemy import ColumnElement, Date, cast, delete, func, literal, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.fixture import Fixture
from src.models.match import Match
from src.models.standing import Standing
from src.models.team import Team
from src.models.two_game import ProviderSnapshot
from src.schemas import UtcDatetime
from src.services.football_provider import (
    CompetitionKey,
    FootballDataProvider,
    FootballDataRefused,
    FormResult,
    LeagueTable,
    MatchResult,
    MatchState,
    TableSource,
    TeamRef,
    current_season,
    form_result,
    season_for,
)
from src.services.result_identity import adopt_identities
from src.services.season_calendar import season_bounds, season_label
from src.services.team_matching import (
    normalise_name,
    record_alias,
    resolve_names,
    resolve_names_by_competition,
)

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

Sleeper = Callable[[float], Awaitable[None]]


def _naive_utc(value: datetime) -> datetime:
    """Strip to naive UTC (the storage convention for every ``*_utc`` column)."""
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


# ── Read views (what the router serialises) ────────────────────────────────────


class FormMatch(BaseModel):
    """One finished match from one club's point of view."""

    match_id: str
    kickoff_utc: UtcDatetime
    opponent: str
    home: bool
    goals_for: int
    goals_against: int
    result: FormResult


class TeamContext(BaseModel):
    """A club's table line and recent form — what sits beside a fixture on the card.

    The two halves come and go separately (Batch 273). :func:`fixture_context` fills the
    table figures when the club's division table was read within :data:`CONTEXT_MAX_AGE`,
    and the form when that division's results were; a club with neither gets no context.
    """

    team_id: str
    name: str
    position: int | None = None
    played: int | None = None
    points: int | None = None
    goal_difference: int | None = None
    #: Most recent **last**, e.g. ``"LWWDW"`` — the order every football table prints.
    form: str = ""
    recent: list[FormMatch] = []


class FixtureContext(BaseModel):
    """Both clubs' context for one fixture. Either side may be unresolved."""

    home: TeamContext | None = None
    away: TeamContext | None = None


class TableEntry(BaseModel):
    """One club's line in a stored table, and the matches its form line is made of.

    ``recent`` is the same shape :class:`TeamContext` carries on the pick screen, so a
    form line means one thing wherever it is drawn. It defaults to empty rather than
    being required: Vercel deploys the client from ``main`` on merge while the API waits
    for ``/ship-prod``, and for that window the browser reads a table from an API that
    has never heard of this field.
    """

    position: int
    team_id: str
    team: str
    played: int
    won: int
    drawn: int
    lost: int
    goals_for: int
    goals_against: int
    goal_difference: int
    points: int
    #: Most recent **last**, e.g. ``"LWWDW"`` — the order every football table prints.
    form: str
    #: Most recent **first** — the order it is trimmed in. See :func:`league_tables`.
    recent: list[FormMatch] = []
    #: ``"East"`` or ``"West"`` in a league played in two halves, where places repeat; empty
    #: everywhere else. Batch 277.
    section: str = ""


class CompetitionTable(BaseModel):
    competition_id: str
    competition: str
    season: int
    #: When this table was last ingested — shown as "as of", because a stored table is
    #: only as current as the last run.
    updated_at: UtcDatetime | None
    #: One section after another, in position order within each.
    rows: list[TableEntry]
    #: Whom the screen credits it to, when the source's licence asks for that. Batch 277.
    source: TableSource | None = None


class ResultEntry(BaseModel):
    match_id: str
    competition_id: str
    competition: str
    kickoff_utc: UtcDatetime
    home: str
    away: str
    home_goals: int
    away_goals: int


class ResultsWeekSummary(BaseModel):
    """One Monday-to-Sunday football week, named by its Saturday (Batch 274)."""

    #: The week's name: a member says "Saturday the 19th", not "the week of the 14th".
    saturday: date
    #: Monday, the week's first London calendar day.
    starts_on: date
    #: Sunday, its last.
    ends_on: date
    #: Finished matches in it, across the whole pool.
    matches: int


class ResultsWeek(BaseModel):
    """One football week of results and the season's weeks that have any (Batch 274).

    Shaped for the Results tab stepping through a season with ‹ › (Batch 275): one
    request answers the week on screen, where the arrows go, and the whole list, so a step
    is one round trip and the screen never has to guess which weeks exist.
    """

    #: The season by its starting year (2026-27 is ``2026``); a week belongs to the season
    #: its Saturday falls in, so a week is never split between two seasons.
    season: int
    #: How the season is written on a screen: ``2026/27``.
    season_label: str
    #: The week on screen. ``None`` only when nothing was asked for and the season holds
    #: no results at all; a week that was asked for always comes back, empty or not.
    week: ResultsWeekSummary | None
    #: The nearest earlier and later weeks *in this season* that have results — where ‹
    #: and › go. ``None`` at either end of the season's results.
    previous_week: date | None
    next_week: date | None
    #: Every week of the season with at least one result, oldest first.
    weeks: list[ResultsWeekSummary]
    #: The week's finished matches, newest first — the same rows and order as
    #: ``GET /football/results``, so one screen groups both the same way.
    results: list[ResultEntry]
    #: True when the week held more rows than the backstop and some were left off.
    truncated: bool


class TeamSeasonMatch(BaseModel):
    """One match on a club's season, from that club's point of view.

    The same shape as :class:`FormMatch` where the two overlap, and wider where a season
    needs it to be: a form line is five finished matches and this is everything, so the
    score is nullable, the state is explicit, and there is no ``result`` for a match that
    has not been played.
    """

    match_id: str
    kickoff_utc: UtcDatetime
    opponent: str
    opponent_team_id: str
    #: True when this club is at home. The one thing a scoreline cannot be read without.
    home: bool
    state: MatchState
    #: The provider's own words — "FT", "PP", a live minute. Display text, not a filter.
    status: str = ""
    goals_for: int | None = None
    goals_against: int | None = None
    #: ``None`` until there is a final score to derive it from. An in-play match has a
    #: running score and no result, which is the same rule the form line follows.
    result: FormResult | None = None


class TeamSeason(BaseModel):
    """A club's complete season in one competition (Batch 110)."""

    team_id: str
    team: str
    competition_id: str
    competition: str
    season: int
    #: Chronological — the order a season is played, and the order the client reverses
    #: for the results half. Postponed and cancelled matches keep their original
    #: kick-off, which is where the provider leaves them and the only place they sort.
    matches: list[TeamSeasonMatch]


class CompetitionSync(BaseModel):
    """What one competition's ingestion did — the job's log line, and its test surface."""

    competition_id: str
    competition: str
    season: int
    table_rows: int = 0
    matches: int = 0
    fixtures_reconciled: int = 0
    carried: bool = True
    #: The results half was answered, whether or not there was anything in it (Batch 273).
    results_read: bool = False


class FootballSweep(BaseModel):
    """What a whole run did, including the competitions that produced no report at all.

    A list of reports cannot answer the question the job actually has to answer, because
    a competition that *raised* leaves no report behind: an empty list means either "the
    card was empty" or "every single competition failed", and those are opposite
    verdicts. Batch 45 exists because the job could not tell them apart and called both
    a success — on 2026-08-20 the production sweep failed all 21 competitions, logged
    ``football data synced``, and exited 0 for weeks.

    ``attempted`` is therefore carried alongside the reports rather than derived from
    them.
    """

    attempted: int = 0
    reports: list[CompetitionSync] = []

    @property
    def carried(self) -> int:
        """Competitions that produced a table or at least one result."""
        return sum(1 for report in self.reports if report.carried)

    @property
    def failed(self) -> int:
        """Competitions that raised, and so are missing from ``reports`` entirely."""
        return self.attempted - len(self.reports)

    @property
    def carried_nothing(self) -> bool:
        """True when the run had work to do and none of it landed.

        One condition covers both shapes of total failure — every competition raising,
        and every competition being honestly empty — because ``carried`` counts reports
        and a competition that raised has none.

        ``attempted == 0`` is *not* a failure: an empty fixture pool is a legitimate
        zero-work run, as is a deployment with no provider (which returns before a sweep
        ever starts). A card where every competition genuinely has nothing yet would be
        called a failure here; across twenty-odd British divisions that is not a state
        that lasts, and a morning where nothing at all could be ingested is worth
        surfacing rather than hiding.
        """
        return self.attempted > 0 and self.carried == 0

    def summary(self) -> dict[str, int]:
        """The figures both the success and the failure log line carry."""
        return {
            "attempted": self.attempted,
            "reported": len(self.reports),
            "failed": self.failed,
            "carried": self.carried,
            "table_rows": sum(report.table_rows for report in self.reports),
            "matches": sum(report.matches for report in self.reports),
        }


# ── Which competitions matter ──────────────────────────────────────────────────


async def pooled_competitions(
    db: AsyncSession, *, since: date | None = None
) -> list[CompetitionKey]:
    """Every competition in the fixture pool, least-recently-synced first.

    ``since`` bounds it to fixtures kicking off on or after a date, so a run does not keep
    paying for a competition that dropped off the card months ago.

    The ordering is what makes a per-run cap safe. Competitions are sorted by when their
    results were last read, or by the newest ``standings.updated_at`` they have where that
    was never recorded, nulls (never synced) first, so a slate with more competitions than
    the budget allows works through them across successive runs instead of always syncing
    the same head of the list.

    Since Batch 51 the tables and results *reads* come from here too, unbounded, which is
    what untied that screen from a league. The ordering is immaterial to them —
    :func:`league_tables` sorts its own output and :func:`recent_results` sorts by kickoff
    — so the two callers do not pull it in different directions.
    """
    query = select(Fixture.competition_id, func.min(Fixture.competition).label("competition"))
    if since is not None:
        query = query.where(Fixture.kickoff_utc >= datetime.combine(since, datetime.min.time()))
    rows = (await db.execute(query.group_by(Fixture.competition_id))).all()
    if not rows:
        return []

    freshness = await db.execute(
        select(Standing.competition_id, func.max(Standing.updated_at)).group_by(
            Standing.competition_id
        )
    )
    last_synced: dict[str, datetime] = {row[0]: row[1] for row in freshness.all() if row[1]}
    last_synced |= await results_read_at(db, [slug for slug, _ in rows])
    never = datetime.min
    return [
        CompetitionKey(slug=slug, name=name)
        for slug, name in sorted(rows, key=lambda row: (last_synced.get(row[0], never), row[0]))
    ]


#: In ``provider_snapshots``, one row per competition: when its results were last read.
#: Apart from ``standings.updated_at`` since Batch 273, because a source may answer with
#: results and no table.
_RESULTS_READ = "football-results:v1:"


async def results_read_at(db: AsyncSession, slugs: Iterable[str]) -> dict[str, datetime]:
    """When each competition's results were last read, for those with a record of it."""
    rows = await db.execute(
        select(ProviderSnapshot.key, ProviderSnapshot.observed_at).where(
            ProviderSnapshot.key.in_([f"{_RESULTS_READ}{slug}" for slug in slugs])
        )
    )
    return {key.removeprefix(_RESULTS_READ): read_at for key, read_at in rows.all()}


async def _record_results_read(db: AsyncSession, reports: Sequence[CompetitionSync]) -> None:
    """Note that a run read these competitions' results, unless it carried nothing at all.

    A source that answers every competition with nothing is broken rather than quiet, and
    recording that as a read would keep old form on the cards as if it were current.
    """
    read = [report for report in reports if report.results_read]
    if not read or not any(report.carried for report in reports):
        return
    stamped_at = _naive_utc(datetime.now(UTC))
    statement = insert(ProviderSnapshot).values(
        [
            {
                "key": f"{_RESULTS_READ}{report.competition_id}",
                "payload": {"matches": report.matches},
                "observed_at": stamped_at,
                "expires_at": datetime.max,
            }
            for report in read
        ]
    )
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=["key"],
            set_={
                "payload": statement.excluded.payload,
                "observed_at": statement.excluded.observed_at,
            },
        )
    )


def season_or_default(season: int | None) -> int:
    """The configured season, or the one today falls in."""
    return season if season is not None else current_season()


# ── Ingestion ──────────────────────────────────────────────────────────────────


async def upsert_teams(
    db: AsyncSession, competition: CompetitionKey, refs: Iterable[TeamRef]
) -> dict[str, Team]:
    """Upsert clubs by ``provider_team_id``, returning them keyed by that id.

    Names are refreshed on every run (clubs rename, and a provider tidies its spellings),
    and each name seen is recorded as an alias so the reconciliation layer keeps up.
    ``competition_id`` is moved to the competition the club was last seen in, which is how
    a promoted club stops being matched against its old division. A cup never moves a club
    that already has one (Batch 273): its division is what a cup tie's card is judged by.
    """
    wanted = {ref.provider_team_id: ref for ref in refs if ref.provider_team_id}
    if not wanted:
        return {}

    existing = await db.execute(select(Team).where(Team.provider_team_id.in_(wanted)))
    by_id = {team.provider_team_id: team for team in existing.scalars().all()}

    for provider_id, ref in wanted.items():
        team = by_id.get(provider_id)
        if team is None:
            team = Team(provider_team_id=provider_id)
            db.add(team)
            by_id[provider_id] = team
        team.name = ref.name[:120]
        team.short_name = ref.short_name[:60]
        team.normalised_name = normalise_name(ref.name)[:120]
        if not (team.competition_id and _is_cup(competition.slug)):
            team.competition_id = competition.slug[:120]
            team.country = competition.country[:60]
    await db.flush()

    for provider_id, ref in wanted.items():
        await record_alias(db, competition.slug, ref.name, by_id[provider_id], source="provider")
        if ref.short_name:
            await record_alias(
                db, competition.slug, ref.short_name, by_id[provider_id], source="provider"
            )
    return by_id


#: In ``provider_snapshots``, one row per table that has something to say about itself: whom
#: it is credited to, and which section each club is in. Batch 277.
_TABLE_NOTE = "football-table:v1:"


async def _note_table(db: AsyncSession, table: LeagueTable, sections: Mapping[str, str]) -> None:
    """Keep a table's credit and sections beside it, or drop the ones the last table left."""
    key = f"{_TABLE_NOTE}{table.season}:{table.competition.slug}"
    if table.source is None and not sections:
        await db.execute(delete(ProviderSnapshot).where(ProviderSnapshot.key == key))
        return
    statement = insert(ProviderSnapshot).values(
        key=key,
        payload={
            "source": table.source.model_dump() if table.source is not None else None,
            "sections": dict(sections),
        },
        observed_at=_naive_utc(datetime.now(UTC)),
        expires_at=datetime.max,
    )
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=["key"],
            set_={
                "payload": statement.excluded.payload,
                "observed_at": statement.excluded.observed_at,
            },
        )
    )


async def sync_table(db: AsyncSession, table: LeagueTable) -> int:
    """Replace one competition-season's stored table with the published one.

    A *replacement*, not a merge: a club that leaves the table — expunged, or the
    competition restructured — has to leave the stored one too, or it would sit in the
    listing forever at whatever position it last held.

    Every kept row's ``updated_at`` is stamped, whether or not its figures moved, because
    two things read it as "when did we last *ask*": the "as of" line on the table, and the
    least-recently-synced ordering in :func:`pooled_competitions`. Stamped here rather than
    with an ``onupdate`` on :class:`~src.models.base.UpdatedAtMixin`, which every other
    model shares and which no other batch asked to change. A server-side default is no use
    for the ordering either — ``NOW()`` is the *transaction's* start time, so a run that
    syncs several competitions would give them all one indistinguishable timestamp.

    Flushes but does not commit.
    """
    stamped_at = _naive_utc(datetime.now(UTC))
    teams = await upsert_teams(db, table.competition, [row.team for row in table.rows])
    existing = await db.execute(
        select(Standing).where(
            Standing.competition_id == table.competition.slug,
            Standing.season == table.season,
        )
    )
    by_team: dict[uuid.UUID, Standing] = {row.team_id: row for row in existing.scalars().all()}

    kept: set[uuid.UUID] = set()
    sections: dict[str, str] = {}
    for row in table.rows:
        team = teams.get(row.team.provider_team_id)
        if team is None:
            continue
        if row.section:
            sections[str(team.id)] = row.section
        standing = by_team.get(team.id)
        if standing is None:
            standing = Standing(
                competition_id=table.competition.slug[:120],
                season=table.season,
                team_id=team.id,
            )
            db.add(standing)
        standing.competition = table.competition.name[:120]
        standing.position = row.position
        standing.played = row.played
        standing.won = row.won
        standing.drawn = row.drawn
        standing.lost = row.lost
        standing.goals_for = row.goals_for
        standing.goals_against = row.goals_against
        standing.points = row.points
        standing.form = row.form[:10]
        standing.updated_at = stamped_at
        kept.add(team.id)

    for team_id, standing in by_team.items():
        if team_id not in kept:
            await db.delete(standing)
    await db.flush()
    await _note_table(db, table, sections)
    return len(kept)


async def sync_results(db: AsyncSession, results: Sequence[MatchResult]) -> int:
    """Upsert matches by ``provider_match_id``. Idempotent; flushes, does not commit.

    Since Batch 110 this also carries unplayed matches, so a repeat sync is where a
    fixture becomes a result: the same ``provider_match_id`` arrives again with a new
    ``state``, a kick-off that may have moved, and a score where there was none. Every
    field is written on every pass for that reason — a match that is postponed and then
    rescheduled has to be able to go back to ``scheduled``, which an update that only
    filled in blanks could never do.
    """
    if not results:
        return 0
    competition = results[0].competition
    refs: dict[str, TeamRef] = {}
    for result in results:
        refs.setdefault(result.home.provider_team_id, result.home)
        refs.setdefault(result.away.provider_team_id, result.away)
    teams = await upsert_teams(db, competition, refs.values())

    ids = [result.provider_match_id for result in results]
    existing = await db.execute(select(Match).where(Match.provider_match_id.in_(ids)))
    by_id = {match.provider_match_id: match for match in existing.scalars().all()}

    written = 0
    for result in results:
        home = teams.get(result.home.provider_team_id)
        away = teams.get(result.away.provider_team_id)
        if home is None or away is None:
            continue
        match = by_id.get(result.provider_match_id)
        if match is None:
            match = Match(provider_match_id=result.provider_match_id)
            db.add(match)
            by_id[result.provider_match_id] = match
        match.competition_id = result.competition.slug[:120]
        match.competition = result.competition.name[:120]
        match.season = result.season
        match.kickoff_utc = _naive_utc(result.kickoff_utc)
        match.home_team_id = home.id
        match.away_team_id = away.id
        match.home_goals = result.home_goals
        match.away_goals = result.away_goals
        # `finished` keeps its older, stricter meaning — terminal *and* scored — because
        # every read written before Batch 110 uses it to mean "there is a scoreline
        # here". `state` is the provider's answer unedited, so a finished match with an
        # unreadable score is visible on a season and absent from the results screen.
        #
        # Derived from `state` rather than from `result.finished`: the two are reconciled
        # when a `MatchResult` is *constructed*, and `model_copy(update=...)` does not
        # re-run that. One field is the source of truth at the boundary that writes.
        match.finished = result.state is MatchState.FINISHED and result.home_goals is not None
        match.state = result.state.value
        match.status = result.status[:24]
        written += 1
    await db.flush()
    return written


async def reconcile_fixture_names(db: AsyncSession, competition: CompetitionKey) -> int:
    """Teach the alias table the odds provider's spellings for one competition.

    Runs after the clubs are stored, over the free-text ``fixtures.home`` / ``away`` in
    that competition. Doing it at ingestion time rather than at read time is what keeps
    the pick screen's inline form a primary-key lookup: the fuzzy matching happens once,
    on the scheduler's clock, and its results are visible rows.

    Returns how many distinct spellings are now resolvable.
    """
    rows = await db.execute(
        select(Fixture.home, Fixture.away).where(Fixture.competition_id == competition.slug)
    )
    names = {name for row in rows.all() for name in row if name}
    if not names:
        return 0
    resolved = await resolve_names(db, competition.slug, names, source="odds")
    if len(resolved) < len(names):
        log.info(
            "fixture names unresolved",
            competition_id=competition.slug,
            resolved=len(resolved),
            seen=len(names),
        )
    return len(resolved)


async def sync_competition(
    db: AsyncSession,
    provider: FootballDataProvider,
    competition: CompetitionKey,
    season: int,
    *,
    since: date | None = None,
    until: date | None = None,
) -> CompetitionSync:
    """Ingest one competition: its table, its results, and the name reconciliation.

    Two upstream requests (plus paging on results), which is the unit the per-run budget
    counts. A competition the provider does not carry costs the same two and returns
    ``carried=False``, so the run can report coverage honestly rather than looking like a
    competition with no football in it.

    Flushes but does not commit — the caller owns the transaction.
    """
    report = CompetitionSync(
        competition_id=competition.slug, competition=competition.name, season=season
    )
    table = await provider.fetch_table(competition, season)
    if table is not None:
        report.table_rows = await sync_table(db, table)

    # The whole season when the source can hand it over in one request, the dated
    # window when it cannot (Batch 110). FotMob publishes the season in the payload the
    # table already came from, so taking all of it costs nothing upstream and is the
    # only way the store learns about a match before it is played. api-football pages
    # its results and answers this with nothing, so it keeps the window it was tuned for.
    matches = await provider.fetch_season_matches(competition, season)
    if not matches:
        matches = await provider.fetch_results(competition, season, since=since, until=until)
    if provider.is_odds_source:
        matches = await adopt_identities(db, matches)
    if matches:
        report.matches = await sync_results(db, matches)

    report.carried = table is not None or bool(matches)
    report.results_read = bool(matches) or provider.is_odds_source
    report.fixtures_reconciled = await reconcile_fixture_names(db, competition)
    return report


#: How far back the odds source is asked about a competition with nothing stored: enough for
#: a last five in any division that plays weekly (Batch 273).
FIRST_READ_DAYS = 92


async def _odds_source_since(
    db: AsyncSession, slugs: Sequence[str], *, day: date, lookback_days: int
) -> dict[str, date]:
    """The first day to ask the odds source about, for each competition. Batch 273.

    Normally ``lookback_days`` ago. This source answers for a window and no more, so a gap
    longer than that would stay a gap: after one the window opens the day before the last
    read, or before the newest stored result when no read was ever recorded, and never
    further back than :data:`FIRST_READ_DAYS`.
    """
    newest = await db.execute(
        select(Match.competition_id, func.max(Match.kickoff_utc))
        .where(Match.competition_id.in_(slugs), Match.finished.is_(True))
        .group_by(Match.competition_id)
    )
    known_to: dict[str, datetime] = {slug: kickoff for slug, kickoff in newest.all()}
    known_to |= await results_read_at(db, slugs)
    usual = day - timedelta(days=lookback_days)
    furthest = min(usual, day - timedelta(days=FIRST_READ_DAYS))
    return {
        slug: max(furthest, min(usual, known_to[slug].date() - timedelta(days=1)))
        if slug in known_to
        else furthest
        for slug in slugs
    }


async def sync_football_data(
    db: AsyncSession,
    provider: FootballDataProvider,
    *,
    season: int,
    limit: int,
    lookback_days: int,
    today: date | None = None,
    competition_spacing_seconds: float = 0.0,
    sleeper: Sleeper = asyncio.sleep,
) -> FootballSweep:
    """The scheduled top-up: the least-recently-synced competitions on the card.

    Bounded by ``limit`` competitions per run — the whole point of the ordering in
    :func:`pooled_competitions`. Results are asked for over a ``lookback_days`` window
    rather than the whole season, because the season's history is the backfill's job and
    re-fetching it daily would spend the entire allowance on data that cannot change.

    One competition's failure does not take the run down: it is logged and the rest
    continue, because a provider that has stopped carrying one division should not cost
    the other twenty-nine their tables. That tolerance is right and is unchanged by
    Batch 45 — what changed is that the *caller* can now see how much of the card was
    attempted, so total failure is distinguishable from an empty card. See
    :class:`FootballSweep`. ``competition_spacing_seconds`` spaces the scheduled sweep
    below API-Football's 10-requests/minute cap; it is injected so tests can assert the
    cadence without waiting. The odds source is never made to wait (Batch 277): its limits
    are by the hour and the day, and the gaps only held a run, and an admin who pressed for
    one, for six minutes.

    A refusal is not one competition's failure (Batch 273). The rest would be refused too,
    each at the price of a request, so the run stops there and keeps what it has; what it
    did not reach sorts to the front of the next one. Each competition is written inside a
    savepoint, so one that fails part-way takes back only its own rows.
    """
    day = today or datetime.now(UTC).date()
    since = day - timedelta(days=lookback_days)
    competitions = await pooled_competitions(db, since=since)
    # Divisions before the cups that draw on them: a club's league is where the odds
    # source's id for it is recognised.
    targets = sorted(competitions[: max(limit, 0)], key=lambda target: _is_cup(target.slug))
    catch_up = (
        await _odds_source_since(
            db, [target.slug for target in targets], day=day, lookback_days=lookback_days
        )
        if provider.is_odds_source
        else {}
    )
    reports: list[CompetitionSync] = []
    attempted = 0
    for competition in targets:
        attempted += 1
        try:
            async with db.begin_nested():
                report = await sync_competition(
                    db,
                    provider,
                    competition,
                    season,
                    since=catch_up.get(competition.slug, since),
                    until=day + timedelta(days=1),
                )
            reports.append(report)
        except FootballDataRefused as exc:
            log.warning(
                "football data run stopped by a refusal",
                competition_id=competition.slug,
                reason=str(exc),
                not_read=len(targets) - len(reports),
            )
            break
        except Exception:
            log.exception("football data sync failed", competition_id=competition.slug)
        waits = competition_spacing_seconds > 0 and not provider.is_odds_source
        if waits and attempted < len(targets):
            await sleeper(competition_spacing_seconds)
    await _record_results_read(db, reports)
    return FootballSweep(attempted=attempted, reports=reports)


async def backfill_season(
    db: AsyncSession,
    provider: FootballDataProvider,
    *,
    season: int,
    competitions: Sequence[CompetitionKey] | None = None,
) -> FootballSweep:
    """Pull a whole season's results and current table for every pooled competition.

    The one-off counterpart to :func:`sync_football_data`: unbounded in date so a season's
    history arrives in one pass, and unbounded in competitions because it is run
    deliberately rather than on a clock. It is still the same two requests per competition
    (plus result paging), so a thirty-competition backfill is affordable in a day — which
    is exactly why the daily job asks for a window instead.

    Reports a :class:`FootballSweep` for the same reason the daily job does. A human runs
    this one and reads its output, which is exactly the sort of thing that makes a silent
    total failure *more* likely to be believed rather than less.
    """
    targets = list(competitions) if competitions is not None else await pooled_competitions(db)
    reports: list[CompetitionSync] = []
    attempted = 0
    for competition in targets:
        attempted += 1
        try:
            reports.append(await sync_competition(db, provider, competition, season))
        except FootballDataRefused as exc:
            log.warning(
                "football data backfill stopped by a refusal",
                competition_id=competition.slug,
                reason=str(exc),
                not_read=len(targets) - len(reports),
            )
            break
        except Exception:
            log.exception("football data backfill failed", competition_id=competition.slug)
    await _record_results_read(db, reports)
    return FootballSweep(attempted=attempted, reports=reports)


# ── Reads (database only — never a provider) ───────────────────────────────────


async def league_tables(
    db: AsyncSession,
    competitions: Sequence[CompetitionKey],
    season: int,
    *,
    form_matches: int,
) -> list[CompetitionTable]:
    """Stored tables for the given competitions, in position order.

    Competitions with nothing stored are omitted rather than returned empty: a cup round
    has no table, and a placeholder saying so on every screen is noise.

    ``form_matches`` is how many matches make up a form line, and it is the same
    :func:`team_form` call :func:`fixture_context` makes — one statement for every club
    on the screen rather than one per club, so a thirty-division read costs two queries
    in total however many rows come back. Pass ``0`` for the table alone.

    The form *string* is then derived from those matches rather than taken from
    ``standings.form``, which matters now that the pips open: the provider's string is
    written by a different upstream call and can disagree with what is stored in
    ``matches``, and a disclosure whose contents contradict the thing that opened it is
    worse than no disclosure. The stored string is still the fallback for a club we hold
    a table line but no matches for — a run of pips with nothing behind them, which the
    client renders inert.

    A table's credit and sections (:func:`_note_table`) come in the same statement.
    """
    slugs = [competition.slug for competition in competitions]
    if not slugs:
        return []
    result = await db.execute(
        select(Standing, Team.name, ProviderSnapshot.payload)
        .join(Team, Team.id == Standing.team_id)
        .outerjoin(
            ProviderSnapshot,
            ProviderSnapshot.key == literal(f"{_TABLE_NOTE}{season}:") + Standing.competition_id,
        )
        .where(Standing.competition_id.in_(slugs), Standing.season == season)
        .order_by(Standing.competition_id, Standing.position)
    )
    rows = result.all()
    form_by_team = await team_form(
        db, [standing.team_id for standing, _, _ in rows], limit=form_matches
    )

    names = {competition.slug: competition.name for competition in competitions}
    tables: dict[str, CompetitionTable] = {}
    for standing, team_name, note in rows:
        table = tables.get(standing.competition_id)
        if table is None:
            table = CompetitionTable(
                competition_id=standing.competition_id,
                competition=standing.competition or names.get(standing.competition_id, ""),
                season=season,
                updated_at=standing.updated_at,
                rows=[],
                source=note["source"] if note else None,
            )
            tables[standing.competition_id] = table
        newest = table.updated_at
        if standing.updated_at and (newest is None or standing.updated_at > newest):
            table.updated_at = standing.updated_at
        recent = form_by_team.get(standing.team_id, [])
        table.rows.append(
            TableEntry(
                position=standing.position,
                team_id=str(standing.team_id),
                team=team_name,
                played=standing.played,
                won=standing.won,
                drawn=standing.drawn,
                lost=standing.lost,
                goals_for=standing.goals_for,
                goals_against=standing.goals_against,
                goal_difference=standing.goals_for - standing.goals_against,
                points=standing.points,
                form=form_string(recent) or standing.form,
                recent=recent,
                section=note["sections"].get(str(standing.team_id), "") if note else "",
            )
        )
    for table in tables.values():
        table.rows.sort(key=lambda row: (row.section, row.position))
    return [tables[slug] for slug in slugs if slug in tables]


#: The zone a match day is named in. Matches the ``Europe/London`` anchor the slate
#: window and every ``starts_on`` already use, so "Saturday's results" means the same
#: Saturday everywhere in the product.
UK_TZ_NAME = "Europe/London"


def _uk_match_day() -> ColumnElement[date]:
    """A match's kick-off as the UK calendar date a member would call it.

    ``kickoff_utc`` is stored naive, so the first ``AT TIME ZONE`` labels it UTC and the
    second moves it to London. One conversion alone would read a naive UTC instant *as*
    London time, which is an hour wrong in summer and puts a 23:30 Friday kick-off on the
    wrong day.
    """
    return cast(Match.kickoff_utc.op("AT TIME ZONE")("UTC").op("AT TIME ZONE")(UK_TZ_NAME), Date)


async def recent_results(
    db: AsyncSession, competitions: Sequence[CompetitionKey], *, days: int, max_rows: int
) -> list[ResultEntry]:
    """Every finished match on the most recent ``days`` that have any, newest first.

    **Days, not rows** (Batch 71). This used to take the newest ``limit`` matches across
    every pooled competition at once, and the screen groups them by day and then by
    competition — so on a busy Saturday most competitions fell off the end of a flat cap
    and the screen read as "partially there". Measured against production on 2026-08-23:
    145 finished matches on 2026-08-22 across 17 competitions, of which the newest twenty
    covered six.

    The days are the most recent ones that *have* results, not the last ``days`` calendar
    days: a midweek gap would otherwise return an empty screen on a Wednesday. UK calendar
    days, because that is what a member means by "Saturday's results" and what the client
    groups on.

    ``max_rows`` is a backstop rather than a page size — it exists so a pathological
    ingestion cannot turn one request into an unbounded response, and nothing observed
    comes near it.
    """
    slugs = [competition.slug for competition in competitions]
    if not slugs or days <= 0 or max_rows <= 0:
        return []
    played = (
        Match.competition_id.in_(slugs),
        Match.finished.is_(True),
        Match.home_goals.is_not(None),
        Match.away_goals.is_not(None),
    )
    match_day = _uk_match_day()
    wanted_days = (
        select(match_day.label("day"))
        .where(*played)
        .distinct()
        .order_by(match_day.desc())
        .limit(days)
        .scalar_subquery()
    )
    home_team = Team.__table__.alias("home_team")
    away_team = Team.__table__.alias("away_team")
    rows = await db.execute(
        select(Match, home_team.c.name, away_team.c.name)
        .join(home_team, home_team.c.id == Match.home_team_id)
        .join(away_team, away_team.c.id == Match.away_team_id)
        .where(*played, match_day.in_(wanted_days))
        .order_by(Match.kickoff_utc.desc(), Match.provider_match_id)
        .limit(max_rows)
    )
    return [
        ResultEntry(
            match_id=str(match.id),
            competition_id=match.competition_id,
            competition=match.competition,
            kickoff_utc=match.kickoff_utc,
            home=home,
            away=away,
            home_goals=match.home_goals or 0,
            away_goals=match.away_goals or 0,
        )
        for match, home, away in rows.all()
    ]


# ── Results by football week (Batch 274) ───────────────────────────────────────
#
# **A different week from the game's.** :func:`~src.services.season_calendar.canonical_saturday`
# and :func:`~src.services.football_week.football_week` are the league's Wednesday-to-Tuesday
# *scoring* week, which exists so a Tuesday night round and the Saturday before it never
# score twice. A member reading results means the calendar week instead: Monday to Sunday,
# named by its Saturday. Reusing the scoring week here would file Monday night's match
# under the previous Saturday and Wednesday's under the next one.


def results_week(day: date) -> ResultsWeekSummary:
    """The Monday-to-Sunday week ``day`` falls in, with no matches counted yet."""
    monday = day - timedelta(days=day.weekday())
    return ResultsWeekSummary(
        saturday=monday + timedelta(days=5),
        starts_on=monday,
        ends_on=monday + timedelta(days=6),
        matches=0,
    )


def results_week_season(saturday: date) -> int:
    """The season a week belongs to: the one its Saturday falls in (1 July to 30 June).

    By the Saturday rather than by each day, so the week of Monday 29 June 2026 to Sunday
    5 July is wholly 2026/27 and no week is ever split across two seasons.
    """
    return season_for(saturday)


def season_week_span(season: int) -> tuple[date, date]:
    """The first Monday and last Sunday of the weeks whose Saturday is in ``season``.

    Consecutive seasons' spans meet exactly: 2026/27 runs from Monday 29 June 2026 to
    Sunday 27 June 2027, and 2027/28 starts on Monday 28 June 2027.
    """
    first, last = season_bounds(season)
    first_saturday = first + timedelta(days=(5 - first.weekday()) % 7)
    last_saturday = last - timedelta(days=(last.weekday() - 5) % 7)
    return first_saturday - timedelta(days=5), last_saturday + timedelta(days=1)


def _uk_week_monday() -> ColumnElement[date]:
    """The Monday of a match's London week, on the same double conversion as the day.

    ``date_trunc('week', …)`` truncates to Monday in PostgreSQL (ISO weeks). It is applied
    to the *London* wall-clock time, so a Sunday 23:30 kick-off in British Summer Time —
    22:30 UTC — stays on Sunday, and a Sunday 23:30 GMT kick-off is not pushed into Monday.
    """
    local = Match.kickoff_utc.op("AT TIME ZONE")("UTC").op("AT TIME ZONE")(UK_TZ_NAME)
    return cast(func.date_trunc("week", local), Date)


async def results_by_week(
    db: AsyncSession,
    competitions: Sequence[CompetitionKey],
    *,
    season: int | None,
    week: date | None,
    max_rows: int,
) -> ResultsWeek:
    """One football week of finished matches, and the season's weeks that have any.

    ``week`` is any date in the wanted week; it is read as the Monday-to-Sunday London
    week around it. ``season`` defaults to that week's season. With neither, the answer
    opens on the newest week that has results anywhere in the pool, which is what the
    Results tab shows first — and on 1 July, before a ball is kicked in the new season, that
    is the end of the last one rather than an empty screen.

    **Empty is an answer, not an error.** Stored history does not reach every week: in
    production on 22 Dec 2026 the 2026/27 season had results in each of its 25 weeks from
    Saturday 11 July, none from 1 to 10 July, and only two cups' worth for 2025/26. A week
    asked for with nothing in it comes back with no rows and the nearest weeks that do have
    results, so the screen can step past it.

    The caller checks that ``week`` is in ``season``; here a mismatch is a programming
    error, so it raises rather than answering with a week from another season.

    ``max_rows`` is a backstop like :func:`recent_results`'s, but sized for a week: the
    busiest production week so far held 294 finished matches across 23 competitions.
    """
    slugs = [competition.slug for competition in competitions]
    played = (
        Match.competition_id.in_(slugs),
        Match.finished.is_(True),
        Match.home_goals.is_not(None),
        Match.away_goals.is_not(None),
    )
    match_day = _uk_match_day()

    if week is None and season is None and slugs:
        newest = (await db.execute(select(func.max(match_day)).where(*played))).scalar()
        if newest is not None:
            week = newest
    wanted = results_week(week) if week is not None else None
    if season is None:
        season = results_week_season(wanted.saturday) if wanted is not None else current_season()
    elif wanted is not None and results_week_season(wanted.saturday) != season:
        raise ValueError(f"week of {wanted.saturday} is not in season {season}")

    first_monday, last_sunday = season_week_span(season)
    weeks: list[ResultsWeekSummary] = []
    if slugs:
        monday = _uk_week_monday()
        counted = await db.execute(
            select(monday.label("monday"), func.count().label("matches"))
            .where(*played, match_day.between(first_monday, last_sunday))
            .group_by(monday)
            .order_by(monday)
        )
        for starts_on, matches in counted.all():
            weeks.append(results_week(starts_on).model_copy(update={"matches": matches}))

    if wanted is None and weeks:
        wanted = weeks[-1]
    elif wanted is not None:
        held = next((each for each in weeks if each.saturday == wanted.saturday), None)
        wanted = held or wanted

    results: list[ResultEntry] = []
    truncated = False
    if wanted is not None and wanted.matches > 0 and max_rows > 0:
        home_team = Team.__table__.alias("home_team")
        away_team = Team.__table__.alias("away_team")
        # The UTC range only lets the kick-off index narrow the scan; the London day
        # decides. London is never more than an hour from UTC, so a day either side is
        # ample.
        near_start = datetime.combine(wanted.starts_on - timedelta(days=1), datetime.min.time())
        near_end = datetime.combine(wanted.ends_on + timedelta(days=2), datetime.min.time())
        rows = await db.execute(
            select(Match, home_team.c.name, away_team.c.name)
            .join(home_team, home_team.c.id == Match.home_team_id)
            .join(away_team, away_team.c.id == Match.away_team_id)
            .where(
                *played,
                Match.kickoff_utc >= near_start,
                Match.kickoff_utc < near_end,
                match_day.between(wanted.starts_on, wanted.ends_on),
            )
            .order_by(Match.kickoff_utc.desc(), Match.provider_match_id)
            .limit(max_rows + 1)
        )
        found = rows.all()
        truncated = len(found) > max_rows
        results = [
            ResultEntry(
                match_id=str(match.id),
                competition_id=match.competition_id,
                competition=match.competition,
                kickoff_utc=match.kickoff_utc,
                home=home,
                away=away,
                home_goals=match.home_goals or 0,
                away_goals=match.away_goals or 0,
            )
            for match, home, away in found[:max_rows]
        ]

    earlier = [each.saturday for each in weeks if wanted and each.saturday < wanted.saturday]
    later = [each.saturday for each in weeks if wanted and each.saturday > wanted.saturday]
    return ResultsWeek(
        season=season,
        season_label=season_label(season),
        week=wanted,
        previous_week=earlier[-1] if earlier else None,
        next_week=later[0] if later else None,
        weeks=weeks,
        results=results,
        truncated=truncated,
    )


async def team_season_matches(
    db: AsyncSession, team_id: uuid.UUID, competition_id: str, season: int
) -> TeamSeason | None:
    """One club's complete season in one competition, chronologically (Batch 110).

    ``None`` when there is no such club, which the router turns into a 404. A club that
    exists but has no stored matches for that competition and season is a different
    answer — an empty season, not a missing one — because a division ingested for the
    first time genuinely has one.

    **Three filters, and each of them is load-bearing.** The team is matched on its own
    primary key, so two clubs that merely spell alike cannot merge (Bangor plays in both
    Wales and Northern Ireland, which is why :class:`~src.models.team.TeamAlias` is keyed
    the way it is). ``competition_id`` keeps a club's cup run out of its league season,
    and ``season`` keeps last year's out of this one. Nothing here is league-scoped
    because nothing in this table ever was — one shared pool, ingested once.

    Never calls a provider, like every other read in this module.
    """
    team = await db.get(Team, team_id)
    if team is None:
        return None

    home_team = Team.__table__.alias("home_team")
    away_team = Team.__table__.alias("away_team")
    rows = await db.execute(
        select(Match, home_team.c.name, away_team.c.name)
        .join(home_team, home_team.c.id == Match.home_team_id)
        .join(away_team, away_team.c.id == Match.away_team_id)
        .where(
            Match.competition_id == competition_id,
            Match.season == season,
            or_(Match.home_team_id == team_id, Match.away_team_id == team_id),
        )
        # `provider_match_id` breaks the tie so a 15:00 Saturday card comes back in the
        # same order twice — an unordered tail would reshuffle under the reader.
        .order_by(Match.kickoff_utc, Match.provider_match_id)
    )

    matches: list[TeamSeasonMatch] = []
    competition = ""
    for match, home_name, away_name in rows.all():
        competition = match.competition
        at_home = match.home_team_id == team_id
        goals_for = match.home_goals if at_home else match.away_goals
        goals_against = match.away_goals if at_home else match.home_goals
        matches.append(
            TeamSeasonMatch(
                match_id=str(match.id),
                kickoff_utc=match.kickoff_utc,
                opponent=away_name if at_home else home_name,
                opponent_team_id=str(match.away_team_id if at_home else match.home_team_id),
                home=at_home,
                state=_match_state(match.state),
                status=match.status,
                goals_for=goals_for,
                goals_against=goals_against,
                # `finished` and not the state, because a result needs a scoreline and
                # the two part company exactly when the provider does not publish one.
                result=(
                    form_result(goals_for, goals_against)
                    if match.finished and goals_for is not None and goals_against is not None
                    else None
                ),
            )
        )

    return TeamSeason(
        team_id=str(team.id),
        team=team.name,
        competition_id=competition_id,
        # The competition's display name lives on its matches, so an empty season has
        # none to read. The slug is always right and the client already has it.
        competition=competition,
        season=season,
        matches=matches,
    )


def _match_state(stored: str) -> MatchState:
    """A stored ``matches.state`` as the enum, tolerating a value we do not know.

    The column is a plain string precisely so a provider can start distinguishing
    something new without a migration, which means a row can outlive the vocabulary that
    wrote it — a rollback to an older image is the ordinary way that happens. Such a row
    reads as ``scheduled`` rather than taking down the whole season with it.
    """
    try:
        return MatchState(stored)
    except ValueError:
        log.warning("unknown match state", state=stored)
        return MatchState.SCHEDULED


async def team_form(
    db: AsyncSession, team_ids: Sequence[uuid.UUID], *, limit: int
) -> dict[uuid.UUID, list[FormMatch]]:
    """Each club's last ``limit`` finished matches, most recent **first**.

    One query for every club on the card rather than one per club: a slate can run past a
    hundred fixtures, and two hundred round trips to draw a form line would be worse than
    not drawing it. Over-fetching and trimming in Python keeps it to a single statement —
    a per-club window function would be tidier SQL but is not worth a second query plan
    for a set this size.
    """
    if not team_ids or limit <= 0:
        return {}
    wanted = set(team_ids)
    home_team = Team.__table__.alias("home_team")
    away_team = Team.__table__.alias("away_team")
    rows = await db.execute(
        select(Match, home_team.c.name, away_team.c.name)
        .join(home_team, home_team.c.id == Match.home_team_id)
        .join(away_team, away_team.c.id == Match.away_team_id)
        .where(
            Match.finished.is_(True),
            Match.home_goals.is_not(None),
            Match.away_goals.is_not(None),
            Match.home_team_id.in_(wanted) | Match.away_team_id.in_(wanted),
        )
        .order_by(Match.kickoff_utc.desc(), Match.provider_match_id)
        .limit(limit * len(wanted) * 2)
    )

    form: dict[uuid.UUID, list[FormMatch]] = {team_id: [] for team_id in wanted}
    for match, home_name, away_name in rows.all():
        for team_id, at_home in ((match.home_team_id, True), (match.away_team_id, False)):
            if team_id not in wanted or len(form[team_id]) >= limit:
                continue
            goals_for = (match.home_goals if at_home else match.away_goals) or 0
            goals_against = (match.away_goals if at_home else match.home_goals) or 0
            form[team_id].append(
                FormMatch(
                    match_id=str(match.id),
                    kickoff_utc=match.kickoff_utc,
                    opponent=away_name if at_home else home_name,
                    home=at_home,
                    goals_for=goals_for,
                    goals_against=goals_against,
                    result=form_result(goals_for, goals_against),
                )
            )
    return form


def form_string(matches: Sequence[FormMatch]) -> str:
    """A form line from matches ordered most-recent-first, printed most-recent-last."""
    return "".join(match.result.value for match in reversed(matches))


#: How long a club's position may sit on a card after its division's table was last read, and
#: its form after that division's results were (Batches 276 and 273). The daily sync reads
#: every pooled competition, so a working source never comes near this; it is there for the
#: source that stops. Measured from the read, not from the last game, so a winter break or a
#: frozen pitch hides nothing.
CONTEXT_MAX_AGE = timedelta(days=7)

#: Words that make a competition slug a cup rather than a division (Batch 276):
#: ``england-fa-cup``, ``scotland-challenge-cup``, ``england-amateur-fa-trophy``.
_CUP_WORDS = frozenset({"cup", "trophy", "shield"})


def _is_cup(competition_id: str) -> bool:
    """Whether a competition slug names a cup, whose table is never a club's position.

    A cup's table, where the provider publishes one, ranks a group or league phase that has
    nothing to do with where the club stands in its division. The Scottish Challenge Cup's
    forty-club table is the case that found this: in December 2026 it put Forfar Athletic
    26th in a ten-club League Two.
    """
    return not _CUP_WORDS.isdisjoint(competition_id.split("-"))


def _division_table(rows: Iterable[Standing], competition_id: str) -> Standing | None:
    """The table row a card shows for a club playing a fixture in ``competition_id``.

    The fixture's own table when that competition is a division; otherwise — a cup tie, or
    a division whose table is not stored — the club's division, the most recently read if
    it somehow holds two. A cup's row is never chosen. Before Batch 276 this was whichever
    of a club's rows the database happened to return last, keyed by club alone.
    """
    divisions = [row for row in rows if not _is_cup(row.competition_id)]
    for row in divisions:
        if row.competition_id == competition_id:
            return row
    if not divisions:
        return None
    return max(divisions, key=lambda row: (row.updated_at, row.competition_id))


async def fixture_context(
    db: AsyncSession,
    fixtures: Sequence[Fixture],
    *,
    season: int,
    form_matches: int,
    learn: bool = True,
    now: datetime | None = None,
) -> dict[str, FixtureContext]:
    """Table position and recent form for both clubs on each fixture, keyed by fixture id.

    This is the inline half of Batch 16 — what the pick screen shows beside a game. It
    resolves the odds provider's free-text club names through the alias table
    (:mod:`src.services.team_matching`), which the ingestion run has usually already
    taught. Learned aliases, standings, form and when results were read make four reads for a
    slate of any size; unseen names add one flat candidate-pool read. No path makes an
    upstream request.

    Fixtures whose clubs cannot be resolved are simply absent from the result. The screen
    then shows the fixture exactly as it did before this batch, which is the right
    degradation: a form line is an enhancement, not a precondition for picking.

    **Only fresh, and only the division (Batch 276).** The card prints a position and five
    pips with no date beside them, so whatever it shows reads as current. When FotMob
    stopped in December 2026 the cards went on showing 2 December's positions and form for
    weeks, and nothing on them said so. So each half is judged by its own read, within
    :data:`CONTEXT_MAX_AGE` of ``now`` (Batch 273): the position by the club's division table
    (:func:`_division_table`), the form by when that division's results were read. Where no
    such read was ever recorded the table's date stands in, because every source before
    Batch 273 read the two together. Either half comes back by itself once its source does.
    ``now`` is the wall clock unless a test pins it.
    """
    if not fixtures:
        return {}

    by_competition: dict[str, list[Fixture]] = {}
    for fixture in fixtures:
        by_competition.setdefault(fixture.competition_id, []).append(fixture)

    names_by_competition = {
        competition_id: {name for fixture in group for name in (fixture.home, fixture.away)}
        for competition_id, group in by_competition.items()
    }
    resolved = await resolve_names_by_competition(
        db, names_by_competition, source="odds", learn=learn
    )

    team_ids = {team.id for teams in resolved.values() for team in teams.values()}
    if not team_ids:
        return {}

    standings = await db.execute(
        select(Standing).where(Standing.team_id.in_(team_ids), Standing.season == season)
    )
    tables_by_team: dict[uuid.UUID, list[Standing]] = {}
    for row in standings.scalars().all():
        tables_by_team.setdefault(row.team_id, []).append(row)
    form_by_team = await team_form(db, list(team_ids), limit=form_matches)
    oldest_shown = _naive_utc(now or datetime.now(UTC)) - CONTEXT_MAX_AGE

    # Each club's table row, and the division whose results its form is judged by: the
    # fixture's own, or for a cup tie the club's. A club known only from cups has neither.
    judged: dict[tuple[str, uuid.UUID], tuple[Standing | None, str]] = {}
    for competition_id, teams in resolved.items():
        for team in teams.values():
            standing = _division_table(tables_by_team.get(team.id, ()), competition_id)
            division = competition_id
            if _is_cup(competition_id):
                division = standing.competition_id if standing is not None else team.competition_id
            judged[competition_id, team.id] = (standing, division)
    read_at = await results_read_at(db, {division for _, division in judged.values()})

    def context_for(competition_id: str, name: str) -> TeamContext | None:
        team = resolved.get(competition_id, {}).get(name)
        if team is None:
            return None
        standing, division = judged[competition_id, team.id]
        results_read = read_at.get(division, standing.updated_at if standing is not None else None)
        table = standing if standing is not None and standing.updated_at >= oldest_shown else None
        context = TeamContext(team_id=str(team.id), name=team.name)
        if table is not None:
            context.position = table.position
            context.played = table.played
            context.points = table.points
            context.goal_difference = table.goals_for - table.goals_against
        if results_read is not None and results_read >= oldest_shown and not _is_cup(division):
            context.recent = form_by_team.get(team.id, [])
            context.form = form_string(context.recent) or (table.form if table is not None else "")
        return context if context.position is not None or context.form else None

    contexts: dict[str, FixtureContext] = {}
    for fixture in fixtures:
        home = context_for(fixture.competition_id, fixture.home)
        away = context_for(fixture.competition_id, fixture.away)
        if home is None and away is None:
            continue
        contexts[str(fixture.id)] = FixtureContext(home=home, away=away)
    return contexts


def competition_names(competitions: Iterable[CompetitionKey]) -> Mapping[str, str]:
    """``slug -> display name``, for callers labelling stored rows."""
    return {competition.slug: competition.name for competition in competitions}
