"""Take a league table from Wikipedia only when it agrees with the results we hold.

Batch 277, ADR 0010. Anybody can edit Wikipedia. From 14 Nov to 19 Dec 2026 its Serie A page had
a wrong score for Juventus 4-0 Venezia on 27 of 36 mornings, most often 0-10. Refusing the page
each time would have hidden a whole division for weeks over one match, and taking it would have
shown a wrong table. So a page that is nearly right is corrected, and one that is not is refused:

* **Where the page lists every score**, our result replaces one that differs from it, and a
  score for a match that has not kicked off is dropped. A score the page has a note about is
  left alone: that is how a result the league decided is shown. More than
  :data:`MOST_CORRECTIONS`, and the page is refused.
* **Where the figures are typed in**, there is no single match to correct. The table must add
  up, its order must follow its points, and no more than :data:`MOST_CLUBS_OFF` clubs may
  differ from what our results make them.
* **Either way**, every club in it must be one we know, every club we hold a result for must be
  in it, and it must have every result older than :data:`BEHIND`.

A refused table leaves the last good one where it was, under the date it was read. The cards
drop a position after seven days (``CONTEXT_MAX_AGE``), so :func:`overdue_tables` names a table
for the admins once it has gone three without being renewed.

Nothing on the page is shown as written. Clubs keep the names we store, and a section is
called what :data:`SECTIONS` calls it.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise, permutations

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.match import Match
from src.models.standing import Standing
from src.models.team import Team, TeamAlias
from src.services.football_data import (
    CONTEXT_MAX_AGE,
    pooled_competitions,
    results_read_at,
    sync_table,
)
from src.services.football_provider import (
    CompetitionKey,
    LeagueTable,
    TableRow,
    TableSource,
    TeamRef,
)
from src.services.team_matching import closest_clubs, normalise_name
from src.services.wikipedia_tables import (
    PAGES,
    Line,
    Meeting,
    Page,
    Score,
    ScoresTable,
    TotalsTable,
    UnreadableTable,
    WikipediaTables,
    read_tables,
)

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

#: How many of a page's scores may need ours in their place. Over 1,926 tables taken in a
#: replay of every morning from 1 Aug to 4 Dec 2026, none needed more than two.
MOST_CORRECTIONS = 3
#: How many clubs' typed-in figures may differ from what our results make them: the two sides
#: of one match, which is what a result the league decided looks like there.
MOST_CLUBS_OFF = 2
#: A result still missing from a page after this long means nobody is keeping the page up.
BEHIND = timedelta(days=4)
#: How long a table may go without being renewed before the admins are told.
OVERDUE = timedelta(days=3)

#: What we call the sections of a league that is played in two halves at once, by what the page
#: calls them. The Lowland League has been East and West since 2026-27.
SECTIONS = {"Lowland League East": "East", "Lowland League West": "West"}


class TableRefused(Exception):
    """Why a page's table was not taken, in words for the log."""


@dataclass(frozen=True)
class Placed:
    """One club's line, with the club it belongs to and its section of the league."""

    team: Team
    line: Line
    section: str = ""


@dataclass
class TableSweep:
    """What one run did: a competition is in exactly one of the three."""

    taken: list[str] = field(default_factory=list)
    not_started: list[str] = field(default_factory=list)
    refused: dict[str, str] = field(default_factory=dict)

    @property
    def carried_nothing(self) -> bool:
        return bool(self.refused) and not (self.taken or self.not_started)


