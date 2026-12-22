"""Football-data ingestion and reads (Batch 16).

The constraint this whole batch is shaped around is a number: API-Football's free plan
allows **100 requests a day**, a fifth of the odds source's. So the request arithmetic is
asserted here rather than left in a comment — a competition costs two requests, a run is
capped at a number of competitions, and the cap is only safe because they rotate.

The other half is the round trip a member actually sees. The odds provider spells a club
"Arsenal" and the football provider spells it "Arsenal FC", and a form line has to survive
that. :class:`~src.services.fake_football.FakeFootballData` is deliberately spelled the
second way, so every ingestion test here exercises the reconciliation layer too.

Postgres-backed from the ingestion section onwards, because everything below it is a claim
about which rows exist afterwards.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import event, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncSession

from src.database import AsyncSessionLocal
from src.models.fixture import Fixture
from src.models.match import Match
from src.models.standing import Standing
from src.models.team import Team, TeamAlias
from src.models.two_game import ProviderSnapshot
from src.services.fake_football import (
    ARSENAL,
    CHELSEA,
    EVERTON,
    LIVERPOOL,
    SAMPLE_EPL,
    SAMPLE_SEASON,
    SAMPLE_SL2,
    SPURS,
    FakeFootballData,
)
from src.services.football_data import (
    CompetitionSync,
    FootballSweep,
    FormMatch,
    TeamContext,
    backfill_season,
    fixture_context,
    form_string,
    league_tables,
    pooled_competitions,
    recent_results,
    results_by_week,
    season_or_default,
    sync_competition,
    sync_football_data,
    sync_results,
    team_season_matches,
)
from src.services.football_provider import (
    CompetitionKey,
    FootballDataAPIError,
    FootballDataProvider,
    FootballDataRefused,
    FormResult,
    LeagueTable,
    MatchResult,
    MatchState,
    TeamRef,
    current_season,
)
from src.services.team_matching import normalise_name, resolve_names

# The odds provider names every league "<Country> - <Competition>", and the fake looks its
# canned data up by the second half — so these are the names a real slate would carry.
EPL_NAME = f"England - {SAMPLE_EPL}"
SL2_NAME = f"Scotland - {SAMPLE_SL2}"


# ── Season naming and form strings (no database) ───────────────────────────────


def _form_match(result: FormResult) -> FormMatch:
    return FormMatch(
        match_id=str(uuid.uuid4()),
        kickoff_utc=datetime(2026, 5, 2, 14, 0),
        opponent="Someone",
        home=True,
        goals_for=1 if result is FormResult.WIN else 0,
        goals_against=1 if result is FormResult.LOSS else 0,
        result=result,
    )


def test_an_explicit_season_is_taken_as_given() -> None:
    """Backfilling a finished season is why this is configurable at all."""
    assert season_or_default(2025) == 2025


def test_no_configured_season_means_the_one_today_falls_in() -> None:
    assert season_or_default(None) == current_season()


def test_a_form_line_prints_the_newest_match_last() -> None:
    """Matches arrive newest-first, because that is the order they are trimmed in; every
    football table in the world prints them the other way round."""
    newest_first = [
        _form_match(FormResult.WIN),
        _form_match(FormResult.DRAW),
        _form_match(FormResult.LOSS),
    ]
    assert form_string(newest_first) == "LDW"


def test_a_club_with_no_finished_matches_has_no_form_line() -> None:
    assert form_string([]) == ""


# ── Postgres-backed ────────────────────────────────────────────────────────────

pytest_db = pytest.mark.skipif(
    not os.environ.get("DATABASE_URL"), reason="DATABASE_URL not set — Postgres-backed test"
)


class CountingFootballData(FakeFootballData):
    """The canned provider with its upstream requests counted.

    Each method here is one request against a hundred-a-day allowance, so the call log is
    the thing under test rather than an implementation detail. ``unavailable`` makes a
    competition fail outright, which is how a provider that has stopped carrying one
    division is simulated.
    """

    def __init__(
        self,
        *,
        tables: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
        results: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
        season: int = SAMPLE_SEASON,
    ) -> None:
        super().__init__(tables=tables, results=results, season=season)
        self.table_calls: list[str] = []
        self.result_calls: list[str] = []
        self.unavailable: set[str] = set()

    @property
    def requests(self) -> int:
        return len(self.table_calls) + len(self.result_calls)

    async def fetch_table(self, competition: CompetitionKey, season: int) -> LeagueTable | None:
        self.table_calls.append(competition.slug)
        if competition.slug in self.unavailable:
            raise FootballDataAPIError(f"no route to {competition.slug}")
        return await super().fetch_table(competition, season)

    async def fetch_results(
        self,
        competition: CompetitionKey,
        season: int,
        *,
        since: date | None = None,
        until: date | None = None,
    ) -> list[MatchResult]:
        self.result_calls.append(competition.slug)
        if competition.slug in self.unavailable:
            raise FootballDataAPIError(f"no route to {competition.slug}")
        return await super().fetch_results(competition, season, since=since, until=until)

    async def fetch_season_matches(
        self, competition: CompetitionKey, season: int
    ) -> list[MatchResult]:
        # Counted as the same one request `fetch_results` was: since Batch 110 the
        # ingestion asks for the season instead of a window, and for FotMob both are
        # the one payload the table already came from. The arithmetic below is unchanged
        # because the *number of requests* is what it was measuring.
        self.result_calls.append(competition.slug)
        if competition.slug in self.unavailable:
            raise FootballDataAPIError(f"no route to {competition.slug}")
        return await super().fetch_season_matches(competition, season)


@pytest_asyncio.fixture
async def session() -> AsyncSession:
    """Rolls back on exit — ingestion flushes, so rows are visible here and vanish after."""
    async with AsyncSessionLocal() as s:
        try:
            yield s
        finally:
            await s.rollback()


def _epl(tag: str) -> CompetitionKey:
    return CompetitionKey(slug=f"england-premier-league-{tag}", name=EPL_NAME)


def _sl2(tag: str) -> CompetitionKey:
    return CompetitionKey(slug=f"scotland-league-two-{tag}", name=SL2_NAME)


def _cup(tag: str) -> CompetitionKey:
    """A competition the provider carries nothing for — a cup has no table at all."""
    return CompetitionKey(slug=f"england-county-cup-{tag}", name="England - Some County Cup")


def _table_of(*clubs: tuple[str, str]) -> dict[str, list[dict[str, Any]]]:
    """A hand-built Premier League table, for asserting what a *shorter* one does."""
    return {
        SAMPLE_EPL: [
            {
                "position": position,
                "team": {"provider_team_id": provider_id, "name": name},
                "played": 10,
                "won": 5,
                "drawn": 2,
                "lost": 3,
                "goals_for": 15,
                "goals_against": 10,
                "points": 17,
                "form": "WDLWW",
            }
            for position, (provider_id, name) in enumerate(clubs, start=1)
        ]
    }


async def _pool(
    session: AsyncSession,
    competition: CompetitionKey,
    *,
    kickoff: datetime,
    teams: Sequence[tuple[str, str]] = (("Arsenal", "Chelsea"),),
) -> list[Fixture]:
    """Put fixtures in the shared pool, spelled the way the *odds* provider spells them."""
    rows = [
        Fixture(
            provider_event_id=f"ev-{uuid.uuid4().hex[:12]}",
            home=home,
            away=away,
            kickoff_utc=kickoff,
            competition=competition.name,
            competition_id=competition.slug,
        )
        for home, away in teams
    ]
    session.add_all(rows)
    await session.flush()
    return rows


async def _run(
    session: AsyncSession,
    provider: CountingFootballData,
    *,
    today: date,
    limit: int,
    competition_spacing_seconds: float = 0.0,
    sleeper: Any = None,
) -> list[CompetitionSync]:
    """The reports a run produced. Callers here are about *what was ingested*; the
    run-level verdict Batch 45 added is exercised through :func:`_sweep` instead."""
    return (
        await _sweep(
            session,
            provider,
            today=today,
            limit=limit,
            competition_spacing_seconds=competition_spacing_seconds,
            sleeper=sleeper,
        )
    ).reports


async def _sweep(
    session: AsyncSession,
    provider: FootballDataProvider,
    *,
    today: date,
    limit: int,
    competition_spacing_seconds: float = 0.0,
    sleeper: Any = None,
) -> FootballSweep:
    kwargs: dict[str, Any] = {}
    if sleeper is not None:
        kwargs["sleeper"] = sleeper
    return await sync_football_data(
        session,
        provider,
        season=SAMPLE_SEASON,
        limit=limit,
        lookback_days=30,
        today=today,
        competition_spacing_seconds=competition_spacing_seconds,
        **kwargs,
    )


async def _stored_table(session: AsyncSession, competition: CompetitionKey) -> list[Standing]:
    rows = await session.execute(
        select(Standing)
        .where(Standing.competition_id == competition.slug)
        .order_by(Standing.position)
    )
    return list(rows.scalars().all())


async def _as_of(session: AsyncSession, competition: CompetitionKey) -> datetime:
    rows = await session.execute(
        select(Standing.updated_at).where(Standing.competition_id == competition.slug)
    )
    return max(rows.scalars().all())


@contextmanager
def counted_statements() -> Iterator[list[str]]:
    """Every SQL statement executed inside the block.

    The section above counts *upstream* requests because the provider allows a hundred a
    day. This counts database round trips for the same kind of reason: the football
    screen reads every competition in the pool in one call, so anything per-club in a
    read here is a query multiplied by twenty clubs and then by thirty divisions.
    """
    seen: list[str] = []

    def record(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        seen.append(statement)

    event.listen(Engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(Engine, "before_cursor_execute", record)


# Far enough ahead that the pool a run sees is only ever the one the test built.
FUTURE_TODAY = date(2030, 6, 15)
FUTURE_KICKOFF = datetime(2030, 6, 12, 14, 0)


# ── The request budget ─────────────────────────────────────────────────────────


@pytest_db
@pytest.mark.asyncio
async def test_a_competition_costs_two_upstream_requests(session: AsyncSession) -> None:
    """One table and one match list — the unit the per-run cap counts.

    Thirty competitions is therefore sixty requests, plus the adapter's one catalogue
    lookup, which is what makes a full daily sweep fit inside a hundred.
    """
    epl = _epl(uuid.uuid4().hex[:8])
    provider = CountingFootballData.with_sample_data()

    await sync_competition(session, provider, epl, SAMPLE_SEASON)

    assert provider.requests == 2
    assert provider.table_calls == [epl.slug]
    assert provider.result_calls == [epl.slug]


@pytest_db
@pytest.mark.asyncio
async def test_a_run_is_capped_and_takes_the_never_synced_competitions_first(
    session: AsyncSession,
) -> None:
    tag = uuid.uuid4().hex[:8]
    epl, sl2 = _epl(tag), _sl2(tag)
    await _pool(session, epl, kickoff=FUTURE_KICKOFF)
    await _pool(session, sl2, kickoff=FUTURE_KICKOFF)
    provider = CountingFootballData.with_sample_data()

    first = await _run(session, provider, today=FUTURE_TODAY, limit=1)
    second = await _run(session, provider, today=FUTURE_TODAY, limit=1)

    assert len(first) == 1
    assert len(second) == 1
    assert {first[0].competition_id, second[0].competition_id} == {epl.slug, sl2.slug}
    assert provider.requests == 4  # two competitions × two requests, nothing spent twice


@pytest_db
@pytest.mark.asyncio
async def test_a_scheduled_sweep_waits_between_competitions(session: AsyncSession) -> None:
    """Two upstream calls per competition need a gap to stay below ten a minute."""
    tag = uuid.uuid4().hex[:8]
    epl, sl2 = _epl(tag), _sl2(tag)
    await _pool(session, epl, kickoff=FUTURE_KICKOFF)
    await _pool(session, sl2, kickoff=FUTURE_KICKOFF, teams=(("Forfar Athletic", "Brechin City"),))
    sleeps: list[float] = []

    async def record_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    reports = await _run(
        session,
        CountingFootballData.with_sample_data(),
        today=FUTURE_TODAY,
        limit=2,
        competition_spacing_seconds=12.0,
        sleeper=record_sleep,
    )

    assert len(reports) == 2
    assert sleeps == [12.0]


@pytest_db
@pytest.mark.asyncio
async def test_the_tail_keeps_rotating_once_every_competition_has_been_synced(
    session: AsyncSession,
) -> None:
    """The cap is only safe while the ordering keeps moving.

    After the first pass there are no never-synced competitions left to sort to the front,
    so the rotation rests entirely on a re-sync advancing ``standings.updated_at``. If it
    did not, the head of the list would be refreshed every morning and everything past the
    cap would never be looked at again — the exact starvation the ordering exists to stop.
    """
    tag = uuid.uuid4().hex[:8]
    epl, sl2 = _epl(tag), _sl2(tag)
    await _pool(session, epl, kickoff=FUTURE_KICKOFF)
    await _pool(session, sl2, kickoff=FUTURE_KICKOFF)
    provider = CountingFootballData.with_sample_data()

    picked = [
        (await _run(session, provider, today=FUTURE_TODAY, limit=1))[0].competition_id
        for _ in range(4)
    ]

    assert picked[0] != picked[1], "the first pass must reach both"
    assert picked[2] == picked[0], "then come back to the one synced longest ago"
    assert picked[3] == picked[1], "and keep alternating rather than starving one"


@pytest_db
@pytest.mark.asyncio
async def test_re_syncing_a_table_advances_its_as_of_time(session: AsyncSession) -> None:
    """The screens print this as "as of", so it has to mean "when we last asked" — not
    "when we first stored a row", which is what an unstamped ``updated_at`` would give."""
    epl = _epl(uuid.uuid4().hex[:8])
    provider = CountingFootballData.with_sample_data()

    await sync_competition(session, provider, epl, SAMPLE_SEASON)
    first = await _as_of(session, epl)
    await sync_competition(session, provider, epl, SAMPLE_SEASON)
    second = await _as_of(session, epl)

    assert second > first


@pytest_db
@pytest.mark.asyncio
async def test_the_pool_orders_never_synced_competitions_ahead_of_synced_ones(
    session: AsyncSession,
) -> None:
    tag = uuid.uuid4().hex[:8]
    epl, sl2 = _epl(tag), _sl2(tag)
    await _pool(session, epl, kickoff=FUTURE_KICKOFF)
    await _pool(session, sl2, kickoff=FUTURE_KICKOFF, teams=(("Forfar Athletic", "Brechin City"),))
    await sync_competition(session, CountingFootballData.with_sample_data(), epl, SAMPLE_SEASON)

    ordered = [
        competition.slug
        for competition in await pooled_competitions(session, since=date(2030, 6, 1))
        if competition.slug in {epl.slug, sl2.slug}
    ]

    assert ordered == [sl2.slug, epl.slug]


# ── What ingestion writes ──────────────────────────────────────────────────────


@pytest_db
@pytest.mark.asyncio
async def test_a_table_is_replaced_rather_than_merged(session: AsyncSession) -> None:
    """A club that leaves the table has to leave the stored one.

    Expulsion and restructuring are rare, and that is exactly when a stale row is most
    visible: it would sit in the listing forever at whatever position it last held.
    """
    epl = _epl(uuid.uuid4().hex[:8])
    await sync_competition(session, CountingFootballData.with_sample_data(), epl, SAMPLE_SEASON)
    assert len(await _stored_table(session, epl)) == 5

    shortened = CountingFootballData(tables=_table_of(ARSENAL, CHELSEA, LIVERPOOL))
    await sync_competition(session, shortened, epl, SAMPLE_SEASON)

    remaining = await _stored_table(session, epl)
    assert [row.position for row in remaining] == [1, 2, 3]


@pytest_db
@pytest.mark.asyncio
async def test_ingesting_the_same_results_twice_writes_no_duplicates(
    session: AsyncSession,
) -> None:
    """Every run re-sees the whole season by design, so it had better be an upsert.

    The count moved from 8 to 11 in Batch 110: the sweep now writes the canned season's
    three unplayed fixtures as well as its eight results. ``recent_results`` still
    answers 8, which is the point — retention widened and no read did.
    """
    epl = _epl(uuid.uuid4().hex[:8])
    provider = CountingFootballData.with_sample_data()

    first = await sync_competition(session, provider, epl, SAMPLE_SEASON)
    second = await sync_competition(session, provider, epl, SAMPLE_SEASON)

    assert first.matches == 11
    assert second.matches == 11
    stored = await session.execute(select(Match).where(Match.competition_id == epl.slug))
    assert len(stored.scalars().all()) == 11
    assert len(await recent_results(session, [epl], days=14, max_rows=100)) == 8


# ── What a whole run reports about itself (Batch 45) ──────────────────────────


@pytest_db
@pytest.mark.asyncio
async def test_a_sweep_where_every_competition_raised_reports_that_it_attempted_them(
    session: AsyncSession,
) -> None:
    """The shape the job could not see before.

    Every competition raising leaves ``reports`` empty — which is byte-for-byte what an
    empty fixture pool produces, and the opposite verdict. ``attempted`` is the only
    thing that separates them, which is why it is carried rather than derived.
    """
    tag = uuid.uuid4().hex[:8]
    epl, sl2 = _epl(tag), _sl2(tag)
    await _pool(session, epl, kickoff=FUTURE_KICKOFF)
    await _pool(session, sl2, kickoff=FUTURE_KICKOFF, teams=(("Forfar Athletic", "Brechin City"),))

    provider = CountingFootballData.with_sample_data()
    provider.unavailable = {epl.slug, sl2.slug}

    sweep = await _sweep(session, provider, today=FUTURE_TODAY, limit=30)

    assert sweep.attempted == 2
    assert sweep.reports == []
    assert sweep.failed == 2
    assert sweep.carried_nothing is True


@pytest_db
@pytest.mark.asyncio
async def test_a_sweep_that_reached_every_competition_and_carried_none_is_not_healthy(
    session: AsyncSession,
) -> None:
    """The 2026-08-20 production run, in miniature: nothing raised, nothing landed.

    Two cups have no table and no results, so every competition is reported honestly and
    ``carried`` is 0. That is indistinguishable from a healthy run with an empty card
    unless ``attempted`` is consulted.
    """
    tag = uuid.uuid4().hex[:8]
    first, second = _cup(f"{tag}a"), _cup(f"{tag}b")
    await _pool(session, first, kickoff=FUTURE_KICKOFF)
    await _pool(session, second, kickoff=FUTURE_KICKOFF, teams=(("Forfar Athletic", "Brechin"),))

    sweep = await _sweep(
        session, CountingFootballData.with_sample_data(), today=FUTURE_TODAY, limit=30
    )

    assert sweep.attempted == 2
    assert len(sweep.reports) == 2  # reached, not raised
    assert sweep.failed == 0
    assert sweep.carried == 0
    assert sweep.carried_nothing is True


@pytest_db
@pytest.mark.asyncio
async def test_a_sweep_over_an_empty_card_is_not_a_failure(session: AsyncSession) -> None:
    """The legitimate zero-work run this must never be confused with."""
    sweep = await _sweep(
        session, CountingFootballData.with_sample_data(), today=FUTURE_TODAY, limit=0
    )

    assert sweep.attempted == 0
    assert sweep.carried_nothing is False


@pytest_db
@pytest.mark.asyncio
async def test_one_competition_carrying_keeps_a_sweep_healthy(session: AsyncSession) -> None:
    """The tolerance the sweep exists for, unchanged: one division the provider dropped
    must not cost the other its table, and the run is still a success."""
    tag = uuid.uuid4().hex[:8]
    epl, sl2 = _epl(tag), _sl2(tag)
    await _pool(session, epl, kickoff=FUTURE_KICKOFF)
    await _pool(session, sl2, kickoff=FUTURE_KICKOFF, teams=(("Forfar Athletic", "Brechin City"),))

    provider = CountingFootballData.with_sample_data()
    provider.unavailable = {sl2.slug}

    sweep = await _sweep(session, provider, today=FUTURE_TODAY, limit=30)

    assert sweep.attempted == 2
    assert sweep.failed == 1
    assert sweep.carried == 1
    assert sweep.carried_nothing is False


@pytest_db
@pytest.mark.asyncio
async def test_a_competition_the_provider_does_not_carry_is_reported_not_raised(
    session: AsyncSession,
) -> None:
    """No source covers every competition the odds provider prices, and a cup has no table
    at all. That is a coverage fact for the run's log, not a failure."""
    report = await sync_competition(
        session, CountingFootballData.with_sample_data(), _cup(uuid.uuid4().hex[:8]), SAMPLE_SEASON
    )

    assert report.carried is False
    assert report.table_rows == 0
    assert report.matches == 0


