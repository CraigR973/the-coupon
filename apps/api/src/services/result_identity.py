"""Join the odds source's results to the clubs and matches already stored — Batch 273.

``teams`` and ``matches`` are keyed by FotMob's ids, and FotMob left a row for every league
match to May before it stopped. odds-api.io has ids of its own. Written as they come, each
match it reports would sit beside the row already there and count twice in a club's last
five, so its results are first rewritten to the stored ids.

**A club**, best evidence first: its odds-api.io id, once that has been linked; its name as
already known in the competition; for an id never seen before, its exact name in the
country's other competitions (Batch 281); a close enough name in this one
(:mod:`src.services.team_matching`); then the fixture list, since the club that a known club
played at that hour is the one its stored fixture names. Only when all five fail is it a
club this store has never held.

The source does not give a club one id everywhere. A Lowland League club has one in the
league and another in the Scottish Cup (Brechin City: 10004039451067 and 2378), so read by
competition alone it became two clubs, and each half's last five missed the other's matches.
A new id is therefore also looked for by name across the country, but only by the exact name
(after :func:`~src.services.team_matching.normalise_name`), never between a men's and a
women's club, and only when exactly one club has that name: Falkirk and Montrose have a
women's side of the same name, and a guess here would merge two clubs for good.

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

**Two records of one club** become one with :func:`join_clubs`: the newer one's matches, table
lines, names and id move to the older, and the newer goes. A read does this when it finds that
a club stored under its own id is a club it already knew; :func:`doubled_clubs` finds the
pairs stored before Batch 281, which ``python -m src.join_doubled_clubs`` joins.
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, timedelta

import structlog
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.match import Match
from src.models.standing import Standing
from src.models.team import Team, TeamAlias
from src.models.two_game import ProviderSnapshot
from src.services.football_provider import CompetitionKey, MatchResult, TeamRef
from src.services.team_matching import closest_clubs, normalise_name

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

#: Where ``team_aliases`` keeps odds-api.io's club ids. Not a competition: an id means the
#: same club in all of them.
LINKS = "odds-api.io"

#: How far apart two sources may put the kick-off of one match.
SAME_MATCH = timedelta(hours=36)

#: Words in a competition's slug that make it a women's one ("scotland-premier-league-1-women",
#: "wales-premier-womens-league"). The source gives a women's side the club's plain name.
WOMENS = frozenset({"women", "womens", "ladies"})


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
    found |= _by_exact_name(results[0].competition, refs, found, teams.values())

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


def _country(name: str) -> str:
    """A country as compared here. "England Amateur" is England, as the odds adapter reads it."""
    return name.strip().casefold().removesuffix(" amateur").strip()


def _womens(competition_id: str) -> bool:
    return not WOMENS.isdisjoint(competition_id.split("-"))


def club_side(team: Team) -> tuple[str, bool]:
    """Which country's clubs, and which of its men's or women's, ``team`` is one of."""
    return _country(team.country), _womens(team.competition_id)


def _by_exact_name(
    competition: CompetitionKey,
    refs: Mapping[str, TeamRef],
    found: Mapping[str, Team],
    teams: Iterable[Team],
) -> dict[str, Team]:
    """Each id never seen before, named exactly as one club of the country. Batch 281.

    Never seen means no link and no club stored under it. Only the men's clubs are looked at
    for a men's competition and only the women's for a women's one, a club recognised under
    another id in this read is nobody else, and a name two clubs have, or two new ids in this
    read have, names nobody.
    """
    side = (_country(competition.country), _womens(competition.slug))
    if not side[0]:
        return {}
    known = list(teams)
    own_ids = {team.provider_team_id for team in known}
    new = {
        key: normalise_name(ref.name)
        for key, ref in refs.items()
        if ref.provider_team_id and key not in found and key not in own_ids
    }
    by_name: dict[str, list[Team]] = {}
    for team in known:
        if club_side(team) == side:
            by_name.setdefault(team.normalised_name, []).append(team)
    asked = Counter(new.values())
    claimed = {team.id for team in found.values()}
    joined: dict[str, Team] = {}
    for key, name in new.items():
        clubs = by_name.get(name, [])
        if name and asked[name] == 1 and len(clubs) == 1 and clubs[0].id not in claimed:
            joined[key] = clubs[0]
            log.info(
                "a new id is a club known in another competition",
                competition_id=competition.slug,
                club=clubs[0].name,
                new_id=key,
                stored_as=clubs[0].provider_team_id,
            )
    return joined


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
        stray = by_own_id.get(key)
        if stray is None:
            db.add(_alias(LINKS, key, ref, team))
        else:
            # Stored as a club of its own by a read that did not recognise it. Its matches,
            # table lines and names now belong to the club it always was.
            await join_clubs(db, keep=team, stray=stray)
            for other, club in found.items():
                if club.id == stray.id:
                    found[other] = team
    await db.flush()


