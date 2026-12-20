"""League tables read from Wikipedia's page source — Batch 277, ADR 0010.

Every league table on these pages is one call to a shared Wikipedia module, with named
parameters, so the source is read instead of the HTML it turns into. The pages use the module
in two ways, and several changed from one to the other during the 2026-27 season, so both are
read for every league:

* **scores**: every match's score is listed and the module works the table out from them. So
  does :meth:`PageTable.lines`, by the same rules. On 19 Dec 2026 its order and shared
  positions matched Wikipedia's own rendering of all 84 tables compared.
* **totals**: each club's wins, draws, losses and goals are typed in, with the order beside
  them.

Nothing here decides whether a table is right; :mod:`src.services.published_tables` does. A
table that uses a feature this reader does not know is refused (:class:`UnreadableTable`), never
half-read.

One request a day. Wikipedia asks callers to say who they are, so the ``User-Agent`` carries
the app's own web address.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx

from src.services.football_provider import FootballDataAPIError

API_URL = "https://en.wikipedia.org/w/api.php"
USER_AGENT = "the-coupon/1.0 (+https://the-coupon-production.vercel.app)"

#: Where each competition's table is, by our own competition id. ``{season}`` is written the way
#: Wikipedia titles one, ``2026–27``. A league's table is kept either on the season's own page or
#: on a template that page includes, and they do move, so both are asked for where both could
#: hold it. The three National League divisions share one page, so only their templates are.
PAGES: dict[str, tuple[str, ...]] = {
    "england-premier-league": (
        "{season} Premier League",
        "Template:{season} Premier League table",
    ),
    "england-championship": (
        "{season} EFL Championship",
        "Template:{season} EFL Championship table",
    ),
    "england-league-one": ("{season} EFL League One", "Template:{season} EFL League One table"),
    "england-league-two": ("{season} EFL League Two", "Template:{season} EFL League Two table"),
    "england-national-league": ("Template:{season} National League table",),
    "england-amateur-national-league-north": ("Template:{season} National League North table",),
    "england-amateur-national-league-south": ("Template:{season} National League South table",),
    "scotland-premiership": (
        "{season} Scottish Premiership",
        "Template:{season} Scottish Premiership table",
    ),
    "scotland-championship": (
        "{season} Scottish Championship",
        "Template:{season} Scottish Championship table",
    ),
    "scotland-league-one": (
        "{season} Scottish League One",
        "Template:{season} Scottish League One table",
    ),
    "scotland-league-two": (
        "{season} Scottish League Two",
        "Template:{season} Scottish League Two table",
    ),
    "scotland-highland-league": ("{season} Highland Football League",),
    "scotland-lowland-league": ("{season} Lowland Football League",),
    "wales-cymru-premier": ("{season} Cymru Premier", "Template:{season} Cymru Premier table"),
    "spain-laliga": ("{season} La Liga", "Template:{season} La Liga table"),
    "italy-serie-a": ("{season} Serie A", "Template:{season} Serie A table"),
    "germany-bundesliga": ("{season} Bundesliga", "Template:{season} Bundesliga table"),
    "france-ligue-1": ("{season} Ligue 1", "Template:{season} Ligue 1 table"),
}

Score = tuple[int, int]


class UnreadableTable(ValueError):
    """The page holds a table this reader cannot be sure it has read correctly."""


@dataclass(frozen=True)
class Page:
    """A page's source, and the title it was found under."""

    title: str
    source: str

    @property
    def url(self) -> str:
        return f"https://en.wikipedia.org/wiki/{quote(self.title.replace(' ', '_'), safe=':')}"


@dataclass(frozen=True)
class PageClub:
    """A club as the page names it: the words printed, and the article they link to."""

    name: str
    article: str


@dataclass(frozen=True)
class Meeting:
    """One match on the page: who is at home, who is away, and which of their games there."""

    home: str
    away: str
    number: int = 1


@dataclass(frozen=True)
class Line:
    """One club's line in a table. ``club`` is the page's own code for it."""

    club: str
    position: int
    won: int
    drawn: int
    lost: int
    goals_for: int
    goals_against: int
    points: int

    @property
    def played(self) -> int:
        return self.won + self.drawn + self.lost