@pytest_db
@pytest.mark.asyncio
async def test_one_competitions_failure_does_not_take_the_run_down(session: AsyncSession) -> None:
    """A provider that has stopped carrying one division must not cost the others theirs."""
    tag = uuid.uuid4().hex[:8]
    epl, sl2 = _epl(tag), _sl2(tag)
    await _pool(session, epl, kickoff=FUTURE_KICKOFF)
    await _pool(session, sl2, kickoff=FUTURE_KICKOFF, teams=(("Forfar Athletic", "Brechin City"),))
    provider = CountingFootballData.with_sample_data()
    provider.unavailable.add(epl.slug)

    reports = await _run(session, provider, today=FUTURE_TODAY, limit=30)

    assert [report.competition_id for report in reports] == [sl2.slug]
    assert await _stored_table(session, sl2)


@pytest_db
@pytest.mark.asyncio
async def test_the_backfill_reaches_matches_the_daily_window_cannot(
    session: AsyncSession,
) -> None:
    """The window keeps a paging provider cheap; the backfill is how its history arrives.

    Respecified by Batch 110 rather than dropped. A source that can hand over the whole
    season in the request the table already cost — FotMob, which is production — is now
    asked for exactly that, so the window bounds nothing for it and the daily sweep is
    the backfill. A source that can only page results still gets the window it was tuned
    for, and for that one the original claim is unchanged; both halves are asserted here.
    """
    tag = uuid.uuid4().hex[:8]
    day = date(2026, 5, 3)

    class PagingProvider(CountingFootballData):
        """api-football's shape: results a page at a time, and no season list at all."""

        async def fetch_season_matches(
            self, competition: CompetitionKey, season: int
        ) -> list[MatchResult]:
            return []

    paging = _epl(f"{tag}-paging")
    windowed = await sync_competition(
        session,
        PagingProvider.with_sample_data(),
        paging,
        SAMPLE_SEASON,
        since=day - timedelta(days=1),
        until=day + timedelta(days=1),
    )
    assert windowed.matches == 2  # only the final Saturday

    (backfilled,) = (
        await backfill_season(
            session,
            PagingProvider.with_sample_data(),
            season=SAMPLE_SEASON,
            competitions=[paging],
        )
    ).reports
    assert backfilled.matches == 8  # the whole canned season, results only

    # And the source that can answer the season ignores the window, which is the point:
    # every fixture still to be played is outside any window ending today.
    whole = _epl(f"{tag}-whole")
    unwindowed = await sync_competition(
        session,
        CountingFootballData.with_sample_data(),
        whole,
        SAMPLE_SEASON,
        since=day - timedelta(days=1),
        until=day + timedelta(days=1),
    )
    assert unwindowed.matches == 11  # eight results and the three fixtures after them


