"""Taking a league table from Wikipedia only when it agrees with our results (Batch 277).

The pages in ``fixtures/wikipedia`` are real. Serie A is the one that matters most: on that
morning the page had Juventus 4-0 Venezia as a 10-0 defeat, which put Juventus 9th, not 6th,
and lifted Venezia off the bottom.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator, Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from src import scheduler
from src.config import FootballDataProviderName, FootballTablesProviderName, settings
from src.models.fixture import Fixture
from src.models.match import Match
from src.models.standing import Standing
from src.models.team import Team, TeamAlias
from src.models.two_game import ProviderSnapshot
from src.services import notification_triggers
from src.services.football_data import (
    CompetitionTable,
    FootballSweep,
    league_tables,
    sync_table,
)
from src.services.football_provider import (
    CompetitionKey,
    FootballDataAPIError,
    LeagueTable,
    TableRow,
    TeamRef,
)
from src.services.notification_triggers import notify_tables_overdue
from src.services.published_tables import (
    Placed,
    TableRefused,
    TableSweep,
    agreed_table,
    overdue_tables,
    sync_published_tables,
)
from src.services.team_matching import normalise_name
from src.services.wikipedia_tables import (
    Meeting,
    ScoresTable,
    TotalsTable,
    WikipediaTables,
    read_tables,
)

PAGES_DIR = Path(__file__).parent / "fixtures" / "wikipedia"
NOW = datetime(2026, 11, 24, 6, 30)
LAST_MONTH = NOW - timedelta(days=30)


def _page(name: str) -> str:
    return (PAGES_DIR / name).read_text()


def _club(name: str) -> Team:
    return Team(
        id=uuid.uuid4(),
        provider_team_id=f"fm-{uuid.uuid4().hex[:12]}",
        name=name,
        short_name="",
        normalised_name=normalise_name(name),
    )


def _match(
    home: Team, away: Team, score: tuple[int, int] | None, kickoff: datetime = LAST_MONTH
) -> Match:
    """A stored match: finished when it has a score, and still to be settled when it has none."""
    return Match(
        home_team_id=home.id,
        away_team_id=away.id,
        home_goals=score[0] if score else None,
        away_goals=score[1] if score else None,
        finished=score is not None,
        kickoff_utc=kickoff,
    )


def _agree(
    source: str,
    clubs: Iterable[Team],
    matches: Iterable[Match],
    *,
    spellings: Mapping[str, uuid.UUID] | None = None,
) -> tuple[list[Placed], list[str]]:
    stored = sorted(matches, key=lambda match: match.kickoff_utc)
    return agreed_table(read_tables(source), list(clubs), spellings or {}, stored, NOW)


def _shown(placed: Sequence[Placed]) -> list[tuple[int, str, int]]:
    return [(club.line.position, club.team.name, club.line.points) for club in placed]


# ── Real pages ─────────────────────────────────────────────────────────────────


def _stored_from(
    tables: Sequence[ScoresTable | TotalsTable], ours: Mapping[str, str] | None = None
) -> tuple[dict[str, Team], dict[Meeting, Match]]:
    """Clubs under the names we store, and every score on the page as a result of ours."""
    clubs = {
        code: _club((ours or {}).get(club.name, club.name))
        for table in tables
        for code, club in table.clubs.items()
    }
    matches = {
        meeting: _match(clubs[meeting.home], clubs[meeting.away], score)
        for table in tables
        if isinstance(table, ScoresTable)
        for meeting, score in table.scores.items()
    }
    return clubs, matches


def test_a_vandalised_score_is_put_right_from_our_own_result() -> None:
    source = _page("serie-a-2026-11-24.wikitext")
    ours = {"Inter Milan": "Inter", "AC Milan": "Milan"}
    clubs, matches = _stored_from(read_tables(source), ours)
    match = matches[Meeting("JUV", "VEN")]
    match.home_goals, match.away_goals = 4, 0

    placed, corrected = _agree(source, clubs.values(), matches.values())

    assert corrected == ["Juventus v Venezia: 4-0, page has 0-10"]
    assert _shown(placed)[:3] == [(1, "Lazio", 32), (2, "Roma", 30), (3, "Inter", 29)]
    assert (6, "Juventus", 21) in _shown(placed)
    assert _shown(placed)[-1] == (20, "Venezia", 6)


def test_typed_in_figures_are_taken_when_they_are_our_results() -> None:
    """74 results as production holds them. The page is one match ahead of us, and it has
    the five points Edinburgh City lost, which no result could tell us."""
    stored = re.findall(
        r"^(\S+) (.+?) (\d+)-(\d+) (.+)$", _page("scottish-league-two-results.txt"), re.MULTILINE
    )
    clubs = {name: _club(name) for _, home, _, _, away in stored for name in (home, away)}
    matches = [
        _match(clubs[home], clubs[away], (int(scored), int(conceded)), datetime.fromisoformat(day))
        for day, home, scored, conceded, away in stored
    ]
    assert (len(clubs), len(matches)) == (10, 74)

    source = _page("scottish-league-two-2026-11-24.wikitext")
    placed, corrected = _agree(source, clubs.values(), matches)

    assert corrected == []
    assert [position for position, _, _ in _shown(placed)] == list(range(1, 11))
    assert _shown(placed)[0] == (1, "Stranraer", 33)
    assert _shown(placed)[8] == (9, "Edinburgh City", 15)
    assert "Spartans FC" in {club.team.name for club in placed}  # "The Spartans" on the page


def test_a_league_in_two_halves_keeps_both_under_our_names_for_them() -> None:
    source = _page("lowland-league-2026-12-19.wikitext")
    clubs, matches = _stored_from(read_tables(source))
    placed, corrected = _agree(source, clubs.values(), matches.values())
    assert corrected == []
    assert [club.section for club in placed] == ["East"] * 16 + ["West"] * 17
    leaders = [(club.section, club.team.name) for club in placed if club.line.position == 1]
    assert leaders == [("East", "Tranent"), ("West", "Clydebank")]


def test_once_a_league_has_split_only_the_tables_after_it_count() -> None:
    source = _page("cymru-premier-2026-07-01.wikitext")
    clubs, _ = _stored_from(read_tables(source))
    placed, _ = _agree(source, clubs.values(), [])
    assert [club.line.position for club in placed] == list(range(1, 13))
    assert {club.section for club in placed} == {""}
    # Third with 38 points when the league split, and sixth with 41 when it ended.
    assert (6, "Penybont", 41) in _shown(placed)
    assert (7, "Haverfordwest County", 48) in _shown(placed)


# ── A page that lists every score ──────────────────────────────────────────────

CODES = "ABCD"
#: Every home and away meeting of four clubs, as both sides have it unless a test says not.
RESULTS: dict[tuple[str, str], tuple[int, int]] = {
    ("A", "B"): (2, 0),
    ("A", "C"): (1, 0),
    ("A", "D"): (3, 1),
    ("B", "A"): (0, 0),
    ("B", "C"): (2, 1),
    ("B", "D"): (1, 0),
    ("C", "A"): (0, 1),
    ("C", "B"): (1, 1),
    ("C", "D"): (2, 0),
    ("D", "A"): (0, 2),
    ("D", "B"): (1, 3),
    ("D", "C"): (0, 0),
}


@pytest.fixture
def clubs() -> dict[str, Team]:
    return {code: _club(f"{code} Town") for code in CODES}


@pytest.fixture
def ours(clubs: dict[str, Team]) -> dict[tuple[str, str], Match]:
    return {
        (home, away): _match(clubs[home], clubs[away], score)
        for (home, away), score in RESULTS.items()
    }


def _scores_page(
    *params: str, codes: str = CODES, results: Mapping[tuple[str, str], str] | None = None
) -> str:
    scores = {pair: f"{home}–{away}" for pair, (home, away) in RESULTS.items()} | dict(
        results or {}
    )
    body = [
        *(f"name_{code}=[[{code} Town F.C.|{code} Town]]" for code in codes),
        "auto_generate_standings=yes",
        *(f"match_{home}_{away}={score}" for (home, away), score in scores.items() if score),
        *params,
    ]
    return "{{#invoke:Sports table|main|style=WDL\n|" + "\n|".join(body) + "\n}}"


WRONG = {("A", "B"): "0–2", ("A", "C"): "0–1", ("A", "D"): "1–3", ("B", "A"): "5–0"}


def test_up_to_three_wrong_scores_are_put_right(
    clubs: dict[str, Team], ours: dict[tuple[str, str], Match]
) -> None:
    three = dict(list(WRONG.items())[:3])
    placed, corrected = _agree(_scores_page(results=three), clubs.values(), ours.values())
    right, _ = _agree(_scores_page(), clubs.values(), ours.values())
    assert len(corrected) == 3
    assert (
        _shown(placed)
        == _shown(right)
        == [
            (1, "A Town", 16),
            (2, "B Town", 11),
            (3, "C Town", 5),
            (4, "D Town", 1),
        ]
    )


def test_a_fourth_wrong_score_refuses_the_page(
    clubs: dict[str, Team], ours: dict[tuple[str, str], Match]
) -> None:
    with pytest.raises(TableRefused, match="4 of its scores differ"):
        _agree(_scores_page(results=WRONG), clubs.values(), ours.values())


def test_a_score_the_page_explains_is_left_as_it_is_and_not_counted(
    clubs: dict[str, Team], ours: dict[tuple[str, str], Match]
) -> None:
    """A match the league awarded 0-3 after we had stored 2-0, beside three wrong ones."""
    awarded = {**WRONG, ("A", "B"): "0–3"}
    page = _scores_page("match_A_B_note=Awarded to B.", results=awarded)
    placed, corrected = _agree(page, clubs.values(), ours.values())
    assert len(corrected) == 3
    assert not any("B Town: 2-0" in change for change in corrected)
    assert _shown(placed)[0] == (1, "B Town", 14)


def test_a_note_on_a_match_the_page_has_no_score_for_explains_nothing(
    clubs: dict[str, Team], ours: dict[tuple[str, str], Match]
) -> None:
    page = _scores_page("match_D_C_note=Postponed.", results={("D", "C"): ""})
    placed, corrected = _agree(page, clubs.values(), ours.values())
    assert corrected == ["D Town v C Town: 0-0, page has no score"]
    assert {club.line.played for club in placed} == {6}


@pytest.mark.parametrize(("days_ago", "counted"), [(1, 0), (5, 1)])
def test_a_result_the_page_lacks_is_filled_in_and_counts_once_it_is_old(
    clubs: dict[str, Team],
    ours: dict[tuple[str, str], Match],
    days_ago: int,
    counted: int,
) -> None:
    ours["D", "C"].kickoff_utc = NOW - timedelta(days=days_ago)
    page = _scores_page(results={("D", "C"): ""})
    placed, corrected = _agree(page, clubs.values(), ours.values())
    assert len(corrected) == counted
    assert {club.line.played for club in placed} == {6}


def test_a_page_nobody_keeps_up_is_refused(
    clubs: dict[str, Team], ours: dict[tuple[str, str], Match]
) -> None:
    gone = {("D", "A"): "", ("D", "B"): "", ("D", "C"): "", ("C", "D"): ""}
    for pair in gone:
        ours[pair].kickoff_utc = NOW - timedelta(days=5)
    with pytest.raises(TableRefused, match="page has no score"):
        _agree(_scores_page(results=gone), clubs.values(), ours.values())


def test_a_score_for_a_match_still_to_come_is_not_a_result(
    clubs: dict[str, Team], ours: dict[tuple[str, str], Match]
) -> None:
    ours["D", "C"] = _match(clubs["D"], clubs["C"], None, NOW + timedelta(days=3))
    placed, corrected = _agree(_scores_page(), clubs.values(), ours.values())
    assert corrected == ["D Town v C Town: not played yet, page has 0-0"]
    assert {club.team.name: club.line.played for club in placed}["D Town"] == 5


def test_a_score_we_have_not_read_yet_is_taken_from_the_page(
    clubs: dict[str, Team], ours: dict[tuple[str, str], Match]
) -> None:
    ours["D", "C"] = _match(clubs["D"], clubs["C"], None, NOW - timedelta(hours=14))
    del ours["D", "B"]
    placed, corrected = _agree(_scores_page(), clubs.values(), ours.values())
    assert corrected == []
    assert {club.line.played for club in placed} == {6}


def test_clubs_that_meet_twice_at_a_ground_are_compared_meeting_by_meeting(
    clubs: dict[str, Team],
) -> None:
    """The first two are the league's. The third is a play-off, which is not in the table."""
    a, b = clubs["A"], clubs["B"]
    matches = [
        _match(a, b, (1, 0), NOW - timedelta(days=60)),
        _match(a, b, (2, 2), NOW - timedelta(days=30)),
        _match(a, b, (0, 4), NOW - timedelta(days=10)),
    ]
    page = (
        "{{#invoke:Sports table|main|legs=2|auto_generate_standings=yes"
        "|name_A=A Town|name_B=B Town|match1_A_B=1–0|match2_A_B=3–3}}"
    )
    placed, corrected = _agree(page, [a, b], matches)
    assert corrected == ["A Town v B Town: 2-2, page has 3-3"]
    assert _shown(placed) == [(1, "A Town", 4), (2, "B Town", 1)]


