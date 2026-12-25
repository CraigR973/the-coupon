"""The Fantasy reserve: one optional 7th pick that covers one void starter. Batch 283.

The owner's rules (23 Dec 2026), as this module applies them:

- Slots 1-6 are starters and slot 7 is the reserve. The reserve is optional.
- The reserve comes in only when a starter that was picked settles void and the reserve's
  own match is not void. It covers one void starter; a second void starter scores 0. It
  never fills an empty starter slot, and with every starter played it scores 0 even when
  it won.
- "Void" is exactly what settlement already calls void; nothing here detects it.

The reserve's *effective* points are stored on its own row (``points_awarded``), with
``covers_slot`` naming the starter it came in for. Every weekly and season sum in the app
adds ``points_awarded`` across a member's picks, so storing the effective value keeps all
of them right without each learning the rule. ``apply_reserves`` recomputes it from the
picks' statuses alone, so it is idempotent and runs after every result, hand-entered
result and correction (``recompute_game`` calls it).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from typing import Literal

from src.config import settings
from src.models.two_game import FantasyPick
from src.services.scoring import points_for

RESERVE_SLOT = 7
STARTER_SLOTS = range(1, 7)

ReserveState = Literal["pending", "came_in", "not_needed"]


def reserve_available(week_label: date) -> bool:
    """Whether the Fantasy week named by this Saturday takes a reserve."""
    first = settings.fantasy_reserve_from
    return first is not None and week_label >= first


def is_reserve(pick: FantasyPick) -> bool:
    return pick.slot == RESERVE_SLOT


def counts(pick: FantasyPick) -> bool:
    """Whether a pick is one of the member's scoring legs: a starter, or a reserve in use."""
    return not is_reserve(pick) or pick.covers_slot is not None


def own_points(pick: FantasyPick) -> int | None:
    """What the reserve's own result is worth, as any pick's would be."""
    if pick.status == "pending":
        return None
    return points_for(pick.frozen_odds) if pick.status == "won" else 0


def cover(
    reserve: FantasyPick, starters: Sequence[FantasyPick], *, status: str | None = None
) -> int | None:
    """The starter this reserve comes in for, or ``None``.

    The lowest-numbered void starter, so "came in for" is stable however the results
    arrive. Only a reserve whose own match resolved won or lost can come in. ``status``
    asks the same question for a result the reserve does not carry yet: Batch 304's
    correction weighs a reserve's new result before it writes it.
    """
    if (reserve.status if status is None else status) not in ("won", "lost"):
        return None
    void = sorted(pick.slot for pick in starters if pick.status == "void")
    return void[0] if void else None


def settled_out(reserve: FantasyPick, starters: Sequence[FantasyPick]) -> bool:
    """Whether a reserve can no longer come in, before its own match has a result.

    Batch 294 (SX289-06): once every starter is settled and none is void, nothing can
    bring the reserve in, so it stops holding its member's week, and the league's, open.
    A correction that later voids a starter brings it back into play.
    """
    return reserve.status == "pending" and all(
        pick.status not in ("pending", "void") for pick in starters
    )


def holds_open(pick: FantasyPick, picks: Sequence[FantasyPick]) -> bool:
    """Whether this pick keeps a Fantasy week from going final: any pending pick, except a
    reserve that has settled out. ``picks`` holds the pick's own member's picks (or more)."""
    if pick.status != "pending":
        return False
    if not is_reserve(pick):
        return True
    starters = [row for row in picks if row.player_id == pick.player_id and not is_reserve(row)]
    return not settled_out(pick, starters)


def apply_reserves(picks: Sequence[FantasyPick]) -> bool:
    """Set each reserve's ``covers_slot`` and effective points from its member's starters.

    ``picks`` may hold several members' picks for one game. Returns whether anything
    changed. A reserve that is not in use scores 0 once its own match is resolved, and
    ``None`` while it is pending, like any pick.
    """
    by_member: dict[uuid.UUID, list[FantasyPick]] = defaultdict(list)
    for pick in picks:
        by_member[pick.player_id].append(pick)
    changed = False
    for own in by_member.values():
        reserve = next((pick for pick in own if is_reserve(pick)), None)
        if reserve is None:
            continue
        starters = [pick for pick in own if not is_reserve(pick)]
        covers = cover(reserve, starters)
        if covers is not None:
            points = own_points(reserve)
        else:
            # Batch 294: a reserve that has settled out scores 0 at once, as it will
            # once its own match is played, so its later result changes nothing.
            pending = reserve.status == "pending" and not settled_out(reserve, starters)
            points = None if pending else 0
        if (reserve.covers_slot, reserve.points_awarded) != (covers, points):
            reserve.covers_slot, reserve.points_awarded = covers, points
            changed = True
    return changed


def reserve_state(reserve: FantasyPick, starters: Sequence[FantasyPick]) -> ReserveState:
    """How the reserve stands for its member: in use, not needed, or still undecided."""
    if reserve.covers_slot is not None:
        return "came_in"
    if reserve.status == "void":
        return "not_needed"
    if reserve.status == "pending":
        return "not_needed" if settled_out(reserve, starters) else "pending"
    if any(pick.status == "pending" for pick in starters):
        # A starter still to settle could yet be void and bring the reserve in.
        return "pending"
    return "not_needed"


def reserve_state_among(picks: Sequence[FantasyPick], reserve: FantasyPick) -> ReserveState:
    """``reserve_state`` with the starters taken from one member's picks."""
    return reserve_state(
        reserve,
        [pick for pick in picks if pick.player_id == reserve.player_id and not is_reserve(pick)],
    )
