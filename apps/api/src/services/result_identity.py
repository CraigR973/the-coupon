"""Join the odds source's results to the clubs and matches already stored — Batch 273.

``teams`` and ``matches`` are keyed by FotMob's ids, and FotMob left a row for every league
match to May before it stopped. odds-api.io has ids of its own. Written as they come, each
match it reports would sit beside the row already there and count twice in a club's last
five, so its results are first rewritten to the stored ids.

**A club**, best evidence first: its odds-api.io id, once that has been linked; its name as
already known in the competition; a close enough name there
(:mod:`src.services.team_matching`); then the fixture list, since the club that a known club
played at that hour is the one its stored fixture names. Only when all four fail is it a
club this store has never held.

Every link is one row in ``team_aliases`` under :data:`LINKS`, visible and correctable like
every other spelling there. A club stored under its odds-api.io id gets no such row: it may
be there only because a read once failed to recognise it, and a later read that does
recognise it must be free to.

**A match**: the row already stored under its odds-api.io id; the same two clubs, same way
round, at about that hour; or their nearest match not yet played, which is how a match that
was postponed stays one match. Otherwise it is new.

Now and then the source lists a match twice, under two ids. Only one listing is used: the
other would find its own row taken and be written over the next meeting of the same two
clubs (Batch 279).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, timedelta

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.match import Match
from src.models.team import Team, TeamAlias
from src.services.football_provider import MatchResult, TeamRef
from src.services.team_matching import closest_clubs, normalise_name

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

#: Where ``team_aliases`` keeps odds-api.io's club ids. Not a competition: an id means the
#: same club in all of them.
LINKS = "odds-api.io"

#: How far apart two sources may put the kick-off of one match.
SAME_MATCH = timedelta(hours=36)


async def adopt_identities(db: AsyncSession, results: Sequence[MatchResult]) -> list[MatchResult]:
    """One competition's ``results``, under the ids the store already uses.

    Leaves out a result with a club it cannot recognise and has no id to store it under, one
    whose two sides come out as the same club, and the second listing of a match. Writes down
    what it learned about club names and ids. Flushes but does not commit.
    """
    if not results:
        return []
    ordered = sorted(results, key=lambda result: (result.kickoff_utc, result.provider_match_id))
    stored = list(
        (
            await db.scalars(
                select(Match).where(
                    Match.competition_id == ordered[0].competition.slug,
                    Match.season.in_({result.season for result in ordered}),
                )
            )
        ).all()
    )
    clubs = await _recognise(db, ordered, stored)

    already_ours = {match.provider_match_id for match in stored} & {
        result.provider_match_id for result in ordered
    }
    free = [match for match in stored if match.provider_match_id not in already_ours]
    adopted: list[MatchResult] = []
    unrecognised = 0
    # A match stored under its own id goes first, so that another listing of it is the second.
    for result in sorted(ordered, key=lambda result: result.provider_match_id not in already_ours):
        home, away = clubs.get(_key(result.home)), clubs.get(_key(result.away))
        home_ref, away_ref = _stored_ref(result.home, home), _stored_ref(result.away, away)
        if (
            not home_ref.provider_team_id
            or not away_ref.provider_team_id
            or home_ref.provider_team_id == away_ref.provider_team_id
        ):
            unrecognised += 1
            continue
        result = result.model_copy(update={"home": home_ref, "away": away_ref})
        twin = next((other for other in adopted if _is_one_match(other, result)), None)
        if twin is not None:
            log.info(
                "a match listed twice by the source",
                competition_id=result.competition.slug,
                match=f"{home_ref.name} v {away_ref.name}",
                used=f"{twin.home_goals}-{twin.away_goals}",
                left_out=f"{result.home_goals}-{result.away_goals}",
            )
            continue
        match_id = result.provider_match_id
        if match_id not in already_ours and home is not None and away is not None:
            row = _same_match(result, home, away, free)
            if row is not None:
                free.remove(row)
                match_id = row.provider_match_id
        adopted.append(result.model_copy(update={"provider_match_id": match_id}))
    if unrecognised:
        log.warning(
            "past results left out: a club was not recognised",
            competition_id=ordered[0].competition.slug,
            left_out=unrecognised,
            seen=len(ordered),
        )
    return adopted


def _key(ref: TeamRef) -> str:
    """What identifies a club inside one read: its id, or its name when it came with none."""
    return ref.provider_team_id or normalise_name(ref.name)


def _stored_ref(ref: TeamRef, team: Team | None) -> TeamRef:
    """The club as the store names it, so writing a result never renames one."""
    if team is None:
        return ref
    return TeamRef(
        provider_team_id=team.provider_team_id, name=team.name, short_name=team.short_name
    )


def _is_one_match(one: MatchResult, other: MatchResult) -> bool:
    """Whether two results, their clubs already named as stored, are the same match."""
    return (
        one.home.provider_team_id == other.home.provider_team_id
        and one.away.provider_team_id == other.away.provider_team_id
        and abs(one.kickoff_utc - other.kickoff_utc) <= SAME_MATCH
    )


def _gap(match: Match, result: MatchResult) -> timedelta:
    return abs(match.kickoff_utc.replace(tzinfo=UTC) - result.kickoff_utc)


def _same_match(
    result: MatchResult, home: Team, away: Team, stored: Sequence[Match]
) -> Match | None:
    """The stored row for this match, if there is one."""
    pair = [
        match for match in stored if match.home_team_id == home.id and match.away_team_id == away.id
    ]
    rows = [match for match in pair if _gap(match, result) <= SAME_MATCH]
    if not rows:
        rows = [match for match in pair if not match.finished]
    return min(rows, key=lambda match: _gap(match, result)) if rows else None


async def _recognise(
    db: AsyncSession, results: Sequence[MatchResult], stored: Sequence[Match]
) -> dict[str, Team]:
    """Every club in ``results`` that the store holds, by :func:`_key`."""
    slug = results[0].competition.slug
    refs = {_key(ref): ref for result in results for ref in (result.home, result.away)}
    teams = {team.id: team for team in (await db.scalars(select(Team))).all()}
    rows = await db.execute(
        select(TeamAlias.competition_id, TeamAlias.normalised, TeamAlias.team_id).where(
            TeamAlias.competition_id.in_((slug, LINKS))
        )
    )
    links: dict[str, uuid.UUID] = {}
    spellings: dict[str, uuid.UUID] = {}
    for scope, value, team_id in rows.all():
        (links if scope == LINKS else spellings)[value] = team_id

    found: dict[str, Team] = {}
    for key, ref in refs.items():
        known = links.get(key) or spellings.get(normalise_name(ref.name))
        if known is not None:
            found[key] = teams[known]

    # A club that already has an id, or a name in this read, is nobody else.
    taken = set(links.values()) | {team.id for team in found.values()}
    pool = [team for team in teams.values() if team.competition_id == slug and team.id not in taken]
    unknown = {key: [normalise_name(ref.name)] for key, ref in refs.items() if key not in found}
    close = closest_clubs(unknown, pool)
    found |= close
    taken |= {team.id for team in close.values()}

    while hits := [hit for result in results if (hit := _by_fixture(result, found, stored, taken))]:
        for key, team_id in hits:
            if key not in found and team_id not in taken:
                found[key] = teams[team_id]
                taken.add(team_id)

    await _remember(db, slug, refs, found, links=links, spellings=spellings, teams=teams)
    return found


def _by_fixture(
    result: MatchResult,
    found: dict[str, Team],
    stored: Sequence[Match],
    taken: set[uuid.UUID],
) -> tuple[str, uuid.UUID] | None:
    """The club still unknown in ``result``, named by the other one's stored fixture."""
    home, away = found.get(_key(result.home)), found.get(_key(result.away))
    if home is not None and away is None:
        unknown = _key(result.away)
        opponents = {
            match.away_team_id
            for match in stored
            if match.home_team_id == home.id and _gap(match, result) <= SAME_MATCH
        }
    elif away is not None and home is None:
        unknown = _key(result.home)
        opponents = {
            match.home_team_id
            for match in stored
            if match.away_team_id == away.id and _gap(match, result) <= SAME_MATCH
        }
    else:
        return None
    opponents -= taken
    return (unknown, opponents.pop()) if len(opponents) == 1 else None