@dataclass(frozen=True)
class TotalsTable:
    """A table whose figures are typed in."""

    section: str
    clubs: Mapping[str, PageClub]
    lines: tuple[Line, ...]
    #: The places after which the table is cut in two, as Scotland's is in April: from then on
    #: a club in the top half stays above one in the bottom half, whatever their points.
    cuts: frozenset[int] = frozenset()


@dataclass(frozen=True)
class ScoresTable:
    """A table the page works out from the scores it lists."""

    section: str
    clubs: Mapping[str, PageClub]
    scores: Mapping[Meeting, Score]
    #: Meetings the page has a note about, which is how it shows a result the league decided.
    noted: frozenset[Meeting]
    #: How many times each pair meets at each ground.
    meetings: int
    #: Points added or, far more often, taken away.
    adjustments: Mapping[str, int]
    #: Where a club stands before any result separates it from another.
    order: tuple[str, ...]
    criteria: tuple[str, ...]
    #: Whether a head-to-head tie-break waits until the clubs level have all met, and whether
    #: they stay level until then (``"freeze"``) or the next one is tried (``"skip"``).
    waits: str = ""
    shares_places: bool = True
    first_place: int = 1
    #: An order, or single places, the page's editors set by hand.
    given_order: tuple[str, ...] = ()
    given_places: Mapping[str, int] = field(default_factory=dict)

    def lines(self, scores: Mapping[Meeting, Score]) -> tuple[Line, ...]:
        """The table these scores make, ranked as the page ranks it.

        Takes the scores instead of using its own, so a table can be worked out again with a
        wrong one put right.
        """
        groups = [[club] for club in self.given_order] or self._ranked(scores)
        lines: list[Line] = []
        for group in groups:
            shared = self.first_place + len(lines)
            for club in group:
                place = shared if self.shares_places else self.first_place + len(lines)
                tally = _tally(club, scores)
                lines.append(
                    Line(
                        club=club,
                        position=self.given_places.get(club, place),
                        won=tally.won,
                        drawn=tally.drawn,
                        lost=tally.lost,
                        goals_for=tally.goals_for,
                        goals_against=tally.goals_against,
                        points=tally.points + self.adjustments.get(club, 0),
                    )
                )
        return tuple(lines)

    def _ranked(self, scores: Mapping[Meeting, Score]) -> list[list[str]]:
        """Clubs in table order. Those the criteria cannot separate share a list."""
        groups = [list(self.order)]
        frozen: set[str] = set()
        for criterion in self.criteria:
            separated: list[list[str]] = []
            for group in groups:
                head_to_head = criterion.startswith("h2h_")
                if len(group) == 1 or group[0] in frozen:
                    separated.append(group)
                elif head_to_head and self.waits and not self._have_all_met(group, scores):
                    if self.waits == "freeze":
                        frozen.update(group)
                    separated.append(group)
                else:
                    value = {
                        club: self._value(criterion, club, group if head_to_head else None, scores)
                        for club in group
                    }
                    separated += [
                        [club for club in group if value[club] == best]
                        for best in sorted(set(value.values()), reverse=True)
                    ]
            groups = separated
        return groups

    def _have_all_met(self, group: Sequence[str], scores: Mapping[Meeting, Score]) -> bool:
        return all(
            Meeting(home, away, number) in scores
            for home in group
            for away in group
            if home != away
            for number in range(1, self.meetings + 1)
        )

    def _value(
        self, criterion: str, club: str, among: list[str] | None, scores: Mapping[Meeting, Score]
    ) -> int:
        """What one criterion gives one club, such as ``gd`` or ``h2h_pts`` or ``aw``."""
        match = _CRITERION.fullmatch(criterion)
        if match is None:
            raise UnreadableTable(f"it ranks clubs by {criterion!r}")
        side, measure = match[1], match[2]
        tally = _tally(club, scores, side=side, among=among)
        if measure == "pts":
            whole_season = among is None and not side
            return tally.points + (self.adjustments.get(club, 0) if whole_season else 0)
        return {
            "gd": tally.goals_for - tally.goals_against,
            "gf": tally.goals_for,
            "ga": tally.goals_against,
            "w": tally.won,
            "d": tally.drawn,
            "l": tally.lost,
        }[measure]


