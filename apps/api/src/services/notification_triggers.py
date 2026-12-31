"""Domain notification triggers — thin wrappers over ``send_notification``.

Batch 1 kept only the league-membership trigger the leagues routers call; Batch 4 adds the
pick-reminder trigger the scheduler drives. Each decides *who* to notify and with what copy;
``send_notification`` enforces per-member mute / quiet hours and does the delivery.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.fixture import Fixture
from src.models.gameweek import Gameweek, GameweekStatus
from src.models.gameweek_completion import GameweekCompletion
from src.models.notification import ActionType, ActorType, AuditLog
from src.models.pick import Pick, PickStatus
from src.models.profile import Profile, UserRole
from src.models.two_game import ProviderSnapshot
from src.rate_limit import consume_durable_limit
from src.services.discovery_health import DiscoveryHealth
from src.services.dues import format_pence, owed_to_pick
from src.services.football_data import CONTEXT_MAX_AGE
from src.services.football_health import FootballAlert, FootballRecovery, FootballTrouble
from src.services.football_provider import CompetitionKey
from src.services.gameweek import (
    NotificationTarget,
    RoundProgress,
    members_missing_picks,
    notification_targets,
)
from src.services.push_notification_service import (
    PreparedNotification,
    PushDeliveryReport,
    collect_notification_intents,
    deliver_prepared_notification,
    prepare_collected_notifications,
    record_notification_outcomes,
    send_notification,
)
from src.services.round_completion import (
    claim_pending_completion,
    complete_rounds_after_roster_change,
    mark_delivered,
)
from src.services.season_calendar import labels_for_gameweeks
from src.services.selection_text import selection_summary

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class PreparedFanout:
    """One trigger's copied push plans, with no live ORM state attached."""

    notifications: tuple[PreparedNotification, ...]
    targeted: int
    completion_id: uuid.UUID | None = None


@dataclass(frozen=True)
class DeliveredFanout:
    """A prepared fan-out and the session-free outcomes it produced."""

    prepared: PreparedFanout
    reports: tuple[PushDeliveryReport, ...]


async def _admin_players(session: AsyncSession) -> Sequence[Profile]:
    """Active, non-deleted admin profiles — recipients for admin alerts."""
    result = await session.execute(
        select(Profile).where(
            Profile.role == UserRole.admin,
            Profile.deleted_at.is_(None),
            Profile.is_active.is_(True),
        )
    )
    return result.scalars().all()


async def notify_member_joined(
    session: AsyncSession,
    player_name: str,
    league_name: str,
    league_id: uuid.UUID,
) -> None:
    """Notify admins when an existing player joins a league via code or invite.

    ``league_id`` is required rather than optional, which is the point of Batch 85. This
    was the one trigger Batch 76 did not update, so a site admin who had muted a league
    still got its "New member" push — the message names the league in both its title and
    its body, so it is exactly the kind ``send_notification``'s league gate exists for.
    Leaving the parameter defaulted would have let a fourth call site reintroduce the
    same omission silently.
    """
    for admin in await _admin_players(session):
        await send_notification(
            session,
            admin.id,
            f"New member: {league_name}",
            f"{player_name} has joined {league_name}.",
            timezone_name=admin.timezone,
            league_id=league_id,
        )


#: How long one "unreachable" row silences the next. Unreachable never pushes and opens no
#: outage: it is a real signal but not one that needs somebody's Saturday afternoon, so it
#: leaves a row at most every six hours for whoever looks on Monday.
FOOTBALL_PROVIDER_QUIET_COOLDOWN = timedelta(hours=6)

#: The ``changes`` key that makes a ``football_provider_degraded`` row part of an outage's
#: record, ``"opened"`` or ``"closed"``. Batch 269. Rows written before it carry no such
#: key, so they neither open an outage nor close one.
OUTAGE_KEY = "outage"

#: Serialises opening and closing an outage. Railway runs one replica, but two containers
#: overlap during a redeploy and both run the scheduler, and without this both could read
#: "no outage" and both push. Arbitrary constant, unique among this app's advisory locks.
_OUTAGE_LOCK_KEY = 930269


@dataclass(frozen=True)
class FootballOutage:
    """The outage still open: what opened it, and when. Batch 269."""

    trouble: FootballTrouble
    source: str | None
    endpoint: str | None
    opened_at: datetime


class OutageAfterRecovery(StrEnum):
    """What a recovery left behind, so its caller knows whether to keep checking."""

    #: It ended the open outage, and the site admins were told.
    closed = "closed"
    #: There was no outage to end.
    none_open = "none_open"
    #: An outage is open and this did not end it.
    still_open = "still_open"


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _how_long(span: timedelta) -> str:
    """``2 days 14 hours``, ``3 hours 5 minutes``, ``1 minute``: the largest two units."""

    def unit(count: int, name: str) -> str:
        return f"{count} {name}" if count == 1 else f"{count} {name}s"

    minutes = max(1, int(span.total_seconds() // 60))
    days, minutes = divmod(minutes, 24 * 60)
    hours, minutes = divmod(minutes, 60)
    if days:
        return unit(days, "day") + (f" {unit(hours, 'hour')}" if hours else "")
    if hours:
        return unit(hours, "hour") + (f" {unit(minutes, 'minute')}" if minutes else "")
    return unit(minutes, "minute")


async def _lock_football_outages(session: AsyncSession) -> None:
    await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _OUTAGE_LOCK_KEY})


