"""Independent game outcomes and versioned facts; no provider or notification I/O."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.fixture import Fixture
from src.models.gameweek import Gameweek, GameweekStatus
from src.models.two_game import FantasyPick, GroupPick, ProviderSnapshot, TwoGame, TwoGameEvent
from src.services.two_game_reserve import (
    apply_reserves,
    counts,
    holds_open,
    is_reserve,
    reserve_state,
)

#: Batch 294 (UX290-01). When members are told a result is late: the moment the site
#: admins get their "A result is missing" push (``SLOW_RESULT_AFTER`` in settlement), so
#: "The organiser has been told" is true when it shows.
RESULT_LATE_AFTER = timedelta(hours=4)


def result_late(
    picks: Sequence[GroupPick | FantasyPick],
    kickoffs: Mapping[uuid.UUID, datetime],
    now: datetime,
) -> bool:
    """Whether a game is waiting on a result 4 h or more past its match's kick-off.

    ``picks`` are one game's picks, every member's. A reserve that has settled out is not
    waited on, so it never makes a week look late.
    """
    fantasy = [pick for pick in picks if isinstance(pick, FantasyPick)]
    for pick in picks:
        waiting = (
            holds_open(pick, fantasy) if isinstance(pick, FantasyPick) else pick.status == "pending"
        )
        kickoff = kickoffs.get(pick.fixture_id)
        if waiting and kickoff is not None and now >= kickoff + RESULT_LATE_AFTER:
            return True
    return False


def late_flag(late: bool) -> dict[str, bool]:
    """``{"late": True}`` for a late game, else nothing, so an on-time result reads exactly
    as it did before Batch 294."""
    return {"late": True} if late else {}


async def pending_kickoffs(
    db: AsyncSession, picks: Sequence[GroupPick | FantasyPick]
) -> dict[uuid.UUID, datetime]:
    """The kick-off of each match a pending pick waits on, for :func:`result_late`."""
    wanted = {pick.fixture_id for pick in picks if pick.status == "pending"}
    if not wanted:
        return {}
    return {
        fixture_id: kickoff
        for fixture_id, kickoff in await db.execute(
            select(Fixture.id, Fixture.kickoff_utc).where(Fixture.id.in_(wanted))
        )
    }


async def game_result_late(db: AsyncSession, game: TwoGame, now: datetime) -> bool:
    """:func:`result_late` for one stored game, read on its own."""
    if now < game.locks_at:
        return False
    picks: list[GroupPick | FantasyPick]
    if game.kind == "group":
        picks = list(await db.scalars(select(GroupPick).where(GroupPick.game_id == game.id)))
    else:
        picks = list(await db.scalars(select(FantasyPick).where(FantasyPick.game_id == game.id)))
    return result_late(picks, await pending_kickoffs(db, picks), now)


def group_outcome(statuses: Sequence[str]) -> str:
    if not statuses:
        return "no_coupon"
    if "pending" in statuses:
        return "pending"
    if "lost" in statuses:
        return "lost"
    return "void" if all(value == "void" for value in statuses) else "won"


def fantasy_entry_status(statuses: Sequence[str]) -> str:
    return (
        "no_entry"
        if not statuses
        else "pending"
        if "pending" in statuses
        else "all_void"
        if all(value == "void" for value in statuses)
        else "scored"
    )


def fantasy_outcome(picks: Sequence[FantasyPick]) -> dict[str, Any]:
    """One member's week. Batch 283: an unused reserve is not a leg.

    A member with no reserve gets exactly the keys and values they always had, so a
    stored result's signature does not change and no finished week is re-announced. A
    reserve adds a ``reserve`` entry; it counts as a leg only once it came in, and the
    week stays pending while the reserve's own match is, unless the reserve has settled
    out (Batch 294): every starter settled and none void.
    """
    reserve = next((pick for pick in picks if is_reserve(pick)), None)
    starters = [pick for pick in picks if not is_reserve(pick)]
    legs = [pick for pick in picks if counts(pick)]
    statuses = [pick.status for pick in legs]
    waiting = reserve is not None and holds_open(reserve, picks)
    result = fantasy_entry_status(statuses + (["pending"] if waiting else []))
    outcome: dict[str, Any] = dict(
        entered=bool(starters) or reserve is not None and reserve.covers_slot is not None,
        slots_filled=len(starters),
        entry_result=result,
        weekly_points=sum(pick.points_awarded or 0 for pick in picks),
        pending=sum(value == "pending" for value in statuses) + waiting,
        won=sum(value == "won" for value in statuses),
        lost=sum(value == "lost" for value in statuses),
        void=sum(value == "void" for value in statuses),
    )
    if reserve is not None:
        outcome["reserve"] = dict(
            state=reserve_state(reserve, starters),
            covers_slot=reserve.covers_slot,
            result=reserve.status,
        )
    return outcome


def weekly_winner_ids(members: Sequence[dict[str, Any]]) -> list[str]:
    """Final scored entries compete as a weekly sum; absent/all-void entries do not."""
    eligible = [member for member in members if member["entry_result"] == "scored"]
    if not eligible:
        return []
    highest = max(member["weekly_points"] for member in eligible)
    return sorted(member["player_id"] for member in eligible if member["weekly_points"] == highest)


def signed_view(semantic: dict[str, Any]) -> dict[str, Any]:
    """What a game's result signature covers. Batch 294.

    A reserve that is not needed changes nothing for anybody, so its own match settling
    later, or being voided at the deadline, must not re-announce a final week as
    corrected. Its status is signed as ``not_needed`` whatever its own result; every other
    value, and every week without such a reserve, is signed exactly as before.
    """
    unused = {
        member["player_id"]
        for member in semantic.get("members", [])
        if member.get("reserve", {}).get("state") == "not_needed"
    }
    if not unused:
        return semantic
    view = dict(semantic)
    view["members"] = [
        {**member, "reserve": {**member["reserve"], "result": "not_needed"}}
        if member["player_id"] in unused
        else member
        for member in semantic["members"]
    ]
    view["legs"] = [
        {**leg, "status": "not_needed"}
        if "covers_slot" in leg and leg["covers_slot"] is None and leg["player_id"] in unused
        else leg
        for leg in semantic["legs"]
    ]
    return view


async def recompute_game(db: AsyncSession, game_id: uuid.UUID, now: datetime) -> bool:
    """Caller holds the league lock; persist a semantic change and its final fact."""
    game = await db.scalar(
        select(TwoGame)
        .where(TwoGame.id == game_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if game is None:
        return False
    payload: dict[str, Any]
    if game.kind == "group":
        group = list(
            await db.scalars(
                select(GroupPick).where(GroupPick.game_id == game.id).order_by(GroupPick.id)
            )
        )
        state = group_outcome([pick.status for pick in group])
        pending = any(pick.status == "pending" for pick in group)
        payload = dict(
            status=state,
            legs=[
                dict(pick_id=str(pick.id), player_id=str(pick.player_id), status=pick.status)
                for pick in group
            ],
        )
        boundary = game.window_start
    else:
        fantasy = list(
            await db.scalars(
                select(FantasyPick)
                .where(FantasyPick.game_id == game.id)
                .order_by(FantasyPick.player_id, FantasyPick.slot)
            )
        )
        # Batch 283: each reserve's effective points before anything is summed.
        if apply_reserves(fantasy):
            await db.flush()
        owners = sorted({pick.player_id for pick in fantasy})
        members = [
            dict(
                player_id=str(owner),
                **fantasy_outcome([pick for pick in fantasy if pick.player_id == owner]),
            )
            for owner in owners
        ]
        # Batch 294: a reserve that has settled out no longer holds the week open.
        pending = any(holds_open(pick, fantasy) for pick in fantasy)
        # An unused reserve is not a leg; with no reserve this is every pick, as before.
        legs = [pick for pick in fantasy if counts(pick)]
        state = (
            "pending"
            if pending
            else "no_entry"
            if not legs
            else "all_void"
            if all(pick.status == "void" for pick in legs)
            else "scored"
        )
        payload = dict(
            status=state,
            members=members,
            legs=[
                dict(
                    pick_id=str(pick.id),
                    player_id=str(pick.player_id),
                    slot=pick.slot,
                    status=pick.status,
                    points=pick.points_awarded,
                    # Only a reserve carries this, so a week without one hashes as before.
                    **({"covers_slot": pick.covers_slot} if is_reserve(pick) else {}),
                )
                for pick in fantasy
            ],
        )
        boundary = game.window_end
    final = now >= boundary and not pending
    if game.kind == "fantasy":
        payload["winner_ids"] = weekly_winner_ids(payload["members"]) if final else []
    semantic = dict(**payload, final=final)
    signature = hashlib.sha256(
        json.dumps(signed_view(semantic), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    key = f"game-result:v1:{game.id}"
    previous = await db.get(ProviderSnapshot, key, populate_existing=True)
    if previous is not None and previous.payload.get("signature") == signature:
        if not final and now >= game.locks_at and game.status != "cancelled":
            game.status = "locked"
        return False
    was_final = game.finalized_at is not None
    game.result_status = state
    game.result_version += 1
    if game.status != "cancelled":
        game.status = "settled" if final else "locked" if now >= game.locks_at else game.status
    if final and game.finalized_at is None:
        game.finalized_at = now
    values = dict(signature=signature, **semantic)
    if previous is None:
        db.add(ProviderSnapshot(key=key, payload=values, observed_at=now, expires_at=datetime.max))
    else:
        previous.payload, previous.observed_at = values, now
    if final:
        db.add(
            TwoGameEvent(
                game_id=game.id,
                league_id=game.league_id,
                week_id=game.week_id,
                game_kind=game.kind,
                kind="game_corrected" if was_final else "game_result",
                version=game.result_version,
                payload=dict(**semantic, result_version=game.result_version),
            )
        )
    await db.flush()
    children = list(await db.scalars(select(TwoGame).where(TwoGame.week_id == game.week_id)))
    if len(children) == 2 and all(child.finalized_at is not None for child in children):
        parent = await db.get(Gameweek, game.week_id)
        if parent is not None and parent.status != GameweekStatus.settled:
            parent.status, parent.settled_at = GameweekStatus.settled, now
    return True
