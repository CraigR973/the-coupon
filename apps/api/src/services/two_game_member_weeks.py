"""One member's picks in both games for every week of a season. Batch 270.

``GET /api/v1/leagues/{league_id}/players/{player_id}/weeks`` reads one member of one
league: every week of a season, newest first, with the legacy pick of each legacy round
and the Group pick and Fantasy picks of each two-game week. Each pick names its fixture,
the price taken, its result and its points; each week carries its totals.

**The lock rule is the week read's.** Nobody sees another member's Fantasy picks, or the
totals they make, before that week's Fantasy lock (owner, 26 Nov 2026). From the lock
they are open to the league (owner decision 2, 14 Dec 2026). Group and legacy picks are
public to the league already, on the Group screen and the legacy coupon, so they show
here as they do there. A site admin reads under the same rule.

**Who may read:** a member of the league or a site admin, about a member of the league.
Anyone else gets the read family's 404, so a league's existence does not leak; a member
who has left reads as not in the league, as the profile does.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.display_name import public_name
from src.models.fixture import Fixture
from src.models.gameweek import Gameweek, GameweekStatus
from src.models.league import League
from src.models.league_membership import LeagueMembership
from src.models.pick import Pick
from src.models.profile import Profile
from src.models.two_game import FantasyPick, GroupPick, TwoGame, TwoGameRollout
from src.services.two_game_read_models import (
    FantasyTotals,
    MemberFantasyWeek,
    MemberGroupWeek,
    MemberLegacyWeek,
    MemberPick,
    MemberWeek,
    MemberWeeks,
)
from src.services.two_game_reserve import is_reserve, reserve_state_among
from src.services.two_game_results import fantasy_outcome, group_outcome
from src.services.two_game_storage import LONDON

#: How :class:`GameReadRefused` says the member asked about is not in the league.
NOT_IN_LEAGUE = "NOT_IN_LEAGUE"


def member_pick(
    pick: Pick | GroupPick | FantasyPick,
    fixture: Fixture,
    siblings: Sequence[FantasyPick] = (),
) -> MemberPick:
    """A pick as the league may see it, named by its fixture.

    ``siblings`` are the same member's Fantasy picks that week, which a reserve needs to
    say whether it is still undecided (Batch 283).
    """
    price: str | None = None
    points: int | None = None
    slot: int | None = None
    reserve: dict[str, Any] = {}
    if isinstance(pick, Pick):
        price, points = str(pick.odds_at_pick), pick.points_awarded
    elif isinstance(pick, FantasyPick):
        price, points, slot = str(pick.frozen_odds), pick.points_awarded or 0, pick.slot
        if is_reserve(pick):
            reserve = dict(
                is_reserve=True,
                covers_slot=pick.covers_slot,
                reserve_state=reserve_state_among([*siblings, pick], pick),
            )
    return MemberPick(
        **reserve,
        fixture_id=fixture.id,
        home=fixture.home,
        away=fixture.away,
        competition=fixture.competition,
        kickoff_at=fixture.kickoff_utc,
        market=str(pick.market),
        outcome=str(pick.outcome),
        runner_name=pick.runner_name,
        price=price,
        result=str(pick.status),
        points=points,
        slot=slot,
    )


def _started(game: TwoGame, now: datetime) -> bool:
    return (
        game.opens_at <= now
        or game.status in ("settled", "cancelled")
        or game.finalized_at is not None
    )


def _legacy_started(parent: Gameweek, now: datetime) -> bool:
    return parent.status != GameweekStatus.scheduled or (
        parent.picks_open_at_utc is not None and parent.picks_open_at_utc <= now
    )


async def load_member_weeks(
    db: AsyncSession,
    *,
    viewer_id: uuid.UUID,
    viewer_is_admin: bool,
    league_id: uuid.UUID,
    player_id: uuid.UUID,
    now: datetime,
    season: int | None,
    two_games_enabled: bool,
) -> MemberWeeks:
    """Every week of ``season`` for ``player_id``, as ``viewer_id`` may see it."""
    from src.services.football_provider import season_for
    from src.services.season_calendar import labels_for_gameweeks, season_bounds
    from src.services.two_game_reads import GameReadRefused

    league = await db.scalar(
        select(League).where(League.id == league_id, League.deleted_at.is_(None))
    )
    if league is None:
        raise GameReadRefused()
    current = set(
        await db.scalars(
            select(LeagueMembership.player_id).where(
                LeagueMembership.league_id == league_id,
                LeagueMembership.player_id.in_([viewer_id, player_id]),
                LeagueMembership.deleted_at.is_(None),
            )
        )
    )
    if viewer_id not in current and not viewer_is_admin:
        raise GameReadRefused()
    profile = await db.get(Profile, player_id)
    if player_id not in current or profile is None:
        raise GameReadRefused(NOT_IN_LEAGUE)
    if season is None:
        season = season_for(now.replace(tzinfo=UTC).astimezone(LONDON).date())
    first, last = season_bounds(season)

    rollout = await db.get(TwoGameRollout, league_id)
    first_week = rollout.first_week if two_games_enabled and rollout and rollout.enabled else None
    parents = list(
        await db.scalars(
            select(Gameweek).where(
                Gameweek.league_id == league_id, Gameweek.starts_on.between(first, last)
            )
        )
    )
    two_game_ids = [
        parent.id
        for parent in parents
        if parent.format == "two_game" and first_week is not None and parent.starts_on >= first_week
    ]
    games: dict[uuid.UUID, dict[str, TwoGame]] = defaultdict(dict)
    if two_game_ids:
        for game in await db.scalars(
            select(TwoGame).where(TwoGame.league_id == league_id, TwoGame.week_id.in_(two_game_ids))
        ):
            games[game.week_id][game.kind] = game
    weeks = sorted(
        (
            parent
            for parent in parents
            if (parent.format == "legacy" and _legacy_started(parent, now))
            or any(_started(game, now) for game in games.get(parent.id, {}).values())
        ),
        key=lambda parent: (parent.starts_on, str(parent.id)),
        reverse=True,
    )

    legacy_ids = [parent.id for parent in weeks if parent.format == "legacy"]
    legacy_picks: dict[uuid.UUID, Pick] = {}
    if legacy_ids:
        legacy_picks = {
            pick.gameweek_id: pick
            for pick in await db.scalars(
                select(Pick).where(
                    Pick.league_id == league_id,
                    Pick.gameweek_id.in_(legacy_ids),
                    Pick.player_id == player_id,
                )
            )
        }
    shown = [game for parent in weeks for game in games.get(parent.id, {}).values()]
    group_ids = [game.id for game in shown if game.kind == "group"]
    group_rows: list[GroupPick] = []
    if group_ids:
        group_rows = list(
            await db.scalars(select(GroupPick).where(GroupPick.game_id.in_(group_ids)))
        )
    revealed = {
        game.id
        for game in shown
        if game.kind == "fantasy" and (viewer_id == player_id or now >= game.locks_at)
    }
    fantasy_rows: list[FantasyPick] = []
    if revealed:
        fantasy_rows = list(
            await db.scalars(
                select(FantasyPick).where(
                    FantasyPick.game_id.in_(revealed), FantasyPick.player_id == player_id
                )
            )
        )
    group_statuses: dict[uuid.UUID, list[str]] = defaultdict(list)
    own_group: dict[uuid.UUID, GroupPick] = {}
    for claim in group_rows:
        group_statuses[claim.game_id].append(claim.status)
        if claim.player_id == player_id:
            own_group[claim.game_id] = claim
    own_fantasy: dict[uuid.UUID, list[FantasyPick]] = defaultdict(list)
    for leg in sorted(fantasy_rows, key=lambda leg: leg.slot):
        own_fantasy[leg.game_id].append(leg)
    fixture_ids = {
        *(pick.fixture_id for pick in legacy_picks.values()),
        *(claim.fixture_id for claim in own_group.values()),
        *(leg.fixture_id for leg in fantasy_rows),
    }
    fixtures: dict[uuid.UUID, Fixture] = {}
    if fixture_ids:
        fixtures = {
            row.id: row
            for row in await db.scalars(select(Fixture).where(Fixture.id.in_(fixture_ids)))
        }
    labels = await labels_for_gameweeks(
        db, [parent for parent in weeks if parent.format == "legacy"]
    )

    output = []
    for parent in weeks:
        if parent.format == "legacy":
            pick = legacy_picks.get(parent.id)
            output.append(
                MemberWeek(
                    week_id=parent.id,
                    week_label=parent.starts_on,
                    week_number=labels.get(parent.id, str(parent.number)),
                    format="legacy",
                    destination=f"/leagues/{league.slug}/predictions?gw={parent.id}#coupon",
                    legacy=MemberLegacyWeek(
                        status=parent.status.value,
                        locks_at=parent.locks_at_utc,
                        pick=member_pick(pick, fixtures[pick.fixture_id]) if pick else None,
                    ),
                )
            )
            continue
        week_games = games[parent.id]
        base = f"/leagues/{league.id}/weeks/{parent.id}"
        group = week_games.get("group")
        fantasy = week_games.get("fantasy")
        group_pick = own_group.get(group.id) if group else None
        picks = own_fantasy.get(fantasy.id, []) if fantasy else []
        output.append(
            MemberWeek(
                week_id=parent.id,
                week_label=parent.starts_on,
                week_number=str(parent.number),
                format="two_game",
                destination=f"{base}/fantasy",
                group=MemberGroupWeek(
                    game_id=group.id,
                    destination=f"{base}/group",
                    status=group.status,
                    locks_at=group.locks_at,
                    pick=member_pick(group_pick, fixtures[group_pick.fixture_id])
                    if group_pick
                    else None,
                    result=group_outcome(group_statuses.get(group.id, [])),
                    final=group.finalized_at is not None or group.status == "settled",
                )
                if group
                else None,
                fantasy=MemberFantasyWeek(
                    game_id=fantasy.id,
                    destination=f"{base}/fantasy",
                    status=fantasy.status,
                    locks_at=fantasy.locks_at,
                    revealed=fantasy.id in revealed,
                    picks=[member_pick(pick, fixtures[pick.fixture_id], picks) for pick in picks]
                    if fantasy.id in revealed
                    else None,
                    totals=FantasyTotals(**fantasy_outcome(picks))
                    if fantasy.id in revealed
                    else None,
                    final=fantasy.finalized_at is not None or fantasy.status == "settled",
                )
                if fantasy
                else None,
            )
        )
    return MemberWeeks(
        league_id=league.id,
        player_id=player_id,
        display_name=public_name(profile.display_name),
        season=season,
        server_now=now,
        weeks=output,
    )