async def open_football_outage(session: AsyncSession) -> FootballOutage | None:
    """The outage still open, if any: whatever the newest opening or closing row says."""
    row = (
        await session.execute(
            select(AuditLog.changes, AuditLog.timestamp)
            .where(
                AuditLog.action_type == ActionType.football_provider_degraded,
                AuditLog.changes[OUTAGE_KEY].astext.in_(("opened", "closed")),
            )
            .order_by(AuditLog.timestamp.desc())
            .limit(1)
        )
    ).one_or_none()
    changes = (row.changes if row is not None else None) or {}
    if row is None or changes.get(OUTAGE_KEY) != "opened":
        return None
    return FootballOutage(
        trouble=FootballTrouble(changes["trouble"]),
        source=changes.get("source"),
        endpoint=changes.get("endpoint"),
        opened_at=row.timestamp,
    )


async def notify_football_provider_trouble(session: AsyncSession, alert: FootballAlert) -> bool:
    """Record that the football data source has bitten, and tell the admins once. Batch 101.

    Returns whether anything was written. ``False`` is the normal answer during an outage
    rather than a failure: a loud alert while one is open adds nothing, however long it
    lasts (Batch 269), and an unreachable one inside its quiet cooldown adds nothing. The
    caller logs either way; this decides only whether to make a noise.

    A loud alert opens an outage: one row and one push to the site admins. The row goes
    down *with* the push and not instead of it. The push is what reaches a person on the
    day; the row is what is still there on Monday when somebody asks how long this has
    been happening, and it is what keeps the next alert quiet, so the silence survives a
    redeploy, which an in-process flag would not.
    """
    if not alert.loud:
        since = _utc_now() - FOOTBALL_PROVIDER_QUIET_COOLDOWN
        recent = await session.execute(
            select(AuditLog.id)
            .where(
                AuditLog.action_type == ActionType.football_provider_degraded,
                AuditLog.timestamp >= since,
            )
            .limit(1)
        )
        if recent.scalar_one_or_none() is not None:
            return False
        session.add(
            AuditLog(
                actor_id=None,
                actor_type=ActorType.system,
                action_type=ActionType.football_provider_degraded,
                target_table="",
                target_id=None,
                changes={"trouble": str(alert.trouble), "detail": alert.detail},
            )
        )
        return True

    await _lock_football_outages(session)
    if await open_football_outage(session) is not None:
        return False
    session.add(
        AuditLog(
            actor_id=None,
            actor_type=ActorType.system,
            action_type=ActionType.football_provider_degraded,
            target_table="",
            target_id=None,
            changes={
                "trouble": str(alert.trouble),
                "detail": alert.detail,
                "source": alert.source,
                "endpoint": alert.endpoint,
                OUTAGE_KEY: "opened",
            },
            # Read after the lock, not the transaction's start: the newest row decides
            # whether an outage is open, so a row must not be dated before one it follows.
            timestamp=_utc_now(),
        )
    )
    for admin in await _admin_players(session):
        await send_notification(
            session,
            admin.id,
            alert.title,
            alert.detail,
            timezone_name=admin.timezone,
        )
    return True


#: In ``provider_snapshots``: the league tables the admins have been told about. Batch 277.
_OVERDUE_TABLES = "football-tables:v1:overdue"


async def notify_tables_overdue(
    session: AsyncSession, overdue: Sequence[CompetitionKey], *, after: timedelta
) -> bool:
    """Tell the admins which league tables have stopped being renewed, once each. Batch 277.

    ``overdue`` is every one that has gone longer than ``after``. A table is named again only
    when it has been renewed since. One that reached nobody, because of quiet hours or no
    subscription, is not counted as told and is tried again at the next run. Returns whether a
    push went out.
    """
    record = await session.get(ProviderSnapshot, _OVERDUE_TABLES)
    told = set(record.payload["competitions"]) if record is not None else set()
    names = {competition.slug: competition.name for competition in overdue}
    new = [name for slug, name in names.items() if slug not in told]
    sent = 0
    if new:
        listed = ", ".join(new[:3]) + (f" and {len(new) - 3} more" if len(new) > 3 else "")
        for admin in await _admin_players(session):
            sent += await send_notification(
                session,
                admin.id,
                "League tables not updating",
                f"{listed}: no new table for over {_how_long(after)}. Positions leave the "
                f"cards after {_how_long(CONTEXT_MAX_AGE)}.",
                # Batch 296: so the alarm leaves an inbox copy, like the backup alarm.
                data={"type": "tables_overdue", "url": "/admin"},
                timezone_name=admin.timezone,
            )
    still = set(names) if sent else told & set(names)
    if record is None:
        record = ProviderSnapshot(key=_OVERDUE_TABLES, expires_at=datetime.max)
        session.add(record)
    record.payload = {"competitions": sorted(still)}
    record.observed_at = _utc_now()
    return sent > 0


