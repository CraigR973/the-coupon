"""Tell the site admins, once, when a finished match waits for a person. Batch 295.

Both markets settle on the score after 90 minutes (Batch 278). When the provider says a
match went to extra time and leaves that score out, the headline goals include extra
time, so settling on them could pay the wrong side: the Newport pick of 5 Dec again. The
provider's verdict now holds such a match (``EventSettlement.held``), every leg on it
stays pending as if it were still being played, and the admins are pushed once per
fixture to enter the score after 90 minutes in Admin → Results (SX289-03, December 2026
review). Until then the only trace was a log line, and logs go with each redeploy.

The same once-per-fixture push carries the morning cross-check's disagreements
(:mod:`src.services.result_cross_check`).

No provider request, and a push that fails never fails the settlement that called it.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.models.fixture import Fixture
from src.models.notification import NotificationSend
from src.models.two_game import ProviderSnapshot, ProviderWork
from src.services.odds_provider import HELD_EXTRA_TIME
from src.services.push_notification_service import send_notification
from src.services.result_alerts import _kickoff_label

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

#: ``notification_sends.kind`` for a match held for its score after 90 minutes.
RESULT_HELD = "result_held"


async def tell_admins_once(
    db: AsyncSession,
    *,
    kind: str,
    fixture: Fixture,
    now: datetime,
    title: str,
    body: Callable[[str], str],
) -> bool:
    """Push every site admin about one fixture, once ever per ``kind``; return whether now.

    The claim is the ``notification_sends`` row (Batch 253's rule), so a second call for the
    same fixture says nothing. ``body`` gets the kick-off in each admin's own timezone. It
    runs in a savepoint: a failure is logged and undone, claim included, so the next pass
    tries again and the caller's own work carries on.
    """
    from src.services.notification_triggers import _admin_players

    try:
        async with db.begin_nested():
            claimed = await db.scalar(
                insert(NotificationSend)
                .values(kind=kind, subject=str(fixture.id), sent_at=now)
                .on_conflict_do_nothing(constraint="uq_notification_sends_kind_subject")
                .returning(NotificationSend.id)
            )
            if claimed is None:
                return False
            for admin in await _admin_players(db):
                await send_notification(
                    db,
                    admin.id,
                    title,
                    body(_kickoff_label(fixture.kickoff_utc, admin.timezone)),
                    data={"type": kind, "url": "/admin/results"},
                    tag=f"{kind.replace('_', '-')}-{fixture.id}",
                    timezone_name=admin.timezone,
                    now_utc=now,
                )
    except Exception:
        log.exception("admin alert failed", kind=kind, fixture_id=str(fixture.id))
        return False
    return True


async def tell_admins_held(db: AsyncSession, fixture: Fixture, now: datetime) -> bool:
    """The held match's push: what happened, and where to enter the score."""
    return await tell_admins_once(
        db,
        kind=RESULT_HELD,
        fixture=fixture,
        now=now,
        title="A cup tie needs its 90-minute score",
        body=lambda kickoff: (
            f"{fixture.home} v {fixture.away}, which kicked off {kickoff}, went to extra time "
            "and the result has no score after 90 minutes, so its picks cannot be settled. "
            "Enter the score after 90 minutes in Admin → Results."
        ),
    )


async def report_held_results(sessions: async_sessionmaker[AsyncSession], now: datetime) -> int:
    """After a two-game settlement pass: push about each newly held match; return how many.

    A held match keeps its settlement work queued, and its latest provider read is the
    one the pass stored, so the queue says which fixtures still wait and the stored read
    says why. A result an admin entered is never a held one.
    """
    from src.services.two_game_settlement import result_key

    told = 0
    async with sessions() as db, db.begin():
        waiting = list(
            await db.scalars(
                select(Fixture)
                .join(ProviderWork, ProviderWork.fixture_id == Fixture.id)
                .where(ProviderWork.kind == "settlement")
                .distinct()
                .order_by(Fixture.kickoff_utc, Fixture.id)
            )
        )
        if not waiting:
            return 0
        by_key = {result_key(fixture.id): fixture for fixture in waiting}
        reads = list(
            await db.scalars(
                select(ProviderSnapshot)
                .where(ProviderSnapshot.key.in_(list(by_key)))
                .order_by(ProviderSnapshot.key)
            )
        )
        for read in reads:
            if read.payload.get("authority") == "manual":
                continue
            settlement = read.payload.get("settlement")
            if not isinstance(settlement, dict) or settlement.get("held") != HELD_EXTRA_TIME:
                continue
            if await tell_admins_held(db, by_key[read.key], now):
                told += 1
    return told
