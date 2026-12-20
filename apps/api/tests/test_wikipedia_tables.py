"""Reading league tables out of the source of Wikipedia's pages (Batch 277, ADR 0010).

The files in ``fixtures/wikipedia`` are real pages cut to their tables, each naming its page
and its date. What is expected of them is what Wikipedia itself showed for that source.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from src.services.football_provider import FootballDataAPIError
from src.services.wikipedia_tables import (
    API_URL,
    PAGES,
    Line,
    Meeting,
    ScoresTable,
    TotalsTable,
    UnreadableTable,
    WikipediaTables,
    read_tables,
)

PAGES_DIR = Path(__file__).parent / "fixtures" / "wikipedia"


def _page(name: str) -> list[ScoresTable | TotalsTable]:
    return read_tables((PAGES_DIR / f"{name}.wikitext").read_text())


def _lines(table: ScoresTable | TotalsTable) -> tuple[Line, ...]:
    return table.lines(table.scores) if isinstance(table, ScoresTable) else table.lines


def _shown(table: ScoresTable | TotalsTable) -> list[tuple[int, str, int, int, int, int, int]]:
    """Place, club, won, drawn, lost, goal difference and points, as a reader sees them."""
    return [
        (
            line.position,
            table.clubs[line.club].name,
            line.won,
            line.drawn,
            line.lost,
            line.goals_for - line.goals_against,
            line.points,
        )
        for line in _lines(table)
    ]


def _source(*params: str) -> str:
    """A page whose table has these parameters. Clubs are A, B, C and D unless it says."""
    names = [f"name_{code}=[[Club {code} F.C.|{code} Town]]" for code in "ABCD"]
    given = [param for param in params if param.startswith("name_")]
    body = [*(given or names), *(param for param in params if not param.startswith("name_"))]
    return "{{#invoke:Sports table|main|style=WDL\n|" + "\n|".join(body) + "\n}}"


def _scores(*params: str) -> ScoresTable:
    [table] = read_tables(_source("auto_generate_standings=yes", *params))
    assert isinstance(table, ScoresTable)
    return table


def _order(table: ScoresTable) -> list[tuple[int, str]]:
    return [(line.position, line.club) for line in table.lines(table.scores)]


# ── Real pages ─────────────────────────────────────────────────────────────────


def test_a_page_that_lists_its_scores_is_worked_out_as_wikipedia_shows_it() -> None:
    [table] = _page("serie-a-2026-11-24")
    assert isinstance(table, ScoresTable)
    assert _shown(table)[:3] == [
        (1, "Lazio", 10, 2, 0, 19, 32),
        (2, "Roma", 9, 3, 0, 25, 30),
        (3, "Inter Milan", 9, 2, 1, 15, 29),
    ]
    assert _shown(table)[-1] == (20, "Udinese", 1, 3, 8, -13, 6)
    # The vandalised score, read as it stood: putting it right is another module's job.
    assert table.scores[Meeting("JUV", "VEN")] == (0, 10)
    assert table.clubs["JUV"].article == "Juventus FC"


def test_a_page_with_typed_in_figures_is_read_as_it_stands() -> None:
    [table] = _page("scottish-league-two-2026-11-24")
    assert isinstance(table, TotalsTable)
    assert _shown(table)[:2] == [
        (1, "Stranraer", 10, 3, 2, 23, 33),
        (2, "Clyde", 10, 3, 2, 15, 33),
    ]
    # Five points taken away: 5 wins and 5 draws would be 20.
    assert _shown(table)[8] == (9, "Edinburgh City", 5, 5, 5, -2, 15)


def test_a_league_in_two_halves_is_two_tables_that_say_which_they_are() -> None:
    east, west = _page("lowland-league-2026-12-19")
    assert (east.section, len(east.clubs)) == ("Lowland League East", 16)
    assert (west.section, len(west.clubs)) == ("Lowland League West", 17)
    assert _shown(east)[0] == (1, "Tranent", 14, 2, 1, 26, 44)
    assert _shown(west)[0] == (1, "Clydebank", 13, 2, 2, 32, 41)
    assert _shown(west)[-1] == (17, "Dalbeattie Star", 0, 2, 15, -48, 2)


def test_the_tables_after_a_split_carry_on_from_the_place_they_start_at() -> None:
    regular, top, bottom = _page("cymru-premier-2026-07-01")
    assert len(regular.clubs) == 12
    assert [line.position for line in _lines(top)] == [1, 2, 3, 4, 5, 6]
    assert [line.position for line in _lines(bottom)] == [7, 8, 9, 10, 11, 12]
    assert _shown(top)[0] == (1, "The New Saints", 26, 2, 4, 56, 80)
    assert _shown(bottom)[0] == (7, "Haverfordwest County", 14, 6, 12, 5, 48)


def test_a_page_without_a_table_has_none() -> None:
    assert read_tables("'''The 2026–27 season''' is the 100th.\n{{Infobox league|name=X}}") == []


# ── Ranking ────────────────────────────────────────────────────────────────────


def test_clubs_nothing_separates_share_a_place_and_the_next_one_is_skipped() -> None:
    table = _scores("match_A_D=2–0", "match_B_C=1–1", "match_D_B=0–0", "match_C_A=0–0")
    assert _order(table) == [(1, "A"), (2, "B"), (2, "C"), (4, "D")]


def test_a_page_can_ask_for_no_shared_places() -> None:
    table = _scores("show_tied_positions=no", "match_B_C=1–1")
    assert [position for position, _ in _order(table)] == [1, 2, 3, 4]


def test_until_a_result_separates_them_clubs_stand_in_the_given_order_then_by_name() -> None:
    assert [club for _, club in _order(_scores("default_order=C, B"))] == ["C", "B", "A", "D"]


#: A and B are level on points, goal difference and goals, and A won the only meeting so far.
_LEVEL = (
    "ranking_criteria=pts, gd, gf, h2h_pts, w",
    "match_A_B=1–0",
    "match_C_A=1–0",
    "match_B_D=1–0",
)


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ((), [(1, "A"), (2, "B")]),
        # Not until they have met both ways, and the criterion after it has them level.
        (("h2h_after_complete=yes",), [(1, "A"), (1, "B")]),
        (("h2h_after_complete=freeze",), [(1, "A"), (1, "B")]),
        # Met both ways, 1-0 and 2-2, and still level on the season: now it counts.
        (
            ("h2h_after_complete=yes", "match_B_A=2–2", "match_B_C=0–0", "match_D_A=0–0"),
            [(1, "A"), (2, "B")],
        ),
    ],
)
def test_head_to_head_waits_when_the_page_says_so(
    extra: tuple[str, ...], expected: list[tuple[int, str]]
) -> None:
    ab = [place for place in _order(_scores(*_LEVEL, *extra)) if place[1] in "AB"]
    first = ab[0][0]
    assert [(place - first + 1, club) for place, club in ab] == expected


@pytest.mark.parametrize(("waits", "expected"), [("yes", [1, 2]), ("freeze", [1, 1])])
def test_a_frozen_tie_stays_one_where_a_skipped_criterion_moves_on(
    waits: str, expected: list[int]
) -> None:
    """A: one win and two defeats. B: three draws. Level on all but wins, and yet to meet."""
    table = _scores(
        "name_A=A",
        "name_B=B",
        "name_C=C",
        "name_D=D",
        "name_E=E",
        "ranking_criteria=pts, gd, gf, h2h_pts, w",
        f"h2h_after_complete={waits}",
        "match_A_C=2–0",
        "match_D_A=1–0",
        "match_E_A=1–0",
        "match_B_C=1–1",
        "match_B_D=1–1",
        "match_E_B=0–0",
    )
    places = [place for place, club in _order(table) if club in "AB"]
    assert [place - places[0] + 1 for place in places] == expected


@pytest.mark.parametrize(
    ("criterion", "first"),
    [
        ("w", "A"),  # A has the win
        ("d", "B"),  # and B the draws
        ("aw", "A"),
        ("agf", "A"),
        ("hgf", "B"),
        ("h2h_gf", None),  # they have not met, so it says nothing
    ],
)
def test_each_criterion_counts_what_it_is_named_for(criterion: str, first: str | None) -> None:
    table = _scores(
        f"ranking_criteria=pts, {criterion}",
        "match_C_A=0–2",
        "match_B_C=1–1",
        "match_B_D=1–1",
        "match_D_B=1–1",
    )
    order = [(place, club) for place, club in _order(table) if club in "AB"]
    if first is None:
        assert order[0][0] == order[1][0]
    else:
        assert order[0][1] == first
        assert order[0][0] < order[1][0]


def test_points_taken_away_count_in_the_table_but_not_between_two_clubs() -> None:
    table = _scores(
        "ranking_criteria=pts, h2h_pts",
        "match_A_B=1–0",
        "match_C_B=0–1",
        "match_A_D=1–0",
        "adjust_points_A=-3",
    )
    lines = {line.club: line for line in table.lines(table.scores)}
    assert lines["A"].points == 3
    assert (lines["A"].position, lines["B"].position) == (1, 2)


@pytest.mark.parametrize("written", ["−3", "-3 points", "three"])
def test_a_deduction_the_page_itself_cannot_read_is_not_made(written: str) -> None:
    """With a typographic minus, for one: Wikipedia shows the club with all its points."""
    table = _scores("match_A_B=1–0", f"adjust_points_A={written}")
    assert next(line for line in table.lines(table.scores) if line.club == "A").points == 3


def test_points_a_club_starts_with_are_added_to_any_adjustment() -> None:
    table = _scores("startpoints_B=10", "adjust_points_B=-4", "match_B_A=1–0")
    assert next(line for line in table.lines(table.scores) if line.club == "B").points == 9


def test_places_the_editors_set_by_hand_win() -> None:
    table = _scores("match_A_B=1–0", "highest_pos=7", "pos_B=8")
    assert _order(table)[0] == (7, "A")
    assert dict((club, place) for place, club in _order(table))["B"] == 8


def test_a_league_that_meets_twice_at_each_ground_counts_each_numbered_meeting() -> None:
    table = _scores("legs=2", "match1_A_B=1–0", "match2_A_B=3–1", "match_A_B=9–9", "match3_A_B=5–5")
    assert table.scores == {Meeting("A", "B", 1): (1, 0), Meeting("A", "B", 2): (3, 1)}


def test_a_table_can_be_worked_out_again_from_a_corrected_score() -> None:
    table = _scores("match_A_B=0–10")
    corrected = table.lines({Meeting("A", "B"): (4, 0)})
    assert (corrected[0].club, corrected[0].points, corrected[0].goals_for) == ("A", 3, 4)


# ── The source as editors write it ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "written",
    [
        "2–1",
        "2-1",
        " 2 − 1 ",
        "2&ndash;1",
        "2&nbsp;–&nbsp;1",
        "[[Derby of the North|2–1]]",
        "[https://example.org/report 2–1]",
        "<small>2–1</small>",
        '2–1<ref name="report/1" />',
        "2–1<ref>{{cite web |title=2–1 |url=https://example.org}}</ref>",
        "2–1<!-- was 1–2 -->",
        "2–1<sup>a</sup>",
        "<sup>a</sup>2–1",
    ],
)
def test_a_score_is_read_however_it_is_written(written: str) -> None:
    assert _scores(f"match_A_B={written}").scores == {Meeting("A", "B"): (2, 1)}


@pytest.mark.parametrize("written", ["", "a", "null", "15 Jan", "P–P", "[[Derby|15 Jan]]"])
def test_a_match_without_a_score_is_not_a_result(written: str) -> None:
    assert _scores(f"match_A_B={written}").scores == {}


def test_notes_links_and_comments_are_not_mistaken_for_parameters() -> None:
    table = _scores(
        "name_A=[[Club A F.C.|A &amp; District]] {{small|(C)}}",
        "name_B=''[[Club B]]''",
        "name_C=C{{efn|name=c|Plays at D|match_B_A=1–0}}",
        "<!-- |match_B_C=9–0 -->",
        "match_A_B=2–0",
        "match_A_B_note=Awarded. See [[Walkover|the rule]] | {{cite web|title=x}}",
        "match_A_Z_note=Nobody called Z",
    )
    assert table.scores == {Meeting("A", "B"): (2, 0)}
    assert table.noted == {Meeting("A", "B")}
    assert [club.name for club in table.clubs.values()] == ["A & District", "Club B", "C"]


def test_a_reference_named_after_an_address_ends_where_it_ends() -> None:
    """Not at the end of the next one, which would take the score between them with it."""
    table = _scores(
        'match_A_B=2–1<ref name="example.org/report" />',
        "match_B_A=1–0<ref>The other report</ref>",
    )
    assert table.scores == {Meeting("A", "B"): (2, 1), Meeting("B", "A"): (1, 0)}


def test_a_code_with_an_underscore_is_matched_to_its_club() -> None:
    table = _scores("name_A_1=One", "name_B=Two", "match_A_1_B=1–0", "match_B_A_1=2–2")
    assert table.scores == {Meeting("A_1", "B"): (1, 0), Meeting("B", "A_1"): (2, 2)}


# ── What it will not guess at ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "params",
    [
        ("winpoints=2",),
        ("withdrawn_teams=B",),
        ("external_teams=E",),
        ("adjust_gf_A=3",),
        ("matchn_A_B=1–0",),
        ("style=WL",),
        ("ranking_criteria=pts, fair_play",),
        ("team1=A",),
        ("team_order=A, B, C",),
        ("team_order=A, B, C, D, A",),
        ("match_A_Z=1–0",),
        ("match_A_A=1–0",),
    ],
)
def test_a_table_it_cannot_be_sure_of_is_refused(params: tuple[str, ...]) -> None:
    with pytest.raises(UnreadableTable):
        table = _scores(*params)
        table.lines(table.scores)


def test_a_typed_in_table_that_lists_a_club_twice_is_refused() -> None:
    with pytest.raises(UnreadableTable):
        read_tables(_source("team1=A", "team2=A", "win_A=1"))


# ── Asking for the pages ───────────────────────────────────────────────────────


def _reader(
    answer: Callable[[httpx.Request], httpx.Response], asked: list[httpx.Request] | None = None
) -> WikipediaTables:
    async def dispatch(request: httpx.Request) -> httpx.Response:
        if asked is not None:
            asked.append(request)
        return answer(request)

    return WikipediaTables(httpx.AsyncClient(transport=httpx.MockTransport(dispatch)))


def _answer(pages: dict[str, str], **extra: Any) -> Callable[[httpx.Request], httpx.Response]:
    """Wikipedia's reply to a ``query`` for pages of which only ``pages`` exist."""

    def reply(request: httpx.Request) -> httpx.Response:
        titles = request.url.params["titles"].split("|")
        moved = {row["from"]: row["to"] for row in extra.get("redirects", [])}
        rows: list[dict[str, Any]] = []
        for title in dict.fromkeys(moved.get(title, title) for title in titles):
            if title in pages:
                slot = {"main": {"content": pages[title]}}
                rows.append({"title": title, "revisions": [{"slots": slot}]})
            else:
                rows.append({"title": title, "missing": True})
        return httpx.Response(200, json={"query": {"pages": rows, **extra}})

    return reply