async def _remember(
    db: AsyncSession,
    slug: str,
    refs: dict[str, TeamRef],
    found: dict[str, Team],
    *,
    links: dict[str, uuid.UUID],
    spellings: dict[str, uuid.UUID],
    teams: dict[uuid.UUID, Team],
) -> None:
    """Write down each new spelling, and each id newly linked to a club.

    The spelling is the one ``fixtures`` uses, because both come from the same source, so it
    is also what puts the club's form beside its next fixture.
    """
    by_own_id = {team.provider_team_id: team for team in teams.values()}
    for key, team in found.items():
        ref = refs[key]
        name = normalise_name(ref.name)
        if name and name not in spellings:
            spellings[name] = team.id
            db.add(_alias(slug, name, ref, team))
        if not ref.provider_team_id or key in links or team.provider_team_id == key:
            continue
        db.add(_alias(LINKS, key, ref, team))
        stray = by_own_id.get(key)
        if stray is not None:
            # Stored as a club of its own by a read that did not recognise it. Its names now
            # mean the club it always was.
            await db.execute(
                update(TeamAlias).where(TeamAlias.team_id == stray.id).values(team_id=team.id)
            )
    await db.flush()


def _alias(scope: str, value: str, ref: TeamRef, team: Team) -> TeamAlias:
    return TeamAlias(
        competition_id=scope,
        normalised=value,
        team_id=team.id,
        alias=ref.name[:120],
        source="odds",
    )