# ── A page whose figures are typed in ──────────────────────────────────────────


def _totals_page(
    *params: str,
    without: Iterable[tuple[str, str]] = (),
    instead: Mapping[tuple[str, str], tuple[int, int]] | None = None,
    order: str = "",
) -> str:
    """The table these results make, worked out here and typed in as an editor would."""
    results = {
        pair: s for pair, s in (RESULTS | dict(instead or {})).items() if pair not in without
    }
    figures: dict[str, dict[str, int]] = {}
    for code in CODES:
        mine = [(h, a) for (home, _), (h, a) in results.items() if home == code]
        mine += [(a, h) for (_, away), (h, a) in results.items() if away == code]
        figures[code] = {
            "win": sum(x > y for x, y in mine),
            "draw": sum(x == y for x, y in mine),
            "loss": sum(x < y for x, y in mine),
            "gf": sum(x for x, _ in mine),
            "ga": sum(y for _, y in mine),
        }

    def rank(code: str) -> tuple[int, int]:
        line = figures[code]
        return 3 * line["win"] + line["draw"], line["gf"] - line["ga"]

    order = order or "".join(sorted(CODES, key=rank, reverse=True))
    body = [
        *(f"team{place}={code}" for place, code in enumerate(order, 1)),
        *(f"name_{code}={code} Town" for code in CODES),
        *(f"{key}_{code}={n}" for code, line in figures.items() for key, n in line.items()),
        *params,
    ]
    return "{{#invoke:Sports table|main|style=WDL\n|" + "\n|".join(body) + "\n}}"