# ── What the screens read back ─────────────────────────────────────────────────


@pytest_db
@pytest.mark.asyncio
async def test_a_table_comes_back_in_position_order(session: AsyncSession) -> None:
    epl = _epl(uuid.uuid4().hex[:8])
    await sync_competition(session, CountingFootballData.with_sample_data(), epl, SAMPLE_SEASON)

    (table,) = await league_tables(session, [epl], SAMPLE_SEASON, form_matches=5)

    assert [row.position for row in table.rows] == [1, 2, 3, 4, 5]
    assert table.rows[0].team == ARSENAL[1]
    assert table.rows[0].points == 26 * 3 + 8
    assert table.rows[0].goal_difference == 84 - 32
    assert table.updated_at is not None


@pytest_db
@pytest.mark.asyncio
async def test_a_table_row_opens_onto_the_matches_its_form_line_is_made_of(
    session: AsyncSession,
) -> None:
    """Batch 53 — the pips on a table row are now a disclosure, so what is behind them
    has to be the same football the letters describe."""
    epl = _epl(uuid.uuid4().hex[:8])
    await sync_competition(session, CountingFootballData.with_sample_data(), epl, SAMPLE_SEASON)

    (table,) = await league_tables(session, [epl], SAMPLE_SEASON, form_matches=5)

    arsenal = next(row for row in table.rows if row.team == ARSENAL[1])
    # Four canned matches, newest first: Chelsea (a), Spurs (h), Liverpool (a), Everton (h).
    assert [(match.opponent, match.home) for match in arsenal.recent] == [
        (CHELSEA[1], False),
        (SPURS[1], True),
        (LIVERPOOL[1], False),
        (EVERTON[1], True),
    ]
    # Goals are for-and-against from this club's side, whichever end it played at.
    assert (arsenal.recent[0].goals_for, arsenal.recent[0].goals_against) == (1, 0)
    assert (arsenal.recent[3].goals_for, arsenal.recent[3].goals_against) == (3, 0)
    # And the letters agree with the rows they open onto, rather than with the table
    # string the provider wrote from a different call.
    assert arsenal.form == form_string(arsenal.recent) == "WDWW"


@pytest_db
@pytest.mark.asyncio
async def test_form_on_a_table_is_trimmed_to_the_configured_number_of_matches(
    session: AsyncSession,
) -> None:
    epl = _epl(uuid.uuid4().hex[:8])
    await sync_competition(session, CountingFootballData.with_sample_data(), epl, SAMPLE_SEASON)

    (table,) = await league_tables(session, [epl], SAMPLE_SEASON, form_matches=2)

    arsenal = next(row for row in table.rows if row.team == ARSENAL[1])
    assert [match.opponent for match in arsenal.recent] == [CHELSEA[1], SPURS[1]]
    assert arsenal.form == "WW"


@pytest_db
@pytest.mark.asyncio
async def test_a_whole_table_costs_one_query_for_its_form_however_many_clubs_it_holds(
    session: AsyncSession,
) -> None:
    """One statement for the table, one for every club's form — not one per club.

    A per-club form query would be invisible on the five-row canned table and ruinous on
    the real screen, which reads every division in the pool at once.
    """
    epl = _epl(uuid.uuid4().hex[:8])
    await sync_competition(session, CountingFootballData.with_sample_data(), epl, SAMPLE_SEASON)
    await session.flush()  # so the read below is not counting an autoflush of ingestion

    with counted_statements() as statements:
        (table,) = await league_tables(session, [epl], SAMPLE_SEASON, form_matches=5)

    assert len(table.rows) == 5
    assert all(row.recent for row in table.rows)
    assert len(statements) == 2

    with counted_statements() as without_form:
        (bare,) = await league_tables(session, [epl], SAMPLE_SEASON, form_matches=0)

    assert [row.recent for row in bare.rows] == [[]] * 5
    assert len(without_form) == 1


@pytest_db
@pytest.mark.asyncio
async def test_a_club_with_a_table_line_but_no_stored_matches_keeps_its_pips_and_opens_nothing(
    session: AsyncSession,
) -> None:
    """The provider writes a form string on the table row itself, and it can outlive the
    matches behind it — a club ingested from `/standings` before any result was carried.
    The letters still show; the disclosure has nothing to open and the client leaves it
    inert rather than opening an empty panel."""
    epl = _epl(uuid.uuid4().hex[:8])
    provider = CountingFootballData(tables=_table_of(("af-991", "Nowhere United")))
    await sync_competition(session, provider, epl, SAMPLE_SEASON)

    (table,) = await league_tables(session, [epl], SAMPLE_SEASON, form_matches=5)

    (row,) = table.rows
    assert row.recent == []
    assert row.form == "WDLWW"  # the string `_table_of` gave the provider


@pytest_db
@pytest.mark.asyncio
async def test_a_competition_with_nothing_stored_is_omitted_rather_than_empty(
    session: AsyncSession,
) -> None:
    """A cup round has no table, and a placeholder saying so on every screen is noise."""
    tag = uuid.uuid4().hex[:8]
    epl, cup = _epl(tag), _cup(tag)
    await sync_competition(session, CountingFootballData.with_sample_data(), epl, SAMPLE_SEASON)

    tables = await league_tables(session, [epl, cup], SAMPLE_SEASON, form_matches=5)

    assert [table.competition_id for table in tables] == [epl.slug]


@pytest_db
@pytest.mark.asyncio
async def test_a_season_that_was_never_ingested_reads_empty(session: AsyncSession) -> None:
    epl = _epl(uuid.uuid4().hex[:8])
    await sync_competition(session, CountingFootballData.with_sample_data(), epl, SAMPLE_SEASON)

    assert await league_tables(session, [epl], SAMPLE_SEASON + 1, form_matches=5) == []


@pytest_db
@pytest.mark.asyncio
async def test_recent_results_are_newest_first_and_bounded_by_days(
    session: AsyncSession,
) -> None:
    epl = _epl(uuid.uuid4().hex[:8])
    await sync_competition(session, CountingFootballData.with_sample_data(), epl, SAMPLE_SEASON)

    results = await recent_results(session, [epl], days=1, max_rows=100)

    assert [result.kickoff_utc for result in results] == sorted(
        (result.kickoff_utc for result in results), reverse=True
    )
    # One day means *one day of matches*, all of them, rather than one match.
    assert {result.kickoff_utc.date() for result in results} == {date(2026, 5, 2)}
    assert (results[0].home, results[0].home_goals) == (CHELSEA[1], 0)
    assert (results[0].away, results[0].away_goals) == (ARSENAL[1], 1)


@pytest_db
@pytest.mark.asyncio
@pytest.mark.parametrize("competition_count", [1, 23, 41])
async def test_fixture_name_resolution_query_count_is_flat_across_competitions(
    session: AsyncSession, competition_count: int
) -> None:
    """Name resolution is two reads for the whole slate, never two per division."""
    tag = uuid.uuid4().hex[:8]
    fixtures: list[Fixture] = []
    for index in range(competition_count):
        competition = CompetitionKey(
            slug=f"flat-{tag}-{index}", name=f"Country {index} - Division {index}"
        )
        fixtures.extend(
            await _pool(
                session,
                competition,
                kickoff=datetime(2060, 8, 8, 14, 0),
                teams=((f"Unknown Home {index}", f"Unknown Away {index}"),),
            )
        )

    with counted_statements() as statements:
        contexts = await fixture_context(session, fixtures, season=SAMPLE_SEASON, form_matches=5)

    assert contexts == {}
    assert len(statements) == 2
    assert "team_aliases" in statements[0].lower()
    assert "teams" in statements[1].lower()