def _back_detail(outage: FootballOutage, recovery: FootballRecovery, span: timedelta) -> str:
    how_long = _how_long(span)
    if outage.trouble is FootballTrouble.blind_cross_check:
        return f"Fixtures are being checked before lock again, after {how_long}."
    refused = outage.source or "The football data source"
    others = sorted({source for source, _ in recovery.answered if source != outage.source})
    itself = any(
        source == outage.source and (outage.endpoint is None or endpoint == outage.endpoint)
        for source, endpoint in recovery.answered
    )
    if others and not itself:
        return f"{others[0]} is answering, {how_long} after {refused} refused."
    return f"{refused} answers again, after {how_long}."


async def notify_football_provider_recovered(
    session: AsyncSession, recovery: FootballRecovery
) -> OutageAfterRecovery:
    """End the open outage if this is the read that ends it, and tell the admins. Batch 269.

    One row and one push, "Football data is back", saying how long it was out. What counts
    as the end is :meth:`FootballRecovery.ends`: the endpoint that refused answering, or
    another source, or a cross-check that verified a fixture after an unchecked card.
    """
    await _lock_football_outages(session)
    outage = await open_football_outage(session)
    if outage is None:
        return OutageAfterRecovery.none_open
    if not recovery.ends(outage.trouble, source=outage.source, endpoint=outage.endpoint):
        return OutageAfterRecovery.still_open
    now = _utc_now()
    detail = _back_detail(outage, recovery, now - outage.opened_at)
    session.add(
        AuditLog(
            actor_id=None,
            actor_type=ActorType.system,
            action_type=ActionType.football_provider_degraded,
            target_table="",
            target_id=None,
            changes={
                "trouble": str(outage.trouble),
                "detail": detail,
                "opened_at": outage.opened_at.isoformat(),
                OUTAGE_KEY: "closed",
            },
            timestamp=now,
        )
    )
    for admin in await _admin_players(session):
        await send_notification(
            session,
            admin.id,
            "Football data is back",
            detail,
            timezone_name=admin.timezone,
        )
    return OutageAfterRecovery.closed


#: How often the discovery-silence alarm may reach a phone while the condition holds.
#:
#: Once a day, which is the cadence of the job that raises it: the alarm exists to be
#: noticed, and an alert that repeats every run is one that gets muted.
DISCOVERY_SILENCE_ALERT_LIMIT = "1/day"

#: The durable bucket the cooldown above is counted in.
#:
#: A rate-limit counter rather than an audit row, deliberately. The cooldown has to
#: survive a redeploy — the failure it guards ran for a week, and an in-process timer
#: would forget it on every release — and ``rate_limit_counters`` is exactly that: one
#: row per bucket, rolled forward in place, already pruned by the scheduler. The
#: alternative was a new ``ActionType``, and `ALTER TYPE ... ADD VALUE` cannot be undone
#: against a production database with no restore point (owner's 2026-07-30 deferral), for
#: an alert-delivery change that has no other reason to migrate.
DISCOVERY_SILENCE_ALERT_KEY = "alert:discovery-silence"


async def notify_discovery_silence(session: AsyncSession, health: DiscoveryHealth) -> bool:
    """Push the discovery-silence alarm to the site admins. Batch 129.

    Returns whether anything was sent. ``False`` means an alert is still inside its
    cooldown, which is the normal answer while a deployment stays broken.

    Batch 119 built these two reads because **no round was created by any scheduled job
    for a week** and nothing surfaced it — and then routed them to the admin dashboard
    and the logs, both of which need somebody to go and look. This is the half that
    reaches a person: the product already has a push channel and a set of site admins,
    and the alarm that exists to catch a silent week should not itself be silent.

    What it detects is untouched; only where it arrives is new.
    """
    if not health.alarm:
        # Guarded here and not only in the caller. A trigger that fires on a healthy read
        # because somebody called it in the wrong branch is a worse failure than the one
        # this exists for: an alert nobody believes is an alert nobody acts on.
        return False

    if not await consume_durable_limit(
        session, DISCOVERY_SILENCE_ALERT_KEY, DISCOVERY_SILENCE_ALERT_LIMIT
    ):
        return False

    starved = health.leagues_without_open_round
    if starved:
        # The urgent half, and the one that comes true within hours: members with a
        # league and nothing in it to play.
        body = ", ".join(f"{league.name} ({league.members})" for league in starved[:3])
        if len(starved) > 3:
            body += f" and {len(starved) - 3} more"
        detail = f"No round to pick in: {body}."
    else:
        hours = health.hours_since_newest_round
        detail = (
            f"No new round has been created for {hours:.0f} hours."
            if hours is not None
            else "No round has ever been created."
        )

    for admin in await _admin_players(session):
        await send_notification(
            session,
            admin.id,
            "The Coupon has stopped building rounds",
            detail,
            data={"type": "discovery_silence", "url": "/admin"},
            tag="discovery-silence",
            timezone_name=admin.timezone,
        )
    return True