def test_typed_in_figures_that_do_not_add_up_are_refused(
    clubs: dict[str, Team], ours: dict[tuple[str, str], Match]
) -> None:
    placed, _ = _agree(_totals_page(), clubs.values(), ours.values())
    assert _shown(placed)[0] == (1, "A Town", 16)
    for one_wrong_figure in ("win_A=7", "draw_D=2", "gf_C=50"):
        with pytest.raises(TableRefused, match="do not add up"):
            _agree(_totals_page(one_wrong_figure), clubs.values(), ours.values())


def test_one_result_the_league_decided_is_taken_as_published(
    clubs: dict[str, Team], ours: dict[tuple[str, str], Match]
) -> None:
    """D v C ended 0-0 and was awarded to D, so two clubs' figures are not our results."""
    page = _totals_page(instead={("D", "C"): (3, 0)})
    placed, corrected = _agree(page, clubs.values(), ours.values())
    assert corrected == []
    assert _shown(placed)[2:] == [(3, "C Town", 4), (4, "D Town", 3)]


def test_figures_that_differ_for_a_third_club_are_refused(
    clubs: dict[str, Team], ours: dict[tuple[str, str], Match]
) -> None:
    page = _totals_page(instead={("D", "C"): (3, 0), ("D", "B"): (2, 2)})
    with pytest.raises(TableRefused, match="differ from our results for B Town, C Town, D Town"):
        _agree(page, clubs.values(), ours.values())