@pytest_db
@pytest.mark.asyncio
async def test_fixture_context_keeps_identical_names_inside_their_competitions(
    session: AsyncSession,
) -> None:
    """A composite alias key prevents one division's club leaking into another."""
    tag = uuid.uuid4().hex[:8]
    wales = CompetitionKey(slug=f"wales-{tag}", name="Wales - Cymru Premier")
    ulster = CompetitionKey(slug=f"ulster-{tag}", name="Northern Ireland - Premiership")
    welsh_team = Team(
        provider_team_id=f"welsh-{tag}",
        name="Bangor City FC",
        normalised_name=normalise_name("Bangor City FC"),
        competition_id=wales.slug,
    )
    ulster_team = Team(
        provider_team_id=f"ulster-{tag}",
        name="Bangor FC",
        normalised_name=normalise_name("Bangor FC"),
        competition_id=ulster.slug,
    )
    session.add_all([welsh_team, ulster_team])
    await session.flush()
    session.add_all(
        [
            TeamAlias(
                competition_id=wales.slug,
                normalised=normalise_name("Bangor"),
                team_id=welsh_team.id,
                alias="Bangor",
                source="odds",
            ),
            TeamAlias(
                competition_id=ulster.slug,
                normalised=normalise_name("Bangor"),
                team_id=ulster_team.id,
                alias="Bangor",
                source="odds",
            ),
            Standing(
                competition_id=wales.slug,
                competition=wales.name,
                season=SAMPLE_SEASON,
                team_id=welsh_team.id,
                position=3,
            ),
            Standing(
                competition_id=ulster.slug,
                competition=ulster.name,
                season=SAMPLE_SEASON,
                team_id=ulster_team.id,
                position=7,
            ),
        ]
    )
    welsh_fixture = (
        await _pool(
            session,
            wales,
            kickoff=datetime(2060, 8, 8, 14, 0),
            teams=(("Bangor", "Unknown Welsh Club"),),
        )
    )[0]
    ulster_fixture = (
        await _pool(
            session,
            ulster,
            kickoff=datetime(2060, 8, 8, 14, 0),
            teams=(("Bangor", "Unknown Ulster Club"),),
        )
    )[0]

    contexts = await fixture_context(
        session, [welsh_fixture, ulster_fixture], season=SAMPLE_SEASON, form_matches=0
    )

    welsh = contexts[str(welsh_fixture.id)].home
    irish = contexts[str(ulster_fixture.id)].home
    assert welsh is not None
    assert irish is not None
    assert (welsh.team_id, welsh.name, welsh.position) == (
        str(welsh_team.id),
        "Bangor City FC",
        3,
    )
    assert (irish.team_id, irish.name, irish.position) == (
        str(ulster_team.id),
        "Bangor FC",
        7,
    )


@pytest_db
@pytest.mark.asyncio
async def test_position_and_form_reach_a_fixture_across_the_spelling_difference(
    session: AsyncSession,
) -> None:
    """The inline half of the batch, end to end.

    The pool says "Arsenal"; the football provider says "Arsenal FC". Ingestion reconciles
    them once, on the scheduler's clock, and the pick screen gets a primary-key lookup.
    """
    epl = _epl(uuid.uuid4().hex[:8])
    (fixture,) = await _pool(session, epl, kickoff=datetime(2026, 8, 8, 14, 0))
    await sync_competition(session, CountingFootballData.with_sample_data(), epl, SAMPLE_SEASON)

    contexts = await fixture_context(session, [fixture], season=SAMPLE_SEASON, form_matches=5)

    context = contexts[str(fixture.id)]
    assert context.home is not None
    assert context.away is not None
    assert (context.home.name, context.home.position) == (ARSENAL[1], 1)
    assert (context.away.name, context.away.position) == (CHELSEA[1], 2)
    # Most recent last, and derived from `matches` rather than the table's own string.
    assert context.home.form == "WDWW"
    assert context.away.form == "DWWL"
    assert context.home.recent[0].opponent == CHELSEA[1]


@pytest_db
@pytest.mark.asyncio
async def test_form_is_trimmed_to_the_configured_number_of_matches(
    session: AsyncSession,
) -> None:
    epl = _epl(uuid.uuid4().hex[:8])
    (fixture,) = await _pool(session, epl, kickoff=datetime(2026, 8, 8, 14, 0))
    await sync_competition(session, CountingFootballData.with_sample_data(), epl, SAMPLE_SEASON)

    contexts = await fixture_context(session, [fixture], season=SAMPLE_SEASON, form_matches=2)

    context = contexts[str(fixture.id)]
    assert context.home is not None
    assert len(context.home.recent) == 2
    assert context.home.form == "WW"


@pytest_db
@pytest.mark.asyncio
async def test_a_fixture_whose_clubs_are_unknown_simply_has_no_context(
    session: AsyncSession,
) -> None:
    """A form line is an enhancement, not a precondition for picking — so the fixture is
    absent from the map and the card renders exactly as it did before this batch."""
    epl = _epl(uuid.uuid4().hex[:8])
    kickoff = datetime(2026, 8, 8, 14, 0)
    (known,) = await _pool(session, epl, kickoff=kickoff)
    (unknown,) = await _pool(
        session, epl, kickoff=kickoff, teams=(("Ashton Athletic", "Runcorn Linnets"),)
    )
    await sync_competition(session, CountingFootballData.with_sample_data(), epl, SAMPLE_SEASON)

    contexts = await fixture_context(
        session, [known, unknown], season=SAMPLE_SEASON, form_matches=5
    )

    assert str(known.id) in contexts
    assert str(unknown.id) not in contexts


# ── Batch 276: the division's table, and only while it is fresh ────────────────
#
# Found read-only in production on 18 Dec 2026, nine days after football data was switched
# off: the cards still showed every club's position from the tables read on 2 Dec and a
# last-5 line from results that stop on 29 Nov, with no date beside either. Three League Two
# clubs showed their Challenge Cup position instead, because tables were keyed by club alone.

READ_AT = datetime(2060, 8, 1, 6, 30)


async def _placed_club(
    session: AsyncSession,
    name: str,
    *,
    tables: Sequence[tuple[CompetitionKey, int, datetime]],
    known_in: Sequence[CompetitionKey],
) -> Team:
    """A club with one table row per ``(competition, position, last read)``, known to the
    odds provider by ``name`` in each of ``known_in``."""
    team = Team(
        provider_team_id=f"placed-{uuid.uuid4().hex[:12]}",
        name=name,
        normalised_name=normalise_name(name),
        competition_id=tables[0][0].slug,
    )
    session.add(team)
    await session.flush()
    session.add_all(
        [
            TeamAlias(
                competition_id=competition.slug,
                normalised=normalise_name(name),
                team_id=team.id,
                alias=name,
                source="odds",
            )
            for competition in known_in
        ]
        + [
            Standing(
                competition_id=competition.slug,
                competition=competition.name,
                season=SAMPLE_SEASON,
                team_id=team.id,
                position=position,
                updated_at=read_at,
            )
            for competition, position, read_at in tables
        ]
    )
    await session.flush()
    return team


@pytest_db
@pytest.mark.asyncio
async def test_a_division_fixture_shows_the_divisions_position_not_a_cup_tables(
    session: AsyncSession,
) -> None:
    """Forfar Athletic were 7th in League Two and 26th in the Challenge Cup's forty-club
    table, and the 19 Dec 2026 cards said 26th."""
    tag = uuid.uuid4().hex[:8]
    league = CompetitionKey(slug=f"scotland-league-two-{tag}", name=SL2_NAME)
    cup = CompetitionKey(slug=f"scotland-challenge-cup-{tag}", name="Scotland - Challenge Cup")
    forfar = await _placed_club(
        session,
        "Forfar Athletic",
        tables=((league, 7, READ_AT), (cup, 26, READ_AT)),
        known_in=(league,),
    )
    (fixture,) = await _pool(
        session,
        league,
        kickoff=datetime(2060, 8, 8, 14, 0),
        teams=(("Forfar Athletic", "Unknown Club"),),
    )

    contexts = await fixture_context(
        session, [fixture], season=SAMPLE_SEASON, form_matches=5, learn=False, now=READ_AT
    )

    home = contexts[str(fixture.id)].home
    assert home is not None
    assert (home.team_id, home.position) == (str(forfar.id), 7)


@pytest_db
@pytest.mark.asyncio
async def test_a_cup_tie_shows_each_clubs_division_judged_by_its_own_table(
    session: AsyncSession,
) -> None:
    """A Scottish Cup tie has no table, so each club shows its division's position — never
    a cup's, however recently that was read — and a club whose division was last read over
    a week ago shows nothing, while the other side keeps its own."""
    tag = uuid.uuid4().hex[:8]
    league_two = CompetitionKey(slug=f"scotland-league-two-{tag}", name=SL2_NAME)
    league_one = CompetitionKey(slug=f"scotland-league-one-{tag}", name="Scotland - League One")
    challenge = CompetitionKey(
        slug=f"scotland-challenge-cup-{tag}", name="Scotland - Challenge Cup"
    )
    tie = CompetitionKey(slug=f"scotland-scottish-cup-{tag}", name="Scotland - Scottish Cup")
    forfar = await _placed_club(
        session,
        "Forfar Athletic",
        tables=((league_two, 7, READ_AT - timedelta(days=2)), (challenge, 26, READ_AT)),
        known_in=(tie,),
    )
    await _placed_club(
        session,
        "Montrose",
        tables=((league_one, 5, READ_AT - timedelta(days=8)),),
        known_in=(tie,),
    )
    (fixture,) = await _pool(
        session,
        tie,
        kickoff=datetime(2060, 8, 8, 14, 0),
        teams=(("Forfar Athletic", "Montrose"),),
    )

    contexts = await fixture_context(
        session, [fixture], season=SAMPLE_SEASON, form_matches=5, learn=False, now=READ_AT
    )

    context = contexts[str(fixture.id)]
    assert context.home is not None
    assert (context.home.team_id, context.home.position) == (str(forfar.id), 7)
    assert context.away is None


@pytest_db
@pytest.mark.asyncio
async def test_a_table_read_inside_the_week_still_puts_position_and_form_on_the_card(
    session: AsyncSession,
) -> None:
    epl = _epl(uuid.uuid4().hex[:8])
    (fixture,) = await _pool(session, epl, kickoff=datetime(2026, 8, 8, 14, 0))
    await sync_competition(session, CountingFootballData.with_sample_data(), epl, SAMPLE_SEASON)
    read_at = await _as_of(session, epl)

    contexts = await fixture_context(
        session,
        [fixture],
        season=SAMPLE_SEASON,
        form_matches=5,
        now=read_at + timedelta(days=6, hours=23),
    )

    context = contexts[str(fixture.id)]
    assert context.home is not None
    assert context.away is not None
    assert (context.home.position, context.home.form) == (1, "WDWW")
    assert (context.away.position, context.away.form) == (2, "DWWL")


@pytest_db
@pytest.mark.asyncio
async def test_a_table_not_read_for_over_a_week_takes_position_and_form_off_the_card(
    session: AsyncSession,
) -> None:
    """The December 2026 outage in miniature. Nothing stored is touched — the Tables screen
    keeps its "as of" line — but a card, which prints no date, stops presenting it as
    current."""
    epl = _epl(uuid.uuid4().hex[:8])
    (fixture,) = await _pool(session, epl, kickoff=datetime(2026, 8, 8, 14, 0))
    await sync_competition(session, CountingFootballData.with_sample_data(), epl, SAMPLE_SEASON)
    read_at = await _as_of(session, epl)

    contexts = await fixture_context(
        session,
        [fixture],
        season=SAMPLE_SEASON,
        form_matches=5,
        now=read_at + timedelta(days=7, minutes=1),
    )

    assert contexts == {}
    assert len(await _stored_table(session, epl)) == 5


