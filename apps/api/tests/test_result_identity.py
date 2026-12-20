"""Joining the odds source's results to the clubs and matches FotMob left (Batch 273).

The store these start from is production's: clubs and matches under FotMob's ids, spelled
its way, with a row for every league match to May. What must never happen is one match
stored twice, because it would count twice in a club's last five.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from src.models.match import Match
from src.models.team import Team, TeamAlias
from src.services.football_data import sync_results, team_form
from src.services.football_provider import CompetitionKey, MatchResult, TeamRef
from src.services.result_identity import LINKS, adopt_identities
from src.services.team_matching import normalise_name

SATURDAY = datetime(2026, 12, 12, 15, 0)
LEAGUE = CompetitionKey(slug="england-identity-league", name="England - Identity League")
CUP = CompetitionKey(slug="england-identity-cup", name="England - Identity Cup")


@pytest_asyncio.fixture
async def db(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Rolls back on exit: nothing here is ever committed."""
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        try:
            yield session
        finally:
            await session.rollback()


async def _club(
    db: AsyncSession,
    name: str,
    *,
    competition: CompetitionKey = LEAGUE,
    known_as: Sequence[str] = (),
) -> Team:
    """A club as FotMob left it, and any odds spelling already learned for it."""
    team = Team(
        provider_team_id=f"fm-{uuid.uuid4().hex[:12]}",
        name=name,
        normalised_name=normalise_name(name),
        competition_id=competition.slug,
    )
    db.add(team)
    await db.flush()
    db.add_all(
        [
            TeamAlias(
                competition_id=competition.slug,
                normalised=normalise_name(spelling),
                team_id=team.id,
                alias=spelling,
            )
            for spelling in {name, *known_as}
        ]
    )
    await db.flush()
    return team


async def _fixture(
    db: AsyncSession, home: Team, away: Team, kickoff: datetime, *, state: str = "scheduled"
) -> Match:
    match = Match(
        provider_match_id=f"fm-{uuid.uuid4().hex[:12]}",
        competition_id=LEAGUE.slug,
        competition=LEAGUE.name,
        season=2026,
        kickoff_utc=kickoff,
        home_team_id=home.id,
        away_team_id=away.id,
        state=state,
    )
    db.add(match)
    await db.flush()
    return match


def _result(
    event: int,
    home: tuple[int | None, str],
    away: tuple[int | None, str],
    score: tuple[int, int],
    *,
    kickoff: datetime = SATURDAY,
    competition: CompetitionKey = LEAGUE,
) -> MatchResult:
    """A result as the adapter hands it over: the source's ids and spellings."""

    def ref(club: tuple[int | None, str]) -> TeamRef:
        club_id, name = club
        return TeamRef(provider_team_id=f"oa:{club_id}" if club_id else "", name=name)

    return MatchResult(
        provider_match_id=f"oa:{event}",
        competition=competition,
        season=2026,
        kickoff_utc=kickoff.replace(tzinfo=UTC),
        home=ref(home),
        away=ref(away),
        home_goals=score[0],
        away_goals=score[1],
        finished=True,
        status="FT",
    )


async def _read(db: AsyncSession, *results: MatchResult) -> int:
    """One competition's read, as the daily sync does it."""
    return await sync_results(db, await adopt_identities(db, results))


async def _matches(db: AsyncSession, competition: CompetitionKey = LEAGUE) -> list[Match]:
    rows = await db.scalars(
        select(Match)
        .where(Match.competition_id == competition.slug)
        .order_by(Match.kickoff_utc)
        .execution_options(populate_existing=True)
    )
    return list(rows.all())


async def _form(db: AsyncSession, team: Team) -> list[tuple[str, int, int]]:
    recent = (await team_form(db, [team.id], limit=5))[team.id]
    return [(match.opponent, match.goals_for, match.goals_against) for match in recent]


# ── Matches ───────────────────────────────────────────────────────────────────


async def test_a_result_lands_on_the_row_fotmob_left(db: AsyncSession) -> None:
    vale, orient = await _club(db, "Port Vale"), await _club(db, "Leyton Orient")
    left = await _fixture(db, vale, orient, SATURDAY - timedelta(hours=2, minutes=30))

    written = await _read(db, _result(1, (31, "Port Vale FC"), (45, "Leyton Orient"), (2, 1)))

    (match,) = await _matches(db)
    assert written == 1
    assert (match.id, match.provider_match_id) == (left.id, left.provider_match_id)
    assert (match.finished, match.home_goals, match.away_goals) == (True, 2, 1)
    assert match.kickoff_utc == SATURDAY
    assert vale.name == "Port Vale"