#: How often a failed off-site backup may reach a phone. Batch 95.
#:
#: The job runs once a week, so this bounds a manual rerun loop rather than the schedule —
#: a person retrying ``python -m src.run_scheduled offsite-backup`` while fixing the target
#: should not be paged on every attempt.
BACKUP_FAILED_ALERT_LIMIT = "1/day"

#: The durable cooldown bucket, for the reason Batch 129 gives above: it survives a
#: redeploy, and it needs no ``ActionType`` migration.
BACKUP_FAILED_ALERT_KEY = "alert:backup-failed"


async def notify_backup_failed(session: AsyncSession, reason: str) -> bool:
    """Push a failed off-site backup to the site admins. Batch 95.

    Returns whether anything was sent; ``False`` means the cooldown held it back.

    The job also writes ``backup_failed`` to the audit log, as the on-demand backup always
    has, but an audit row and a log line both wait for somebody to look — and a weekly
    backup that fails quietly is one nobody learns about until the day they need it.
    """
    if not await consume_durable_limit(session, BACKUP_FAILED_ALERT_KEY, BACKUP_FAILED_ALERT_LIMIT):
        return False
    detail = reason if len(reason) <= 180 else reason[:177] + "..."
    for admin in await _admin_players(session):
        await send_notification(
            session,
            admin.id,
            "The weekly backup failed",
            detail,
            data={"type": "backup_failed", "url": "/admin"},
            tag="backup-failed",
            timezone_name=admin.timezone,
        )
    return True


def _lock_label(locks_at_utc: datetime, timezone_name: str) -> str:
    """The deadline on the member's own clock, as ``Sat 14:30``.

    The copy said "14:30" flat until Batch 30. Lock time has been per-league since
    Batch 14 and admin-configurable since Batch 15, so a constant is simply wrong for
    a league playing Friday to Monday — and the reminder can precede the deadline by
    more than a day, which is why the weekday is named too. Unknown timezones fall back
    to UTC, matching ``push_notification_service``.
    """
    try:
        zone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        zone = ZoneInfo("UTC")
    return locks_at_utc.replace(tzinfo=UTC).astimezone(zone).strftime("%a %H:%M")


async def send_pick_reminders(session: AsyncSession, gameweek: Gameweek) -> int:
    """Push a reminder to every active member who hasn't picked for ``gameweek``.

    Returns the number of members nudged (a member in N leagues without a pick is nudged
    once per league). ``send_notification`` honours each member's mute / quiet hours, so a
    suppressed recipient is still counted here — this reports who was *targeted*, and the
    delivery layer decides what actually goes out.

    The ``url`` is the point of naming the league in the body: before Batch 30 no address
    in the app named a league's coupon, so ``sw.ts`` fell back to ``/`` and a reminder about
    league B dropped the member on a list of every league they play.
    """
    reminded = 0
    members = await members_missing_picks(session, gameweek)
    # Batch 205 (ADR 0009). In a league that charges a fee, a member who owes cannot pick
    # until they pay, so their reminder says so. A league without a fee reads nothing more.
    owed = (
        await owed_to_pick(session, gameweek, [uuid.UUID(m.player_id) for m in members])
        if any(member.league_entry_fee_pence is not None for member in members)
        else {}
    )
    for member in members:
        lock = _lock_label(gameweek.locks_at_utc, member.timezone)
        amount = owed.get(uuid.UUID(member.player_id))
        body = (
            f"You haven't made your pick in {member.league_name} yet — picks lock {lock}."
            if amount is None
            else f"You haven't made your pick in {member.league_name} yet. You owe "
            f"{format_pence(amount)}, so pay to pick before picks lock {lock}."
        )
        await send_notification(
            session,
            uuid.UUID(member.player_id),
            "Pick due",
            body,
            data={
                "type": "pick_reminder",
                "league_id": member.league_id,
                "url": f"/leagues/{member.league_slug}/predictions",
            },
            tag=f"pick-reminder-{member.league_id}",
            timezone_name=member.timezone,
            league_id=uuid.UUID(member.league_id),
        )
        reminded += 1
    return reminded