@pytest.mark.parametrize(("days_ago", "taken"), [(3, True), (5, False)])
def test_typed_in_figures_may_be_a_few_days_behind_and_no_more(
    clubs: dict[str, Team], ours: dict[tuple[str, str], Match], days_ago: int, taken: bool
) -> None:
    ours["D", "C"].kickoff_utc = NOW - timedelta(days=days_ago)
    page = _totals_page(without=[("D", "C")])
    if taken:
        placed, _ = _agree(page, clubs.values(), ours.values())
        assert {club.line.played for club in placed} == {5, 6}
    else:
        with pytest.raises(TableRefused, match="is missing .* match of 2026-11-19"):
            _agree(page, clubs.values(), ours.values())


def test_figures_ahead_of_ours_can_only_be_higher(
    clubs: dict[str, Team], ours: dict[tuple[str, str], Match]
) -> None:
    """The page has the last round, which we have not read: fine. Not if it also has fewer
    goals than we hold for clubs whose matches we do."""
    for pair in (("D", "C"), ("B", "A")):
        ours[pair] = _match(clubs[pair[0]], clubs[pair[1]], None, NOW - timedelta(hours=14))
    placed, _ = _agree(_totals_page(), clubs.values(), ours.values())
    assert {club.line.played for club in placed} == {6}

    fewer = {("A", "D"): (2, 0), ("B", "C"): (1, 0)}
    with pytest.raises(TableRefused, match="differ from our results"):
        _agree(_totals_page(instead=fewer), clubs.values(), ours.values())


def test_typed_in_places_must_follow_the_points_except_across_a_split(
    clubs: dict[str, Team], ours: dict[tuple[str, str], Match]
) -> None:
    """B has 11 points and C has 5. C can only be above B when the league was cut there."""
    with pytest.raises(TableRefused, match="order does not follow its points"):
        _agree(_totals_page(order="ACBD"), clubs.values(), ours.values())
    page = _totals_page("split2=yes", order="ACBD")
    placed, _ = _agree(page, clubs.values(), ours.values())
    assert [name for _, name, _ in _shown(placed)] == ["A Town", "C Town", "B Town", "D Town"]


# ── Whose table it is ──────────────────────────────────────────────────────────


def test_a_page_that_leaves_a_club_out_is_refused_by_name(
    clubs: dict[str, Team], ours: dict[tuple[str, str], Match]
) -> None:
    without_d = {pair: "" for pair in RESULTS if "D" in pair}
    with pytest.raises(TableRefused, match="it leaves out D Town"):
        _agree(_scores_page(codes="ABC", results=without_d), clubs.values(), ours.values())


def test_a_page_with_a_club_we_do_not_hold_is_refused_by_name(
    clubs: dict[str, Team], ours: dict[tuple[str, str], Match]
) -> None:
    page = _scores_page("name_E=Entirely Different United")
    with pytest.raises(TableRefused, match="no match for: Entirely Different United"):
        _agree(page, clubs.values(), ours.values())


def test_a_club_is_known_by_its_article_or_by_a_spelling_already_learned(
    clubs: dict[str, Team], ours: dict[tuple[str, str], Match]
) -> None:
    """One page name is nothing like ours but links to it; another was learned from the odds."""
    page = _scores_page("name_A=[[A Town F.C.|The Zebras]]", "name_B=Quite Another Name")
    learned = {normalise_name("Quite Another Name"): clubs["B"].id}
    placed, _ = _agree(page, clubs.values(), ours.values(), spellings=learned)
    assert _shown(placed)[:2] == [(1, "A Town", 16), (2, "B Town", 11)]


