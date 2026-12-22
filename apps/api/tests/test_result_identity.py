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

from src.join_doubled_clubs import PairRefused, affected_rows, join_all, named_pairs
from src.models.match import Match
from src.models.standing import Standing
from src.models.team import Team, TeamAlias
from src.models.two_game import ProviderSnapshot
from src.services.football_data import FormMatch, form_string, sync_results, team_form
from src.services.football_provider import CompetitionKey, MatchResult, TeamRef
from src.services.result_identity import LINKS, adopt_identities, doubled_clubs, join_clubs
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


# ── One club in its league and in the cups (Batch 281) ────────────────────────
#
# The source gives a Lowland League club one id in the league and another in the Scottish
# Cup. These competitions are in a country of their own, so rows other modules commit can
# never be a club of the same name here.

LOWLAND = CompetitionKey(slug="caledonia-lowland-league", name="Caledonia - Lowland League")
SCOTTISH_CUP = CompetitionKey(slug="caledonia-scottish-cup", name="Caledonia - Scottish Cup")
PREMIERSHIP = CompetitionKey(slug="caledonia-premiership", name="Caledonia - Premiership")
WOMENS_LEAGUE = CompetitionKey(
    slug="caledonia-premier-league-1-women", name="Caledonia - Premier League 1, Women"
)
WELSH_CUP = CompetitionKey(slug="cambria-welsh-cup", name="Cambria - Welsh Cup")
CYMRU_NORTH = CompetitionKey(
    slug="cambria-cymru-championship-north", name="Cambria - Cymru Championship, North"
)
ULSTER = CompetitionKey(slug="ulster-premiership", name="Ulster - Premiership")
EARLY, LATE = datetime(2026, 9, 5, 5, 30), datetime(2026, 12, 20, 15, 42)


async def _stored(
    db: AsyncSession,
    name: str,
    competition: CompetitionKey,
    *,
    provider_id: str | None = None,
    created: datetime | None = None,
) -> Team:
    """A club as an earlier read left it: filed under ``competition``, named as it was there."""
    team = Team(
        provider_team_id=provider_id or f"fm-{uuid.uuid4().hex[:12]}",
        name=name,
        normalised_name=normalise_name(name),
        competition_id=competition.slug,
        country=competition.country,
    )
    if created is not None:
        team.created_at = created
    db.add(team)
    await db.flush()
    db.add(
        TeamAlias(
            competition_id=competition.slug,
            normalised=normalise_name(name),
            team_id=team.id,
            alias=name,
        )
    )
    await db.flush()
    return team


async def _played(
    db: AsyncSession,
    home: Team,
    away: Team,
    score: tuple[int, int],
    *,
    kickoff: datetime,
    competition: CompetitionKey,
) -> Match:
    match = Match(
        provider_match_id=f"fm-{uuid.uuid4().hex[:12]}",
        competition_id=competition.slug,
        competition=competition.name,
        season=2026,
        kickoff_utc=kickoff,
        home_team_id=home.id,
        away_team_id=away.id,
        home_goals=score[0],
        away_goals=score[1],
        finished=True,
        state="finished",
    )
    db.add(match)
    await db.flush()
    return match


async def _recent(db: AsyncSession, team: Team) -> list[FormMatch]:
    return (await team_form(db, [team.id], limit=5))[team.id]


async def _caledonian(db: AsyncSession, name: str) -> list[Team]:
    """Every club of that name stored in this module's countries."""
    rows = await db.scalars(
        select(Team)
        .where(
            Team.normalised_name == normalise_name(name),
            Team.country.in_(("Caledonia", "Cambria", "Ulster", "Mercia", "Mercia Amateur")),
        )
        .order_by(Team.created_at)
        .execution_options(populate_existing=True)
    )
    return list(rows.all())