async def sync_published_tables(
    db: AsyncSession,
    reader: WikipediaTables,
    *,
    season: int,
    since: date,
    now: datetime | None = None,
) -> TableSweep:
    """Renew the table of every competition on the cards since ``since`` that has a page.

    One request for all of them. Each table is written inside a savepoint, so one that fails
    part-way takes back only its own rows. Flushes but does not commit.
    """
    at = now or datetime.now(UTC).replace(tzinfo=None)
    sweep = TableSweep()
    competitions = [
        competition
        for competition in await pooled_competitions(db, since=since)
        if competition.slug in PAGES
    ]
    if not competitions:
        return sweep
    pages = await reader.fetch([competition.slug for competition in competitions], season)
    read_at = await results_read_at(db, [competition.slug for competition in competitions])
    for competition in competitions:
        slug = competition.slug
        try:
            if read_at.get(slug, datetime.min) < at - CONTEXT_MAX_AGE:
                raise TableRefused("its results are too old to check a table against")
            if slug not in pages:
                raise TableRefused("no page has it")
            async with db.begin_nested():
                taken = await _take(db, competition, pages[slug], season, at)
            (sweep.taken if taken else sweep.not_started).append(slug)
        except (TableRefused, UnreadableTable) as exc:
            sweep.refused[slug] = str(exc)
            log.warning("league table not taken", competition_id=slug, reason=str(exc))
        except Exception:
            sweep.refused[slug] = "it could not be stored"
            log.exception("league table sync failed", competition_id=slug)
    return sweep


async def _take(
    db: AsyncSession, competition: CompetitionKey, page: Page, season: int, now: datetime
) -> bool:
    """Store the page's table once it agrees with our results. ``False`` before a season starts."""
    tables = read_tables(page.source)
    matches = (
        await db.scalars(
            select(Match)
            .where(Match.competition_id == competition.slug, Match.season == season)
            .order_by(Match.kickoff_utc)
        )
    ).all()
    playing = {side for match in matches for side in (match.home_team_id, match.away_team_id)}
    teams = (await db.scalars(select(Team).where(Team.id.in_(playing)))).all()
    aliases = await db.execute(
        select(TeamAlias.normalised, TeamAlias.team_id).where(
            TeamAlias.competition_id == competition.slug
        )
    )
    spellings: dict[str, uuid.UUID] = {name: team_id for name, team_id in aliases.all()}

    placed, corrected = agreed_table(tables, teams, spellings, matches, now)
    if not any(club.line.played for club in placed):
        return False
    if corrected:
        log.warning(
            "league table corrected from our results",
            competition_id=competition.slug,
            corrected=corrected,
        )
    await sync_table(
        db,
        LeagueTable(
            competition=competition,
            season=season,
            rows=[_row(club) for club in placed],
            source=TableSource(
                name="Wikipedia",
                url=page.url,
                licence="CC BY-SA 4.0",
                licence_url="https://creativecommons.org/licenses/by-sa/4.0/",
            ),
        ),
    )
    return True


def _row(club: Placed) -> TableRow:
    """A line as the store takes it, under the names it already has, so nothing is renamed."""
    line, team = club.line, club.team
    return TableRow(
        position=line.position,
        team=TeamRef(
            provider_team_id=team.provider_team_id, name=team.name, short_name=team.short_name
        ),
        played=line.played,
        won=line.won,
        drawn=line.drawn,
        lost=line.lost,
        goals_for=line.goals_for,
        goals_against=line.goals_against,
        points=line.points,
        section=club.section,
    )


# ── Agreeing a page with our results ───────────────────────────────────────────