async def join_clubs(db: AsyncSession, *, keep: Team, stray: Team) -> None:
    """Make two records of one club one, ``keep``. Batch 281.

    ``stray``'s matches, table lines, names (and the table's section beside each line) and
    its id, as a link, move to ``keep``, and ``stray`` is deleted. Where both hold a line in
    one table, the one read last stays. ``keep`` takes ``stray``'s division when its own
    competition is a cup, as the next read of that division would have it. Flushes but does
    not commit.
    """
    # Imported here because football_data imports this module.
    from src.services.football_data import _TABLE_NOTE, _is_cup

    if keep.id == stray.id:
        raise ValueError("a club cannot be joined to itself")
    await db.execute(
        update(Match).where(Match.home_team_id == stray.id).values(home_team_id=keep.id)
    )
    await db.execute(
        update(Match).where(Match.away_team_id == stray.id).values(away_team_id=keep.id)
    )

    lines = (
        await db.scalars(select(Standing).where(Standing.team_id.in_((keep.id, stray.id))))
    ).all()
    held = {(line.competition_id, line.season): line for line in lines if line.team_id == keep.id}
    for line in (line for line in lines if line.team_id == stray.id):
        other = held.get((line.competition_id, line.season))
        if other is not None and other.updated_at >= line.updated_at:
            await db.delete(line)
            continue
        if other is not None:
            await db.delete(other)
            await db.flush()
        line.team_id = keep.id

    notes = await db.scalars(
        select(ProviderSnapshot).where(ProviderSnapshot.key.startswith(_TABLE_NOTE))
    )
    for note in notes.all():
        sections = dict(note.payload.get("sections") or {})
        if str(stray.id) in sections:
            section = sections.pop(str(stray.id))
            sections.setdefault(str(keep.id), section)
            note.payload = {**note.payload, "sections": sections}

    await db.execute(update(TeamAlias).where(TeamAlias.team_id == stray.id).values(team_id=keep.id))
    link = await db.get(TeamAlias, (LINKS, stray.provider_team_id))
    if link is None:
        db.add(
            TeamAlias(
                competition_id=LINKS,
                normalised=stray.provider_team_id,
                team_id=keep.id,
                alias=stray.name[:120],
                source="odds",
            )
        )
    else:
        link.team_id = keep.id
    if stray.competition_id and not _is_cup(stray.competition_id):
        if not keep.competition_id or _is_cup(keep.competition_id):
            keep.competition_id = stray.competition_id
            keep.country = stray.country or keep.country
    await db.delete(stray)
    await db.flush()
    log.info(
        "two records of one club joined",
        club=keep.name,
        kept=keep.provider_team_id,
        joined=stray.provider_team_id,
    )


async def doubled_clubs(db: AsyncSession) -> list[tuple[Team, Team]]:
    """Each club stored twice, as ``(older, newer)``: the reads before Batch 281 made them.

    :func:`_by_exact_name`'s rule, as if the newer record's id were new: the same name, the
    same country, both men's or both women's, and no third club with that name. Two records
    that ever played each other or ever played in one competition are two clubs, however
    they are named.
    """
    teams = (await db.scalars(select(Team).order_by(Team.created_at, Team.id))).all()
    groups: dict[tuple[str, bool, str], list[Team]] = {}
    for team in teams:
        side = club_side(team)
        if side[0] and team.normalised_name:
            groups.setdefault((*side, team.normalised_name), []).append(team)
    pairs = [(group[0], group[1]) for group in groups.values() if len(group) == 2]
    if not pairs:
        return []
    played = await competitions_played(db, [team.id for pair in pairs for team in pair])
    return [
        (older, newer)
        for older, newer in pairs
        if played.get(older.id, set()).isdisjoint(played.get(newer.id, set()))
    ]


async def competitions_played(
    db: AsyncSession, team_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, set[str]]:
    """The competitions each club has a match or a table line in."""
    played: dict[uuid.UUID, set[str]] = {}
    matches = await db.execute(
        select(Match.home_team_id, Match.away_team_id, Match.competition_id).where(
            or_(Match.home_team_id.in_(team_ids), Match.away_team_id.in_(team_ids))
        )
    )
    for home, away, competition_id in matches.all():
        played.setdefault(home, set()).add(competition_id)
        played.setdefault(away, set()).add(competition_id)
    lines = await db.execute(
        select(Standing.team_id, Standing.competition_id).where(Standing.team_id.in_(team_ids))
    )
    for team_id, competition_id in lines.all():
        played.setdefault(team_id, set()).add(competition_id)
    return played


def _alias(scope: str, value: str, ref: TeamRef, team: Team) -> TeamAlias:
    return TeamAlias(
        competition_id=scope,
        normalised=value,
        team_id=team.id,
        alias=ref.name[:120],
        source="odds",
    )