async def notify_picks_open(session: AsyncSession, gameweek: Gameweek) -> int:
    """Tell a league its round is now claimable. Batch 76.

    ``run_open_gameweeks`` has flipped ``scheduled -> open`` hourly since Batch 27 and
    returned the rounds it moved; it simply told nobody. This is that missing half.

    **Dead code in 2-1 Hibs until the owner sets an offset**, and shipped anyway. That
    league has ``pick_open_offset_minutes`` unset, so its rounds are born ``open`` at
    discovery and ``open_due_gameweeks`` will never move one — there is no opening instant
    to announce. It is correct for ``the-coupon``, which carries the offset already.

    Everyone active and unmuted is told, not only those without a pick: nobody can hold a
    pick in a round that has this instant only just passed.
    """
    told = 0
    for member in await notification_targets(session, gameweek):
        await send_notification(
            session,
            uuid.UUID(member.player_id),
            "Picks are open",
            f"The coupon is open in {member.league_name} — "
            f"picks lock {_lock_label(gameweek.locks_at_utc, member.timezone)}.",
            data={
                "type": "picks_open",
                "league_id": member.league_id,
                "url": f"/leagues/{member.league_slug}/predictions",
            },
            tag=f"picks-open-{member.league_id}-{gameweek.id}",
            timezone_name=member.timezone,
            league_id=uuid.UUID(member.league_id),
        )
        told += 1
    return told


#: The fragment the web app answers its copy section at.
#:
#: Batch 105 merged the combined coupon into the current round and made this the section's
#: one address — ``COUPON_SECTION_ID`` in ``apps/web/src/lib/leagues.ts``, exported there
#: precisely so the anchor, the redirect and this link cannot drift apart. A notification
#: is the only place outside that module where the address gets minted by hand, which is
#: why it is a named constant here and asserted in a test rather than typed into an
#: f-string.
COUPON_SECTION_HASH = "#coupon"


def coupon_section_url(league_slug: str, gameweek_id: uuid.UUID) -> str:
    """A deep link to one round's copy section — the completion alert's destination.

    Both halves of the address are load-bearing. The gameweek id is league-scoped, so it
    only resolves against the league it came from; and the round has to be named because
    "all picks are in" is worth reading after the coupon has moved on, at which point the
    league's *current* round is a different one.
    """
    return f"/leagues/{league_slug}/predictions?gw={gameweek_id}{COUPON_SECTION_HASH}"


async def notify_pick_made(
    session: AsyncSession,
    gameweek: Gameweek,
    picker_id: uuid.UUID,
    picker_name: str,
    selection: str,
    odds: Decimal,
    *,
    moved: bool,
    progress: RoundProgress,
) -> int:
    """Tell the rest of the league somebody claimed — or moved. Batch 76, reworded in 107.

    The event the game is actually built around: the coupon is a land-grab, and until
    Batch 76 nothing announced a grab. ``moved`` carries the more useful half — a member
    switching frees their old selection back into the pool, and nothing in the product
    said so.

    **The copy is one line now.** It read
    ``New pick in 2-1 Hibs`` / ``Dave took Arsenal at 1.80 in 2-1 Hibs.`` — which named
    the league twice, in a tray entry that is already league-scoped, and spent both of
    them saying nothing a member wanted. It now reads
    ``2-1 Hibs`` / ``Dave picked Arsenal @ 1.80 · 3/12 picked``: the league once, in the
    title where the tray puts it, and the recovered room given to the thing nobody could
    previously find out from a phone — how close the coupon is to being worth copying.

    **None of this is a disclosure.** ``routers/gameweek.py``'s ``_gameweek_members``
    already serves every member's pick, the holder's name and the frozen price to any
    member of that league *before* lock, because the land-grab is unreadable otherwise.
    This says on a phone what the screen already says.

    ``odds`` is ``Pick.odds_at_pick`` — the price frozen onto the row at claim time, never
    a live quote. A winning pick scores ``round(odds × 10)`` against that stored number, so
    an alert quoting anything else would be quoting a score nobody gets. ``progress`` is
    passed in for the same reason: the submitting member's response carries those two
    numbers, and a push that re-counted them would be free to disagree with the screen
    that member is looking at.

    The ``tag`` collapses per ``(league, round)``, which is load-bearing rather than tidy:
    twelve members each notifying eleven others is 132 sends a round in 2-1 Hibs, and the
    owner has chosen that over a digest. One live pick alert in the tray is what makes it
    survivable — that and the per-league mute, which this passes.
    """
    verb = "moved to" if moved else "picked"
    told = 0
    for member in await notification_targets(session, gameweek, excluding=picker_id):
        await send_notification(
            session,
            uuid.UUID(member.player_id),
            member.league_name,
            f"{picker_name} {verb} {selection} @ {odds:.2f} · "
            f"{progress.picked_count}/{progress.member_count} picked",
            data={
                "type": "pick_changed" if moved else "pick_made",
                "league_id": member.league_id,
                "url": f"/leagues/{member.league_slug}/predictions",
            },
            tag=f"pick-made-{member.league_id}-{gameweek.id}",
            timezone_name=member.timezone,
            league_id=uuid.UUID(member.league_id),
        )
        told += 1
    return told


