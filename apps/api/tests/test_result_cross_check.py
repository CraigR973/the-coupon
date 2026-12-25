"""Batch 295: each morning, last week's legs are settled again from the stored results.

SX289-02: settlement reads one provider endpoint, and nothing compared it with the past
results the app also stores. A disagreement pushes the site admins once per fixture,
agreement says nothing, and the check makes no provider request.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, select, update

from src.config import settings
from src.models.fixture import Fixture
from src.models.match import Match
from src.models.team import Team
from src.models.two_game import FantasyPick, GroupPick
from src.services.result_cross_check import CrossCheck, cross_check_results
from src.services.team_matching import normalise_name
from src.services.two_game_storage import london_utc
from tests import test_result_holds as hold_tests
from tests import test_two_game_settlement as settlement_tests

baseline_db_engine = settlement_tests.baseline_db_engine
result_store = settlement_tests.result_store
db_engine = settlement_tests.db_engine
fantasy = settlement_tests.fantasy
results = settlement_tests.results
WEEK = settlement_tests.WEEK
#: The Monday after the week, at the job's own time.
MONDAY_MORNING = london_utc(WEEK + timedelta(days=2), 9, 45)


@pytest_asyncio.fixture
async def stored(results):
    """Store a past result for a chosen fixture, by its own names and kick-off; all of
    them are taken away again afterwards, so no other test's coupon reads them."""
    f = results.fantasy
    teams: list[uuid.UUID] = []
    matches: list[uuid.UUID] = []

    async def store(fixture, home_goals, away_goals, *, status="FT"):
        async with f.sessions() as db, db.begin():
            row = await db.get(Fixture, f.fixtures[fixture].id)
            sides = [
                Team(
                    provider_team_id=f"synthetic-{uuid.uuid4().hex}",
                    name=name,
                    normalised_name=normalise_name(name),
                    competition_id=row.competition_id,
                )
                for name in (row.home, row.away)
            ]
            db.add_all(sides)
            await db.flush()
            match = Match(
                provider_match_id=f"synthetic-{uuid.uuid4().hex}",
                competition_id=row.competition_id,
                competition=row.competition,
                season=2026,
                kickoff_utc=row.kickoff_utc,
                home_team_id=sides[0].id,
                away_team_id=sides[1].id,
                home_goals=home_goals,
                away_goals=away_goals,
                finished=True,
                state="finished",
                status=status,
            )
            db.add(match)
            await db.flush()
            teams.extend(side.id for side in sides)
            matches.append(match.id)
            return match.id

    try:
        yield store
    finally:
        async with f.sessions() as db, db.begin():
            await db.execute(delete(Match).where(Match.id.in_(matches)))
            await db.execute(delete(Team).where(Team.id.in_(teams)))


async def leg_statuses(f, fixture):
    async with f.sessions() as db:
        return [
            await db.scalar(
                select(model.status)
                .where(model.fixture_id == f.fixtures[fixture].id)
                .execution_options(populate_existing=True)
            )
            for model in (FantasyPick, GroupPick)
        ]


@pytest.mark.asyncio
async def test_a_planted_disagreement_alerts_once_and_agreement_stays_silent(
    results, stored, monkeypatch
):
    f = results.fantasy
    await settlement_tests.site_admin(f, monkeypatch)
    sent = hold_tests.capture_pushes(monkeypatch)
    assert (await f.save(slot=1, body=f.body(0))).status_code == 200
    await hold_tests.group_pick(f, 0, player=1)
    f.source.clock.now = london_utc(WEEK, 18)
    await results.worker().run()
    # Every synthetic result is 2-0 to the home side, so both home picks won.
    assert await leg_statuses(f, 0) == ["won", "won"]
    match = await stored(0, 2, 0)
    calls, spent = list(results.calls), await results.spent()

    assert await cross_check_results(f.sessions, MONDAY_MORNING) == CrossCheck(legs=2, agree=1)
    assert sent == []

    # Plant the disagreement: the stored result says the away side won.
    async with f.sessions() as db, db.begin():
        await db.execute(update(Match).where(Match.id == match).values(home_goals=0, away_goals=2))
    assert await cross_check_results(f.sessions, MONDAY_MORNING) == CrossCheck(
        legs=2, disagree=1, told=1
    )
    told = [entry for entry in sent if entry[0] == f.players[0].id]
    assert [(title, data) for _, title, _, data in told] == [
        ("A result may be wrong", dict(type="result_disagrees", url="/admin/results"))
    ]
    assert told[0][2] == (
        "Home 0 v Away 0, which kicked off Sat 15:00: 2 settled picks disagree with the "
        "stored result, 0-2. Check the score in Admin → Results."
    )

    # The next morning finds the same disagreement and says nothing more.
    assert await cross_check_results(f.sessions, MONDAY_MORNING + timedelta(days=1)) == CrossCheck(
        legs=2, disagree=1
    )
    assert [entry for entry in sent if entry[0] == f.players[0].id] == told

    # It only reads: the legs keep what settlement gave them, and the provider is never asked.
    assert await leg_statuses(f, 0) == ["won", "won"]
    assert results.calls == calls and await results.spent() == spent


@pytest.mark.asyncio
async def test_legs_it_cannot_check_are_counted_and_never_guessed(results, stored, monkeypatch):
    f = results.fantasy
    await settlement_tests.site_admin(f, monkeypatch)
    sent = hold_tests.capture_pushes(monkeypatch)
    for slot, fixture in ((1, 0), (2, 1), (3, 2)):
        assert (await f.save(slot=slot, body=f.body(fixture))).status_code == 200
    f.source.clock.now = london_utc(WEEK, 18)
    await results.worker().run()
    # "Home 0 v Away 0" and "Home 1 v Away 1" are close enough for the name rule to call
    # them the same match, as two real clubs' names are not.
    names = {0: ("Alder Town", "Birch Rovers"), 1: ("Cedar United", "Damson Athletic")}
    names[2] = ("Elm Park", "Fir Wanderers")
    async with f.sessions() as db, db.begin():
        for fixture, (home, away) in names.items():
            await db.execute(
                update(Fixture)
                .where(Fixture.id == f.fixtures[fixture].id)
                .values(home=home, away=away)
            )
    # Their stored goals include extra time, and both markets settle on the 90 minutes.
    await stored(0, 3, 2, status="AET")
    await stored(2, 1, 1, status="Pen")
    # Fixture 1 has no stored result at all.
    calls = list(results.calls)

    assert await cross_check_results(f.sessions, MONDAY_MORNING) == CrossCheck(
        unmatched=1, extra_time=2
    )
    assert sent == []
    # Eight days on, the week is out of the window and nothing is read.
    later = london_utc(WEEK + timedelta(days=8), 9, 45)
    assert await cross_check_results(f.sessions, later) == CrossCheck()
    assert results.calls == calls


@pytest.mark.parametrize("enabled", [False, True])
def test_the_cross_check_runs_at_quarter_to_ten_each_morning_with_two_games_on(
    monkeypatch, enabled
):
    from src.scheduler import create_scheduler

    monkeypatch.setattr(settings, "two_games_enabled", enabled)
    job = create_scheduler().get_job("cross_check_results")
    if enabled:
        assert job is not None
        assert str(job.trigger) == "cron[hour='9', minute='45']"
        assert str(job.trigger.timezone) == "Europe/London"
        assert job.coalesce and job.max_instances == 1
    else:
        assert job is None


@pytest.mark.asyncio
async def test_the_scheduled_cross_check_runs_against_the_database(db_engine):
    from src import scheduler

    assert await scheduler.run_cross_check_results() is True
