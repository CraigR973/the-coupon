"""Shared manual truth, serialised across legacy and both independent games."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.league import League
from src.models.pick import Pick, PickMarket, PickOutcome
from src.models.two_game import FantasyPick, GroupPick, ProviderSnapshot
from src.services.odds_provider import EventSettlement
from src.services.scoring import resolve_pick, resolve_status
from src.services.two_game_reserve import RESERVE_SLOT, cover, is_reserve
from src.services.two_game_results import recompute_game
from src.services.two_game_settlement import result_key, result_lock, settlement_locks


@dataclass
class Correction:
    checked: int = 0
    legacy: list[dict[str, Any]] = field(default_factory=list)
    fantasy: list[dict[str, Any]] = field(default_factory=list)
    group: list[dict[str, Any]] = field(default_factory=list)
    by_league: dict[tuple[uuid.UUID, str], list[dict[str, Any]]] = field(default_factory=dict)
    legacy_pick_ids: list[uuid.UUID] = field(default_factory=list)


class CorrectionScopeChanged(Exception):
    """A new affected league appeared while ordered locks were being acquired."""


async def _reserve_points(db: AsyncSession, reserve: FantasyPick, status: str, points: int) -> int:
    """The points the reserve rule leaves a reserve with this result. Batch 304 (SX289-04).

    A reserve scores its own result only while it covers a void starter; otherwise it holds
    0, which is what ``apply_reserves`` writes when the game is recomputed. Weighed raw, an
    unused reserve that won always read as "0 → N": it was listed as changed and audited, the
    reserve rule then put it back to 0, and no correction on its match was ever idempotent.
    """
    starters = await db.scalars(
        select(FantasyPick).where(
            FantasyPick.game_id == reserve.game_id,
            FantasyPick.player_id == reserve.player_id,
            FantasyPick.slot != RESERVE_SLOT,
        )
    )
    return points if cover(reserve, list(starters), status=status) is not None else 0


@dataclass(frozen=True)
class _Reserve:
    """What one member's reserve holds: read from the row, so a copy is never stale."""

    pick_id: uuid.UUID
    week_id: uuid.UUID
    status: str
    covers_slot: int | None
    points: int | None


async def _reserves(db: AsyncSession, game_id: uuid.UUID) -> list[_Reserve]:
    """Every member's reserve in one Fantasy week; a Group game has none."""
    rows = await db.execute(
        select(
            FantasyPick.id,
            FantasyPick.week_id,
            FantasyPick.status,
            FantasyPick.covers_slot,
            FantasyPick.points_awarded,
        )
        .where(FantasyPick.game_id == game_id, FantasyPick.slot == RESERVE_SLOT)
        .order_by(FantasyPick.id)
    )
    return [_Reserve(*row) for row in rows]


def _report_reserves(
    result: Correction,
    league: tuple[uuid.UUID, str],
    game_id: uuid.UUID,
    before: list[_Reserve],
    after: list[_Reserve],
) -> None:
    """List each reserve the correction brought in or sent back out. Batch 312.

    The reserve rule runs when the week is recomputed, and it moves a pick that is usually
    on another match, so the pass over the corrected match's own picks never sees it. What
    is listed is a change in *whether the reserve counts*, even at 0 to 0 for one that
    lost; one that only covers a different void starter counts as it did. A reserve on the
    corrected match may already have its line, which keeps its "before" and ends on the
    points the rule left it with.
    """
    listed = {row["pick_id"]: row for row in result.fantasy}
    was = {reserve.pick_id: reserve for reserve in before}
    for now in after:
        prior = was.get(now.pick_id)
        if prior is None or (prior.covers_slot is None) == (now.covers_slot is None):
            continue
        line = listed.get(str(now.pick_id))
        if line is not None:
            line["points"] = now.points
            continue
        change = dict(
            pick_id=str(now.pick_id),
            league_slug=league[1],
            status_before=prior.status,
            points_before=prior.points,
            status=now.status,
            points=now.points,
            week_id=str(now.week_id),
            game_id=str(game_id),
            slot=RESERVE_SLOT,
        )
        result.fantasy.append(change)
        result.by_league.setdefault(league, []).append(change)