async def prepare_pick_made_fanout(
    session: AsyncSession,
    gameweek: Gameweek,
    picker_id: uuid.UUID,
    picker_name: str,
    selection: str,
    odds: Decimal,
    *,
    moved: bool,
    progress: RoundProgress,
) -> PreparedFanout:
    """Run the ordinary trigger as a read-only preparation phase.

    The trigger above remains the single authority for audience, copy, tags and mute
    policy. Inside the collector, its ``send_notification`` calls copy subscriptions and
    payloads rather than touching the network.
    """
    with collect_notification_intents() as intents:
        targeted = await notify_pick_made(
            session,
            gameweek,
            picker_id=picker_id,
            picker_name=picker_name,
            selection=selection,
            odds=odds,
            moved=moved,
            progress=progress,
        )
    notifications = await prepare_collected_notifications(session, intents)
    return PreparedFanout(notifications=tuple(notifications), targeted=targeted)


def _completion_body(completion: GameweekCompletion) -> str:
    """``Dave picked Arsenal @ 1.80 · 12/12 picked — all picks are in``.

    Deliberately the ordinary pick line with a clause on the end rather than a message of
    its own. It replaces that alert rather than following it, so it has to carry what the
    alert would have carried: the last member's name is the one piece of the round nobody
    else in the league can see coming, and burying it under a bare "all picks are in"
    would make the completion the *less* informative of the two events.

    Every value comes off the row, frozen at the transition. A retry can run after that
    member has moved their pick, and the event is what happened when the coupon filled.

    **What it names changed in Batch 116.** It printed ``completion.selection``, which is
    ``Pick.runner_name`` — a team name for Match Odds and ``The Draw`` or ``Yes`` for
    everything else — so the one alert a round only ever sends could reach twelve phones
    saying a price and a progress count and no fixture. Revision ``024`` froze the four
    values a selection is *named* from onto the row, and the phrase is rendered here from
    those, in the same words the coupon uses.

    A row written before ``024`` has none of them and falls back to ``selection``: that is
    the alert it would have produced anyway, and there is nothing honest to backfill it
    from — the round may since have settled and the picker may since have moved.
    """
    named = (
        selection_summary(
            completion.market,
            completion.outcome,
            completion.fixture_home,
            completion.fixture_away,
        )
        if completion.market is not None
        and completion.outcome is not None
        and completion.fixture_home is not None
        and completion.fixture_away is not None
        else completion.selection
    )
    if not completion.final_picker_name:
        # Batch 130. The round filled because the roster changed — somebody left, was
        # removed or was deactivated — so there is no last pick to name and no member to
        # credit. The line the pick path produces is untouched; this is the case that
        # previously produced no line at all.
        #
        # Keyed on the empty **name**, not on a null id. `final_picker_id` is nullable for
        # an older reason — a deleted profile sets it null and leaves the row — so a null
        # id also means "the member who completed this has since gone", which is a
        # different thing and still has a name to print. Nothing but the roster-change
        # path ever writes an empty name.
        return f"{completion.member_count}/{completion.member_count} picked " f"— all picks are in"
    return (
        f"{completion.final_picker_name} picked {named} "
        f"@ {completion.odds:.2f} · {completion.member_count}/{completion.member_count} "
        f"picked — all picks are in"
    )


async def settle_completion_after_roster_change(session: AsyncSession, league_id: uuid.UUID) -> int:
    """Complete and announce any round this roster change has just filled. Batch 130.

    Returns how many notifications went out. Commits its own work and swallows its own
    failures, for the same reason the pick path's announcements do: leaving a league,
    being removed from one, or having an account deleted must not turn into a 500
    because a push subscription is dead.

    Called *after* the membership change has committed, so the progress it reads is the
    one the league actually has.
    """
    try:
        told = 0
        for gameweek in await complete_rounds_after_roster_change(session, league_id):
            told += await announce_all_picked(session, gameweek) or 0
        await session.commit()
        if told:
            log.info("round completed by a roster change", league_id=str(league_id), told=told)
        return told
    except Exception:
        log.exception("roster-change completion failed", league_id=str(league_id))
        await session.rollback()
        return 0


async def announce_all_picked(session: AsyncSession, gameweek: Gameweek) -> int | None:
    """Deliver this round's completion event, if one is waiting to be delivered.

    Returns the number of members told, or ``None`` when there was nothing to do — the
    round is not complete, its event has already gone out, or another request holds it.
    The caller commits; a raise here leaves ``delivered_at`` null and the next submission
    on the round tries again.

    **Everybody, including the final picker.** Every other pick alert excludes the person
    who caused it, because telling someone what they just did is noise. This one is the
    exception and the reason is the whole point of the batch: the member who completes the
    coupon is the one person for whom something has changed — the round is now worth
    copying and placing, and they are the one holding it.
    """
    completion = await claim_pending_completion(session, gameweek)
    if completion is None:
        return None

    told = await _send_all_picked(session, gameweek, completion)
    mark_delivered(completion)
    return told


async def _send_all_picked(
    session: AsyncSession,
    gameweek: Gameweek,
    completion: GameweekCompletion,
) -> int:
    """Send the claimed completion; its caller decides when it is durable."""
    body = _completion_body(completion)
    told = 0
    for member in await notification_targets(session, gameweek):
        await send_notification(
            session,
            uuid.UUID(member.player_id),
            member.league_name,
            body,
            data={
                "type": "all_picked",
                "league_id": member.league_id,
                "url": coupon_section_url(member.league_slug, gameweek.id),
            },
            tag=f"all-picked-{member.league_id}-{gameweek.id}",
            timezone_name=member.timezone,
            league_id=uuid.UUID(member.league_id),
        )
        told += 1
    return told