def test_two_tables_that_share_places_need_names_we_know() -> None:
    west = "{{#invoke:Sports table|main|auto_generate_standings=yes|name_C=C Town|name_D=D Town"
    east = "{{#invoke:Sports table|main|auto_generate_standings=yes|name_A=A Town|name_B=B Town"
    clubs = [_club(f"{code} Town") for code in CODES]
    placed, _ = _agree(
        f"{east}|section=Lowland League East}}}}{west}|section=Lowland League West}}}}", clubs, []
    )
    assert [club.section for club in placed] == ["East", "East", "West", "West"]
    with pytest.raises(TableRefused, match="share places"):
        _agree(f"{east}|section=Lowland League East}}}}{west}|section=<b>X</b>}}}}", clubs, [])


def test_a_club_in_two_tables_that_are_not_the_same_clubs_is_refused() -> None:
    first = "{{#invoke:Sports table|main|auto_generate_standings=yes|name_A=A Town|name_B=B Town}}"
    second = "{{#invoke:Sports table|main|auto_generate_standings=yes|name_B=B Town|name_C=C Town}}"
    with pytest.raises(TableRefused, match="a club is in two of its tables"):
        _agree(first + second, [_club(f"{code} Town") for code in "ABC"], [])


# ── Storing it ─────────────────────────────────────────────────────────────────
#
# In a season far ahead, so that rows other modules commit are never among the fixtures.

SEASON = 2031
MORNING = datetime(2031, 11, 24, 6, 30)
SINCE = date(2031, 10, 25)
SERIE_A = CompetitionKey(slug="italy-serie-a", name="Italy - Serie A")
LIGA = CompetitionKey(slug="spain-laliga", name="Spain - LaLiga")
LOWLAND = CompetitionKey(slug="scotland-lowland-league", name="Scotland - Lowland League")
CUP = CompetitionKey(slug="italy-coppa-italia", name="Italy - Coppa Italia")