async def test_every_competition_is_asked_for_at_once_and_the_app_says_who_it_is() -> None:
    asked: list[httpx.Request] = []
    reader = WikipediaTables()
    agent = reader._client.headers["User-Agent"]
    await reader.close()
    assert agent == "the-coupon/1.0 (+https://the-coupon-production.vercel.app)"

    reader = _reader(_answer({"2026–27 Serie A": _source("match_A_B=1–0")}), asked)
    found = await reader.fetch([*PAGES, "england-fa-cup"], 2026)
    [request] = asked
    assert str(request.url).startswith(API_URL)
    titles = request.url.params["titles"].split("|")
    assert len(titles) <= 50  # the most one request may name
    assert {"2026–27 Serie A", "Template:2026–27 National League North table"} <= set(titles)
    assert list(found) == ["italy-serie-a"]
    assert found["italy-serie-a"].url == "https://en.wikipedia.org/wiki/2026%E2%80%9327_Serie_A"


async def test_the_turn_of_a_century_is_written_as_wikipedia_writes_it() -> None:
    asked: list[httpx.Request] = []
    await _reader(_answer({}), asked).fetch(["italy-serie-a"], 2099)
    assert asked[0].url.params["titles"].startswith("2099–00 Serie A|")


async def test_nothing_is_asked_when_no_competition_has_a_page() -> None:
    asked: list[httpx.Request] = []
    assert await _reader(_answer({}), asked).fetch(["england-fa-cup"], 2026) == {}
    assert asked == []