@dataclass
class _Tally:
    won: int = 0
    drawn: int = 0
    lost: int = 0
    goals_for: int = 0
    goals_against: int = 0

    @property
    def points(self) -> int:
        return 3 * self.won + self.drawn

    def add(self, scored: int, conceded: int) -> None:
        self.goals_for += scored
        self.goals_against += conceded
        self.won += scored > conceded
        self.drawn += scored == conceded
        self.lost += scored < conceded


def _tally(
    club: str,
    scores: Mapping[Meeting, Score],
    *,
    side: str = "",
    among: Iterable[str] | None = None,
) -> _Tally:
    """One club's record: all of it, its home (``h``) or away (``a``) half, or ``among`` a few."""
    tally = _Tally()
    for meeting, (home, away) in scores.items():
        if among is not None and not {meeting.home, meeting.away} <= set(among):
            continue
        if meeting.home == club and side != "a":
            tally.add(home, away)
        elif meeting.away == club and side != "h":
            tally.add(away, home)
    return tally


# ── Asking for the pages ───────────────────────────────────────────────────────


class WikipediaTables:
    """The pages that hold our competitions' tables, all in one request."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client or httpx.AsyncClient(timeout=30.0, headers={"User-Agent": USER_AGENT})

    async def close(self) -> None:
        await self._client.aclose()

    async def fetch(self, competition_ids: Iterable[str], season: int) -> dict[str, Page]:
        """The page each competition's table is on, for those that have one.

        Raises :class:`~src.services.football_provider.FootballDataAPIError` when Wikipedia
        cannot be read at all.
        """
        label = f"{season}\u2013{(season + 1) % 100:02d}"
        wanted = {
            slug: [title.format(season=label) for title in PAGES[slug]]
            for slug in competition_ids
            if slug in PAGES
        }
        if not wanted:
            return {}
        query = await self._query([title for titles in wanted.values() for title in titles])
        renamed = {
            row["from"]: row["to"]
            for key in ("normalized", "redirects")
            for row in query.get(key, ())
        }
        sources = {page["title"]: _source(page) for page in query.get("pages", ())}
        found: dict[str, Page] = {}
        for slug, titles in wanted.items():
            for title in titles:
                while title in renamed:
                    title = renamed.pop(title)
                if _CALL.search(sources.get(title, "")):
                    found[slug] = Page(title=title, source=sources[title])
                    break
        return found

    async def _query(self, titles: Sequence[str]) -> dict[str, Any]:
        """One ``action=query`` for the current source of every title."""
        try:
            response = await self._client.get(
                API_URL,
                params={
                    "action": "query",
                    "prop": "revisions",
                    "rvprop": "content",
                    "rvslots": "main",
                    "redirects": "1",
                    "titles": "|".join(titles),
                    "format": "json",
                    "formatversion": "2",
                },
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise FootballDataAPIError(f"wikipedia could not be read: {exc}") from exc
        query = body.get("query") if isinstance(body, dict) else None
        if not isinstance(query, dict) or "continue" in body:
            # An error it describes itself, or a reply it cut short because it was too long.
            raise FootballDataAPIError(f"wikipedia answered without the pages: {str(body)[:200]}")
        return query


def _source(page: Mapping[str, Any]) -> str:
    """A page's text. Empty when there is no such page, or its text has been hidden."""
    for revision in page.get("revisions", ()):
        return str(revision.get("slots", {}).get("main", {}).get("content", ""))
    return ""


# ── Reading a page ─────────────────────────────────────────────────────────────