async def test_a_lowland_club_is_one_club_in_its_league_and_the_cup(db: AsyncSession) -> None:
    """Brechin City as FotMob left it, filed under the Scottish Cup. The cup's id for it is
    linked already; the league's id is new, and it is the same club."""
    brechin = await _stored(db, "Brechin City", SCOTTISH_CUP)
    await _read(
        db,
        _result(
            1,
            (2378, "Brechin City FC"),
            (77, "Spartans"),
            (1, 2),
            kickoff=SATURDAY - timedelta(days=14),
            competition=SCOTTISH_CUP,
        ),
    )

    await _read(
        db,
        _result(
            2, (10004039451067, "Brechin City FC"), (88, "Tranent FC"), (3, 0), competition=LOWLAND
        ),
    )

    assert await _form(db, brechin) == [("Tranent FC", 3, 0), ("Spartans", 1, 2)]
    assert await _caledonian(db, "Brechin City") == [brechin]
    link = await db.get(TeamAlias, (LINKS, "oa:10004039451067"))
    assert link is not None
    assert link.team_id == brechin.id
    spelling = await db.get(TeamAlias, (LOWLAND.slug, "brechin city"))
    assert spelling is not None
    assert spelling.team_id == brechin.id
    assert (brechin.name, brechin.competition_id) == ("Brechin City", LOWLAND.slug)


async def test_a_club_new_to_the_store_is_one_club_when_its_cup_is_read(
    db: AsyncSession,
) -> None:
    """The league is read first and stores it; the cup's new id for it is that club."""
    await _read(
        db,
        _result(
            1,
            (501, "Cumbernauld Colts FC"),
            (502, "Dalbeattie Star FC"),
            (2, 2),
            competition=LOWLAND,
        ),
    )

    await _read(
        db,
        _result(
            2,
            (9001, "Cumbernauld Colts"),
            (77, "Spartans"),
            (0, 1),
            kickoff=SATURDAY + timedelta(days=7),
            competition=SCOTTISH_CUP,
        ),
    )

    (colts,) = await _caledonian(db, "Cumbernauld Colts")
    assert await _form(db, colts) == [("Spartans", 0, 1), ("Dalbeattie Star FC", 2, 2)]
    assert (colts.provider_team_id, colts.competition_id) == ("oa:501", LOWLAND.slug)


@pytest.mark.parametrize(
    ("stored_in", "read_in"), [(PREMIERSHIP, WOMENS_LEAGUE), (WOMENS_LEAGUE, PREMIERSHIP)]
)
async def test_a_womens_side_of_the_same_name_is_another_club(
    db: AsyncSession, stored_in: CompetitionKey, read_in: CompetitionKey
) -> None:
    """Falkirk and Montrose have a women's side the source calls by the club's own name."""
    falkirk = await _stored(db, "Falkirk", stored_in)

    await _read(
        db, _result(1, (345040, "Falkirk FC"), (12, "Hibernian"), (0, 3), competition=read_in)
    )

    assert await _form(db, falkirk) == []
    assert [team.provider_team_id for team in await _caledonian(db, "Falkirk")] == [
        falkirk.provider_team_id,
        "oa:345040",
    ]


async def test_a_club_of_the_same_name_in_another_country_is_another_club(
    db: AsyncSession,
) -> None:
    bangor = await _stored(db, "Bangor", WELSH_CUP)

    await _read(db, _result(1, (40, "Bangor"), (41, "Larne"), (1, 1), competition=ULSTER))

    assert await _form(db, bangor) == []
    assert len(await _caledonian(db, "Bangor")) == 2


async def test_a_name_two_clubs_have_names_nobody(db: AsyncSession) -> None:
    one, other = await _stored(db, "Burgh", SCOTTISH_CUP), await _stored(db, "Burgh", PREMIERSHIP)

    await _read(db, _result(1, (80, "Burgh FC"), (81, "Pollok"), (2, 0), competition=LOWLAND))

    assert (await _form(db, one), await _form(db, other)) == ([], [])
    assert len(await _caledonian(db, "Burgh")) == 3


async def test_two_new_ids_with_one_name_in_a_read_name_nobody(db: AsyncSession) -> None:
    broxburn = await _stored(db, "Broxburn Athletic", SCOTTISH_CUP)

    await _read(
        db,
        _result(1, (61, "Broxburn Athletic"), (63, "Linlithgow Rose"), (1, 0), competition=LOWLAND),
        _result(
            2, (62, "Broxburn Athletic FC"), (64, "Lochee United"), (0, 0), competition=LOWLAND
        ),
    )

    assert await _form(db, broxburn) == []
    assert [team.provider_team_id for team in await _caledonian(db, "Broxburn Athletic")] == [
        broxburn.provider_team_id,
        "oa:61",
        "oa:62",
    ]