# ── Batch 273: results from the odds source, with no table beside them ─────────


class OddsSource(FootballDataProvider):
    """The odds source as the daily run meets it: results under its own ids, no tables."""

    is_odds_source = True

    def __init__(
        self, answers: Mapping[str, Sequence[MatchResult]], *, refuse_at: str = ""
    ) -> None:
        self.answers = answers
        self.refuse_at = refuse_at
        self.asked: list[str] = []
        self.since: dict[str, date | None] = {}

    async def close(self) -> None:  # pragma: no cover - nothing to release
        return None

    async def fetch_table(self, competition: CompetitionKey, season: int) -> LeagueTable | None:
        return None

    async def fetch_results(
        self,
        competition: CompetitionKey,
        season: int,
        *,
        since: date | None = None,
        until: date | None = None,
    ) -> list[MatchResult]:
        self.asked.append(competition.slug)
        self.since[competition.slug] = since
        if competition.slug == self.refuse_at:
            raise FootballDataRefused("not on this plan")
        return list(self.answers.get(competition.slug, ()))


def _past(
    competition: CompetitionKey, home: str, away: str, score: tuple[int, int] = (2, 1)
) -> MatchResult:
    return MatchResult(
        provider_match_id=f"oa:{uuid.uuid4().hex[:12]}",
        competition=competition,
        season=SAMPLE_SEASON,
        kickoff_utc=datetime(2030, 6, 8, 14, 0, tzinfo=UTC),
        home=TeamRef(provider_team_id=f"oa:{competition.slug[-8:]}-{home}", name=home),
        away=TeamRef(provider_team_id=f"oa:{competition.slug[-8:]}-{away}", name=away),
        home_goals=score[0],
        away_goals=score[1],
        finished=True,
        status="FT",
    )


def _results_read(competition: CompetitionKey, read_at: datetime) -> ProviderSnapshot:
    """The record a run leaves of when it last read a competition's results."""
    return ProviderSnapshot(
        key=f"football-results:v1:{competition.slug}",
        payload={},
        observed_at=read_at,
        expires_at=datetime.max,
    )


@pytest_db
@pytest.mark.asyncio
async def test_a_run_from_the_odds_source_does_not_wait_between_competitions(
    session: AsyncSession,
) -> None:
    """Its limits are by the hour and the day, so a gap would only make the run longer."""
    tag = uuid.uuid4().hex[:8]
    epl, sl2 = _epl(tag), _sl2(tag)
    await _pool(session, epl, kickoff=FUTURE_KICKOFF)
    await _pool(session, sl2, kickoff=FUTURE_KICKOFF, teams=(("Forfar Athletic", "Brechin City"),))
    source = OddsSource({})
    sleeps: list[float] = []

    async def record_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    await _sweep(
        session,
        source,
        today=FUTURE_TODAY,
        limit=2,
        competition_spacing_seconds=12.0,
        sleeper=record_sleep,
    )

    assert len(source.asked) == 2
    assert sleeps == []


@pytest_db
@pytest.mark.asyncio
async def test_form_reaches_the_card_with_no_table_at_all(session: AsyncSession) -> None:
    """What the cards show between this source being switched on and a table arriving."""
    sl2 = _sl2(uuid.uuid4().hex[:8])
    (fixture,) = await _pool(
        session, sl2, kickoff=FUTURE_KICKOFF, teams=(("Forfar Athletic", "Brechin City"),)
    )
    source = OddsSource({sl2.slug: [_past(sl2, "Forfar Athletic", "Brechin City")]})

    sweep = await _sweep(session, source, today=FUTURE_TODAY, limit=30)
    contexts = await fixture_context(
        session, [fixture], season=SAMPLE_SEASON, form_matches=5, learn=False
    )

    assert (sweep.carried, sweep.reports[0].table_rows) == (1, 0)
    context = contexts[str(fixture.id)]
    assert context.home is not None
    assert context.away is not None
    assert (context.home.form, context.home.position, context.home.points) == ("W", None, None)
    assert (context.away.form, context.away.recent[0].opponent) == ("L", "Forfar Athletic")


@pytest_db
@pytest.mark.asyncio
async def test_form_goes_a_week_after_the_last_read_and_a_fresh_position_stays(
    session: AsyncSession,
) -> None:
    sl2 = _sl2(uuid.uuid4().hex[:8])
    (fixture,) = await _pool(
        session, sl2, kickoff=FUTURE_KICKOFF, teams=(("Forfar Athletic", "Brechin City"),)
    )
    await _placed_club(session, "Forfar Athletic", tables=((sl2, 7, READ_AT),), known_in=(sl2,))
    await sync_results(session, [_past(sl2, "Forfar Athletic", "Brechin City")])
    forfar = (await resolve_names(session, sl2.slug, ["Forfar Athletic"]))["Forfar Athletic"]
    await session.execute(
        update(Match).where(Match.competition_id == sl2.slug).values(home_team_id=forfar.id)
    )
    record = _results_read(sl2, READ_AT - timedelta(days=7))
    session.add(record)
    await session.flush()

    async def home() -> TeamContext | None:
        contexts = await fixture_context(
            session, [fixture], season=SAMPLE_SEASON, form_matches=5, learn=False, now=READ_AT
        )
        return contexts[str(fixture.id)].home

    within, record.observed_at = await home(), READ_AT - timedelta(days=7, minutes=1)
    await session.flush()
    after = await home()

    assert within is not None
    assert after is not None
    assert (within.position, within.form, len(within.recent)) == (7, "W", 1)
    assert (after.position, after.form, after.recent) == (7, "", [])


@pytest_db
@pytest.mark.asyncio
async def test_a_cup_ties_form_is_judged_by_each_clubs_own_division(
    session: AsyncSession,
) -> None:
    """Both played in the cup yesterday. Forfar's division was read yesterday too, Montrose's
    a fortnight ago, and Civil Service Strollers have never been seen in a division."""
    tag = uuid.uuid4().hex[:8]
    sl2 = _sl2(tag)
    sl1 = CompetitionKey(slug=f"scotland-league-one-{tag}", name="Scotland - League One")
    tie = CompetitionKey(slug=f"scotland-scottish-cup-{tag}", name="Scotland - Scottish Cup")
    await sync_results(session, [_past(sl2, "Forfar Athletic", "Brechin City")])
    await sync_results(session, [_past(sl1, "Montrose", "Alloa Athletic")])
    by_name = {
        team.name: team
        for team in await session.scalars(
            select(Team).where(Team.competition_id.in_([sl2.slug, sl1.slug]))
        )
    }
    cup_tie = _past(tie, "Forfar Athletic", "Montrose", (1, 1))
    for side, name in (("home", "Forfar Athletic"), ("away", "Montrose")):
        ref = TeamRef(provider_team_id=by_name[name].provider_team_id, name=name)
        cup_tie = cup_tie.model_copy(update={side: ref})
    await sync_results(session, [cup_tie, _past(tie, "Civil Service Strollers", "Threave Rovers")])
    now = datetime.now(UTC).replace(tzinfo=None)
    session.add_all(
        [
            _results_read(tie, now),
            _results_read(sl2, now - timedelta(days=1)),
            _results_read(sl1, now - timedelta(days=14)),
        ]
    )
    played, unplaced = await _pool(
        session,
        tie,
        kickoff=FUTURE_KICKOFF,
        teams=(("Forfar Athletic", "Montrose"), ("Civil Service Strollers", "Threave Rovers")),
    )

    contexts = await fixture_context(
        session, [played, unplaced], season=SAMPLE_SEASON, form_matches=5, learn=False
    )

    context = contexts[str(played.id)]
    assert context.home is not None
    assert sorted(context.home.form) == ["D", "W"]
    assert context.away is None
    assert str(unplaced.id) not in contexts


@pytest_db
@pytest.mark.asyncio
async def test_the_first_refusal_ends_the_run_and_keeps_what_was_read(
    session: AsyncSession,
) -> None:
    """Asking the rest would spend a request each on the same answer. What was not reached
    sorts to the front of the next run."""
    tag = uuid.uuid4().hex[:8]
    epl, sl2 = _epl(tag), _sl2(tag)
    tie = CompetitionKey(slug=f"england-fa-cup-{tag}", name="England - FA Cup")
    for competition in (tie, epl, sl2):
        await _pool(session, competition, kickoff=FUTURE_KICKOFF)
    source = OddsSource({epl.slug: [_past(epl, "Arsenal", "Chelsea")]}, refuse_at=sl2.slug)

    sweep = await _sweep(session, source, today=FUTURE_TODAY, limit=30)

    assert source.asked == [epl.slug, sl2.slug]
    assert (sweep.attempted, sweep.failed, sweep.carried) == (2, 1, 1)
    assert len(await recent_results(session, [epl], days=3, max_rows=10)) == 1
    waiting = [c.slug for c in await pooled_competitions(session, since=date(2030, 6, 1))]
    assert waiting == [tie.slug, sl2.slug, epl.slug]


@pytest_db
@pytest.mark.asyncio
async def test_a_backfill_stops_at_a_refusal_too(session: AsyncSession) -> None:
    tag = uuid.uuid4().hex[:8]
    epl, sl2 = _epl(tag), _sl2(tag)
    source = OddsSource({}, refuse_at=epl.slug)

    sweep = await backfill_season(session, source, season=SAMPLE_SEASON, competitions=[epl, sl2])

    assert source.asked == [epl.slug]
    assert (sweep.attempted, sweep.carried_nothing) == (1, True)


@pytest_db
@pytest.mark.asyncio
async def test_divisions_are_read_before_the_cups_that_draw_on_them(
    session: AsyncSession,
) -> None:
    """A club's league is where its odds-source id is recognised."""
    tag = uuid.uuid4().hex[:8]
    tie = CompetitionKey(slug=f"england-fa-cup-{tag}", name="England - FA Cup")
    epl, sl2 = _epl(tag), _sl2(tag)
    for competition in (tie, epl, sl2):
        await _pool(session, competition, kickoff=FUTURE_KICKOFF)
    source = OddsSource({})

    await _sweep(session, source, today=FUTURE_TODAY, limit=30)

    assert source.asked == [epl.slug, sl2.slug, tie.slug]


