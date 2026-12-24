"""Whether the league's Monzo link is failing. Batch 293 (MN288-01 b).

One rule, read in two places, so the two can never disagree: the site admins' "Monzo has
stopped reading" push (:mod:`src.services.payment_notices`) and the member line on the
week's payment strip ("Payments may take longer to show; the organiser has been told").

The link is failing when Monzo has refused the saved login (``needs_reconnect``), or when it
is meant to be reading (``connected``) and has not read anything for an hour. That second
half is how a lapsed approval looks: Monzo refuses every read while the link still says
``connected``. A link half-way through a connect, or never connected, is not failing.

Only the health columns are read; the sealed tokens never are.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.league import League
from src.models.monzo_connection import MonzoConnection, MonzoLinkStatus

#: "Has failed to read for an hour" (owner, 2026-10-18): measured from the last successful
#: read, so it catches a payments service that has stopped as well as one that fails.
LINK_STALE_AFTER = timedelta(hours=1)


def link_failing(
    status: MonzoLinkStatus | str,
    last_success_at: datetime | None,
    created_at: datetime,
    now: datetime,
) -> bool:
    """The rule above, on the connection's health columns."""
    status = MonzoLinkStatus(status)
    if status == MonzoLinkStatus.needs_reconnect:
        return True
    if status != MonzoLinkStatus.connected:
        return False
    return now - (last_success_at or created_at) >= LINK_STALE_AFTER


async def payments_delayed(db: AsyncSession, league: League, now: datetime) -> bool:
    """Whether this league's members should be told their link payments may show late.

    Only a league whose payments are read through the Monzo link (it has a link id) is
    affected; any other league's members pay in ways the link never sees.
    """
    if not league.monzo_link_id:
        return False
    row = (
        await db.execute(
            select(
                MonzoConnection.status,
                MonzoConnection.last_success_at,
                MonzoConnection.created_at,
            )
        )
    ).one_or_none()
    if row is None:
        return False
    return link_failing(row.status, row.last_success_at, row.created_at, now)