async def test_a_close_name_in_another_competition_is_not_enough(db: AsyncSession) -> None:
    gala = await _stored(db, "Gala Fairydean Rovers", SCOTTISH_CUP)

    await _read(
        db, _result(1, (90, "Gala Fairydean"), (91, "Civil Service"), (4, 1), competition=LOWLAND)
    )

    assert await _form(db, gala) == []


async def test_a_club_already_recognised_in_the_read_is_nobody_else(db: AsyncSession) -> None:
    """Pollok's id from the cup turns up in the league too, so a new id calling itself Pollok
    in the same read is somebody else."""
    pollok = await _stored(db, "Pollok", SCOTTISH_CUP)
    await _read(
        db,
        _result(
            1,
            (70, "Pollok FC"),
            (72, "Troon FC"),
            (1, 0),
            kickoff=SATURDAY - timedelta(days=14),
            competition=SCOTTISH_CUP,
        ),
    )

    await _read(
        db,
        _result(2, (70, "Pollok FC"), (73, "Renfrew FC"), (2, 2), competition=LOWLAND),
        _result(3, (71, "Pollok"), (74, "Tranent FC"), (0, 4), competition=LOWLAND),
    )

    assert await _form(db, pollok) == [("Renfrew FC", 2, 2), ("Troon FC", 1, 0)]


async def test_a_countrys_amateur_divisions_and_its_cup_are_one_country(
    db: AsyncSession,
) -> None:
    """The source files England's lower divisions under "England Amateur"."""
    amateur = CompetitionKey(
        slug="mercia-amateur-northern-league", name="Mercia Amateur - Northern"
    )
    cup = CompetitionKey(slug="mercia-fa-cup", name="Mercia - FA Cup")
    spennymoor = await _stored(db, "Spennymoor Town", amateur)

    await _read(
        db, _result(1, (95, "Spennymoor Town"), (96, "Blyth Spartans"), (2, 1), competition=cup)
    )

    assert await _form(db, spennymoor) == [("Blyth Spartans", 2, 1)]
    assert spennymoor.competition_id == amateur.slug


async def test_a_club_stored_twice_already_waits_to_be_joined(db: AsyncSession) -> None:
    """Its league id has a club of its own, so it is not new: a release alone changes no club
    already stored. ``src.join_doubled_clubs`` joins those, on the owner's go."""
    clydebank = await _stored(db, "Clydebank", SCOTTISH_CUP, created=EARLY)
    second = await _stored(
        db, "Clydebank FC", LOWLAND, provider_id="oa:10001578598492", created=LATE
    )

    await _read(
        db,
        _result(
            1, (10001578598492, "Clydebank FC"), (88, "Tranent FC"), (5, 0), competition=LOWLAND
        ),
    )

    assert await _form(db, clydebank) == []
    assert await _form(db, second) == [("Tranent FC", 5, 0)]
    assert await _caledonian(db, "Clydebank") == [clydebank, second]


async def test_an_id_already_stored_is_its_own_club_whatever_it_is_called_now(
    db: AsyncSession,
) -> None:
    """The league's id for Spartans is stored as "The Spartans", and the source now calls them
    Spartans, the name of the club in the cup. Only an id never seen before is joined by name."""
    spartans = await _stored(db, "Spartans", SCOTTISH_CUP, created=EARLY)
    theirs = await _stored(db, "The Spartans", LOWLAND, provider_id="oa:600", created=LATE)

    await _read(db, _result(1, (600, "Spartans"), (88, "Tranent FC"), (1, 0), competition=LOWLAND))

    assert await _form(db, spartans) == []
    assert await _form(db, theirs) == [("Tranent FC", 1, 0)]