_CALL = re.compile(r"\{\{\s*#invoke:\s*sports[ _]table\s*\|\s*main\b", re.IGNORECASE)
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_REFERENCE = re.compile(r"<ref\b[^>]*/>|<ref\b.*?</ref>", re.DOTALL | re.IGNORECASE)
_LINK = re.compile(r"\[\[([^\]|]*)(?:\|([^\]]*))?\]\]")
_TEMPLATE = re.compile(r"\{\{[^{}]*\}\}")
_MATCH = re.compile(r"match(\d*)_(.+)")
_CRITERION = re.compile(r"(?:h2h_)?([ha]?)(pts|gd|gf|ga|w|d|l)")
_DASHES = str.maketrans(dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212", "-"))

#: Parameters that change what a table adds up to, or its order, in ways not followed here. No
#: page has used one since August 2026.
_NOT_READ = re.compile(
    r"winpoints|drawpoints|losspoints|goalpoints|rwpoints|show_draw|matches_format"
    r"|external_teams|withdrawn_teams|team_order_start|adjust_g[fa]_.+|rw_.+|matchn\d*_.+",
    re.IGNORECASE,
)


def read_tables(source: str) -> list[ScoresTable | TotalsTable]:
    """Every league table in a page's source, in the order the page shows them."""
    return [table for params in _calls(source) if (table := _table(params)).clubs]


def _calls(source: str) -> Iterator[dict[str, str]]:
    """The parameters of each call to the table module."""
    source = _REFERENCE.sub("", _COMMENT.sub("", source))
    for call in _CALL.finditer(source):
        params = {}
        for part in _parts(source, call.start() + 2):
            key, equals, value = part.partition("=")
            if equals and value.strip():
                params[key.strip()] = value.strip()
        yield params


def _parts(source: str, start: int) -> Iterator[str]:
    """What lies between the ``|`` of the call opened just before ``start``.

    A ``|`` inside a link or another template is part of a value, so the brackets are counted.
    """
    depth, part_start, at = 0, start, start
    while at < len(source):
        pair = source[at : at + 2]
        if pair == "}}" and depth == 0:
            break
        if pair in ("{{", "[["):
            depth, at = depth + 1, at + 2
        elif pair in ("}}", "]]"):
            depth, at = depth - 1, at + 2
        else:
            if source[at] == "|" and depth == 0:
                yield source[part_start:at]
                part_start = at + 1
            at += 1
    yield source[part_start:at]


def _table(params: Mapping[str, str]) -> ScoresTable | TotalsTable:
    unknown = sorted(key for key in params if _NOT_READ.fullmatch(key))
    if unknown or params.get("style", "WDL").upper() != "WDL":
        raise UnreadableTable(f"it uses {', '.join(unknown) or 'style=' + params['style']}")
    clubs = {
        key.removeprefix("name_"): _club(value)
        for key, value in params.items()
        if key.startswith("name_")
    }
    worked_out = _yes(params.get("auto_generate_standings"))
    given = _codes(params.get("team_order", ""))
    numbered = {
        int(key.removeprefix("team")): value
        for key, value in params.items()
        if re.fullmatch(r"team\d+", key)
    }
    if numbered and worked_out:
        raise UnreadableTable("some clubs' places are set by hand")
    given = given or [numbered[place] for place in sorted(numbered)]
    if len(set(given)) < len(given) or not set(given) <= set(clubs):
        raise UnreadableTable("its order names a club twice, or one it does not list")
    places = {
        key.removeprefix("pos_"): int(value)
        for key, value in params.items()
        if key.startswith("pos_") and value.isdecimal()
    }
    adjustments = {
        club: _number(params.get(f"adjust_points_{club}"))
        + _number(params.get(f"startpoints_{club}"))
        for club in clubs
    }
    first_place = _number(params.get("highest_pos")) or 1
    section = params.get("section", "")
    if not worked_out:
        return TotalsTable(
            section=section,
            clubs={club: clubs[club] for club in given},
            lines=tuple(
                _typed_line(club, places.get(club, place), adjustments[club], params)
                for place, club in enumerate(given, first_place)
            ),
            cuts=frozenset(
                int(key.removeprefix("split"))
                for key, value in params.items()
                if re.fullmatch(r"split\d+", key) and _yes(value)
            ),
        )
    if given and set(given) != set(clubs):
        raise UnreadableTable("its order leaves a club out")
    meetings = _number(params.get("legs")) or 1
    scores, noted = _scores(params, clubs, meetings)
    waits = params.get("h2h_after_complete", "").lower()
    return ScoresTable(
        section=section,
        clubs=clubs,
        scores=scores,
        noted=noted,
        meetings=meetings,
        adjustments=adjustments,
        order=_starting_order(clubs, _codes(params.get("default_order", ""))),
        criteria=tuple(
            re.sub(r"\s+", "_", criterion.lower())
            for criterion in _codes(params.get("ranking_criteria", "pts, gd, gf"))
        ),
        waits="freeze" if waits == "freeze" else "skip" if _yes(waits) else "",
        shares_places=_yes(params.get("show_tied_positions", "yes")),
        first_place=first_place,
        given_order=tuple(given),
        given_places=places,
    )


def _typed_line(club: str, position: int, adjustment: int, params: Mapping[str, str]) -> Line:
    won, drawn, lost, goals_for, goals_against = (
        _number(params.get(f"{figure}_{club}")) for figure in ("win", "draw", "loss", "gf", "ga")
    )
    return Line(
        club=club,
        position=position,
        won=won,
        drawn=drawn,
        lost=lost,
        goals_for=goals_for,
        goals_against=goals_against,
        points=3 * won + drawn + adjustment,
    )


def _scores(
    params: Mapping[str, str], clubs: Mapping[str, PageClub], meetings: int
) -> tuple[dict[Meeting, Score], frozenset[Meeting]]:
    """Every score the page counts, and the meetings it has a note about."""
    scores: dict[Meeting, Score] = {}
    noted: set[Meeting] = set()
    for key, value in params.items():
        match = _MATCH.fullmatch(key)
        if match is None or int(match[1] or 1) > meetings or (meetings > 1 and not match[1]):
            continue
        pair = match[2].removesuffix("_note")
        score = _score(value)
        sides = [
            (pair[:cut], pair[cut + 1 :])
            for cut in (at.start() for at in re.finditer("_", pair))
            if pair[:cut] in clubs and pair[cut + 1 :] in clubs
        ]
        if not sides or sides[0][0] == sides[0][1]:
            if score is not None and pair == match[2]:
                raise UnreadableTable(f"it has a score for {pair}, which is not two of its clubs")
            continue
        meeting = Meeting(*sides[0], number=int(match[1] or 1))
        if pair != match[2]:
            noted.add(meeting)
        elif score is not None:
            scores[meeting] = score
    return scores, frozenset(noted)


def _starting_order(clubs: Mapping[str, PageClub], given: Sequence[str]) -> tuple[str, ...]:
    """The order the page sets, then everybody else by name."""
    first = [club for club in given if club in clubs]
    return (*first, *sorted(set(clubs) - set(first), key=lambda club: clubs[club].name.lower()))


def _club(value: str) -> PageClub:
    link = _LINK.search(value)
    if link is None:
        name = html.unescape(_TEMPLATE.sub("", value)).strip()
        return PageClub(name=name, article=name)
    name = html.unescape(link[2] or link[1]).replace("''", "").strip()
    return PageClub(name=name, article=html.unescape(link[1]).strip())


def _codes(value: str) -> list[str]:
    return [code.strip() for code in re.split("[;,]", value) if code.strip()]


def _yes(value: str | None) -> bool:
    return (value or "").strip().lower() in ("yes", "y", "true", "t", "on", "1")


def _number(value: str | None) -> int:
    """A whole number, or nought for anything else, because the page counts that as nought."""
    text = (value or "").strip()
    return int(text) if re.fullmatch(r"[+-]?\d+", text) else 0


def _score(value: str) -> Score | None:
    """``"4\u20130"`` as two numbers, or ``None`` for a match with no score yet."""
    text = re.sub(r"<sup.*?</sup>", "", value, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"</?\w+[^<>]*>", "", text)
    text = _LINK.sub(lambda link: link[2] or link[1], text)
    text = re.sub(r"\[\S+\s+([^\[\]]*)\]", r"\1", text)
    match = re.match(r"\s*(\d+)\s*-+\s*(\d+)", html.unescape(text).translate(_DASHES))
    return (int(match[1]), int(match[2])) if match else None