async def test_reading_the_same_results_again_changes_nothing(db: AsyncSession) -> None:
    vale, orient = await _club(db, "Port Vale"), await _club(db, "Leyton Orient")
    await _fixture(db, vale, orient, SATURDAY)
    results = [
        _result(1, (31, "Port Vale"), (45, "Leyton Orient"), (2, 1)),
        _result(2, (45, "Leyton Orient"), (900, "Newcomers"), (0, 0), kickoff=SATURDAY),
    ]

    await _read(db, *results)
    first = [(m.id, m.provider_match_id) for m in await _matches(db)]
    await _read(db, *results)

    assert [(m.id, m.provider_match_id) for m in await _matches(db)] == first
    assert len(first) == 2


async def test_a_corrected_score_replaces_the_one_stored(db: AsyncSession) -> None:
    vale, orient = await _club(db, "Port Vale"), await _club(db, "Leyton Orient")
    await _fixture(db, vale, orient, SATURDAY)

    await _read(db, _result(1, (31, "Port Vale"), (45, "Leyton Orient"), (2, 1)))
    await _read(db, _result(1, (31, "Port Vale"), (45, "Leyton Orient"), (2, 2)))

    assert await _form(db, vale) == [("Leyton Orient", 2, 2)]


async def test_a_postponed_match_played_weeks_later_stays_one_match(db: AsyncSession) -> None:
    """November's frozen pitch, played in December: the nearest meeting still to be played
    takes the score, and the return of the same fixture in spring does not."""
    vale, orient = await _club(db, "Port Vale"), await _club(db, "Leyton Orient")
    november = await _fixture(db, vale, orient, SATURDAY - timedelta(days=28), state="postponed")
    spring = await _fixture(db, vale, orient, SATURDAY + timedelta(days=90))

    await _read(db, _result(1, (31, "Port Vale"), (45, "Leyton Orient"), (3, 0)))

    played, waiting = await _matches(db)
    assert (played.id, played.state, played.home_goals) == (november.id, "finished", 3)
    assert played.kickoff_utc == SATURDAY
    assert (waiting.id, waiting.state) == (spring.id, "scheduled")


async def test_the_second_meeting_of_a_season_is_not_the_first_one_again(
    db: AsyncSession,
) -> None:
    """Scottish divisions play each fixture twice at the same ground."""
    vale, orient = await _club(db, "Port Vale"), await _club(db, "Leyton Orient")
    await _fixture(db, vale, orient, SATURDAY - timedelta(days=90))
    await _read(
        db,
        _result(
            1,
            (31, "Port Vale"),
            (45, "Leyton Orient"),
            (1, 0),
            kickoff=SATURDAY - timedelta(days=90),
        ),
    )

    await _read(db, _result(2, (31, "Port Vale"), (45, "Leyton Orient"), (0, 2)))

    assert await _form(db, vale) == [("Leyton Orient", 0, 2), ("Leyton Orient", 1, 0)]


async def test_a_match_stored_under_its_own_id_never_takes_another_row(
    db: AsyncSession,
) -> None:
    """Read again after the return fixture has been stored: that one is still to be played."""
    vale, orient = await _club(db, "Port Vale"), await _club(db, "Leyton Orient")
    result = _result(1, (31, "Port Vale"), (45, "Leyton Orient"), (2, 1))
    await _read(db, result)
    spring = await _fixture(db, vale, orient, SATURDAY + timedelta(days=90))

    await _read(db, result)

    played, waiting = await _matches(db)
    assert (played.provider_match_id, played.state) == ("oa:1", "finished")
    assert (waiting.id, waiting.state) == (spring.id, "scheduled")


async def test_a_match_listed_twice_leaves_the_return_fixture_alone(db: AsyncSession) -> None:
    """Cove Rangers v East Kilbride was abandoned, played on 15 Dec 2026 and listed under two
    ids. The second listing was written over the fixture they had on 1 May."""
    vale, orient = await _club(db, "Port Vale"), await _club(db, "Leyton Orient")
    due = await _fixture(db, vale, orient, SATURDAY, state="postponed")
    may = SATURDAY + timedelta(days=137)
    spring = await _fixture(db, vale, orient, may)
    listings = [
        _result(event, (31, "Port Vale"), (45, "Leyton Orient"), (1, 2)) for event in (1, 2)
    ]

    for _ in range(2):
        await _read(db, *listings)

        played, waiting = await _matches(db)
        assert (played.id, played.state) == (due.id, "finished")
        assert (waiting.id, waiting.state, waiting.kickoff_utc) == (spring.id, "scheduled", may)
        assert waiting.home_goals is None
        assert await _form(db, vale) == [("Leyton Orient", 1, 2)]