def agreed_table(
    tables: Sequence[ScoresTable | TotalsTable],
    teams: Sequence[Team],
    spellings: Mapping[str, uuid.UUID],
    matches: Sequence[Match],
    now: datetime,
) -> tuple[list[Placed], list[str]]:
    """A page's table once it agrees with ``matches``, and what had to be corrected in it.

    ``matches`` is the competition's season as stored, oldest first. Raises
    :class:`TableRefused` when they do not agree. A page may hold several tables. One after a
    split replaces the lines its clubs had before it; two that share places are sections of one
    league, and each is named.
    """
    used: list[list[Placed]] = []
    typed_in: list[Placed] = []
    corrected: list[str] = []
    seen: set[uuid.UUID] = set()
    for table in reversed(tables):
        club = _stored_clubs(table, teams, spellings)
        ids = {team.id for team in club.values()}
        if ids <= seen:
            continue
        if ids & seen:
            raise TableRefused("a club is in two of its tables")
        seen |= ids
        if isinstance(table, ScoresTable):
            scores, changes = _corrected(table, club, matches, now)
            corrected += changes
            lines, cuts = table.lines(scores), frozenset[int]()
        else:
            lines, cuts = table.lines, table.cuts
        if not _in_order(lines, cuts):
            raise TableRefused("its order does not follow its points")
        placed = [Placed(club[line.club], line, SECTIONS.get(table.section, "")) for line in lines]
        used.insert(0, placed)
        if isinstance(table, TotalsTable):
            typed_in += placed

    if len(corrected) > MOST_CORRECTIONS:
        raise TableRefused(f"{len(corrected)} of its scores differ from ours: {corrected[:5]}")
    _check_figures(typed_in, matches, now)
    missing = {
        side
        for match in matches
        if match.finished
        for side in (match.home_team_id, match.away_team_id)
    } - seen
    if missing:
        names = sorted(team.name for team in teams if team.id in missing)
        raise TableRefused(f"it leaves out {', '.join(names)}")

    places = [{club.line.position for club in placed} for placed in used]
    if sum(map(len, places)) == len(set().union(*places)):
        return [Placed(club.team, club.line) for placed in used for club in placed], corrected
    if not all(club.section for placed in used for club in placed):
        raise TableRefused("two of its tables share places and we have no name for each")
    return [club for placed in used for club in placed], corrected


def _stored_clubs(
    table: ScoresTable | TotalsTable, teams: Sequence[Team], spellings: Mapping[str, uuid.UUID]
) -> dict[str, Team]:
    """Our club for each of the page's codes, by the name it prints or the article it links."""
    names = {
        code: [normalise_name(club.name), normalise_name(club.article)]
        for code, club in table.clubs.items()
    }
    by_id = {team.id: team for team in teams}
    found: dict[str, Team] = {}
    for code, spelt in names.items():
        for name in spelt:
            team = by_id.pop(spellings[name], None) if name in spellings else None
            if team is not None:
                found[code] = team
                break
    # More than once, because "Inter Milan" may be either of two clubs until Milan is taken.
    while close := closest_clubs(
        {code: spelt for code, spelt in names.items() if code not in found}, list(by_id.values())
    ):
        found |= close
        for team in close.values():
            del by_id[team.id]
    unknown = sorted(club.name for code, club in table.clubs.items() if code not in found)
    if unknown:
        raise TableRefused(f"it lists clubs we hold no match for: {', '.join(unknown)}")
    return found


def _corrected(
    table: ScoresTable, club: Mapping[str, Team], matches: Sequence[Match], now: datetime
) -> tuple[dict[Meeting, Score], list[str]]:
    """The page's scores with ours put right in them, and a line for each one that was wrong.

    The first games a pair played at a ground are the league's; a play-off comes after them. A
    recent result the page does not have yet is filled in, which is not a fault in the page.
    """
    held: dict[tuple[uuid.UUID, uuid.UUID], list[Match]] = {}
    for match in matches:
        held.setdefault((match.home_team_id, match.away_team_id), []).append(match)
    scores = dict(table.scores)
    corrected: list[str] = []
    for home, away in permutations(table.clubs, 2):
        games = held.get((club[home].id, club[away].id), [])[: table.meetings]
        for number, match in enumerate(games, 1):
            meeting = Meeting(home, away, number)
            theirs = scores.get(meeting)
            label = f"{club[home].name} v {club[away].name}"
            if match.home_goals is None or match.away_goals is None or not match.finished:
                if theirs is not None and match.kickoff_utc > now:
                    del scores[meeting]
                    corrected.append(f"{label}: not played yet, page has {_text(theirs)}")
                continue
            ours = (match.home_goals, match.away_goals)
            if theirs == ours or (theirs is not None and meeting in table.noted):
                continue
            scores[meeting] = ours
            if theirs is not None:
                corrected.append(f"{label}: {_text(ours)}, page has {_text(theirs)}")
            elif match.kickoff_utc < now - BEHIND:
                corrected.append(f"{label}: {_text(ours)}, page has no score")
    return scores, corrected


