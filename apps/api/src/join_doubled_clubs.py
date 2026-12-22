"""Join each club the odds source's first reads stored twice. Batch 281.

The source gives a Lowland League club one id in the league and another in the Scottish Cup.
Until Batch 281 a read looked a new id up only inside its own competition, so on 20 Dec 2026
30 of the 33 Lowland clubs gained a second record for the league beside the one they already
had for the cups, and each record's last five missed the other's matches. A read now joins a
new id to the club of that exact name in the country (:mod:`src.services.result_identity`);
this joins the records already stored, by the same rule, keeping the older one.

Two records named differently are joined only by hand, once they are known to be one club,
with ``--pair <older club's id> <newer club's id>``, repeated for each pair. ``--pair`` joins
those pairs and nothing else. Two Cymru North clubs are the case: on 20 Dec 2026 the Welsh Cup's
read linked the league's id for CPD Y Rhyl 1879 to Rhyl 1879 and moved its names, but a read
then moved no matches, so the league's matches before 21 Nov stayed on the newer record.

Before writing anything it prints every row it will change, as one ``ROWS`` line of JSON:
keep that output, it is the copy to put them back from. Dry run first::

    python -m src.join_doubled_clubs --dry-run
    python -m src.join_doubled_clubs --apply

Idempotent: once joined, a pair is one club and is not found again.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.database import AsyncSessionLocal
from src.models.base import Base
from src.models.match import Match
from src.models.standing import Standing
from src.models.team import Team, TeamAlias
from src.models.two_game import ProviderSnapshot
from src.services.football_data import _TABLE_NOTE
from src.services.result_identity import (
    LINKS,
    club_side,
    competitions_played,
    doubled_clubs,
    join_clubs,
)


class PairRefused(ValueError):
    """A pair named by hand that this cannot show to be one club."""


async def named_pairs(db: AsyncSession, ids: Sequence[tuple[str, str]]) -> list[tuple[Team, Team]]:
    """The pairs given by hand, as ``(older, newer)`` clubs, refusing any that cannot be one.

    Both must be stored, in the same country, both men's or both women's, and they must never
    have played each other. Neither may have played in a competition the other has, unless a
    read has already linked the newer one's id to the older: then the matches were split
    between them by date, a read having moved only the club's names (before Batch 281).
    """
    wanted = {provider_id for pair in ids for provider_id in pair}
    found = await db.scalars(select(Team).where(Team.provider_team_id.in_(wanted)))
    teams = {team.provider_team_id: team for team in found.all()}
    pairs: list[tuple[Team, Team]] = []
    for older_id, newer_id in ids:
        older, newer = teams.get(older_id), teams.get(newer_id)
        if older is None or newer is None or older.id == newer.id:
            raise PairRefused(f"{older_id} and {newer_id} are not two stored clubs")
        if club_side(older) != club_side(newer) or not club_side(older)[0]:
            raise PairRefused(f"{older.name} and {newer.name} are not clubs of one country")
        met = await db.scalar(
            select(func.count())
            .select_from(Match)
            .where(
                or_(
                    (Match.home_team_id == older.id) & (Match.away_team_id == newer.id),
                    (Match.home_team_id == newer.id) & (Match.away_team_id == older.id),
                )
            )
        )
        if met:
            raise PairRefused(f"{older.name} and {newer.name} have played each other")
        played = await competitions_played(db, [older.id, newer.id])
        shared = played.get(older.id, set()) & played.get(newer.id, set())
        link = await db.get(TeamAlias, (LINKS, newer.provider_team_id))
        if shared and (link is None or link.team_id != older.id):
            raise PairRefused(f"{older.name} and {newer.name} both play in {sorted(shared)[0]}")
        pairs.append((older, newer))
    return pairs


async def affected_rows(db: AsyncSession, pairs: Sequence[tuple[Team, Team]]) -> dict[str, Any]:
    """Every row :func:`join_all` may change, as stored now."""
    ids = [team.id for pair in pairs for team in pair]
    aliases = await db.scalars(select(TeamAlias).where(TeamAlias.team_id.in_(ids)))
    links = await db.scalars(
        select(TeamAlias).where(
            TeamAlias.competition_id == LINKS,
            TeamAlias.normalised.in_([team.provider_team_id for pair in pairs for team in pair]),
        )
    )
    lines = await db.scalars(select(Standing).where(Standing.team_id.in_(ids)))
    matches = await db.scalars(
        select(Match).where(or_(Match.home_team_id.in_(ids), Match.away_team_id.in_(ids)))
    )
    notes = await db.scalars(
        select(ProviderSnapshot).where(ProviderSnapshot.key.startswith(_TABLE_NOTE))
    )
    return {
        "teams": [_row(team) for pair in pairs for team in pair],
        "team_aliases": [_row(alias) for alias in {*aliases.all(), *links.all()}],
        "standings": [_row(line) for line in lines.all()],
        "matches": [_row(match) for match in matches.all()],
        "provider_snapshots": [
            _row(note)
            for note in notes.all()
            if any(str(team_id) in (note.payload.get("sections") or {}) for team_id in ids)
        ],
    }


async def join_all(db: AsyncSession, pairs: Sequence[tuple[Team, Team]]) -> list[str]:
    """Join each pair into its older club; one line per pair saying what moved."""
    report = []
    for older, newer in pairs:
        matches = await db.scalar(
            select(func.count())
            .select_from(Match)
            .where(or_(Match.home_team_id == newer.id, Match.away_team_id == newer.id))
        )
        lines = await db.scalar(
            select(func.count()).select_from(Standing).where(Standing.team_id == newer.id)
        )
        report.append(
            f"{newer.name} ({newer.provider_team_id}) into {older.name}"
            f" ({older.provider_team_id}): {_count(matches or 0, 'match', 'matches')},"
            f" {_count(lines or 0, 'table line', 'table lines')}"
        )
        await join_clubs(db, keep=older, stray=newer)
    return report


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def _row(row: Base) -> dict[str, Any]:
    return {column.key: getattr(row, column.key) for column in row.__table__.columns}


async def _run(apply_changes: bool, ids: Sequence[tuple[str, str]]) -> None:
    async with AsyncSessionLocal() as db:
        pairs = await named_pairs(db, ids) if ids else await doubled_clubs(db)
        rows = await affected_rows(db, pairs)
        print("ROWS", json.dumps(rows, default=str, sort_keys=True))
        print(f"clubs stored twice: {len(pairs)}")
        for line in await join_all(db, pairs):
            print(f"  {line}")
        if not apply_changes:
            await db.rollback()
            print("\nDRY RUN — nothing written.")
            return
        await db.commit()
        print(f"\nAPPLIED at {datetime.now(UTC).isoformat()}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true", help="join them, then roll back")
    group.add_argument("--apply", action="store_true", help="join them and commit")
    parser.add_argument(
        "--pair",
        nargs=2,
        action="append",
        default=[],
        metavar=("OLDER_ID", "NEWER_ID"),
        help="join these two clubs, by provider_team_id, and no others",
    )
    args = parser.parse_args()
    asyncio.run(_run(bool(args.apply), [tuple(pair) for pair in args.pair]))


if __name__ == "__main__":
    main()