async def test_joining_two_records_moves_matches_table_line_names_and_id(
    db: AsyncSession,
) -> None:
    """Clydebank as production held them on 20 Dec 2026: the cup tie of 28 Nov on the older
    record, the league on the newer, so the cards showed WWWWW for WLWWW."""
    clydebank = await _stored(db, "Clydebank", SCOTTISH_CUP, created=EARLY)
    second = await _stored(
        db, "Clydebank FC", LOWLAND, provider_id="oa:10001578598492", created=LATE
    )
    rivals = [await _stored(db, name, LOWLAND) for name in ("Pollok", "Troon", "Renfrew", "Largs")]
    spartans = await _stored(db, "Spartans", SCOTTISH_CUP)
    played = [
        (second, rivals[0], SATURDAY - timedelta(days=42), LOWLAND),
        (spartans, clydebank, SATURDAY - timedelta(days=14), SCOTTISH_CUP),
        (second, rivals[1], SATURDAY - timedelta(days=10), LOWLAND),
        (rivals[2], second, SATURDAY - timedelta(days=7), LOWLAND),
        (second, rivals[3], SATURDAY, LOWLAND),
    ]
    for home, away, kickoff, competition in played:
        won = (2, 0) if home in (second, clydebank) else (0, 2)
        lost = (2, 1)
        await _played(
            db,
            home,
            away,
            lost if home is spartans else won,
            kickoff=kickoff,
            competition=competition,
        )
    db.add(
        Standing(
            competition_id=LOWLAND.slug,
            competition=LOWLAND.name,
            season=2026,
            team_id=second.id,
            position=1,
        )
    )
    note = ProviderSnapshot(
        key=f"football-table:v1:2026:{LOWLAND.slug}",
        payload={"source": None, "sections": {str(second.id): "West"}},
        observed_at=SATURDAY,
        expires_at=datetime.max,
    )
    db.add(note)
    await db.flush()
    assert form_string(await _recent(db, clydebank)) == "L"

    await join_clubs(db, keep=clydebank, stray=second)

    assert form_string(await _recent(db, clydebank)) == "WLWWW"
    assert await db.get(Team, second.id) is None
    (line,) = (
        await db.scalars(select(Standing).where(Standing.competition_id == LOWLAND.slug))
    ).all()
    assert (line.team_id, line.position) == (clydebank.id, 1)
    assert note.payload["sections"] == {str(clydebank.id): "West"}
    spelling = await db.get(TeamAlias, (LOWLAND.slug, "clydebank"))
    link = await db.get(TeamAlias, (LINKS, "oa:10001578598492"))
    assert spelling is not None and link is not None
    assert (spelling.team_id, link.team_id, link.alias) == (
        clydebank.id,
        clydebank.id,
        "Clydebank FC",
    )
    assert (clydebank.name, clydebank.competition_id) == ("Clydebank", LOWLAND.slug)

    await _read(
        db,
        _result(
            9,
            (10001578598492, "Clydebank FC"),
            (88, "Tranent FC"),
            (3, 3),
            kickoff=SATURDAY + timedelta(days=7),
            competition=LOWLAND,
        ),
    )

    assert form_string(await _recent(db, clydebank)) == "LWWWD"
    assert await _caledonian(db, "Clydebank") == [clydebank]


@pytest.mark.parametrize(("kept_read", "joined_read", "position"), [(1, 2, 7), (2, 1, 4)])
async def test_where_both_records_hold_a_line_in_one_table_the_later_one_stays(
    db: AsyncSession, kept_read: int, joined_read: int, position: int
) -> None:
    keep = await _stored(db, "Tranent", SCOTTISH_CUP, created=EARLY)
    stray = await _stored(db, "Tranent FC", LOWLAND, provider_id="oa:10001139065129", created=LATE)
    for team, day, place in ((keep, kept_read, 4), (stray, joined_read, 7)):
        db.add(
            Standing(
                competition_id=LOWLAND.slug,
                competition=LOWLAND.name,
                season=2026,
                team_id=team.id,
                position=place,
                updated_at=SATURDAY + timedelta(days=day),
            )
        )
    await db.flush()

    await join_clubs(db, keep=keep, stray=stray)

    (line,) = (
        await db.scalars(select(Standing).where(Standing.competition_id == LOWLAND.slug))
    ).all()
    assert (line.team_id, line.position) == (keep.id, position)


