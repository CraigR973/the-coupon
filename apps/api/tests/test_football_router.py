"""The football-data endpoints (Batch 16, untied from a league in Batch 51).

``GET /football/tables`` and ``/football/results`` — the "own section" half of Batch 16,
the inline half being ``GameweekSlateResponse.fixtures[].context``. Batch 110 adds
``GET /football/teams/{team_id}/season``, the club's-whole-season read behind Batch 111's
team page.

Three things are worth an HTTP-level test rather than a service one. First, the **scope**:
these read the whole shared fixture pool, not the competitions the caller's own league
plays, which is the change Batch 51 made and the one a future refactor could silently
undo. Second, the gating: authentication still applies, membership no longer does — a
league table is public information, and with the competition selection out of the picture
there is no league configuration left to protect. Third, and most important, that
**neither endpoint can reach a provider** — against a hundred-requests-a-day allowance,
one member refreshing a screen that fetched upstream would exhaust the day before lunch,
so that is a property to pin rather than to remember.

Postgres-backed, and it commits: the endpoints open their own session, so rows only this
test's session could see would not exist as far as the app is concerned. Every seed is
keyed on a per-run tag, so repeated runs against one scratch database cannot collide —
and because the pool is shared, every assertion narrows to this run's own competitions
rather than to the length of the whole response.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth import create_access_token, hash_pin
from src.config import settings
from src.database import AsyncSessionLocal
from src.main import app
from src.models.fixture import Fixture
from src.models.league import League
from src.models.league_membership import LeagueMembership
from src.models.match import Match
from src.models.profile import Profile, UserRole
from src.models.standing import Standing
from src.models.team import Team, TeamAlias
from src.routers import football as football_router
from src.services.fake_football import SAMPLE_EPL, SAMPLE_SEASON, SAMPLE_SL2, FakeFootballData
from src.services.football_data import sync_competition
from src.services.football_provider import CompetitionKey

pytestmark = pytest.mark.skipif(
    not os.environ.get("DATABASE_URL"), reason="DATABASE_URL not set — Postgres-backed test"
)

EPL_NAME = f"England - {SAMPLE_EPL}"
SL2_NAME = f"Scotland - {SAMPLE_SL2}"

TABLES_URL = "/api/v1/football/tables"
RESULTS_URL = "/api/v1/football/results"
WEEK_URL = "/api/v1/football/results/week"


def season_url(team_id: object, competition: str, season: int = SAMPLE_SEASON) -> str:
    return f"/api/v1/football/teams/{team_id}/season?competition={competition}&season={season}"


@pytest_asyncio.fixture
async def client() -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


class Seed:
    """Two ingested competitions in the pool, and a league whose card covers only one."""

    def __init__(
        self,
        league: League,
        member: Profile,
        outsider: Profile,
        played: CompetitionKey,
        unplayed: CompetitionKey,
    ) -> None:
        self.league = league
        self.member = member
        self.outsider = outsider
        self.played = played
        self.unplayed = unplayed

    @property
    def competitions(self) -> tuple[CompetitionKey, CompetitionKey]:
        return (self.played, self.unplayed)

    @property
    def slugs(self) -> set[str]:
        return {competition.slug for competition in self.competitions}

    def auth(self, player: Profile) -> dict[str, str]:
        return {"Authorization": f"Bearer {create_access_token(player.id, player.role)}"}

    def ours(self, entries: list[dict[str, object]]) -> list[dict[str, object]]:
        """Only the rows this run seeded — the pool is shared with every other test."""
        return [entry for entry in entries if entry["competition_id"] in self.slugs]


@pytest_asyncio.fixture
async def seed() -> AsyncIterator[Seed]:
    """A league playing one of two pooled competitions. Committed, then removed afterwards."""
    tag = uuid.uuid4().hex[:8]
    played = CompetitionKey(slug=f"england-premier-league-{tag}", name=EPL_NAME)
    unplayed = CompetitionKey(slug=f"scotland-league-two-{tag}", name=SL2_NAME)
    async with AsyncSessionLocal() as session:
        member = Profile(
            display_name=f"member-{tag}", pin_hash=hash_pin("1234"), role=UserRole.player
        )
        outsider = Profile(
            display_name=f"outsider-{tag}", pin_hash=hash_pin("1234"), role=UserRole.player
        )
        session.add_all([member, outsider])
        await session.flush()
        league = League(
            slug=f"football-{tag}",
            name=f"Football {tag}",
            created_by=member.id,
            # One division, explicitly chosen. Before Batch 51 that selection was also
            # the screen's scope; the point of these tests is that it no longer is.
            competitions=[{"slug": played.slug, "name": played.name}],
        )
        session.add(league)
        await session.flush()
        session.add(LeagueMembership(league_id=league.id, player_id=member.id))
        # The pool is what the untied read walks, and it is fixtures that make a
        # competition part of it. The club spellings are the odds provider's ("Arsenal",
        # not "Arsenal FC"), so reconciliation is doing real work here as in production.
        session.add_all(
            [
                Fixture(
                    provider_event_id=f"ev-epl-{tag}",
                    home="Arsenal",
                    away="Chelsea",
                    kickoff_utc=datetime(2026, 8, 29, 14, 0),
                    competition=played.name,
                    competition_id=played.slug,
                ),
                Fixture(
                    provider_event_id=f"ev-sl2-{tag}",
                    home="Forfar Athletic",
                    away="Brechin City",
                    kickoff_utc=datetime(2026, 8, 29, 14, 0),
                    competition=unplayed.name,
                    competition_id=unplayed.slug,
                ),
            ]
        )
        provider = FakeFootballData.with_sample_data()
        for competition in (played, unplayed):
            await sync_competition(session, provider, competition, SAMPLE_SEASON)
        await session.commit()
        for row in (member, outsider, league):
            await session.refresh(row)

    try:
        yield Seed(league, member, outsider, played, unplayed)
    finally:
        async with AsyncSessionLocal() as session:
            await _tear_down(session, league, [played, unplayed], [member, outsider])
            await session.commit()


async def _tear_down(
    session: AsyncSession,
    league: League,
    competitions: list[CompetitionKey],
    players: list[Profile],
) -> None:
    """Committed rows have to be removed by hand — nothing else in the suite owns them.

    The fixtures matter as much as the rest now: a leaked one would leave a competition in
    the shared pool for every later run to read.
    """
    slugs = [competition.slug for competition in competitions]
    await session.execute(delete(Match).where(Match.competition_id.in_(slugs)))
    await session.execute(delete(Standing).where(Standing.competition_id.in_(slugs)))
    await session.execute(delete(TeamAlias).where(TeamAlias.competition_id.in_(slugs)))
    await session.execute(delete(Team).where(Team.competition_id.in_(slugs)))
    await session.execute(delete(Fixture).where(Fixture.competition_id.in_(slugs)))
    await session.execute(delete(LeagueMembership).where(LeagueMembership.league_id == league.id))
    await session.execute(delete(League).where(League.id == league.id))
    await session.execute(delete(Profile).where(Profile.id.in_([player.id for player in players])))


# ── Scope: the pool, not the caller's card ─────────────────────────────────────


@pytest.mark.asyncio
async def test_the_tables_cover_the_pool_not_the_leagues_own_division(
    client: AsyncClient, seed: Seed
) -> None:
    """The whole point of Batch 51: one division on the card, both in the tables."""
    response = await client.get(
        TABLES_URL, params={"season": SAMPLE_SEASON}, headers=seed.auth(seed.member)
    )

    assert response.status_code == 200
    assert {table["competition_id"] for table in seed.ours(response.json())} == seed.slugs


async def _kicks_off(competition: CompetitionKey, days_from_now: int) -> None:
    """Move a seeded competition's only fixture, so it sits inside or outside the lookback."""
    moment = datetime.now(UTC).replace(tzinfo=None) + timedelta(days=days_from_now)
    async with AsyncSessionLocal() as session:
        await session.execute(
            update(Fixture)
            .where(Fixture.competition_id == competition.slug)
            .values(kickoff_utc=moment)
        )
        await session.commit()