@pytest.mark.parametrize("apart", [timedelta(0), timedelta(hours=3), timedelta(days=1)])
async def test_a_match_new_to_the_store_is_added_once_however_it_is_listed(
    db: AsyncSession, apart: timedelta
) -> None:
    """Both listings, then only the second, then both again with the second one first."""
    vale = await _club(db, "Port Vale")
    first = _result(1, (31, "Port Vale"), (45, "Leyton Orient"), (2, 1))
    second = _result(2, (31, "Port Vale"), (45, "Leyton Orient"), (2, 1), kickoff=SATURDAY + apart)

    for listings in ([first, second], [second], [second, first]):
        await _read(db, *listings)

        assert [match.provider_match_id for match in await _matches(db)] == ["oa:1"]
        assert await _form(db, vale) == [("Leyton Orient", 2, 1)]


async def test_different_matches_in_one_read_are_all_kept(db: AsyncSession) -> None:
    """Both of a season's meetings at one ground, and each club against somebody else."""
    vale = await _club(db, "Port Vale")
    next_day = SATURDAY + timedelta(days=1)

    await _read(
        db,
        _result(
            1,
            (31, "Port Vale"),
            (45, "Leyton Orient"),
            (1, 0),
            kickoff=SATURDAY - timedelta(days=90),
        ),
        _result(2, (31, "Port Vale"), (45, "Leyton Orient"), (0, 2)),
        _result(3, (31, "Port Vale"), (7, "Barnet"), (3, 3), kickoff=next_day),
        _result(4, (7, "Barnet"), (45, "Leyton Orient"), (1, 1), kickoff=next_day),
    )

    assert len(await _matches(db)) == 4
    assert await _form(db, vale) == [
        ("Barnet", 3, 3),
        ("Leyton Orient", 0, 2),
        ("Leyton Orient", 1, 0),
    ]


async def test_the_listing_already_held_is_the_one_used(db: AsyncSession) -> None:
    """Even when the other has a lower id, an earlier kick-off and another score."""
    vale = await _club(db, "Port Vale")
    held = _result(5, (31, "Port Vale"), (45, "Leyton Orient"), (2, 1))
    other = _result(
        4, (31, "Port Vale"), (45, "Leyton Orient"), (0, 0), kickoff=SATURDAY - timedelta(hours=2)
    )
    await _read(db, held)

    await _read(db, other, held)

    assert [match.provider_match_id for match in await _matches(db)] == ["oa:5"]
    assert await _form(db, vale) == [("Leyton Orient", 2, 1)]


# ── Clubs ─────────────────────────────────────────────────────────────────────


async def test_a_club_keeps_its_identity_in_a_cup_that_spells_it_differently(
    db: AsyncSession,
) -> None:
    """The league read links the source's id; the cup read then needs no name at all. The
    cup does not become the club's division either."""
    vale, orient = await _club(db, "Port Vale"), await _club(db, "Leyton Orient")
    await _read(db, _result(1, (31, "Port Vale"), (45, "Leyton Orient"), (2, 1)))

    await _read(
        db,
        _result(
            2,
            (31, "Port Vale"),
            (45, "Orient of London"),
            (2, 2),
            kickoff=SATURDAY + timedelta(days=4),
            competition=CUP,
        ),
    )

    assert await _form(db, orient) == [("Port Vale", 2, 2), ("Port Vale", 1, 2)]
    assert (vale.competition_id, orient.competition_id) == (LEAGUE.slug, LEAGUE.slug)


async def test_a_name_nothing_like_the_stored_one_is_found_in_the_fixture_list(
    db: AsyncSession,
) -> None:
    """FotMob's "FC Köln" is this source's "1. FC Cologne". Union's fixture that afternoon
    was against Köln, so that is who Cologne are, here and in the next read."""
    union, koln = await _club(db, "Union Berlin"), await _club(db, "FC Köln")
    await _fixture(db, union, koln, SATURDAY)

    await _read(db, _result(1, (7, "Union Berlin"), (8, "1. FC Cologne"), (0, 1)))
    await _read(
        db,
        _result(
            2,
            (8, "1. FC Cologne"),
            (9, "Some Newcomers"),
            (4, 0),
            kickoff=SATURDAY + timedelta(days=7),
        ),
    )

    assert await _form(db, koln) == [("Some Newcomers", 4, 0), ("Union Berlin", 1, 0)]
    link = await db.get(TeamAlias, (LINKS, "oa:8"))
    assert link is not None
    assert (link.team_id, link.alias) == (koln.id, "1. FC Cologne")


async def test_two_possible_fixtures_name_nobody(db: AsyncSession) -> None:
    """Union's stored fixtures disagree about who they played, so Cologne stay a club of
    their own rather than take a guess."""
    union, koln, mainz = (
        await _club(db, "Union Berlin"),
        await _club(db, "FC Köln"),
        await _club(db, "Mainz 05"),
    )
    await _fixture(db, union, koln, SATURDAY)
    await _fixture(db, union, mainz, SATURDAY + timedelta(hours=20))

    await _read(db, _result(1, (7, "Union Berlin"), (8, "1. FC Cologne"), (0, 1)))

    assert await _form(db, koln) == []
    assert await _form(db, union) == [("1. FC Cologne", 0, 1)]