async def test_a_club_first_met_in_a_cup_brings_its_tie_when_its_league_is_read(
    db: AsyncSession,
) -> None:
    """As in the case above, but the tie is not read again: it moves with the club."""
    vale = await _club(db, "Port Vale")
    await _club(db, "Leyton Orient")
    await _read(
        db,
        _result(
            1,
            (31, "Port Vale"),
            (900, "Wimborne Town"),
            (3, 0),
            kickoff=SATURDAY - timedelta(days=7),
            competition=CUP,
        ),
    )

    await _read(db, _result(2, (31, "Port Vale"), (45, "Leyton Orient"), (2, 1)))

    assert await _form(db, vale) == [("Leyton Orient", 2, 1), ("Wimborne Town", 3, 0)]
    assert await db.scalar(select(Team).where(Team.provider_team_id == "oa:31")) is None


async def test_a_club_is_never_joined_to_itself(db: AsyncSession) -> None:
    clydebank = await _stored(db, "Clydebank", SCOTTISH_CUP)

    with pytest.raises(ValueError, match="itself"):
        await join_clubs(db, keep=clydebank, stray=clydebank)


async def test_the_clubs_stored_twice_are_found_older_first(db: AsyncSession) -> None:
    """Only a pair that one name, one country and one side make, and that never shared a
    competition. Montrose's women, three clubs called Burgh, and Kelty, who met, stay apart."""
    brechin = await _stored(db, "Brechin City", SCOTTISH_CUP, created=EARLY)
    brechin_fc = await _stored(
        db, "Brechin City FC", LOWLAND, provider_id="oa:10004039451067", created=LATE
    )
    others = [
        await _stored(db, "Montrose", PREMIERSHIP, created=EARLY),
        await _stored(db, "Montrose FC", WOMENS_LEAGUE, created=LATE),
        *[
            await _stored(db, "Burgh", competition)
            for competition in (LOWLAND, SCOTTISH_CUP, PREMIERSHIP)
        ],
        await _stored(db, "Bangor", WELSH_CUP),
        await _stored(db, "Bangor", ULSTER),
    ]
    kelty, kelty_fc = (
        await _stored(db, "Kelty Hearts", SCOTTISH_CUP),
        await _stored(db, "Kelty Hearts FC", LOWLAND),
    )
    await _played(db, kelty, kelty_fc, (1, 1), kickoff=SATURDAY, competition=SCOTTISH_CUP)
    ours = {team.id for team in (brechin, brechin_fc, kelty, kelty_fc, *others)}

    found = [
        (older.id, newer.id)
        for older, newer in await doubled_clubs(db)
        if older.id in ours or newer.id in ours
    ]

    assert found == [(brechin.id, brechin_fc.id)]


async def test_the_command_keeps_every_row_it_changes_then_joins_each_pair(
    db: AsyncSession,
) -> None:
    burgh = await _stored(db, "Johnstone Burgh", SCOTTISH_CUP, created=EARLY)
    burgh_fc = await _stored(
        db, "Johnstone Burgh FC", LOWLAND, provider_id="oa:10002997273987", created=LATE
    )
    tranent = await _stored(db, "Tranent", LOWLAND)
    await _played(db, burgh_fc, tranent, (2, 1), kickoff=SATURDAY, competition=LOWLAND)
    pairs = [pair for pair in await doubled_clubs(db) if burgh_fc in pair]

    rows = await affected_rows(db, pairs)
    report = await join_all(db, pairs)

    assert pairs == [(burgh, burgh_fc)]
    assert {row["id"] for row in rows["teams"]} == {burgh.id, burgh_fc.id}
    assert (len(rows["matches"]), len(rows["team_aliases"]), rows["standings"]) == (1, 2, [])
    assert report == [
        f"Johnstone Burgh FC (oa:10002997273987) into Johnstone Burgh ({burgh.provider_team_id}):"
        " 1 match, 0 table lines"
    ]
    assert await _form(db, burgh) == [("Tranent", 2, 1)]
    assert [pair for pair in await doubled_clubs(db) if burgh in pair] == []