def _text(score: Score) -> str:
    return f"{score[0]}-{score[1]}"


def _in_order(lines: Sequence[Line], cuts: Iterable[int]) -> bool:
    """Whether places rise and points fall down the table, or down each half of a split one."""
    return all(
        higher.position <= lower.position
        and (higher.points >= lower.points or higher.position in cuts)
        for higher, lower in pairwise(lines)
    )


def _check_figures(placed: Sequence[Placed], matches: Sequence[Match], now: datetime) -> None:
    """Refuse typed-in figures that do not add up, are out of date, or are not our results."""
    lines = [club.line for club in placed]
    if (
        sum(line.won for line in lines) != sum(line.lost for line in lines)
        or sum(line.drawn for line in lines) % 2
        or sum(line.goals_for for line in lines) != sum(line.goals_against for line in lines)
    ):
        raise TableRefused("its figures do not add up")
    played: dict[uuid.UUID, list[Match]] = {}
    for match in matches:
        if match.finished:
            played.setdefault(match.home_team_id, []).append(match)
            played.setdefault(match.away_team_id, []).append(match)
    off: list[str] = []
    for club in placed:
        games, line = played.get(club.team.id, []), club.line
        if line.played < len(games) and games[line.played].kickoff_utc < now - BEHIND:
            day = games[line.played].kickoff_utc.date()
            raise TableRefused(f"it is missing {club.team.name}'s match of {day}")
        theirs = (line.won, line.drawn, line.lost, line.goals_for, line.goals_against)
        ours = _record(club.team.id, games[: line.played])
        # With a match we have not read yet, the page's figures can only be higher than ours.
        ahead = line.played > len(games)
        if theirs != ours and not (
            ahead and all(a >= b for a, b in zip(theirs, ours, strict=True))
        ):
            off.append(club.team.name)
    if len(off) > MOST_CLUBS_OFF:
        raise TableRefused(f"its figures differ from our results for {', '.join(sorted(off))}")


def _record(team_id: uuid.UUID, games: Iterable[Match]) -> tuple[int, int, int, int, int]:
    """Won, drawn, lost, for and against in these games."""
    won = drawn = lost = scored = conceded = 0
    for match in games:
        home, away = match.home_goals or 0, match.away_goals or 0
        mine, theirs = (home, away) if match.home_team_id == team_id else (away, home)
        won, drawn, lost = won + (mine > theirs), drawn + (mine == theirs), lost + (mine < theirs)
        scored, conceded = scored + mine, conceded + theirs
    return won, drawn, lost, scored, conceded


# ── Noticing when one stops ────────────────────────────────────────────────────


async def overdue_tables(
    db: AsyncSession, *, season: int, since: date, now: datetime | None = None
) -> list[CompetitionKey]:
    """Competitions with fixtures from ``since`` on whose table is not being renewed.

    That is :data:`OVERDUE` after it was last taken, or after the season's first result when
    it never was. Before a season's first result there is no table to miss.
    """
    at = now or datetime.now(UTC).replace(tzinfo=None)
    competitions = [
        competition
        for competition in await pooled_competitions(db, since=since)
        if competition.slug in PAGES
    ]
    slugs = [competition.slug for competition in competitions]
    started = await db.execute(
        select(Match.competition_id, func.min(Match.kickoff_utc))
        .where(Match.competition_id.in_(slugs), Match.season == season, Match.finished.is_(True))
        .group_by(Match.competition_id)
    )
    renewed = await db.execute(
        select(Standing.competition_id, func.max(Standing.updated_at))
        .where(Standing.competition_id.in_(slugs), Standing.season == season)
        .group_by(Standing.competition_id)
    )
    good_at: dict[str, datetime] = dict(started.tuples().all()) | dict(renewed.tuples().all())
    return [
        competition
        for competition in competitions
        if good_at.get(competition.slug, at) < at - OVERDUE
    ]