@pytest_db
@pytest.mark.asyncio
async def test_the_odds_source_is_asked_back_to_where_its_last_read_ended(
    session: AsyncSession,
) -> None:
    """It answers for a window and no more, so a gap longer than the usual 30 days would
    otherwise stay a gap for good."""
    tag = uuid.uuid4().hex[:8]
    midnight = datetime.combine(FUTURE_TODAY, datetime.min.time())
    read_days_ago = {"read-yesterday": 1, "read-before-a-gap": 40, "read-last-spring": 200}
    names = [*read_days_ago, "stored-by-another-source", "never-read"]
    pooled = {
        name: CompetitionKey(slug=f"{name}-{tag}", name=f"England - {name}") for name in names
    }
    for competition in pooled.values():
        await _pool(session, competition, kickoff=FUTURE_KICKOFF)
    session.add_all(
        [
            _results_read(pooled[name], midnight - timedelta(days=days, hours=-6))
            for name, days in read_days_ago.items()
        ]
    )
    stored = _past(pooled["stored-by-another-source"], "Arsenal", "Chelsea")
    kickoff = (midnight - timedelta(days=45, hours=-15)).replace(tzinfo=UTC)
    await sync_results(session, [stored.model_copy(update={"kickoff_utc": kickoff})])
    source = OddsSource({})

    await _sweep(session, source, today=FUTURE_TODAY, limit=30)

    asked_back = {
        name: (FUTURE_TODAY - since).days
        for name, competition in pooled.items()
        if (since := source.since[competition.slug]) is not None
    }
    assert asked_back == {
        "read-yesterday": 30,
        "read-before-a-gap": 41,
        "read-last-spring": 92,
        "stored-by-another-source": 46,
        "never-read": 92,
    }


@pytest_db
@pytest.mark.asyncio
async def test_a_run_of_nothing_but_empty_answers_is_not_recorded_as_a_read(
    session: AsyncSession,
) -> None:
    """An empty answer is an answer, since a division can have a quiet month. A source with
    nothing for anybody is broken, and must not make old form look fresh."""
    tag = uuid.uuid4().hex[:8]
    epl, sl2 = _epl(tag), _sl2(tag)
    for competition in (epl, sl2):
        await _pool(session, competition, kickoff=FUTURE_KICKOFF)

    async def recorded() -> set[str]:
        keys = await session.scalars(
            select(ProviderSnapshot.key).where(ProviderSnapshot.key.endswith(tag))
        )
        return {key.removeprefix("football-results:v1:") for key in keys}

    broken = await _sweep(session, OddsSource({}), today=FUTURE_TODAY, limit=30)
    after_broken = await recorded()
    quiet = OddsSource({epl.slug: [_past(epl, "Arsenal", "Chelsea")]})
    await _sweep(session, quiet, today=FUTURE_TODAY, limit=30)

    assert broken.carried_nothing
    assert after_broken == set()
    assert await recorded() == {epl.slug, sl2.slug}


@pytest_db
@pytest.mark.asyncio
async def test_a_competition_that_cannot_be_written_costs_only_itself(
    session: AsyncSession,
) -> None:
    """A database error ends its transaction, and the whole run shares one."""
    tag = uuid.uuid4().hex[:8]
    epl, sl2 = _epl(tag), _sl2(tag)
    for competition in (epl, sl2):
        await _pool(session, competition, kickoff=FUTURE_KICKOFF)
    source = OddsSource(
        {
            epl.slug: [_past(epl, "Arsenal", "Chelsea", (99_999, 0))],
            sl2.slug: [_past(sl2, "Forfar Athletic", "Brechin City")],
        }
    )

    sweep = await _sweep(session, source, today=FUTURE_TODAY, limit=30)

    assert (sweep.attempted, sweep.failed, sweep.carried) == (2, 1, 1)
    assert len(await recent_results(session, [epl, sl2], days=3, max_rows=10)) == 1


# ── Batch 71: a busy Saturday, at the shape production actually holds ──────────
#
# Measured read-only against production on 2026-08-23: 567 finished matches across 18
# competitions, every one inside the 30-day lookback — so the *ingestion* was healthy,
# which Batch 45 is the reason to check rather than assume. 145 of them were on Saturday
# 2026-08-22 across 17 competitions, and the flat `limit=20` returned twenty rows
# covering **six**. Eleven divisions vanished off the end of a global row count, which is
# the "partially there" a member reported.
#
# Reconstructed here at that shape rather than asserted against production, because a
# test that needs a live database is a test that does not run.


async def _busy_day(session: AsyncSession, competitions: int, per_competition: int) -> date:
    """One Saturday played across many divisions, as a real card looks."""
    day = date(2026, 8, 22)
    for index in range(competitions):
        slug = f"busy-{uuid.uuid4().hex[:8]}"
        teams = []
        for side in ("home", "away"):
            team = Team(
                provider_team_id=f"t-{uuid.uuid4().hex[:10]}",
                name=f"{side.title()} {index}",
                normalised_name=f"{side} {index}",
                competition_id=slug,
            )
            session.add(team)
            teams.append(team)
        await session.flush()
        for match_index in range(per_competition):
            session.add(
                Match(
                    provider_match_id=f"m-{uuid.uuid4().hex[:10]}",
                    competition_id=slug,
                    competition=f"Busy Division {index}",
                    season=SAMPLE_SEASON,
                    kickoff_utc=datetime(2026, 8, 22, 14, 0) + timedelta(minutes=match_index),
                    home_team_id=teams[0].id,
                    away_team_id=teams[1].id,
                    home_goals=1,
                    away_goals=0,
                    finished=True,
                )
            )
    await session.flush()
    return day


@pytest_db
@pytest.mark.asyncio
async def test_one_busy_saturday_returns_every_competition_that_played(
    session: AsyncSession,
) -> None:
    """The defect, and the fix, at production's measured shape.

    Seventeen competitions, 145 matches, one day. A flat cap of twenty would return six
    divisions; a day window returns all seventeen.
    """
    await _busy_day(session, competitions=17, per_competition=9)
    keys = [
        CompetitionKey(slug=slug, name=name)
        for slug, name in (
            await session.execute(
                select(Match.competition_id, Match.competition)
                .where(Match.competition.like("Busy Division%"))
                .distinct()
            )
        ).all()
    ]

    results = await recent_results(session, keys, days=1, max_rows=400)

    assert len(results) == 17 * 9
    assert len({entry.competition_id for entry in results}) == 17


@pytest_db
@pytest.mark.asyncio
async def test_the_row_cap_is_a_backstop_and_not_a_page_size(session: AsyncSession) -> None:
    """It exists so a pathological ingestion cannot answer with everything.

    Set absurdly low here to prove it still bites; the shipped value is far above
    anything a real Saturday produces.
    """
    await _busy_day(session, competitions=17, per_competition=9)
    keys = [
        CompetitionKey(slug=slug, name=name)
        for slug, name in (
            await session.execute(
                select(Match.competition_id, Match.competition)
                .where(Match.competition.like("Busy Division%"))
                .distinct()
            )
        ).all()
    ]

    assert len(await recent_results(session, keys, days=1, max_rows=5)) == 5


@pytest_db
@pytest.mark.asyncio
async def test_the_window_counts_days_with_results_not_calendar_days(
    session: AsyncSession,
) -> None:
    """A Wednesday still answers with the weekend.

    Counting calendar days would empty the screen every midweek — production's own
    distribution has days holding one match and days holding 145.
    """
    epl = _epl(uuid.uuid4().hex[:8])
    await sync_competition(session, CountingFootballData.with_sample_data(), epl, SAMPLE_SEASON)
    stored = (
        (await session.execute(select(Match).where(Match.competition_id == epl.slug)))
        .scalars()
        .all()
    )
    # Push the two oldest a month back, leaving a long gap behind the recent ones.
    for match in sorted(stored, key=lambda m: m.kickoff_utc)[:2]:
        match.kickoff_utc -= timedelta(days=30)
    await session.flush()

    # Finished only: since Batch 110 the store also holds fixtures nobody has played, and
    # `recent_results` has never claimed to return those.
    played = [m for m in stored if m.finished]
    days_present = {m.kickoff_utc.date() for m in played}
    results = await recent_results(session, [epl], days=len(days_present), max_rows=400)

    assert len(results) == len(played), "every day that has results is reachable"


@pytest_db
@pytest.mark.asyncio
async def test_reading_a_slate_of_no_fixtures_asks_the_database_nothing(
    session: AsyncSession,
) -> None:
    assert await fixture_context(session, [], season=SAMPLE_SEASON, form_matches=5) == {}
    assert await league_tables(session, [], SAMPLE_SEASON, form_matches=5) == []
    assert await recent_results(session, [], days=3, max_rows=10) == []


# ── The whole season, not just the played part (Batch 110) ────────────────────
#
# The store held finished matches and nothing else, because the FotMob adapter dropped
# every other kind on the way in. That is why it could not answer "what is this club
# playing next", which is the question Batch 111's team page is built on.


def _season_match(
    match_id: str,
    competition: CompetitionKey,
    *,
    day: str,
    home: tuple[str, str],
    away: tuple[str, str],
    state: MatchState,
    home_goals: int | None = None,
    away_goals: int | None = None,
    status: str = "",
) -> MatchResult:
    return MatchResult(
        provider_match_id=match_id,
        competition=competition,
        season=SAMPLE_SEASON,
        kickoff_utc=datetime.fromisoformat(f"{day}T14:00:00+00:00"),
        home=TeamRef(provider_team_id=home[0], name=home[1]),
        away=TeamRef(provider_team_id=away[0], name=away[1]),
        home_goals=home_goals,
        away_goals=away_goals,
        state=state,
        status=status,
    )


async def _team_id(session: AsyncSession, provider_team_id: str) -> uuid.UUID:
    found = await session.execute(select(Team.id).where(Team.provider_team_id == provider_team_id))
    return found.scalar_one()


@pytest_db
@pytest.mark.asyncio
async def test_a_sweep_keeps_the_fixtures_that_have_not_been_played(
    session: AsyncSession,
) -> None:
    epl = _epl(uuid.uuid4().hex[:8])
    provider = CountingFootballData.with_sample_data()

    await sync_competition(session, provider, epl, SAMPLE_SEASON)

    stored = await session.execute(select(Match).where(Match.competition_id == epl.slug))
    by_state: dict[str, int] = {}
    for match in stored.scalars().all():
        by_state[match.state] = by_state.get(match.state, 0) + 1
    assert by_state == {"finished": 8, "scheduled": 2, "postponed": 1}