async def test_the_table_is_found_on_the_template_when_the_article_only_includes_it() -> None:
    pages = {
        "2026–27 Serie A": "==Table==\n{{2026–27 Serie A table}}",
        "Template:2026–27 Serie A table": _source("match_A_B=1–0"),
    }
    found = await _reader(_answer(pages)).fetch(["italy-serie-a"], 2026)
    assert found["italy-serie-a"].title == "Template:2026–27 Serie A table"
    assert found["italy-serie-a"].url == (
        "https://en.wikipedia.org/wiki/Template:2026%E2%80%9327_Serie_A_table"
    )


async def test_the_article_is_taken_when_both_hold_a_table() -> None:
    both = ("2026–27 Serie A", "Template:2026–27 Serie A table")
    reader = _reader(_answer(dict.fromkeys(both, _source("match_A_B=1–0"))))
    assert (await reader.fetch(["italy-serie-a"], 2026))["italy-serie-a"].title == both[0]


async def test_a_page_that_has_moved_is_followed_and_credited_by_its_new_name() -> None:
    reader = _reader(
        _answer(
            {"2026–27 Serie A (men)": _source("match_A_B=1–0")},
            redirects=[{"from": "2026–27 Serie A", "to": "2026–27 Serie A (men)"}],
        )
    )
    found = await reader.fetch(["italy-serie-a"], 2026)
    assert found["italy-serie-a"].title == "2026–27 Serie A (men)"