async def prepare_all_picked_fanout(
    session: AsyncSession, gameweek: Gameweek
) -> PreparedFanout | None:
    """Claim and prepare a completion without stamping it delivered yet."""
    completion = await claim_pending_completion(session, gameweek)
    if completion is None:
        return None
    with collect_notification_intents() as intents:
        targeted = await _send_all_picked(session, gameweek, completion)
    notifications = await prepare_collected_notifications(session, intents)
    return PreparedFanout(
        notifications=tuple(notifications),
        targeted=targeted,
        completion_id=completion.id,
    )


async def deliver_prepared_fanout(prepared: PreparedFanout) -> DeliveredFanout:
    """Perform a whole fan-out sequentially, with no session in scope."""
    reports = []
    for notification in prepared.notifications:
        reports.append(await deliver_prepared_notification(notification))
    return DeliveredFanout(prepared=prepared, reports=tuple(reports))


async def record_prepared_fanout(session: AsyncSession, delivered: DeliveredFanout) -> None:
    """Persist delivery outcomes and, only then, finish a completion event."""
    await record_notification_outcomes(session, delivered.reports)
    completion_id = delivered.prepared.completion_id
    if completion_id is None:
        return
    completion = await session.get(GameweekCompletion, completion_id, with_for_update=True)
    if completion is not None and completion.delivered_at is None:
        mark_delivered(completion)


# ── The round has settled (Batch 135) ─────────────────────────────────────────


def round_name(season_week: str | None, number: int | None, starts_on: date) -> str:
    """What a round is called, as the round screen calls it — ``roundName`` in
    ``lib/coupon.ts``.

    The season's week label first, then the league's own number, then the date, so the
    message names the round the way the screen it opens on does. Every production round
    carries a number, so the date is a fallback nobody should normally read.
    """
    if season_week:
        return f"Gameweek {season_week}"
    if number is not None:
        return f"Gameweek {number}"
    return f"The round of {starts_on:%a} {starts_on.day} {starts_on:%b %Y}"


def _settled_body(round_label: str, held: tuple[Pick, Fixture] | None) -> str:
    """``Gameweek 12 has settled. Your pick, Arsenal (v Chelsea) @ 1.80, won 18 points.``

    The member's own result and nobody else's. The selection is named in the coupon's
    words (Batch 116) and priced at the frozen ``odds_at_pick`` the points were scored
    against, so the line agrees with the badge on the screen it opens.

    A member with no pick is still told, and told plainly: the table they sit in has
    moved, and "you had no pick" is their result for the week.
    """
    opening = f"{round_label} has settled."
    if held is None:
        return f"{opening} You had no pick this round."
    pick, fixture = held
    named = selection_summary(pick.market, pick.outcome, fixture.home, fixture.away)
    if pick.status is PickStatus.won:
        return (
            f"{opening} Your pick, {named} @ {pick.odds_at_pick:.2f}, "
            f"won {pick.points_awarded} points."
        )
    if pick.status is PickStatus.lost:
        return f"{opening} Your pick, {named} @ {pick.odds_at_pick:.2f}, lost."
    if pick.status is PickStatus.void:
        return f"{opening} Your pick, {named}, was void — no points."
    # A round flips to settled only once nothing in it is pending, and a correction
    # (Batch 134) never writes pending back.
    return opening  # pragma: no cover


async def notify_round_settled(session: AsyncSession, gameweek: Gameweek) -> int:
    """Tell a league its round has settled, and each member what their pick did.

    Until Batch 135 nothing did: the weekly loop's payoff — points landing, the table
    moving — was the one moment the product never mentioned, and a member found out by
    opening the app. Returns how many members were targeted; the caller commits.

    Recipients are :func:`~src.services.gameweek.notification_targets`, the rule every
    league trigger shares — active, unmuted members of this round's league — and the
    league is passed through so ``send_notification``'s mute gate is the authority, as
    it is for every other message about a league.

    The ``tag`` collapses per ``(league, round)``, so a repeat would replace the entry in
    the tray rather than stack on it. :func:`announce_round_settled` is what keeps it from
    being sent twice; the tag is only what a repeat would look like if it ever were.
    """
    targets = await notification_targets(session, gameweek)
    if not targets:
        return 0
    rows = await session.execute(
        select(Pick, Fixture)
        .join(Fixture, Fixture.id == Pick.fixture_id)
        .where(Pick.gameweek_id == gameweek.id)
    )
    held = {pick.player_id: (pick, fixture) for pick, fixture in rows.tuples().all()}
    labels = await labels_for_gameweeks(session, [gameweek])
    label = round_name(labels.get(gameweek.id), gameweek.number, gameweek.starts_on)

    told = 0
    for member in targets:
        player_id = uuid.UUID(member.player_id)
        await send_notification(
            session,
            player_id,
            member.league_name,
            _settled_body(label, held.get(player_id)),
            data={
                "type": "round_settled",
                "league_id": member.league_id,
                "url": coupon_section_url(member.league_slug, gameweek.id),
            },
            tag=f"round-settled-{member.league_id}-{gameweek.id}",
            timezone_name=member.timezone,
            league_id=uuid.UUID(member.league_id),
        )
        told += 1
    return told