async def test_two_records_named_differently_are_joined_only_by_hand(db: AsyncSession) -> None:
    """CPD Y Rhyl 1879 in the league and Rhyl 1879 in the Welsh Cup look like one club."""
    rhyl = await _stored(db, "Rhyl 1879", WELSH_CUP, created=EARLY)
    cpd = await _stored(db, "CPD Y Rhyl 1879", CYMRU_NORTH, created=LATE)

    assert [pair for pair in await doubled_clubs(db) if rhyl in pair] == []
    assert await named_pairs(db, [(rhyl.provider_team_id, cpd.provider_team_id)]) == [(rhyl, cpd)]


async def test_a_club_whose_matches_a_read_split_by_date_is_joined_by_hand(
    db: AsyncSession,
) -> None:
    """Production on 21 Dec 2026: the league's id for CPD Y Rhyl 1879 linked to Rhyl 1879, its
    names moved, and its league matches before 21 Nov left on the newer record."""
    rhyl = await _stored(db, "Rhyl 1879", CYMRU_NORTH, created=EARLY)
    cpd = await _stored(db, "CPD Y Rhyl 1879", WELSH_CUP, provider_id="oa:4914", created=LATE)
    db.add(TeamAlias(competition_id=LINKS, normalised="oa:4914", team_id=rhyl.id, alias=cpd.name))
    rivals = [await _stored(db, name, CYMRU_NORTH) for name in ("Penrhyncoch", "Llanuwchllyn")]
    await _played(
        db, cpd, rivals[0], (4, 2), kickoff=SATURDAY - timedelta(days=21), competition=CYMRU_NORTH
    )
    await _played(db, rhyl, rivals[1], (3, 2), kickoff=SATURDAY, competition=CYMRU_NORTH)

    pairs = await named_pairs(db, [(rhyl.provider_team_id, "oa:4914")])
    await join_all(db, pairs)

    assert await _form(db, rhyl) == [("Llanuwchllyn", 3, 2), ("Penrhyncoch", 4, 2)]


@pytest.mark.parametrize(
    "fault",
    [
        "unknown",
        "itself",
        "another country",
        "a women's side",
        "they met",
        "both in one league",
        "both in one league, linked to another club",
        "linked, but they met",
    ],
)
async def test_a_pair_named_by_hand_is_refused_when_it_cannot_be_one_club(
    db: AsyncSession, fault: str
) -> None:
    rhyl = await _stored(db, "Rhyl 1879", WELSH_CUP)
    elsewhere = {
        "another country": ULSTER,
        "a women's side": CompetitionKey(
            slug="cambria-premier-womens-league", name="Cambria - Premier Womens League"
        ),
    }.get(fault, CYMRU_NORTH)
    cpd = await _stored(db, "CPD Y Rhyl 1879", elsewhere)
    if fault in ("they met", "linked, but they met"):
        await _played(db, rhyl, cpd, (0, 1), kickoff=SATURDAY, competition=WELSH_CUP)
    if fault == "linked, but they met":
        db.add(
            TeamAlias(
                competition_id=LINKS,
                normalised=cpd.provider_team_id,
                team_id=rhyl.id,
                alias=cpd.name,
            )
        )
    if fault == "both in one league, linked to another club":
        other = await _stored(db, "Prestatyn Town", CYMRU_NORTH)
        db.add(
            TeamAlias(
                competition_id=LINKS,
                normalised=cpd.provider_team_id,
                team_id=other.id,
                alias=cpd.name,
            )
        )
    if fault.startswith("both in one league"):
        rival = await _stored(db, "Holyhead Hotspur", CYMRU_NORTH)
        await _played(db, rhyl, rival, (1, 1), kickoff=SATURDAY, competition=CYMRU_NORTH)
        await _played(
            db, rival, cpd, (0, 2), kickoff=SATURDAY + timedelta(days=7), competition=CYMRU_NORTH
        )
    newer = {"unknown": "oa:0", "itself": rhyl.provider_team_id}.get(fault, cpd.provider_team_id)

    with pytest.raises(PairRefused):
        await named_pairs(db, [(rhyl.provider_team_id, newer)])