async def test_a_page_whose_text_is_hidden_costs_nobody_else_their_table() -> None:
    hidden = {"title": "2026–27 La Liga", "revisions": [{"slots": {"main": {"texthidden": True}}}]}
    shown = {"main": {"content": _source("match_A_B=1–0")}}
    rows = [hidden, {"title": "2026–27 Serie A", "revisions": [{"slots": shown}]}]
    reader = _reader(lambda _: httpx.Response(200, json={"query": {"pages": rows}}))
    assert list(await reader.fetch(["spain-laliga", "italy-serie-a"], 2026)) == ["italy-serie-a"]


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(503, text="try later"),
        httpx.Response(200, text="<html>not json</html>"),
        httpx.Response(200, json={"error": {"code": "maxlag", "info": "waiting"}}),
        httpx.Response(200, json=["not", "an", "object"]),
        # A reply cut short would look like pages that do not exist.
        httpx.Response(200, json={"continue": {"rvcontinue": "1|2"}, "query": {"pages": []}}),
    ],
)
async def test_an_answer_without_the_pages_is_an_error(reply: httpx.Response) -> None:
    with pytest.raises(FootballDataAPIError):
        await _reader(lambda _: reply).fetch(["italy-serie-a"], 2026)


async def test_a_connection_that_fails_is_the_same_error() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    with pytest.raises(FootballDataAPIError):
        await _reader(refuse).fetch(["italy-serie-a"], 2026)