async def test_a_club_the_store_has_never_held_is_added_once(db: AsyncSession) -> None:
    await _read(
        db,
        _result(1, (701, "Buckley Town"), (702, "Llanuwchllyn"), (2, 0)),
        _result(2, (703, "Mold Alex"), (701, "Buckley Town"), (1, 1), kickoff=SATURDAY),
    )

    added = (await db.scalars(select(Team).where(Team.competition_id == LEAGUE.slug))).all()
    assert {team.provider_team_id for team in added} == {"oa:701", "oa:702", "oa:703"}
    (buckley,) = (team for team in added if team.name == "Buckley Town")
    assert sorted(await _form(db, buckley)) == [("Llanuwchllyn", 2, 0), ("Mold Alex", 1, 1)]


async def test_a_close_name_is_not_given_to_a_club_that_already_has_an_id(
    db: AsyncSession,
) -> None:
    """Hibernian are id 50. Another id calling itself Hibernians is somebody else."""
    hibs = await _club(db, "Hibernian")
    await _club(db, "Motherwell")
    await _read(db, _result(1, (50, "Hibernian"), (51, "Motherwell"), (2, 0)))

    await _read(
        db,
        _result(2, (99, "Hibernians"), (51, "Motherwell"), (0, 5), kickoff=SATURDAY),
    )

    assert await _form(db, hibs) == [("Motherwell", 2, 0)]


async def test_a_short_name_goes_to_the_one_club_it_can_still_mean(db: AsyncSession) -> None:
    """ "Boston" could be United or Town, until United are known by an id of their own."""
    united, town = await _club(db, "Boston United"), await _club(db, "Boston Town")
    await _read(db, _result(1, (5, "Boston United"), (9, "Spalding"), (1, 0)))

    await _read(db, _result(2, (6, "Boston"), (9, "Spalding"), (3, 3)))

    assert await _form(db, town) == [("Spalding", 3, 3)]
    assert await _form(db, united) == [("Spalding", 1, 0)]


async def test_two_new_ids_cannot_both_be_the_same_club(db: AsyncSession) -> None:
    """The closer name has it, and the other is somebody else."""
    thistle = await _club(db, "Inverness Caledonian Thistle")

    await _read(
        db,
        _result(1, (60, "Inverness"), (70, "Elgin City"), (0, 4)),
        _result(2, (61, "Inverness Caledonian Thistles"), (71, "Forres"), (1, 0)),
    )

    assert await _form(db, thistle) == [("Forres", 1, 0)]


async def test_a_club_with_no_id_is_matched_by_name_or_left_out(db: AsyncSession) -> None:
    vale, orient = await _club(db, "Port Vale"), await _club(db, "Leyton Orient")

    written = await _read(
        db,
        _result(1, (None, "Port Vale"), (45, "Leyton Orient"), (2, 1)),
        _result(2, (None, "Nobody We Know"), (31, "Port Vale"), (9, 0)),
    )

    assert written == 1
    assert await _form(db, vale) == [("Leyton Orient", 2, 1)]
    assert await _form(db, orient) == [("Port Vale", 1, 2)]


async def test_a_club_first_met_in_a_cup_becomes_itself_when_its_league_is_read(
    db: AsyncSession,
) -> None:
    """The cup was read on two days while the league's read was failing, under a spelling the
    cup had never seen. Once the league is read it recognises the club, and the cup's
    spelling and its tie follow."""
    vale = await _club(db, "Port Vale")
    await _club(db, "Leyton Orient")
    tie = _result(
        1,
        (31, "Port Vale"),
        (900, "Wimborne Town"),
        (3, 0),
        kickoff=SATURDAY - timedelta(days=7),
        competition=CUP,
    )
    await _read(db, tie)
    await _read(db, tie)
    assert await _form(db, vale) == []

    await _read(db, _result(2, (31, "Port Vale"), (45, "Leyton Orient"), (2, 1)))
    await _read(db, tie)

    assert await _form(db, vale) == [("Leyton Orient", 2, 1), ("Wimborne Town", 3, 0)]
    assert len(await _matches(db, CUP)) == 1
    spelling = await db.scalar(
        select(TeamAlias)
        .where(TeamAlias.competition_id == CUP.slug, TeamAlias.normalised == "port vale")
        .execution_options(populate_existing=True)
    )
    assert spelling is not None
    assert spelling.team_id == vale.id


async def test_nothing_read_is_nothing_to_do(db: AsyncSession) -> None:
    assert await adopt_identities(db, []) == []