async def correct_shared_fixture(
    db: AsyncSession, fixture_id: uuid.UUID, settlement: EventSettlement, now: datetime
) -> Correction:
    models: tuple[type[Pick] | type[GroupPick] | type[FantasyPick], ...] = (
        Pick,
        GroupPick,
        FantasyPick,
    )
    leagues: set[uuid.UUID] = set()
    for model in models:
        leagues |= set(
            await db.scalars(
                select(model.league_id)
                .join(League, League.id == model.league_id)
                .where(
                    model.fixture_id == fixture_id,
                    League.deleted_at.is_(None),
                )
            )
        )
    await settlement_locks(db, list(leagues))
    await result_lock(db, fixture_id)
    for model in models:
        current_leagues = set(
            await db.scalars(
                select(model.league_id)
                .join(League, League.id == model.league_id)
                .where(model.fixture_id == fixture_id, League.deleted_at.is_(None))
            )
        )
        if not current_leagues <= leagues:
            raise CorrectionScopeChanged
    result = Correction()
    games: dict[uuid.UUID, tuple[uuid.UUID, str]] = {}
    for model in models:
        rows = (
            await db.execute(
                select(model, League.slug)
                .join(League, League.id == model.league_id)
                .where(
                    model.fixture_id == fixture_id,
                    model.status != "pending",
                    League.deleted_at.is_(None),
                )
                .order_by(model.id)
                .with_for_update(of=model)
                .execution_options(populate_existing=True)
            )
        ).all()
        for pick, slug in rows:
            result.checked += 1
            prior_status = pick.status.value if isinstance(pick, Pick) else pick.status
            if isinstance(pick, GroupPick):
                verdict = resolve_status(
                    PickMarket(pick.market), PickOutcome(pick.outcome), settlement
                )
                if verdict is None or verdict.value == prior_status:
                    continue
                pick.status = verdict.value
                change = dict(
                    pick_id=str(pick.id),
                    league_slug=slug,
                    week_id=str(pick.week_id),
                    game_id=str(pick.game_id),
                    status_before=prior_status,
                    status=pick.status,
                )
                result.group.append(change)
                games[pick.game_id] = (pick.league_id, slug)
            else:
                odds = pick.odds_at_pick if isinstance(pick, Pick) else pick.frozen_odds
                resolution = resolve_pick(
                    PickMarket(pick.market), PickOutcome(pick.outcome), odds, settlement
                )
                if resolution is None:
                    continue
                points = resolution.points
                if isinstance(pick, FantasyPick) and is_reserve(pick):
                    points = await _reserve_points(db, pick, resolution.status.value, points)
                if (resolution.status.value, points) == (prior_status, pick.points_awarded):
                    continue
                before_points = pick.points_awarded
                pick.status = (
                    resolution.status if isinstance(pick, Pick) else resolution.status.value
                )
                pick.points_awarded = points
                change = dict(
                    pick_id=str(pick.id),
                    league_slug=slug,
                    status_before=prior_status,
                    points_before=before_points,
                    status=resolution.status.value,
                    points=points,
                )
                if isinstance(pick, Pick):
                    result.legacy.append(change)
                    result.legacy_pick_ids.append(pick.id)
                else:
                    change.update(
                        week_id=str(pick.week_id), game_id=str(pick.game_id), slot=pick.slot
                    )
                    result.fantasy.append(change)
                    games[pick.game_id] = (pick.league_id, slug)
            result.by_league.setdefault((pick.league_id, slug), []).append(change)
    # Shared fixture input alone becomes global manual truth. Identical repeated
    # input advances only when canonical truth or a resolved claim actually changes.
    state = await db.get(ProviderSnapshot, result_key(fixture_id), populate_existing=True)
    payload = dict(state.payload) if state else {}
    entered = settlement.model_dump(mode="json")
    if result.checked and (
        payload.get("authority") != "manual"
        or payload.get("settlement") != entered
        or bool(result.by_league)
    ):
        payload.update(
            authority="manual", settlement=entered, generation=int(payload.get("generation", 0)) + 1
        )
        if state is None:
            db.add(
                ProviderSnapshot(
                    key=result_key(fixture_id),
                    fixture_id=fixture_id,
                    payload=payload,
                    observed_at=now,
                    expires_at=datetime.max,
                )
            )
        else:
            state.payload, state.observed_at = payload, now
    await db.flush()
    for game_id in sorted(games):
        before = await _reserves(db, game_id)
        await recompute_game(db, game_id, now)
        _report_reserves(result, games[game_id], game_id, before, await _reserves(db, game_id))
    # Stage legacy correction text after its rows are updated, using the existing
    # recipient/copy policy. Delivery is handled after the caller's commit.
    if result.legacy_pick_ids:
        from src.services.two_game_events import stage_legacy_corrections

        await stage_legacy_corrections(db, result.legacy_pick_ids, now, int(payload["generation"]))
    return result
