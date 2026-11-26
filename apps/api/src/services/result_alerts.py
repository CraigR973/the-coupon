"""Tell the site admins, once, when a picked fixture still has no result. Batch 253.

The first two-game weekend check (26 Nov 2026) found the gap. odds-api.io can keep a
called-off match "pending" for days, as it did on 22 Aug and with the abandoned tie of
24 Oct, and nothing told anybody: settlement just kept asking. A Fantasy or Group week
holding such a leg never goes final, so Home stays on that week and nobody gets a
result. Four hours after kick-off a missing result is no longer a match finishing late,
so the admins hear about it once per fixture, and the Results screen is where they enter
the score or void it.

No provider request, and it never fails the settlement pass that calls it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.models.notification import NotificationSend
from src.services.push_notification_service import send_notification

RESULT_MISSING = "result_missing"


def _kickoff_label(kickoff_utc: datetime, timezone_name: str) -> str:
    try:
        zone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        zone = ZoneInfo("UTC")
    return kickoff_utc.replace(tzinfo=UTC).astimezone(zone).strftime("%a %H:%M")


async def report_missing_results(sessions: async_sessionmaker[AsyncSession], now: datetime) -> int:
    """Push one alert per newly overdue fixture to every site admin; return how many."""
    from src.services.notification_triggers import _admin_players
    from src.services.two_game_settlement import unresolved_after

    told = 0
    async with sessions() as db, db.begin():
        overdue = await unresolved_after(db, now)
        if not overdue:
            return 0
        admins = await _admin_players(db)
        for fixture in overdue:
            claimed = await db.scalar(
                insert(NotificationSend)
                .values(kind=RESULT_MISSING, subject=str(fixture.id), sent_at=now)
                .on_conflict_do_nothing(constraint="uq_notification_sends_kind_subject")
                .returning(NotificationSend.id)
            )
            if claimed is None:
                continue
            for admin in admins:
                await send_notification(
                    db,
                    admin.id,
                    "A result is missing",
                    f"No result yet for {fixture.home} v {fixture.away}, which kicked off "
                    f"{_kickoff_label(fixture.kickoff_utc, admin.timezone)}. Enter the score "
                    "or void it in Admin → Results.",
                    data={"type": RESULT_MISSING, "url": "/admin/results"},
                    tag=f"result-missing-{fixture.id}",
                    timezone_name=admin.timezone,
                    now_utc=now,
                )
            told += 1
    return told