@pytest_db
@pytest.mark.asyncio
async def test_a_fixture_becomes_a_result_in_place_rather_than_a_second_row(
    session: AsyncSession,
) -> None:
    """The whole reason the sync is an upsert on ``provider_match_id``.

    A match is seen many times before it is played, and the run that finds it finished
    is the same run that found it scheduled the day before. Every field is rewritten,
    which is what lets a postponement move a kick-off and then move it back.
    """
    epl = _epl(uuid.uuid4().hex[:8])
    scheduled = _season_match(
        "m-transition",
        epl,
        day="2026-05-09",
        home=ARSENAL,
        away=CHELSEA,
        state=MatchState.SCHEDULED,
    )
    await sync_results(session, [scheduled])

    live = scheduled.model_copy(
        update={"state": MatchState.LIVE, "home_goals": 1, "away_goals": 0, "status": "63"}
    )
    await sync_results(session, [live])
    mid = (
        await session.execute(select(Match).where(Match.provider_match_id == "m-transition"))
    ).scalar_one()
    assert (mid.state, mid.home_goals, mid.finished) == ("live", 1, False)

    full_time = scheduled.model_copy(
        update={
            "state": MatchState.FINISHED,
            "home_goals": 2,
            "away_goals": 1,
            "status": "FT",
        }
    )
    await sync_results(session, [full_time])

    rows = (
        (await session.execute(select(Match).where(Match.provider_match_id == "m-transition")))
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert (rows[0].state, rows[0].home_goals, rows[0].away_goals, rows[0].finished) == (
        "finished",
        2,
        1,
        True,
    )


@pytest_db
@pytest.mark.asyncio
async def test_a_postponement_can_be_rescheduled_back(session: AsyncSession) -> None:
    """A state that could only ever move one way would strand every called-off match."""
    epl = _epl(uuid.uuid4().hex[:8])
    off = _season_match(
        "m-off",
        epl,
        day="2026-05-09",
        home=ARSENAL,
        away=CHELSEA,
        state=MatchState.POSTPONED,
        status="PP",
    )
    await sync_results(session, [off])
    back_on = _season_match(
        "m-off",
        epl,
        day="2026-05-19",
        home=ARSENAL,
        away=CHELSEA,
        state=MatchState.SCHEDULED,
    )
    await sync_results(session, [back_on])

    row = (
        await session.execute(select(Match).where(Match.provider_match_id == "m-off"))
    ).scalar_one()
    assert row.state == "scheduled"
    assert row.kickoff_utc.date() == date(2026, 5, 19)


@pytest_db
@pytest.mark.asyncio
async def test_a_teams_season_reads_back_complete_and_in_order(session: AsyncSession) -> None:
    epl = _epl(uuid.uuid4().hex[:8])
    provider = CountingFootballData.with_sample_data()
    await sync_competition(session, provider, epl, SAMPLE_SEASON)
    arsenal = await _team_id(session, ARSENAL[0])

    season = await team_season_matches(session, arsenal, epl.slug, SAMPLE_SEASON)

    assert season is not None
    assert season.team == "Arsenal FC"
    assert season.competition_id == epl.slug
    kickoffs = [match.kickoff_utc for match in season.matches]
    assert kickoffs == sorted(kickoffs)
    # Five results and the two fixtures the canned season ends on.
    assert [match.state for match in season.matches] == [
        MatchState.FINISHED,
        MatchState.FINISHED,
        MatchState.FINISHED,
        MatchState.FINISHED,
        MatchState.SCHEDULED,
        MatchState.POSTPONED,
    ]


@pytest_db
@pytest.mark.asyncio
async def test_a_season_says_home_or_away_and_scores_it_from_that_club(
    session: AsyncSession,
) -> None:
    """``2-1`` means nothing until you know which side of it the club was on."""
    epl = _epl(uuid.uuid4().hex[:8])
    provider = CountingFootballData.with_sample_data()
    await sync_competition(session, provider, epl, SAMPLE_SEASON)
    arsenal = await _team_id(session, ARSENAL[0])

    season = await team_season_matches(session, arsenal, epl.slug, SAMPLE_SEASON)
    assert season is not None
    away_day = next(m for m in season.matches if not m.home and m.opponent == "Chelsea FC")

    # af-m-107: Chelsea 0 Arsenal 1 — a win, read from the away side.
    assert (away_day.goals_for, away_day.goals_against) == (1, 0)
    assert away_day.result is FormResult.WIN


@pytest_db
@pytest.mark.asyncio
async def test_an_unplayed_fixture_carries_no_score_and_no_result(
    session: AsyncSession,
) -> None:
    epl = _epl(uuid.uuid4().hex[:8])
    provider = CountingFootballData.with_sample_data()
    await sync_competition(session, provider, epl, SAMPLE_SEASON)
    arsenal = await _team_id(session, ARSENAL[0])

    season = await team_season_matches(session, arsenal, epl.slug, SAMPLE_SEASON)
    assert season is not None
    upcoming = [m for m in season.matches if m.state is not MatchState.FINISHED]

    assert upcoming
    for match in upcoming:
        assert match.goals_for is None
        assert match.goals_against is None
        assert match.result is None


@pytest_db
@pytest.mark.asyncio
async def test_a_season_does_not_leak_another_competition_season_or_club(
    session: AsyncSession,
) -> None:
    """The three filters, each shown doing its job against data built to defeat it."""
    tag = uuid.uuid4().hex[:8]
    league, cup = _epl(tag), _cup(tag)
    await sync_results(
        session,
        [
            _season_match(
                f"m-{tag}-league",
                league,
                day="2026-05-09",
                home=ARSENAL,
                away=CHELSEA,
                state=MatchState.FINISHED,
                home_goals=1,
                away_goals=0,
                status="FT",
            ),
            _season_match(
                f"m-{tag}-other-club",
                league,
                day="2026-05-09",
                home=SPURS,
                away=EVERTON,
                state=MatchState.FINISHED,
                home_goals=2,
                away_goals=2,
                status="FT",
            ),
        ],
    )
    # Same club, same day, a different competition — and a different season of the same one.
    await sync_results(
        session,
        [
            _season_match(
                f"m-{tag}-cup",
                cup,
                day="2026-05-09",
                home=ARSENAL,
                away=CHELSEA,
                state=MatchState.FINISHED,
                home_goals=3,
                away_goals=0,
                status="FT",
            )
        ],
    )
    last_year = _season_match(
        f"m-{tag}-last-year",
        league,
        day="2025-05-09",
        home=ARSENAL,
        away=CHELSEA,
        state=MatchState.FINISHED,
        home_goals=4,
        away_goals=0,
        status="FT",
    )
    await sync_results(session, [last_year.model_copy(update={"season": SAMPLE_SEASON - 1})])
    arsenal = await _team_id(session, ARSENAL[0])

    season = await team_season_matches(session, arsenal, league.slug, SAMPLE_SEASON)

    assert season is not None
    assert [match.match_id for match in season.matches] == [
        str(
            (
                await session.execute(
                    select(Match.id).where(Match.provider_match_id == f"m-{tag}-league")
                )
            ).scalar_one()
        )
    ]


@pytest_db
@pytest.mark.asyncio
async def test_a_club_with_nothing_stored_is_an_empty_season_not_a_missing_one(
    session: AsyncSession,
) -> None:
    """A division ingested for the first time genuinely has this shape."""
    tag = uuid.uuid4().hex[:8]
    epl = _epl(tag)
    await sync_results(
        session,
        [
            _season_match(
                f"m-{tag}",
                epl,
                day="2026-05-09",
                home=ARSENAL,
                away=CHELSEA,
                state=MatchState.SCHEDULED,
            )
        ],
    )
    arsenal = await _team_id(session, ARSENAL[0])

    empty = await team_season_matches(session, arsenal, epl.slug, SAMPLE_SEASON + 5)

    assert empty is not None
    assert empty.matches == []
    assert empty.team == "Arsenal FC"


@pytest_db
@pytest.mark.asyncio
async def test_a_club_we_do_not_hold_is_not_a_season_at_all(session: AsyncSession) -> None:
    assert await team_season_matches(session, uuid.uuid4(), "england-premier-league", 2026) is None


# ── Results by football week (Batch 274) ───────────────────────────────────────
#
# Season 2059 and fixed ids, so nothing here can meet another module's rows: the read is
# narrowed to these two competitions, and the session rolls back. 1 July 2059 is a Tuesday,
# so the week of Monday 30 June 2059 belongs to 2059/60; 13 September 2059 is a Saturday in
# British Summer Time; Saturday 3 January 2060 names the week across the new year.

WEEK_LEAGUE = CompetitionKey(slug="b274-week-league", name="Scotland - Week League")
WEEK_CUP = CompetitionKey(slug="b274-week-cup", name="Scotland - Week Cup")


async def _week_clubs(session: AsyncSession) -> tuple[uuid.UUID, uuid.UUID]:
    home = Team(
        provider_team_id="b274-home",
        name="Week Rovers",
        normalised_name="week rovers",
        competition_id=WEEK_LEAGUE.slug,
    )
    away = Team(
        provider_team_id="b274-away",
        name="Week Athletic",
        normalised_name="week athletic",
        competition_id=WEEK_LEAGUE.slug,
    )
    session.add_all([home, away])
    await session.flush()
    return home.id, away.id


async def _week_matches(
    session: AsyncSession,
    kickoffs: Sequence[datetime],
    *,
    competition: CompetitionKey = WEEK_LEAGUE,
    finished: bool = True,
    goals: tuple[int | None, int | None] = (2, 1),
    tag: str = "m",
) -> None:
    """Finished matches at naive-UTC kick-offs, the way the store keeps them."""
    found = await session.execute(select(Team.id).where(Team.provider_team_id == "b274-home"))
    home = found.scalar_one_or_none()
    if home is None:
        home, away = await _week_clubs(session)
    else:
        away = (
            await session.execute(select(Team.id).where(Team.provider_team_id == "b274-away"))
        ).scalar_one()
    session.add_all(
        [
            Match(
                provider_match_id=f"b274-{competition.slug}-{tag}-{index}",
                competition_id=competition.slug,
                competition=competition.name,
                season=2059,
                kickoff_utc=kickoff,
                home_team_id=home,
                away_team_id=away,
                home_goals=goals[0],
                away_goals=goals[1],
                finished=finished,
                state="finished",
            )
            for index, kickoff in enumerate(kickoffs)
        ]
    )
    await session.flush()


async def _week(session: AsyncSession, **kwargs: Any) -> Any:
    kwargs.setdefault("season", None)
    kwargs.setdefault("week", None)
    kwargs.setdefault("max_rows", 100)
    return await results_by_week(session, [WEEK_LEAGUE, WEEK_CUP], **kwargs)


@pytest_db
@pytest.mark.asyncio
async def test_a_results_week_runs_monday_to_sunday_on_the_london_clock(
    session: AsyncSession,
) -> None:
    """Both edges of a summer-time week, each an hour from the UTC date line.

    Monday 00:30 in London is still Sunday in UTC, and Sunday 23:30 in London is 22:30 UTC.
    Read with one time-zone conversion, or with the UTC date, each lands in the wrong week.
    """
    await _week_matches(
        session,
        [
            datetime(2059, 9, 7, 22, 30),  # Sunday 7 Sep 23:30 London: the week before
            datetime(2059, 9, 7, 23, 30),  # Monday 8 Sep 00:30 London: this week
            datetime(2059, 9, 13, 14, 0),  # Saturday 13 Sep 15:00
            datetime(2059, 9, 14, 22, 30),  # Sunday 14 Sep 23:30 London: still this week
            datetime(2059, 9, 14, 23, 30),  # Monday 15 Sep 00:30 London: the week after
        ],
    )

    week = await _week(session, week=date(2059, 9, 13))

    assert week.week.saturday == date(2059, 9, 13)
    assert (week.week.starts_on, week.week.ends_on) == (date(2059, 9, 8), date(2059, 9, 14))
    assert week.week.matches == 3
    assert [entry.kickoff_utc.replace(tzinfo=None) for entry in week.results] == [
        datetime(2059, 9, 14, 22, 30),
        datetime(2059, 9, 13, 14, 0),
        datetime(2059, 9, 7, 23, 30),
    ]
    assert [(each.saturday, each.matches) for each in week.weeks] == [
        (date(2059, 9, 6), 1),
        (date(2059, 9, 13), 3),
        (date(2059, 9, 20), 1),
    ]


@pytest_db
@pytest.mark.asyncio
async def test_a_results_week_is_not_the_leagues_wednesday_to_tuesday_week(
    session: AsyncSession,
) -> None:
    """Monday and Tuesday belong to the Saturday after them, Wednesday too.

    The scoring week would file Monday 8 and Tuesday 9 September under Saturday the 6th.
    """
    await _week_matches(
        session,
        [
            datetime(2059, 9, 8, 18, 45),  # Monday
            datetime(2059, 9, 9, 18, 45),  # Tuesday
            datetime(2059, 9, 10, 18, 45),  # Wednesday
            datetime(2059, 9, 6, 14, 0),  # Saturday the 6th
        ],
    )

    week = await _week(session, week=date(2059, 9, 9))

    assert week.week.saturday == date(2059, 9, 13)
    assert week.week.matches == 3
    assert [(each.saturday, each.matches) for each in week.weeks] == [
        (date(2059, 9, 6), 1),
        (date(2059, 9, 13), 3),
    ]


@pytest_db
@pytest.mark.asyncio
async def test_a_week_belongs_to_the_season_its_saturday_is_in(session: AsyncSession) -> None:
    """Monday 30 June 2059 is in 2058/59 by its date, but its Saturday is 5 July."""
    await _week_matches(
        session,
        [
            datetime(2059, 6, 28, 14, 0),  # Saturday 28 June: 2058/59's last week
            datetime(2059, 6, 30, 18, 45),  # Monday 30 June: 2059/60's first week
            datetime(2060, 6, 26, 14, 0),  # Saturday 26 June 2060: 2059/60's last week
            datetime(2060, 6, 29, 18, 45),  # Tuesday 29 June 2060: 2060/61's first week
        ],
    )

    this = await _week(session, season=2059)
    before = await _week(session, season=2058)
    after = await _week(session, season=2060)

    assert (this.season, this.season_label) == (2059, "2059/60")
    assert [each.saturday for each in this.weeks] == [date(2059, 7, 5), date(2060, 6, 26)]
    assert [each.saturday for each in before.weeks] == [date(2059, 6, 28)]
    assert [each.saturday for each in after.weeks] == [date(2060, 7, 3)]
    first = await _week(session, week=date(2059, 6, 30))
    assert (first.season, first.week.saturday, first.week.matches) == (2059, date(2059, 7, 5), 1)


@pytest_db
@pytest.mark.asyncio
async def test_the_week_across_the_new_year_is_one_week_of_its_season(
    session: AsyncSession,
) -> None:
    await _week_matches(
        session,
        [
            datetime(2059, 12, 27, 15, 0),  # Saturday 27 December
            datetime(2059, 12, 31, 19, 45),  # Wednesday 31 December
            datetime(2060, 1, 2, 15, 0),  # Friday 2 January
            datetime(2060, 1, 3, 15, 0),  # Saturday 3 January
        ],
    )

    week = await _week(session, week=date(2060, 1, 1))

    assert week.season == 2059
    assert (week.week.saturday, week.week.matches) == (date(2060, 1, 3), 3)
    assert (week.week.starts_on, week.week.ends_on) == (date(2059, 12, 29), date(2060, 1, 4))
    assert [each.saturday for each in week.weeks] == [date(2059, 12, 27), date(2060, 1, 3)]
    assert week.previous_week == date(2059, 12, 27)


@pytest_db
@pytest.mark.asyncio
async def test_with_nothing_asked_the_read_opens_on_the_newest_week_with_results(
    session: AsyncSession,
) -> None:
    await _week_matches(
        session,
        [
            datetime(2059, 9, 6, 14, 0),
            datetime(2059, 9, 13, 14, 0),
            datetime(2059, 10, 4, 14, 0),
        ],
    )

    newest = await _week(session)
    in_season = await _week(session, season=2059)

    for answer in (newest, in_season):
        assert answer.season == 2059
        assert answer.week.saturday == date(2059, 10, 4)
        assert answer.previous_week == date(2059, 9, 13)
        assert answer.next_week is None
        assert len(answer.results) == 1


@pytest_db
@pytest.mark.asyncio
async def test_on_1_july_the_read_opens_on_the_end_of_the_season_just_gone(
    session: AsyncSession,
) -> None:
    """Before a ball is kicked in the new season, the newest results are last season's."""
    await _week_matches(session, [datetime(2060, 5, 22, 14, 0)])

    opened = await _week(session)

    assert (opened.season, opened.week.saturday) == (2059, date(2060, 5, 22))


@pytest_db
@pytest.mark.asyncio
async def test_an_empty_week_is_answered_with_where_the_results_are(
    session: AsyncSession,
) -> None:
    await _week_matches(
        session,
        [
            datetime(2059, 8, 30, 14, 0),
            datetime(2059, 9, 6, 14, 0),
            datetime(2059, 10, 4, 14, 0),
            datetime(2059, 10, 11, 14, 0),
        ],
    )

    gap = await _week(session, week=date(2059, 9, 20))

    assert (gap.week.saturday, gap.week.matches) == (date(2059, 9, 20), 0)
    assert gap.results == []
    assert (gap.previous_week, gap.next_week) == (date(2059, 9, 6), date(2059, 10, 4))
    assert [each.saturday for each in gap.weeks] == [
        date(2059, 8, 30),
        date(2059, 9, 6),
        date(2059, 10, 4),
        date(2059, 10, 11),
    ]
    assert gap.truncated is False


@pytest_db
@pytest.mark.asyncio
async def test_the_arrows_stop_at_the_seasons_edges(session: AsyncSession) -> None:
    """The week before a season's first is last season's, so ‹ has nowhere to go."""
    await _week_matches(
        session,
        [
            datetime(2059, 6, 28, 14, 0),  # 2058/59
            datetime(2059, 7, 12, 14, 0),
            datetime(2060, 7, 3, 14, 0),  # 2060/61
        ],
    )

    first = await _week(session, week=date(2059, 7, 12))

    assert (first.previous_week, first.next_week) == (None, None)
    assert [each.saturday for each in first.weeks] == [date(2059, 7, 12)]


@pytest_db
@pytest.mark.asyncio
async def test_a_season_with_no_results_has_no_week_to_open_on(session: AsyncSession) -> None:
    await _week_matches(session, [datetime(2059, 9, 6, 14, 0)])

    empty = await _week(session, season=2063)

    assert (empty.season, empty.season_label) == (2063, "2063/64")
    assert (empty.week, empty.weeks, empty.results) == (None, [], [])
    assert (empty.previous_week, empty.next_week) == (None, None)


@pytest_db
@pytest.mark.asyncio
async def test_a_results_week_counts_only_finished_scored_matches_in_its_pool(
    session: AsyncSession,
) -> None:
    saturday = datetime(2059, 9, 13, 14, 0)
    await _week_matches(session, [saturday], tag="played")
    await _week_matches(session, [saturday], competition=WEEK_CUP, tag="cup")
    await _week_matches(session, [saturday], finished=False, tag="live")
    await _week_matches(session, [saturday], goals=(None, None), tag="noscore")
    outside = CompetitionKey(slug="b274-not-asked", name="Scotland - Not Asked")
    await _week_matches(session, [saturday], competition=outside, tag="outside")

    week = await _week(session, week=date(2059, 9, 13))

    assert week.week.matches == 2
    assert sorted(entry.competition_id for entry in week.results) == [
        WEEK_CUP.slug,
        WEEK_LEAGUE.slug,
    ]
    first = next(entry for entry in week.results if entry.competition_id == WEEK_LEAGUE.slug)
    assert (first.home, first.away, first.home_goals, first.away_goals) == (
        "Week Rovers",
        "Week Athletic",
        2,
        1,
    )
    assert first.competition == WEEK_LEAGUE.name


@pytest_db
@pytest.mark.asyncio
async def test_a_week_past_the_backstop_is_cut_newest_first_and_says_so(
    session: AsyncSession,
) -> None:
    await _week_matches(
        session,
        [datetime(2059, 9, 12, 19, 45), datetime(2059, 9, 13, 14, 0), datetime(2059, 9, 14, 14, 0)],
    )

    cut = await _week(session, week=date(2059, 9, 13), max_rows=2)
    whole = await _week(session, week=date(2059, 9, 13), max_rows=3)

    assert cut.truncated is True
    assert [entry.kickoff_utc.day for entry in cut.results] == [14, 13]
    assert cut.week.matches == 3
    assert whole.truncated is False
    assert len(whole.results) == 3


@pytest_db
@pytest.mark.asyncio
async def test_a_week_from_another_season_is_refused_by_the_read(session: AsyncSession) -> None:
    with pytest.raises(ValueError):
        await _week(session, season=2058, week=date(2059, 9, 13))


@pytest_db
@pytest.mark.asyncio
async def test_a_results_week_with_no_pool_is_empty(session: AsyncSession) -> None:
    week = await results_by_week(session, [], season=2059, week=date(2059, 9, 13), max_rows=10)

    assert (week.week.saturday, week.week.matches) == (date(2059, 9, 13), 0)
    assert (week.weeks, week.results) == ([], [])