def _is_current(monkeypatch: pytest.MonkeyPatch, season: int) -> None:
    """Make the sample season both the one served by default and the one the calendar is in."""
    monkeypatch.setattr(settings, "football_season", season)
    monkeypatch.setattr(football_router, "current_season", lambda: season)


async def _served(client: AsyncClient, seed: Seed, **params: object) -> set[object]:
    response = await client.get(TABLES_URL, params=params, headers=seed.auth(seed.member))
    assert response.status_code == 200
    return {table["competition_id"] for table in seed.ours(response.json())}


@pytest.mark.asyncio
async def test_a_competition_that_has_left_every_card_is_not_served_as_current(
    client: AsyncClient, seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Batch 305 (SX289-05): eight competitions left every card in October and went on
    being served with their October tables. The current season now lists only what the sync
    keeps fresh: a competition with a fixture on a card within its lookback."""
    _is_current(monkeypatch, SAMPLE_SEASON)
    await _kicks_off(seed.played, -3)
    await _kicks_off(seed.unplayed, -(settings.football_results_lookback_days + 30))
    assert await _served(client, seed) == {seed.played.slug}
    # Named, the current season is bounded the same way.
    assert await _served(client, seed, season=SAMPLE_SEASON) == {seed.played.slug}


@pytest.mark.asyncio
async def test_upcoming_fixtures_keep_a_competition_current_and_a_past_season_stays_whole(
    client: AsyncClient, seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A competition whose only fixture is still to come is current. A past season asked for
    by name is an archive, so every competition it held is still served."""
    _is_current(monkeypatch, SAMPLE_SEASON)
    await _kicks_off(seed.played, -(settings.football_results_lookback_days + 30))
    await _kicks_off(seed.unplayed, 5)
    assert await _served(client, seed) == {seed.unplayed.slug}
    # The calendar moves on to the next season: the one asked for is now an archive.
    monkeypatch.setattr(football_router, "current_season", lambda: SAMPLE_SEASON + 1)
    assert await _served(client, seed, season=SAMPLE_SEASON) == seed.slugs


@pytest.mark.asyncio
async def test_the_results_cover_the_pool_too(client: AsyncClient, seed: Seed) -> None:
    response = await client.get(RESULTS_URL, params={"limit": 100}, headers=seed.auth(seed.member))

    assert response.status_code == 200
    assert {entry["competition_id"] for entry in seed.ours(response.json())} == seed.slugs


@pytest.mark.asyncio
async def test_a_player_in_no_league_at_all_reads_the_same_pool(
    client: AsyncClient, seed: Seed
) -> None:
    """Membership stopped gating this screen when it stopped being a league's screen."""
    response = await client.get(
        TABLES_URL, params={"season": SAMPLE_SEASON}, headers=seed.auth(seed.outsider)
    )

    assert response.status_code == 200
    assert {table["competition_id"] for table in seed.ours(response.json())} == seed.slugs


# ── Tables ─────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_table_comes_back_in_position_order(client: AsyncClient, seed: Seed) -> None:
    response = await client.get(
        TABLES_URL, params={"season": SAMPLE_SEASON}, headers=seed.auth(seed.member)
    )

    assert response.status_code == 200
    (table,) = (t for t in response.json() if t["competition_id"] == seed.played.slug)
    assert [row["position"] for row in table["rows"]] == [1, 2, 3, 4, 5]
    assert table["rows"][0]["team"] == "Arsenal FC"
    assert table["rows"][0]["goal_difference"] == 84 - 32
    # "as of" — a stored table is only ever as current as the last ingestion run.
    assert datetime.fromisoformat(table["updated_at"])


@pytest.mark.asyncio
async def test_every_row_carries_the_matches_behind_its_form_line(
    client: AsyncClient, seed: Seed
) -> None:
    """Batch 53 — the pips on a table row open, so the endpoint has to serve what is
    behind them. One pip per match, both ways round: a row whose letters outnumbered its
    matches would open onto a panel that answers a different question."""
    response = await client.get(
        TABLES_URL, params={"season": SAMPLE_SEASON}, headers=seed.auth(seed.member)
    )

    assert response.status_code == 200
    (table,) = (t for t in response.json() if t["competition_id"] == seed.played.slug)
    assert all(len(row["recent"]) == len(row["form"]) for row in table["rows"])

    arsenal = next(row for row in table["rows"] if row["team"] == "Arsenal FC")
    newest = arsenal["recent"][0]
    assert (newest["opponent"], newest["home"]) == ("Chelsea FC", False)
    assert (newest["goals_for"], newest["goals_against"], newest["result"]) == (1, 0, "W")


@pytest.mark.asyncio
async def test_a_season_with_nothing_ingested_is_empty_rather_than_an_error(
    client: AsyncClient, seed: Seed
) -> None:
    """A deployment that has not run ingestion yet shows no football, not a 500."""
    response = await client.get(
        TABLES_URL, params={"season": SAMPLE_SEASON + 1}, headers=seed.auth(seed.member)
    )

    assert response.status_code == 200
    assert seed.ours(response.json()) == []


@pytest.mark.asyncio
async def test_an_anonymous_caller_is_refused(client: AsyncClient, seed: Seed) -> None:
    # 401 since Batch 61 raised the pins to fastapi==0.141.1. `HTTPBearer` answered a
    # missing Authorization header with 403 on fastapi==0.111.0 and answers 401 now,
    # which is the correct code: RFC 7235 reserves 403 for a caller who *is*
    # authenticated and still forbidden. This asserts what `requirements.txt` ships,
    # which is what production runs — written against the wrong version it failed every
    # CI run from Batch 16 (2026-08-06) to 2026-08-15 while passing locally, which is
    # why scripts/ci-local.sh installs the pins rather than borrowing a venv.
    assert (await client.get(TABLES_URL)).status_code == 401
    assert (await client.get(RESULTS_URL)).status_code == 401


@pytest.mark.asyncio
async def test_the_old_league_scoped_routes_are_gone(client: AsyncClient, seed: Seed) -> None:
    """Removed rather than left redirecting: two addresses for one screen is one too many."""
    stale = f"/api/v1/leagues/{seed.league.slug}/football/tables"

    assert (await client.get(stale, headers=seed.auth(seed.member))).status_code == 404


# ── Results ────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_results_come_back_newest_first(client: AsyncClient, seed: Seed) -> None:
    response = await client.get(RESULTS_URL, params={"days": 14}, headers=seed.auth(seed.member))

    assert response.status_code == 200
    results = response.json()
    assert [entry["kickoff_utc"] for entry in results] == sorted(
        (entry["kickoff_utc"] for entry in results), reverse=True
    )
    ours = seed.ours(results)
    assert len(ours) == 14  # eight canned Premier League results, six Scottish
    assert ours[0]["kickoff_utc"].startswith("2026-05-02")


@pytest.mark.asyncio
async def test_a_day_of_results_means_every_competition_that_played(
    client: AsyncClient, seed: Seed
) -> None:
    """Batch 71 — the defect the owner reported, at the endpoint.

    The old flat row cap took the newest twenty matches across the whole pool, and the
    screen groups by day and then by competition, so most divisions fell off the end of a
    busy day. Production on 2026-08-23 held 145 finished matches on 2026-08-22 across 17
    competitions, and the newest twenty covered six.

    A day now means *the whole day*: every competition that played on it is present.
    """
    response = await client.get(RESULTS_URL, params={"days": 1}, headers=seed.auth(seed.member))

    assert response.status_code == 200
    ours = seed.ours(response.json())
    newest_day = ours[0]["kickoff_utc"][:10]
    assert {entry["kickoff_utc"][:10] for entry in ours} == {newest_day}
    # Both canned competitions played that day, and both are here — which is exactly what
    # a cap of one or two rows would have hidden.
    assert len({entry["competition_id"] for entry in ours}) == 2


@pytest.mark.asyncio
async def test_the_day_window_is_capped_by_the_endpoint(client: AsyncClient, seed: Seed) -> None:
    """Bounded at the signature so no caller can ask for the whole match table."""
    response = await client.get(RESULTS_URL, params={"days": 500}, headers=seed.auth(seed.member))

    assert response.status_code == 422


# ── The property the whole design rests on ─────────────────────────────────────


@pytest.mark.asyncio
async def test_neither_endpoint_can_reach_a_provider(
    client: AsyncClient, seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The read path is database-only, and has to stay that way.

    API-Football allows a hundred requests a *day*. A screen that fetched upstream would
    be exhausted by one member pulling to refresh — the mistake the odds side had to build
    a whole cache to undo. Booby-trapping the shared session turns "we remembered not to"
    into something that fails loudly the moment someone wires a provider in here.

    Untying the screen raised the stakes rather than lowering them: the read now spans
    every competition in the pool, so an upstream call here would multiply by all of them.
    """
    from src.services import football_session as session_module

    async def forbidden() -> None:
        raise AssertionError("the football read path must never acquire a provider")

    monkeypatch.setattr(session_module.football_session, "acquire", forbidden)

    tables = await client.get(TABLES_URL, headers=seed.auth(seed.member))
    results = await client.get(RESULTS_URL, headers=seed.auth(seed.member))
    season = await client.get(
        season_url(await _arsenal_id(seed), seed.played.slug), headers=seed.auth(seed.member)
    )

    assert tables.status_code == 200
    assert results.status_code == 200
    assert season.status_code == 200


# ── One club's whole season (Batch 110) ────────────────────────────────────────


async def _arsenal_id(seed: Seed) -> uuid.UUID:
    """The stored club, by the id the route is addressed with rather than by name."""
    async with AsyncSessionLocal() as session:
        found = await session.execute(
            select(Team.id).where(
                Team.competition_id == seed.played.slug, Team.name == "Arsenal FC"
            )
        )
        return found.scalar_one()


@pytest.mark.asyncio
async def test_a_teams_season_comes_back_whole_and_in_order(
    client: AsyncClient, seed: Seed
) -> None:
    response = await client.get(
        season_url(await _arsenal_id(seed), seed.played.slug), headers=seed.auth(seed.member)
    )

    assert response.status_code == 200
    body = response.json()
    assert body["team"] == "Arsenal FC"
    assert body["competition_id"] == seed.played.slug
    assert body["season"] == SAMPLE_SEASON
    kickoffs = [match["kickoff_utc"] for match in body["matches"]]
    assert kickoffs == sorted(kickoffs)
    # The results and the fixtures after them — the whole reason this route exists.
    assert {match["state"] for match in body["matches"]} == {
        "finished",
        "scheduled",
        "postponed",
    }


@pytest.mark.asyncio
async def test_an_unplayed_fixture_is_served_with_a_null_score(
    client: AsyncClient, seed: Seed
) -> None:
    """A `null` score and a `0` are different answers, and only one of them is honest."""
    response = await client.get(
        season_url(await _arsenal_id(seed), seed.played.slug), headers=seed.auth(seed.member)
    )

    upcoming = [m for m in response.json()["matches"] if m["state"] != "finished"]
    assert upcoming
    for match in upcoming:
        assert match["goals_for"] is None
        assert match["goals_against"] is None
        assert match["result"] is None


@pytest.mark.asyncio
async def test_a_season_is_scoped_to_the_competition_it_names(
    client: AsyncClient, seed: Seed
) -> None:
    """The club is in one of the two pooled competitions; the other must answer empty."""
    arsenal = await _arsenal_id(seed)

    own = await client.get(season_url(arsenal, seed.played.slug), headers=seed.auth(seed.member))
    other = await client.get(
        season_url(arsenal, seed.unplayed.slug), headers=seed.auth(seed.member)
    )

    assert own.json()["matches"]
    assert other.status_code == 200
    assert other.json()["matches"] == []


@pytest.mark.asyncio
async def test_a_season_we_have_not_ingested_is_empty_rather_than_an_error(
    client: AsyncClient, seed: Seed
) -> None:
    response = await client.get(
        season_url(await _arsenal_id(seed), seed.played.slug, season=SAMPLE_SEASON + 5),
        headers=seed.auth(seed.member),
    )

    assert response.status_code == 200
    assert response.json()["matches"] == []


@pytest.mark.asyncio
async def test_a_club_we_do_not_hold_is_a_404(client: AsyncClient, seed: Seed) -> None:
    response = await client.get(
        season_url(uuid.uuid4(), seed.played.slug), headers=seed.auth(seed.member)
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_a_team_id_that_is_not_an_id_is_refused_rather_than_guessed_at(
    client: AsyncClient, seed: Seed
) -> None:
    """Addressed by id precisely so a name can never be resolved fuzzily here."""
    response = await client.get(
        "/api/v1/football/teams/Arsenal/season?competition=x", headers=seed.auth(seed.member)
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_a_season_needs_a_competition(client: AsyncClient, seed: Seed) -> None:
    """A club plays a league and a cup in one year; neither is inferable from the club."""
    response = await client.get(
        f"/api/v1/football/teams/{await _arsenal_id(seed)}/season",
        headers=seed.auth(seed.member),
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_an_anonymous_caller_gets_no_season(client: AsyncClient, seed: Seed) -> None:
    response = await client.get(season_url(await _arsenal_id(seed), seed.played.slug))

    assert response.status_code in (401, 403)


# ── Results by football week (Batch 274) ───────────────────────────────────────
#
# Committed, like everything in this module, so the rows sit in a season nothing else
# reads (2062/63) under fixed ids, and are removed afterwards. Saturdays 2, 9 and 16
# September 2062; the 9th's week is left empty on purpose.

WEEK_COMPETITIONS = (
    CompetitionKey(slug="b274-http-league", name="Scotland - Week League"),
    CompetitionKey(slug="b274-http-cup", name="Scotland - Week Cup"),
)


class WeekSeed:
    def __init__(self, reader: Profile) -> None:
        self.reader = reader

    def auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {create_access_token(self.reader.id, self.reader.role)}"}


@pytest_asyncio.fixture
async def week_seed() -> AsyncIterator[WeekSeed]:
    league, cup = WEEK_COMPETITIONS
    slugs = [competition.slug for competition in WEEK_COMPETITIONS]
    async with AsyncSessionLocal() as session:
        reader = Profile(
            display_name="b274-reader", pin_hash=hash_pin("1234"), role=UserRole.player
        )
        home = Team(
            provider_team_id="b274-http-home",
            name="Week Rovers",
            normalised_name="week rovers",
            competition_id=league.slug,
        )
        away = Team(
            provider_team_id="b274-http-away",
            name="Week Athletic",
            normalised_name="week athletic",
            competition_id=league.slug,
        )
        session.add_all([reader, home, away])
        await session.flush()
        session.add_all(
            [
                Fixture(
                    provider_event_id=f"b274-http-{competition.slug}",
                    home="Week Rovers",
                    away="Week Athletic",
                    kickoff_utc=datetime(2062, 9, 23, 14, 0),
                    competition=competition.name,
                    competition_id=competition.slug,
                )
                for competition in WEEK_COMPETITIONS
            ]
        )
        played = [
            (league, datetime(2062, 9, 2, 14, 0), 1, 0),
            (league, datetime(2062, 9, 12, 18, 45), 3, 3),  # Tuesday
            (cup, datetime(2062, 9, 16, 14, 0), 0, 2),
            (league, datetime(2062, 9, 17, 22, 30), 1, 1),  # Sunday 23:30 in London
        ]
        session.add_all(
            [
                Match(
                    provider_match_id=f"b274-http-{index}",
                    competition_id=competition.slug,
                    competition=competition.name,
                    season=2062,
                    kickoff_utc=kickoff,
                    home_team_id=home.id,
                    away_team_id=away.id,
                    home_goals=home_goals,
                    away_goals=away_goals,
                    finished=True,
                    state="finished",
                )
                for index, (competition, kickoff, home_goals, away_goals) in enumerate(played)
            ]
        )
        await session.commit()
        await session.refresh(reader)

    try:
        yield WeekSeed(reader)
    finally:
        async with AsyncSessionLocal() as session:
            await session.execute(delete(Match).where(Match.competition_id.in_(slugs)))
            await session.execute(delete(Team).where(Team.competition_id.in_(slugs)))
            await session.execute(delete(Fixture).where(Fixture.competition_id.in_(slugs)))
            await session.execute(delete(Profile).where(Profile.id == reader.id))
            await session.commit()


@pytest.mark.asyncio
async def test_the_weekly_read_opens_on_the_newest_week_in_the_pool(
    client: AsyncClient, week_seed: WeekSeed, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The shape Batch 275's screen is built on, pinned field by field."""
    monkeypatch.setattr(settings, "football_season", None)

    response = await client.get(WEEK_URL, headers=week_seed.auth())

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "season",
        "season_label",
        "week",
        "previous_week",
        "next_week",
        "weeks",
        "results",
        "truncated",
    }
    assert (body["season"], body["season_label"]) == (2062, "2062/63")
    assert body["week"] == {
        "saturday": "2062-09-16",
        "starts_on": "2062-09-11",
        "ends_on": "2062-09-17",
        "matches": 3,
    }
    assert (body["previous_week"], body["next_week"]) == ("2062-09-02", None)
    assert [(week["saturday"], week["matches"]) for week in body["weeks"]] == [
        ("2062-09-02", 1),
        ("2062-09-16", 3),
    ]
    assert body["truncated"] is False
    newest = body["results"][0]
    assert set(newest) == {
        "match_id",
        "competition_id",
        "competition",
        "kickoff_utc",
        "home",
        "away",
        "home_goals",
        "away_goals",
    }
    assert newest["kickoff_utc"].startswith("2062-09-17T22:30:00")
    assert [entry["competition_id"] for entry in body["results"]] == [
        "b274-http-league",
        "b274-http-cup",
        "b274-http-league",
    ]


@pytest.mark.asyncio
async def test_any_day_asked_for_answers_the_week_named_by_its_saturday(
    client: AsyncClient, week_seed: WeekSeed
) -> None:
    for day in ("2062-09-11", "2062-09-13", "2062-09-17"):
        response = await client.get(WEEK_URL, params={"week": day}, headers=week_seed.auth())

        assert response.status_code == 200
        assert response.json()["week"]["saturday"] == "2062-09-16"
        assert len(response.json()["results"]) == 3


@pytest.mark.asyncio
async def test_an_empty_week_asked_for_is_answered_not_refused(
    client: AsyncClient, week_seed: WeekSeed
) -> None:
    response = await client.get(
        WEEK_URL, params={"season": 2062, "week": "2062-09-09"}, headers=week_seed.auth()
    )

    assert response.status_code == 200
    body = response.json()
    assert body["week"] == {
        "saturday": "2062-09-09",
        "starts_on": "2062-09-04",
        "ends_on": "2062-09-10",
        "matches": 0,
    }
    assert body["results"] == []
    assert (body["previous_week"], body["next_week"]) == ("2062-09-02", "2062-09-16")


@pytest.mark.asyncio
async def test_a_season_alone_opens_on_its_newest_week_and_an_empty_one_on_none(
    client: AsyncClient, week_seed: WeekSeed
) -> None:
    held = await client.get(WEEK_URL, params={"season": 2062}, headers=week_seed.auth())
    empty = await client.get(WEEK_URL, params={"season": 2064}, headers=week_seed.auth())

    assert held.json()["week"]["saturday"] == "2062-09-16"
    assert empty.status_code == 200
    assert (empty.json()["season_label"], empty.json()["week"]) == ("2064/65", None)
    assert empty.json()["weeks"] == []


@pytest.mark.asyncio
async def test_a_week_and_a_season_that_disagree_are_refused(
    client: AsyncClient, week_seed: WeekSeed
) -> None:
    response = await client.get(
        WEEK_URL, params={"season": 2061, "week": "2062-09-16"}, headers=week_seed.auth()
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "The week of Saturday 16 Sep 2062 is not in 2061/62."


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "params",
    [
        {"season": 1899},
        {"season": 3000},
        {"week": "9999-12-31"},
        {"week": "1899-12-31"},
        {"week": "16-09-2062"},
        {"week": "next"},
    ],
)
async def test_a_season_or_week_out_of_reach_is_refused(
    client: AsyncClient, week_seed: WeekSeed, params: dict[str, object]
) -> None:
    response = await client.get(WEEK_URL, params=params, headers=week_seed.auth())

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_an_anonymous_caller_gets_no_week(client: AsyncClient, week_seed: WeekSeed) -> None:
    assert (await client.get(WEEK_URL)).status_code == 401


@pytest.mark.asyncio
async def test_the_weekly_read_never_reaches_a_provider(
    client: AsyncClient, week_seed: WeekSeed, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services import football_session as session_module

    async def forbidden() -> None:
        raise AssertionError("the football read path must never acquire a provider")

    monkeypatch.setattr(session_module.football_session, "acquire", forbidden)

    response = await client.get(WEEK_URL, params={"week": "2062-09-16"}, headers=week_seed.auth())

    assert response.status_code == 200


@pytest.mark.asyncio
async def test_a_configured_season_narrows_only_a_read_that_names_no_week(
    client: AsyncClient, week_seed: WeekSeed, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "football_season", 2064)

    opened = await client.get(WEEK_URL, headers=week_seed.auth())
    asked = await client.get(WEEK_URL, params={"week": "2062-09-16"}, headers=week_seed.auth())

    assert (opened.json()["season"], opened.json()["week"]) == (2064, None)
    assert asked.status_code == 200
    assert (asked.json()["season"], asked.json()["week"]["matches"]) == (2062, 3)