async def announce_round_settled(session: AsyncSession, gameweek_id: uuid.UUID) -> int:
    """Announce a round whose settlement has just committed. Batch 135.

    Both ways a round settles call this — the evening sweep and an admin's hand-entered
    results — and only for a round that flipped to ``settled`` in that same call.

    **Once, and after the points.** A round becomes settled exactly once:
    ``settle_gameweek`` flips it only while it is not already settled, the sweep never
    selects a settled round, hand entry refuses one, and nothing moves a round back. So
    announcing the flip *after* it has committed cannot repeat, and nobody is told about
    points that a failed commit then took away. The price is the other direction: if the
    process dies between the commit and the last send, the rest of that league is not
    told. That was chosen over a durable outbox, which would need a migration, because a
    missed message costs a member nothing the app does not already show them.

    Returns how many members were told. Commits its own work and swallows its own
    failures, like :func:`settle_completion_after_roster_change`: the settlement has
    already committed, and a dead push service must not turn it into a failed sweep or an
    admin's 500. Takes the round's id rather than the row because a failure here rolls
    the session back, which expires every instance on it, and the sweep announces its
    other rounds on the same session.
    """
    try:
        gameweek = await session.get(Gameweek, gameweek_id)
        if gameweek is None:  # pragma: no cover — it committed a moment ago
            return 0
        told = await notify_round_settled(session, gameweek)
        await session.commit()
        return told
    except Exception:
        log.exception("round settlement announcement failed", gameweek_id=str(gameweek_id))
        await session.rollback()
        return 0


# ── A corrected result (Batch 187) ────────────────────────────────────────────


#: What opens a re-sent settle line, so the member reads it as a change, not a repeat.
CORRECTION_PREFIX = "Result corrected."


async def announce_corrected_results(session: AsyncSession, pick_ids: Sequence[uuid.UUID]) -> int:
    """Re-send each member whose result a correction changed their settle line. Batch 187.

    CORR-22: Batch 135 tells a member their result when a round settles, and a correction
    rewrote that result afterwards and said nothing — so the one member whose points moved
    was the one person who would not look. Each changed pick on a **settled** round now
    re-sends :func:`_settled_body`, opened with :data:`CORRECTION_PREFIX` and tagged
    exactly as the original so it replaces that entry in the tray. A pick on a round still
    settling is left alone: the round's own settle line will carry the corrected result.

    The same recipients rule as every league trigger — the member still active, still in
    the league, the league not muted — through
    :func:`~src.services.gameweek.notification_targets`, with ``league_id`` passed so
    ``send_notification``'s mute gate is the authority.

    Returns how many members were told. Commits its own work and swallows its own failures,
    like :func:`announce_round_settled`: the correction has already committed.
    """
    if not pick_ids:
        return 0
    try:
        rows = (
            await session.execute(
                select(Pick, Fixture, Gameweek)
                .join(Fixture, Fixture.id == Pick.fixture_id)
                .join(Gameweek, Gameweek.id == Pick.gameweek_id)
                .where(Pick.id.in_(list(pick_ids)))
            )
        ).all()
        settled = [
            (pick, fixture, gw) for pick, fixture, gw in rows if gw.status is GameweekStatus.settled
        ]
        labels = await labels_for_gameweeks(session, [gw for _, _, gw in settled])
        targets: dict[uuid.UUID, dict[str, NotificationTarget]] = {}
        told = 0
        for pick, fixture, gameweek in settled:
            if gameweek.id not in targets:
                targets[gameweek.id] = {
                    member.player_id: member
                    for member in await notification_targets(session, gameweek)
                }
            member = targets[gameweek.id].get(str(pick.player_id))
            if member is None:
                continue
            label = round_name(labels.get(gameweek.id), gameweek.number, gameweek.starts_on)
            await send_notification(
                session,
                pick.player_id,
                member.league_name,
                f"{CORRECTION_PREFIX} {_settled_body(label, (pick, fixture))}",
                data={
                    "type": "result_corrected",
                    "league_id": str(gameweek.league_id),
                    "url": coupon_section_url(member.league_slug, gameweek.id),
                },
                tag=f"round-settled-{gameweek.league_id}-{gameweek.id}",
                timezone_name=member.timezone,
                league_id=gameweek.league_id,
            )
            told += 1
        await session.commit()
        return told
    except Exception:
        log.exception("correction announcement failed", picks=len(pick_ids))
        await session.rollback()
        return 0