@pytest_asyncio.fixture
async def db(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Rolls back on exit: nothing here is ever committed."""
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        try:
            yield session
        finally:
            await session.rollback()


async def _on_the_cards(db: AsyncSession, competition: CompetitionKey) -> None:
    db.add(
        Fixture(
            provider_event_id=f"test-{uuid.uuid4().hex[:12]}",
            competition_id=competition.slug,
            competition=competition.name,
            home="Home",
            away="Away",
            kickoff_utc=MORNING + timedelta(days=4),
        )
    )
    await db.flush()


async def _season(
    db: AsyncSession,
    competition: CompetitionKey,
    *,
    read_at: datetime | None = MORNING,
    results: Mapping[tuple[str, str], tuple[int, int]] = RESULTS,
) -> dict[str, Team]:
    """Four clubs, a season of results, a fixture on the cards, and when they were last read."""
    await _on_the_cards(db, competition)
    clubs = {code: _club(f"{code} Town") for code in CODES}
    for club in clubs.values():
        club.competition_id = competition.slug
    db.add_all(clubs.values())
    await db.flush()
    db.add(
        TeamAlias(
            competition_id=competition.slug,
            normalised="an odds spelling",
            team_id=clubs["A"].id,
            alias="An Odds Spelling",
        )
    )
    for (home, away), score in results.items():
        match = _match(clubs[home], clubs[away], score, MORNING - timedelta(days=30))
        match.provider_match_id = f"test-{uuid.uuid4().hex[:12]}"
        match.competition_id, match.competition = competition.slug, competition.name
        match.season = SEASON
        db.add(match)
    if read_at is not None:
        db.add(
            ProviderSnapshot(
                key=f"football-results:v1:{competition.slug}",
                payload={"matches": len(results)},
                observed_at=read_at,
                expires_at=datetime.max,
            )
        )
    await db.flush()
    return clubs


def _wikipedia(
    pages: Mapping[str, str], asked: list[httpx.Request] | None = None
) -> WikipediaTables:
    async def dispatch(request: httpx.Request) -> httpx.Response:
        if asked is not None:
            asked.append(request)
        rows = [
            {"title": title, "revisions": [{"slots": {"main": {"content": pages[title]}}}]}
            if title in pages
            else {"title": title, "missing": True}
            for title in request.url.params["titles"].split("|")
        ]
        return httpx.Response(200, json={"query": {"pages": rows}})

    return WikipediaTables(httpx.AsyncClient(transport=httpx.MockTransport(dispatch)))


async def _renew(db: AsyncSession, reader: WikipediaTables) -> TableSweep:
    return await sync_published_tables(db, reader, season=SEASON, since=SINCE, now=MORNING)


async def _stored(db: AsyncSession, competition: CompetitionKey) -> CompetitionTable | None:
    found = await league_tables(db, [competition], season=SEASON, form_matches=5)
    return found[0] if found else None


async def test_an_agreed_table_is_stored_with_whom_to_credit(db: AsyncSession) -> None:
    clubs = await _season(db, SERIE_A)
    page = _scores_page("name_A=An Odds Spelling", "adjust_points_A=-6")
    sweep = await _renew(db, _wikipedia({"2031–32 Serie A": page}))
    assert (sweep.taken, sweep.refused) == (["italy-serie-a"], {})

    table = await _stored(db, SERIE_A)
    assert table is not None
    # Our names and our clubs, with the deduction only the page could tell us.
    assert [(row.position, row.team, row.points) for row in table.rows] == [
        (1, "B Town", 11),
        (2, "A Town", 10),
        (3, "C Town", 5),
        (4, "D Town", 1),
    ]
    assert {row.team_id for row in table.rows} == {str(club.id) for club in clubs.values()}
    assert {row.section for row in table.rows} == {""}
    assert table.model_dump(mode="json")["source"] == {
        "name": "Wikipedia",
        "url": "https://en.wikipedia.org/wiki/2031%E2%80%9332_Serie_A",
        "licence": "CC BY-SA 4.0",
        "licence_url": "https://creativecommons.org/licenses/by-sa/4.0/",
    }


async def test_a_refused_page_leaves_the_last_good_table_and_its_date(db: AsyncSession) -> None:
    await _season(db, SERIE_A)
    await _renew(db, _wikipedia({"2031–32 Serie A": _scores_page()}))
    good = await _stored(db, SERIE_A)

    page = _scores_page(results=WRONG)
    sweep = await _renew(db, _wikipedia({"2031–32 Serie A": page}))
    assert list(sweep.refused) == ["italy-serie-a"]
    assert sweep.carried_nothing
    assert await _stored(db, SERIE_A) == good


async def test_the_sections_of_a_league_are_stored_and_shown_one_after_the_other(
    db: AsyncSession,
) -> None:
    await _season(db, LOWLAND, results={("A", "B"): (1, 0), ("D", "C"): (2, 0)})
    table = (
        "{{{{#invoke:Sports table|main|auto_generate_standings=yes|section=Lowland League {}}}}}"
    )
    west = table.format("West|name_A=A Town|name_B=B Town|match_A_B=1–0")
    east = table.format("East|name_C=C Town|name_D=D Town|match_D_C=2–0")
    sweep = await _renew(db, _wikipedia({"2031–32 Lowland Football League": west + east}))
    assert sweep.taken == ["scotland-lowland-league"]
    shown = await _stored(db, LOWLAND)
    assert shown is not None
    assert [(row.section, row.position, row.team) for row in shown.rows] == [
        ("East", 1, "D Town"),
        ("East", 2, "C Town"),
        ("West", 1, "A Town"),
        ("West", 2, "B Town"),
    ]


@pytest.mark.parametrize("read_at", [None, MORNING - timedelta(days=8)])
async def test_a_table_is_not_renewed_without_fresh_results_to_check_it(
    db: AsyncSession, read_at: datetime | None
) -> None:
    await _season(db, SERIE_A, read_at=read_at)
    sweep = await _renew(db, _wikipedia({"2031–32 Serie A": _scores_page()}))
    assert "too old to check" in sweep.refused["italy-serie-a"]
    assert await _stored(db, SERIE_A) is None


async def test_one_league_that_fails_costs_the_others_nothing(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A page with an unreadable table, and a database error part-way through another."""
    await _season(db, SERIE_A)
    await _season(db, LIGA)
    await _season(db, LOWLAND)
    real = sync_table

    async def failing(session: AsyncSession, table: LeagueTable) -> int:
        stored = await real(session, table)
        if table.competition == LIGA:
            raise RuntimeError("the connection went away")
        return stored

    monkeypatch.setattr("src.services.published_tables.sync_table", failing)
    sweep = await _renew(
        db,
        _wikipedia(
            {
                "2031–32 Serie A": _scores_page(),
                "2031–32 La Liga": _scores_page(),
                "2031–32 Lowland Football League": _scores_page("winpoints=2"),
            }
        ),
    )
    assert sweep.taken == ["italy-serie-a"]
    assert sweep.refused == {
        "scotland-lowland-league": "it uses winpoints",
        "spain-laliga": "it could not be stored",
    }
    assert not sweep.carried_nothing
    assert await _stored(db, SERIE_A) is not None
    assert await _stored(db, LIGA) is None


async def test_only_competitions_on_the_cards_that_have_a_page_are_asked_for(
    db: AsyncSession,
) -> None:
    await _on_the_cards(db, CUP)
    asked: list[httpx.Request] = []
    assert await _renew(db, _wikipedia({}, asked)) == TableSweep()
    assert asked == []

    await _season(db, SERIE_A)
    sweep = await _renew(db, _wikipedia({}, asked))
    [request] = asked
    assert request.url.params["titles"] == "2031–32 Serie A|Template:2031–32 Serie A table"
    assert sweep.refused == {"italy-serie-a": "no page has it"}


async def test_a_season_that_has_not_started_is_neither_a_table_nor_a_refusal(
    db: AsyncSession,
) -> None:
    await _season(db, SERIE_A)
    played = (await db.scalars(select(Match).where(Match.competition_id == SERIE_A.slug))).all()
    for match in played:
        match.finished, match.home_goals, match.away_goals = False, None, None
        match.kickoff_utc = MORNING + timedelta(days=10)
    await db.flush()
    nothing_yet = _scores_page(results=dict.fromkeys(RESULTS, ""))
    sweep = await _renew(db, _wikipedia({"2031–32 Serie A": nothing_yet}))
    assert (sweep.not_started, sweep.refused) == (["italy-serie-a"], {})
    assert not sweep.carried_nothing
    assert await _stored(db, SERIE_A) is None


async def test_wikipedia_not_answering_is_the_whole_runs_failure(db: AsyncSession) -> None:
    await _season(db, SERIE_A)
    down = httpx.MockTransport(lambda _: httpx.Response(503))
    with pytest.raises(FootballDataAPIError):
        await _renew(db, WikipediaTables(httpx.AsyncClient(transport=down)))


async def test_a_table_from_another_source_drops_the_credit(db: AsyncSession) -> None:
    clubs = await _season(db, SERIE_A)
    await _renew(db, _wikipedia({"2031–32 Serie A": _scores_page()}))
    ref = TeamRef(provider_team_id=clubs["A"].provider_team_id, name="A Town")
    row = TableRow(
        position=1,
        team=ref,
        played=1,
        won=1,
        drawn=0,
        lost=0,
        goals_for=1,
        goals_against=0,
        points=3,
    )
    await sync_table(db, LeagueTable(competition=SERIE_A, season=SEASON, rows=[row]))
    table = await _stored(db, SERIE_A)
    assert table is not None
    assert (len(table.rows), table.source) == (1, None)


# ── Noticing when one stops ────────────────────────────────────────────────────


async def _standing(db: AsyncSession, club: Team, at: datetime) -> None:
    db.add(
        Standing(
            competition_id=club.competition_id or "",
            competition="",
            season=SEASON,
            team_id=club.id,
            position=1,
            played=1,
            points=3,
            updated_at=at,
        )
    )
    await db.flush()


async def _overdue(db: AsyncSession) -> list[str]:
    found = await overdue_tables(db, season=SEASON, since=MORNING.date(), now=MORNING)
    return [competition.slug for competition in found]


async def test_a_table_is_overdue_three_days_after_it_was_last_taken(db: AsyncSession) -> None:
    fresh, stale = await _season(db, SERIE_A), await _season(db, LIGA)
    await _standing(db, fresh["A"], MORNING - timedelta(days=2, hours=23))
    await _standing(db, stale["A"], MORNING - timedelta(days=3, hours=1))
    assert await _overdue(db) == ["spain-laliga"]


async def test_a_table_never_taken_is_overdue_three_days_after_the_first_result(
    db: AsyncSession,
) -> None:
    clubs = await _season(db, SERIE_A)
    assert await _overdue(db) == ["italy-serie-a"]
    for match in (await db.scalars(select(Match).where(Match.season == SEASON))).all():
        match.kickoff_utc = MORNING - timedelta(days=2)
    await db.flush()
    assert await _overdue(db) == []
    assert clubs


async def test_a_league_that_is_over_or_has_no_page_is_never_overdue(db: AsyncSession) -> None:
    await _season(db, SERIE_A)
    await _season(db, CUP)
    last = (await db.scalars(select(Fixture).where(Fixture.competition_id == SERIE_A.slug))).all()
    for fixture in last:
        if fixture.kickoff_utc > MORNING:
            fixture.kickoff_utc = MORNING - timedelta(days=2)
    await db.flush()
    assert await _overdue(db) == []


@pytest.fixture
def pushes(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What one site admin is sent. Each push reaches them unless a test says otherwise."""
    sent: list[str] = []

    async def send(*args: Any, **_: Any) -> int:
        sent.append(args[3])
        return 1

    admin = SimpleNamespace(id=uuid.uuid4(), timezone="Europe/London")
    monkeypatch.setattr(notification_triggers, "_admin_players", AsyncMock(return_value=[admin]))
    monkeypatch.setattr(notification_triggers, "send_notification", send)
    return sent


async def test_the_admins_are_told_about_each_table_once(
    db: AsyncSession, pushes: list[str]
) -> None:
    days = timedelta(days=3)
    assert await notify_tables_overdue(db, [SERIE_A], after=days) is True
    assert pushes == [
        "Italy - Serie A: no new table for over 3 days. Positions leave the cards after 7 days."
    ]
    # The next morning, and the one after with a second table beside it.
    assert await notify_tables_overdue(db, [SERIE_A], after=days) is False
    assert await notify_tables_overdue(db, [SERIE_A, LIGA], after=days) is True
    assert len(pushes) == 2
    assert pushes[1].startswith("Spain - LaLiga: no new table")
    # Serie A is renewed, and then stops again.
    assert await notify_tables_overdue(db, [LIGA], after=days) is False
    assert await notify_tables_overdue(db, [SERIE_A, LIGA], after=days) is True
    assert pushes[2].startswith("Italy - Serie A: no new table")


async def test_a_push_that_reached_nobody_is_tried_again(
    db: AsyncSession, pushes: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """At 06:30 somebody's quiet hours may hold it back."""
    held = AsyncMock(return_value=0)
    with monkeypatch.context() as quiet:
        quiet.setattr(notification_triggers, "send_notification", held)
        assert await notify_tables_overdue(db, [SERIE_A], after=timedelta(days=3)) is False
    held.assert_awaited_once()
    assert await notify_tables_overdue(db, [SERIE_A], after=timedelta(days=3)) is True
    assert len(pushes) == 1


async def test_a_long_list_of_tables_is_cut_short(db: AsyncSession, pushes: list[str]) -> None:
    many = [CompetitionKey(slug=f"league-{n}", name=f"League {n}") for n in range(1, 6)]
    await notify_tables_overdue(db, many, after=timedelta(days=3))
    assert pushes[0].startswith("League 1, League 2, League 3 and 2 more: no new table")


# ── The daily job ──────────────────────────────────────────────────────────────


class _Session:
    """Stands in for ``AsyncSessionLocal``, and notes each commit among the job's steps."""

    def __init__(self, steps: list[str]) -> None:
        self.steps = steps

    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def commit(self) -> None:
        self.steps.append("commit")


@pytest.fixture
def steps(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Both settings on, every step replaced by a note of itself, and nothing going wrong."""
    done: list[str] = []

    def step(name: str, answer: Any) -> Any:
        async def run(*_: Any, **__: Any) -> Any:
            done.append(name)
            if isinstance(answer, Exception):
                raise answer
            return answer

        return run

    results = FootballSweep(attempted=0, reports=[])
    monkeypatch.setattr(settings, "football_data_provider", FootballDataProviderName.oddsapi)
    monkeypatch.setattr(settings, "football_tables_provider", FootballTablesProviderName.wikipedia)
    monkeypatch.setattr(scheduler, "AsyncSessionLocal", lambda: _Session(done))
    monkeypatch.setattr(scheduler.football_session, "acquire", AsyncMock(return_value=object()))
    monkeypatch.setattr(scheduler, "sync_football_data", step("results", results))
    monkeypatch.setattr(
        scheduler, "sync_published_tables", step("tables", TableSweep(taken=["italy-serie-a"]))
    )
    monkeypatch.setattr(scheduler, "overdue_tables", step("overdue", []))
    monkeypatch.setattr(scheduler, "notify_tables_overdue", step("notify", False))
    return done


TABLE_STEPS = ["tables", "commit", "overdue", "notify", "commit"]


async def test_the_daily_job_stores_the_results_before_it_reads_the_tables(
    steps: list[str],
) -> None:
    assert await scheduler.run_sync_football_data() is True
    assert steps == ["results", "commit", *TABLE_STEPS]


@pytest.mark.parametrize(
    ("data", "tables"),
    [
        (FootballDataProviderName.oddsapi, FootballTablesProviderName.none),
        (FootballDataProviderName.none, FootballTablesProviderName.wikipedia),
    ],
)
async def test_tables_are_left_alone_unless_both_settings_are_on(
    steps: list[str],
    monkeypatch: pytest.MonkeyPatch,
    data: FootballDataProviderName,
    tables: FootballTablesProviderName,
) -> None:
    monkeypatch.setattr(settings, "football_data_provider", data)
    monkeypatch.setattr(settings, "football_tables_provider", tables)
    assert await scheduler.run_sync_football_data() is True
    assert steps == ["results", "commit"]


async def test_results_that_fail_do_not_stop_the_tables(
    steps: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scheduler, "sync_football_data", AsyncMock(side_effect=RuntimeError))
    assert await scheduler.run_sync_football_data() is False
    assert steps == TABLE_STEPS


@pytest.mark.parametrize(
    ("sweep", "passes"),
    [
        (TableSweep(refused={"italy-serie-a": "no page has it"}), False),
        (TableSweep(taken=["spain-laliga"], refused={"italy-serie-a": "no page has it"}), True),
        (TableSweep(not_started=["spain-laliga"], refused={"italy-serie-a": "no page"}), True),
        (TableSweep(), True),
    ],
)
async def test_the_run_fails_only_when_every_table_was_refused(
    steps: list[str], monkeypatch: pytest.MonkeyPatch, sweep: TableSweep, passes: bool
) -> None:
    monkeypatch.setattr(scheduler, "sync_published_tables", AsyncMock(return_value=sweep))
    assert await scheduler.run_sync_football_data() is passes
    assert steps[-3:] == ["overdue", "notify", "commit"]


async def test_overdue_tables_are_looked_for_even_when_wikipedia_is_down(
    steps: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    down = AsyncMock(side_effect=FootballDataAPIError("wikipedia could not be read"))
    closed = AsyncMock()
    monkeypatch.setattr(scheduler, "sync_published_tables", down)
    monkeypatch.setattr(WikipediaTables, "close", closed)
    assert await scheduler.run_sync_football_data() is False
    assert steps == ["results", "commit", "overdue", "notify", "commit"]
    closed.assert_awaited_once()


async def test_an_alert_that_cannot_be_sent_fails_the_run_without_losing_the_tables(
    steps: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scheduler, "notify_tables_overdue", AsyncMock(side_effect=RuntimeError))
    assert await scheduler.run_sync_football_data() is False
    assert steps == ["results", "commit", "tables", "commit", "overdue"]
