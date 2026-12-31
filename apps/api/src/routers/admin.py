"""The site admin's console: people, and the operational half.

Batch 66, and the reason it exists is a journey that stopped halfway. Batch 56 made
``/auth/pin/reset-request`` truthful — it had promised "an admin will be notified" and
notified nobody, and it now writes an audit row and pushes every active site admin. The
notification was real and **the action behind it did not exist**: the push sent the admin
to their own settings page because there was nowhere else to send them, and exactly one
endpoint in the whole API used the ``AdminUser`` dependency (avatar removal). A member
who forgot four digits was a lost account.

Batch 69 added the operational half — dashboard, manual sync, manual results — on the
strength of work already being done by hand: Batch 64 opened with a Motherwell pick
returned manually and twelve fixtures removed manually, and Batch 68 is a backfill run
straight against the database.

**A manual sync trigger spends a shared, rate-limited budget.** It draws on the very same
per-admin bucket the ad-hoc slate fetch uses (``PROVIDER_SLATE_FETCH_SCOPE``) rather than a
second one of its own, because two ``2/hour`` limits against a plan with room for two is
simply ``4/hour``. See :mod:`src.services.admin_ops` for the cost each button carries.

Everything on this router is refused to a non-admin by :data:`~src.auth.AdminUser`, which
is a dependency rather than a check inside each handler so a new route cannot be added
without one.
"""

import secrets
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, union_all, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Subquery

from src.auth import AdminUser, generate_join_code
from src.config import settings
from src.database import get_db
from src.models.fixture import Fixture
from src.models.gameweek import Gameweek, GameweekStatus
from src.models.invite import Invite
from src.models.league import League
from src.models.league_membership import LeagueMembership
from src.models.monzo_connection import (
    CONNECT_TOKEN_LASTS,
    MonzoConnection,
    MonzoLinkStatus,
    connect_token_hash,
)
from src.models.notification import ActionType, ActorType, AuditLog
from src.models.pick import Pick, PickStatus
from src.models.profile import Profile, UserRole
from src.models.season_calendar import SeasonCalendar
from src.models.two_game import FantasyPick, GroupPick
from src.payments_service.settings import CONNECT_PATH, PRODUCTION_ORIGIN
from src.rate_limit import consume_shared_limit, limiter, per_user_key
from src.routers.leagues import PROVIDER_SLATE_FETCH_LIMIT, PROVIDER_SLATE_FETCH_SCOPE
from src.schemas import UtcDatetime
from src.services.admin_ops import (
    job_by_key,
    manual_jobs,
    settlement_from_score,
    voided_settlement,
)
from src.services.credentials import (
    STAGE_RESET,
    clear_pin,
    notify_pin_reset,
    pin_reset_audit,
    revoke_all_refresh_tokens,
)
from src.services.discovery_health import discovery_health
from src.services.dues import NOTE_ROUND_VOIDED, reverse_round_dues
from src.services.football_provider import current_season
from src.services.football_week import UNDECLARED_SAME_WEEK_ROUND, settle_refusal
from src.services.gameweek import PICKABLE_STATES, release_unlocked_picks
from src.services.notification_triggers import (
    announce_corrected_results,
    announce_round_settled,
    settle_completion_after_roster_change,
)
from src.services.odds_session import odds_session
from src.services.scoring import resolve_pick, settle_gameweek
from src.services.season_calendar import (
    declare_extra_week,
    listed_weeks,
    move_anchor,
    season_label,
    withdraw_extra_week,
)
from src.services.two_game_rollout_admin import (
    RolloutRefused,
    activate_rollout,
    reconciliation,
    resume_rollout,
    rollout_status,
    suspend_rollout,
)
from src.services.weekly_fees import close_memberships, financial_locks, member_barrier

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])

Db = Annotated[AsyncSession, Depends(get_db)]


# ── Deployment season calendar (Batch 113) ──────────────────────────────────


class CalendarWeekOut(BaseModel):
    starts_on: date
    label: str
    is_extra: bool


class SeasonCalendarOut(BaseModel):
    season: int
    label: str
    week_one_anchor: date
    weeks: list[CalendarWeekOut]


class SeasonAnchorRequest(BaseModel):
    season: int
    week_one_anchor: date


class ExtraWeekRequest(BaseModel):
    season: int
    starts_on: date


def _calendar_out(calendar: SeasonCalendar) -> SeasonCalendarOut:
    return SeasonCalendarOut(
        season=calendar.season,
        label=season_label(calendar.season),
        week_one_anchor=calendar.week_one_anchor,
        weeks=[
            CalendarWeekOut(
                starts_on=week.starts_on,
                label=week.label,
                is_extra=week.is_extra,
            )
            for week in listed_weeks(calendar)
        ],
    )


@router.get("/calendar", response_model=SeasonCalendarOut)
async def get_season_calendar(
    admin: AdminUser,
    db: Db,
    season: int | None = None,
) -> SeasonCalendarOut:
    """Read the deployment calendar. No league owns or may override it."""
    wanted = current_season() if season is None else season
    calendar = await db.get(SeasonCalendar, wanted)
    if calendar is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="SEASON_CALENDAR_NOT_FOUND",
        )
    return _calendar_out(calendar)


@router.put("/calendar/anchor", response_model=SeasonCalendarOut)
@limiter.limit("30/hour", key_func=per_user_key)
async def put_season_anchor(
    request: Request,
    body: SeasonAnchorRequest,
    admin: AdminUser,
    db: Db,
) -> SeasonCalendarOut:
    """Set the anchor only while the season has no settled history."""
    before = await db.scalar(
        select(SeasonCalendar.week_one_anchor).where(SeasonCalendar.season == body.season)
    )
    try:
        calendar = await move_anchor(db, body.season, body.week_one_anchor)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    db.add(
        _audit_calendar(
            admin,
            "anchor_set",
            body.season,
            {
                "from": before.isoformat() if before else None,
                "to": body.week_one_anchor.isoformat(),
            },
        )
    )
    await db.commit()
    return _calendar_out(calendar)


@router.post("/calendar/extra-weeks", response_model=SeasonCalendarOut)
@limiter.limit("30/hour", key_func=per_user_key)
async def post_extra_week(
    request: Request,
    body: ExtraWeekRequest,
    admin: AdminUser,
    db: Db,
) -> SeasonCalendarOut:
    """Declare one date globally; the next discovery run materialises it."""
    try:
        calendar = await declare_extra_week(db, body.season, body.starts_on)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PermissionError as exc:
        # Batch 132. `EXTRA_WEEK_LOCKED` — the week has already settled, so relabelling it
        # would rewrite a round members have played. A 409 for the same reason
        # `SEASON_ANCHOR_LOCKED` is one: the request is well formed and the state refuses it.
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    db.add(
        _audit_calendar(
            admin, "extra_week_added", body.season, {"starts_on": body.starts_on.isoformat()}
        )
    )
    await db.commit()
    return _calendar_out(calendar)


@router.delete("/calendar/extra-weeks", response_model=SeasonCalendarOut)
@limiter.limit("30/hour", key_func=per_user_key)
async def delete_extra_week(
    request: Request,
    body: ExtraWeekRequest,
    admin: AdminUser,
    db: Db,
) -> SeasonCalendarOut:
    """Withdraw an unclaimed global date; discovery retires its empty rounds."""
    try:
        calendar = await withdraw_extra_week(db, body.season, body.starts_on)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    db.add(
        _audit_calendar(
            admin, "extra_week_withdrawn", body.season, {"starts_on": body.starts_on.isoformat()}
        )
    )
    await db.commit()
    return _calendar_out(calendar)


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _audit(
    actor: Profile,
    action: ActionType,
    target_table: str,
    target_id: uuid.UUID | None = None,
    changes: dict[str, object] | None = None,
) -> AuditLog:
    return AuditLog(
        actor_id=actor.id,
        actor_type=ActorType.admin,
        action_type=action,
        target_table=target_table,
        target_id=target_id,
        changes=changes,
    )


def _audit_calendar(
    actor: Profile, operation: str, season: int, changes: dict[str, object]
) -> AuditLog:
    """A change to the season's dates, which every league plays by. A season has no uuid."""
    return _audit(
        actor,
        ActionType.season_calendar_changed,
        "season_calendars",
        None,
        {"operation": operation, "season": season, **changes},
    )


# ---------------------------------------------------------------------------
# Players
# ---------------------------------------------------------------------------


class AdminPlayer(BaseModel):
    """One member, as the console needs to see them.

    ``pin_set`` rather than anything about the hash: the console has to distinguish a
    member who simply cannot remember their PIN from one whose reset is already done and
    waiting on them, and those look identical from the outside otherwise.
    """

    id: str
    display_name: str
    role: str
    is_active: bool
    pin_set: bool
    failed_login_count: int
    locked_until: UtcDatetime | None
    deleted_at: UtcDatetime | None
    league_count: int
    created_at: UtcDatetime


class ResetPinResult(BaseModel):
    """What a reset did, so the console can say it rather than imply it."""

    pin_cleared: bool
    sessions_revoked: int


async def _load_player(db: AsyncSession, player_id: uuid.UUID) -> Profile:
    player = (await db.execute(select(Profile).where(Profile.id == player_id))).scalar_one_or_none()
    if player is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Player not found")
    return player


@router.get("/players", response_model=list[AdminPlayer])
@limiter.limit("60/minute", key_func=per_user_key)
async def list_players(request: Request, admin: AdminUser, db: Db) -> list[AdminPlayer]:
    """Every member, deleted ones included.

    Deleted members are listed rather than filtered out because the delete is a *soft*
    one and their name stays reserved (see :func:`delete_player`) — an admin asking "why
    can nobody register as Dave" needs to be able to see the answer.
    """
    league_counts = (
        select(
            LeagueMembership.player_id.label("player_id"),
            func.count().label("leagues"),
        )
        .where(LeagueMembership.deleted_at.is_(None))
        .group_by(LeagueMembership.player_id)
        .subquery()
    )
    rows = (
        await db.execute(
            select(Profile, func.coalesce(league_counts.c.leagues, 0))
            .outerjoin(league_counts, league_counts.c.player_id == Profile.id)
            .order_by(Profile.display_name)
        )
    ).all()
    return [
        AdminPlayer(
            id=str(player.id),
            display_name=player.display_name,
            role=player.role.value,
            is_active=player.is_active,
            pin_set=player.pin_hash is not None,
            failed_login_count=player.failed_login_count,
            locked_until=player.locked_until,
            deleted_at=player.deleted_at,
            league_count=leagues,
            created_at=player.created_at,
        )
        for player, leagues in rows
    ]


#: Batch 321. Said to a site admin who tries to reset a site admin, themselves included.
SITE_ADMIN_PIN_NOT_RESET_HERE = "A site admin's PIN can't be reset here."


@router.post("/players/{player_id}/reset-pin", response_model=ResetPinResult)
@limiter.limit("20/hour", key_func=per_user_key)
async def reset_player_pin(
    request: Request, player_id: uuid.UUID, admin: AdminUser, db: Db
) -> ResetPinResult:
    """Clear a member's PIN so they can choose a new one at their next sign-in.

    No temporary PIN is minted and nothing is returned for the admin to read out — the
    owner's decision on 2026-08-23, and the point of it is that no secret passes through
    a third person. The whole of what this does lives in
    :func:`~src.services.credentials.clear_pin`, because "an admin reset revokes every
    session" is a rule and a rule with two implementations is a rule with one bug. Since
    Batch 179 this is the only reset there is: the league-admin one is retired.

    The audit row is what makes the cleared state claimable: ``/auth/pin/set`` reads it
    for the window, so a reset that is not recorded is a reset that cannot be used.

    The member is pushed once it has committed (Batch 179). Until then a reset reached them
    as a PIN that had stopped working, and the window it opens is claimable by whoever
    names the account first — so the push asks them to choose their new PIN now.

    A site admin's account is refused (Batch 321): a PIN that is known is changed in
    Settings, and one that is forgotten is set by ``docs/runbooks/site-admin-pin.md``.
    """
    player = await _load_player(db, player_id)
    if player.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Player not found")
    if player.role is UserRole.admin:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=SITE_ADMIN_PIN_NOT_RESET_HERE
        )

    revoked = await clear_pin(db, player)
    db.add(pin_reset_audit(admin, player, STAGE_RESET))
    await db.commit()
    log.info(
        "pin cleared by site admin",
        player_id=str(player_id),
        admin_id=str(admin.id),
        sessions_revoked=revoked,
    )
    await notify_pin_reset(db, player)
    return ResetPinResult(pin_cleared=True, sessions_revoked=revoked)


@router.post("/players/{player_id}/unlock", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("30/hour", key_func=per_user_key)
async def unlock_player(request: Request, player_id: uuid.UUID, admin: AdminUser, db: Db) -> None:
    """Give a locked-out member their attempts back without touching their PIN.

    The lighter of the two remedies and usually the right one: a member who *knows* their
    PIN and mistyped it five times needs the counter cleared, not their credential taken
    away. Batch 56 already stopped an expired lockout ratcheting; this is for the fifteen
    minutes before it expires.

    Recorded since Batch 301, with whether the account was locked at the time.
    """
    player = await _load_player(db, player_id)
    was_locked = player.locked_until is not None and player.locked_until > _now()
    player.failed_login_count = 0
    player.locked_until = None
    player.updated_at = _now()
    db.add(
        _audit(
            admin,
            ActionType.account_unlocked,
            "profiles",
            player.id,
            {"scope": "site", "was_locked": was_locked},
        )
    )
    await db.commit()
    log.info("account unlocked by admin", player_id=str(player_id), admin_id=str(admin.id))


async def _leagues_of(db: AsyncSession, player_id: uuid.UUID) -> list[uuid.UUID]:
    """Every league this member still had an undeleted membership row in.

    Read before the delete would be wrong and after it is fine: the membership rows are
    untouched by a soft account delete — it is `Profile.is_active` that takes them out of
    `round_progress`'s count.
    """
    rows = await db.execute(
        select(LeagueMembership.league_id).where(
            LeagueMembership.player_id == player_id,
            LeagueMembership.deleted_at.is_(None),
        )
    )
    return list(rows.scalars().all())


@router.delete("/players/{player_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("20/hour", key_func=per_user_key)
async def delete_player(request: Request, player_id: uuid.UUID, admin: AdminUser, db: Db) -> None:
    """Remove a member from the product without removing them from its history.

    A **soft** delete (owner, 2026-08-23): ``deleted_at`` is stamped, the profile is
    deactivated and every session is revoked, and their locked and settled picks stay
    exactly where they are so past leaderboards read as they were played. A hard delete
    would silently rewrite settled weeks other members remember. A pick on a round still
    open is a claim rather than history, and is released (Batch 185).

    **Their display name stays reserved**, and that is a consequence rather than an
    oversight. ``display_name`` is globally unique and is the login identifier, and Batch
    63's case-insensitive uniqueness check includes soft-deleted rows specifically so a
    departed member's name cannot be re-registered by somebody else. Freeing it would
    mean reversing that, which is a different decision from deleting a player.

    An admin cannot delete themselves — there is no undelete screen, and locking the only
    admin out of the console is not a state to make one click away.
    """
    if player_id == admin.id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="You cannot delete your own account here.",
        )
    player = await _load_player(db, player_id)
    if player.deleted_at is not None:
        return

    await member_barrier(db, player.id, deleting=True)
    affected_leagues = await _leagues_of(db, player.id)
    await financial_locks(db, affected_leagues)
    await db.refresh(player)
    if player.deleted_at is not None:
        return
    departure = _now()
    await close_memberships(db, affected_leagues, departure, player_id=player.id)
    player.deleted_at = departure
    player.is_active = False
    player.updated_at = _now()
    revoked = await revoke_all_refresh_tokens(db, player.id)
    # Batch 185. Every league they were in loses their open claims; their history stays.
    await release_unlocked_picks(db, player.id, actor_id=admin.id, now=departure)
    db.add(
        _audit(
            admin,
            # No site-level "player deleted" value exists and adding one is irreversible
            # (see :func:`unlock_player`). ``member_removed`` is the nearest true thing
            # and ``target_table`` says which kind of removal this was.
            ActionType.member_removed,
            "profiles",
            player.id,
            {"display_name": player.display_name, "scope": "site"},
        )
    )
    await db.commit()
    log.info(
        "player soft-deleted by admin",
        player_id=str(player_id),
        admin_id=str(admin.id),
        sessions_revoked=revoked,
    )
    # Batch 130. A deleted account stops being an active member of every league it was
    # in, so any round where it was the last outstanding picker is now complete.
    for league_id in await _leagues_of(db, player.id):
        await settle_completion_after_roster_change(db, league_id)


# ---------------------------------------------------------------------------
# Invites
# ---------------------------------------------------------------------------


def _names_subquery() -> Subquery:
    """A handle on ``profiles`` carrying only the two columns the invite join wants.

    An invite names two members — who made it and who spent it — so the query needs the
    table twice. A subquery per side rather than ``aliased(Profile)`` because nothing
    here wants a whole profile, and joining the full mapper twice for two strings drags
    every column of both.
    """
    return select(Profile.id, Profile.display_name).subquery()


class AdminInvite(BaseModel):
    id: str
    token: str
    display_name_hint: str | None
    league_id: str
    league_name: str
    league_slug: str
    created_by_name: str | None
    claimed_by_name: str | None
    claimed_at: UtcDatetime | None
    expires_at: UtcDatetime | None
    is_active: bool
    created_at: UtcDatetime


@router.get("/invites", response_model=list[AdminInvite])
@limiter.limit("60/minute", key_func=per_user_key)
async def list_invites(request: Request, admin: AdminUser, db: Db) -> list[AdminInvite]:
    """Every invite in the product, live and spent, newest first.

    The league-admin screen already lists a single league's *active* invites. This one is
    cross-league and includes the claimed ones, because the question it answers is "who
    let this person in", which the active-only view cannot.
    """
    creator = _names_subquery()
    claimer = _names_subquery()
    rows = (
        await db.execute(
            select(Invite, League, creator.c.display_name, claimer.c.display_name)
            .join(League, League.id == Invite.league_id)
            .outerjoin(creator, creator.c.id == Invite.created_by)
            .outerjoin(claimer, claimer.c.id == Invite.claimed_by)
            .order_by(Invite.created_at.desc())
        )
    ).all()
    return [
        AdminInvite(
            id=str(invite.id),
            token=invite.token,
            display_name_hint=invite.display_name_hint,
            league_id=str(league.id),
            league_name=league.name,
            league_slug=league.slug,
            created_by_name=created_by,
            claimed_by_name=claimed_by,
            claimed_at=invite.claimed_at,
            expires_at=invite.expires_at,
            is_active=invite.is_active,
            created_at=invite.created_at,
        )
        for invite, league, created_by, claimed_by in rows
    ]


@router.delete("/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("30/hour", key_func=per_user_key)
async def revoke_invite(request: Request, invite_id: uuid.UUID, admin: AdminUser, db: Db) -> None:
    """Deactivate one invite link, whichever league it belongs to."""
    invite = (await db.execute(select(Invite).where(Invite.id == invite_id))).scalar_one_or_none()
    if invite is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invite not found")
    invite.is_active = False
    db.add(_audit(admin, ActionType.league_invite_revoked, "invites", invite.id, {"scope": "site"}))
    await db.commit()
    log.info("invite revoked by site admin", invite_id=str(invite_id), admin_id=str(admin.id))


# ---------------------------------------------------------------------------
# Leagues
# ---------------------------------------------------------------------------


class AdminLeague(BaseModel):
    id: str
    slug: str
    name: str
    privacy: str
    join_code: str | None
    member_count: int
    max_members: int
    created_at: UtcDatetime
    deleted_at: UtcDatetime | None


class RotatedJoinCode(BaseModel):
    join_code: str


@router.get("/leagues", response_model=list[AdminLeague])
@limiter.limit("60/minute", key_func=per_user_key)
async def list_leagues(request: Request, admin: AdminUser, db: Db) -> list[AdminLeague]:
    """Every league, including ones the admin is not a member of.

    That is the whole point of the screen: a site admin is not automatically in any
    league, so without this there is no way to see one they were never invited to, and
    the join code they would need to rotate is only served to members.
    """
    member_counts = (
        select(
            LeagueMembership.league_id.label("league_id"),
            func.count().label("members"),
        )
        .where(LeagueMembership.deleted_at.is_(None))
        .group_by(LeagueMembership.league_id)
        .subquery()
    )
    rows = (
        await db.execute(
            select(League, func.coalesce(member_counts.c.members, 0))
            .outerjoin(member_counts, member_counts.c.league_id == League.id)
            .order_by(League.name)
        )
    ).all()
    return [
        AdminLeague(
            id=str(league.id),
            slug=league.slug,
            name=league.name,
            privacy=league.privacy.value,
            join_code=league.join_code,
            member_count=members,
            max_members=league.max_members,
            created_at=league.created_at,
            deleted_at=league.deleted_at,
        )
        for league, members in rows
    ]


@router.post("/leagues/{league_id}/rotate-join-code", response_model=RotatedJoinCode)
@limiter.limit("20/hour", key_func=per_user_key)
async def rotate_league_join_code(
    request: Request, league_id: uuid.UUID, admin: AdminUser, db: Db
) -> RotatedJoinCode:
    """Mint a new join code for any league. The old link stops working immediately."""
    league = (await db.execute(select(League).where(League.id == league_id))).scalar_one_or_none()
    if league is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="League not found")
    league.join_code = generate_join_code()
    league.updated_at = _now()
    db.add(
        _audit(admin, ActionType.league_join_code_rotated, "leagues", league.id, {"scope": "site"})
    )
    await db.commit()
    log.info("join code rotated by site admin", league_id=str(league_id), admin_id=str(admin.id))
    return RotatedJoinCode(join_code=league.join_code)


# ---------------------------------------------------------------------------
# Dashboard (Batch 69)
# ---------------------------------------------------------------------------


class UpcomingLock(BaseModel):
    """The next deadline one league is running towards."""

    league_slug: str
    league_name: str
    gameweek_id: str
    starts_on: date
    locks_at_utc: UtcDatetime
    picks_in: int
    members: int


class StuckRound(BaseModel):
    """A round past its lock that has not settled — the shape that hangs forever.

    Batch 64's phantom Scottish Premiership round is the worked example: the odds provider
    never resolved the fixtures, so the picks stayed pending, so the round never settled,
    and Batch 65 had to bound how long such a round may keep pinning its league. Counting
    them is how an admin finds out before a member does.
    """

    league_slug: str
    league_name: str
    gameweek_id: str
    starts_on: date
    locks_at_utc: UtcDatetime
    pending_picks: int


class AuditEntry(BaseModel):
    id: str
    actor_name: str | None
    action_type: str
    target_table: str
    target_id: str | None
    timestamp: UtcDatetime


class SchedulerJobState(BaseModel):
    id: str
    next_run_utc: UtcDatetime | None


class SchedulerState(BaseModel):
    """Whether the in-process scheduler is actually running, and what it holds.

    ``enabled`` is the configured intent and ``running`` is the fact. They come apart in
    exactly the case worth knowing about — a container that restarted into a state where
    APScheduler never started — and the runbook's answer to that is the external cron
    (``docs/runbooks/scheduled-jobs-cron.md``), which this screen's manual triggers are the
    third way of reaching.
    """

    enabled: bool
    running: bool
    jobs: list[SchedulerJobState]


class OddsBudgetState(BaseModel):
    """What the odds provider's plan has left, as this process has counted it (Batch 114).

    Nothing counted it before, which is why an exhausted allowance and a five-hour-old
    card looked identical from the outside on 2026-09-05: members were refused with
    ``ODDS_UNAVAILABLE`` on a match morning and the only way to find out why was to read
    the logs. Now it is on the screen an admin already checks.

    An estimate rather than the provider's own accounting — see
    :class:`~src.services.odds_cache.OddsBudget`. ``live`` is false when no provider
    session has been established since this process started, in which case the counts are
    zero because nothing has been spent *by this process*, not because the plan is full.
    """

    live: bool
    hour_used: int
    hour_limit: int
    hour_remaining: int
    day_used: int
    day_limit: int
    day_remaining: int
    #: Seconds left on the ``429`` cooldown, or ``None`` when upstream is not suppressed.
    rate_limited_for: float | None


class SilentLeagueState(BaseModel):
    """A league with members and no round any of them can still pick on."""

    league_slug: str
    league_name: str
    members: int


class DiscoveryHealthState(BaseModel):
    """Whether anything is still producing rounds, and who is going without (Batch 119).

    The reading this screen could not give. Between 2026-09-04 and 2026-09-11 no scheduled
    job created a single round, and every panel here said the deployment was healthy:
    ``scheduler`` showed APScheduler up with `discover_fixtures` due at 06:00, and
    ``stuck_rounds`` was empty because every round the deployment held had already been
    played. Twelve members had nothing to play for a week and the only thing that surfaced
    it was somebody going looking.

    Two reads, one query each, no provider request — see
    :mod:`src.services.discovery_health` for why the first needs a week-long threshold and
    the second needs none.
    """

    newest_round_created_at: UtcDatetime | None
    hours_since_newest_round: float | None
    stale_after_hours: float
    #: Round creation has stopped, or has never started.
    stale: bool
    leagues_without_open_round: list[SilentLeagueState]
    #: Either alarm — what the screen colours on.
    alarm: bool


class AdminDashboard(BaseModel):
    active_members: int
    members_awaiting_pin: int
    leagues: int
    upcoming_locks: list[UpcomingLock]
    stuck_rounds: list[StuckRound]
    recent_audit: list[AuditEntry]
    scheduler: SchedulerState
    odds_budget: OddsBudgetState
    discovery: DiscoveryHealthState


#: How much of the audit trail the dashboard shows. Enough to see this morning's activity,
#: short enough that the screen stays a summary rather than a log viewer.
RECENT_AUDIT_ROWS = 25


def _odds_budget_state() -> OddsBudgetState:
    """The provider budget, read from the live session without establishing one.

    Read-only in the strongest sense: the dashboard must not authenticate a provider, and
    certainly must not spend a request, to report on how many are left.
    """
    budget = odds_session.budget()
    if budget is None:
        return OddsBudgetState(
            live=False,
            hour_used=0,
            hour_limit=settings.odds_hourly_request_limit,
            hour_remaining=settings.odds_hourly_request_limit,
            day_used=0,
            day_limit=settings.odds_daily_request_limit,
            day_remaining=settings.odds_daily_request_limit,
            rate_limited_for=None,
        )
    return OddsBudgetState(
        live=True,
        hour_used=budget.hour_used,
        hour_limit=budget.hour_limit,
        hour_remaining=budget.hour_remaining,
        day_used=budget.day_used,
        day_limit=budget.day_limit,
        day_remaining=budget.day_remaining,
        rate_limited_for=budget.rate_limited_for,
    )


def _scheduler_state(request: Request) -> SchedulerState:
    """What the running scheduler holds, read from the live instance rather than config.

    ``main.py`` stores it on ``app.state`` and starts it only when ``scheduler_enabled``.
    Reading the instance means a scheduler that was configured on and failed to start
    reports ``running: false`` rather than being reported by its own setting.
    """
    scheduler = getattr(request.app.state, "scheduler", None)
    if scheduler is None:
        return SchedulerState(enabled=settings.scheduler_enabled, running=False, jobs=[])
    jobs = [
        SchedulerJobState(
            id=str(job.id),
            next_run_utc=(
                job.next_run_time.astimezone(UTC).replace(tzinfo=None)
                if getattr(job, "next_run_time", None)
                else None
            ),
        )
        for job in scheduler.get_jobs()
    ]
    return SchedulerState(
        enabled=settings.scheduler_enabled,
        running=bool(scheduler.running),
        jobs=sorted(jobs, key=lambda entry: entry.id),
    )


@router.get("/dashboard", response_model=AdminDashboard)
@limiter.limit("60/minute", key_func=per_user_key)
async def dashboard(request: Request, admin: AdminUser, db: Db) -> AdminDashboard:
    """One read of everything an admin checks on a Saturday morning.

    Read-only: nothing here triggers a job, spends a provider request or writes a row, so
    it is safe to leave open on a second screen.
    """
    now = _now()

    active_members = (
        await db.execute(
            select(func.count())
            .select_from(Profile)
            .where(Profile.deleted_at.is_(None), Profile.is_active.is_(True))
        )
    ).scalar_one()
    awaiting_pin = (
        await db.execute(
            select(func.count())
            .select_from(Profile)
            .where(
                Profile.deleted_at.is_(None),
                Profile.is_active.is_(True),
                Profile.pin_hash.is_(None),
            )
        )
    ).scalar_one()
    league_count = (
        await db.execute(
            select(func.count()).select_from(League).where(League.deleted_at.is_(None))
        )
    ).scalar_one()

    picks_on_round = (
        select(Pick.gameweek_id.label("gameweek_id"), func.count().label("picks"))
        .group_by(Pick.gameweek_id)
        .subquery()
    )
    pending_on_round = (
        select(Pick.gameweek_id.label("gameweek_id"), func.count().label("pending"))
        .where(Pick.status == PickStatus.pending)
        .group_by(Pick.gameweek_id)
        .subquery()
    )
    members_in_league = (
        select(LeagueMembership.league_id.label("league_id"), func.count().label("members"))
        .where(LeagueMembership.deleted_at.is_(None))
        .group_by(LeagueMembership.league_id)
        .subquery()
    )

    # The next deadline per league, not every future round: the horizon holds two or
    # three, and only the nearest is a thing anyone can still act on.
    ranked = (
        select(
            Gameweek.id,
            Gameweek.league_id,
            Gameweek.starts_on,
            Gameweek.locks_at_utc,
            func.row_number()
            .over(partition_by=Gameweek.league_id, order_by=Gameweek.locks_at_utc.asc())
            .label("rn"),
        )
        .where(
            Gameweek.format == "legacy",
            Gameweek.status.in_(PICKABLE_STATES),
            Gameweek.locks_at_utc > now,
        )
        .subquery()
    )
    lock_rows = (
        await db.execute(
            select(
                ranked.c.id,
                ranked.c.starts_on,
                ranked.c.locks_at_utc,
                League.slug,
                League.name,
                func.coalesce(picks_on_round.c.picks, 0),
                func.coalesce(members_in_league.c.members, 0),
            )
            .join(League, League.id == ranked.c.league_id)
            .outerjoin(picks_on_round, picks_on_round.c.gameweek_id == ranked.c.id)
            .outerjoin(members_in_league, members_in_league.c.league_id == League.id)
            .where(ranked.c.rn == 1, League.deleted_at.is_(None))
            .order_by(ranked.c.locks_at_utc)
        )
    ).all()

    stuck_rows = (
        await db.execute(
            select(
                Gameweek.id,
                Gameweek.starts_on,
                Gameweek.locks_at_utc,
                League.slug,
                League.name,
                func.coalesce(pending_on_round.c.pending, 0),
            )
            .join(League, League.id == Gameweek.league_id)
            .outerjoin(pending_on_round, pending_on_round.c.gameweek_id == Gameweek.id)
            .where(
                Gameweek.format == "legacy",
                Gameweek.status != GameweekStatus.settled,
                Gameweek.locks_at_utc <= now,
                League.deleted_at.is_(None),
            )
            .order_by(Gameweek.locks_at_utc)
        )
    ).all()

    health = await discovery_health(db, now, stale_after_hours=settings.discovery_stale_after_hours)

    actor = _names_subquery()
    audit_rows = (
        await db.execute(
            select(AuditLog, actor.c.display_name)
            .outerjoin(actor, actor.c.id == AuditLog.actor_id)
            .order_by(AuditLog.timestamp.desc())
            .limit(RECENT_AUDIT_ROWS)
        )
    ).all()

    return AdminDashboard(
        active_members=active_members,
        members_awaiting_pin=awaiting_pin,
        leagues=league_count,
        upcoming_locks=[
            UpcomingLock(
                league_slug=slug,
                league_name=name,
                gameweek_id=str(gameweek_id),
                starts_on=starts_on,
                locks_at_utc=locks_at,
                picks_in=picks,
                members=members,
            )
            for gameweek_id, starts_on, locks_at, slug, name, picks, members in lock_rows
        ],
        stuck_rounds=[
            StuckRound(
                league_slug=slug,
                league_name=name,
                gameweek_id=str(gameweek_id),
                starts_on=starts_on,
                locks_at_utc=locks_at,
                pending_picks=pending,
            )
            for gameweek_id, starts_on, locks_at, slug, name, pending in stuck_rows
        ],
        recent_audit=[
            AuditEntry(
                id=str(entry.id),
                actor_name=actor_name,
                action_type=entry.action_type.value,
                target_table=entry.target_table,
                target_id=str(entry.target_id) if entry.target_id else None,
                timestamp=entry.timestamp,
            )
            for entry, actor_name in audit_rows
        ],
        scheduler=_scheduler_state(request),
        odds_budget=_odds_budget_state(),
        discovery=DiscoveryHealthState(
            newest_round_created_at=health.newest_round_created_at,
            hours_since_newest_round=health.hours_since_newest_round,
            stale_after_hours=health.stale_after_hours,
            stale=health.stale,
            leagues_without_open_round=[
                SilentLeagueState(
                    league_slug=league.slug, league_name=league.name, members=league.members
                )
                for league in health.leagues_without_open_round
            ],
            alarm=health.alarm,
        ),
    )


# ---------------------------------------------------------------------------
# Sync — per-job status and manual trigger (Batch 69)
# ---------------------------------------------------------------------------


class SyncJob(BaseModel):
    """One job an admin may run now, with what it will cost before they press it."""

    key: str
    label: str
    summary: str
    #: Estimated upstream calls against odds-api.io's metered plan. ``0`` is free.
    provider_requests: int
    spends_budget: bool
    #: How many of the shared bucket's hits one press costs. The bucket is denominated in
    #: slate walks, so a job walking the whole horizon costs more than one.
    budget_units: int
    next_run_utc: UtcDatetime | None


class SyncJobs(BaseModel):
    """The buttons, plus the budget they are all drawing on.

    ``hourly_budget`` and ``budget_limit`` are on the response rather than hard-coded in
    the client because the cost is only meaningful against the plan: "30 requests" says
    nothing, "30 of 100 an hour, shared with the scheduler" says what pressing it risks.
    """

    jobs: list[SyncJob]
    hourly_budget: int
    budget_limit: str


class SyncRunResult(BaseModel):
    key: str
    ok: bool


#: odds-api.io's free plan, measured 2026-08-04 and asserted in
#: ``tests/test_request_budget.py``. Shown beside each job's cost so an admin can see how
#: much of the hour a button takes.
PROVIDER_HOURLY_BUDGET = 100


@router.get("/jobs", response_model=SyncJobs)
@limiter.limit("60/minute", key_func=per_user_key)
async def list_jobs(request: Request, admin: AdminUser) -> SyncJobs:
    """What can be run by hand, when it is next due, and what running it costs."""
    scheduled = {job.id: job.next_run_utc for job in _scheduler_state(request).jobs}
    # The cron entry point and the in-process scheduler name the same job differently —
    # ``refresh-slate`` against ``refresh_slate`` — so the two are joined on the shape
    # rather than assumed equal.
    return SyncJobs(
        jobs=[
            SyncJob(
                key=job.key,
                label=job.label,
                summary=job.summary,
                provider_requests=job.provider_requests,
                spends_budget=job.spends_budget,
                budget_units=job.budget_units,
                next_run_utc=scheduled.get(job.key.replace("-", "_")),
            )
            for job in manual_jobs()
        ],
        hourly_budget=PROVIDER_HOURLY_BUDGET,
        budget_limit=PROVIDER_SLATE_FETCH_LIMIT,
    )


@router.post("/jobs/{key}/run", response_model=SyncRunResult)
@limiter.limit("30/hour", key_func=per_user_key)
async def run_job(request: Request, key: str, admin: AdminUser, db: Db) -> SyncRunResult:
    """Run one scheduled job now — the same coroutine the scheduler runs.

    Taken from :data:`~src.run_scheduled.JOBS`, so there is no second implementation to
    drift: a hand-triggered settle and a 20:00 settle are the same call on the same input
    and write the same rows.

    **A job that spends the provider budget is charged to the shared per-admin bucket**
    rather than to a limit of its own. odds-api.io allows roughly 100 requests an hour
    across the whole deployment, the scheduler's jobs are sized against that, and a second
    ``2/hour`` limit beside the existing one would simply be ``4/hour`` — which is how an
    admin refreshing a slate at 14:00 on a Saturday 429s the refresh that matters. Free
    jobs are charged nothing, because pricing the harmless ones out is how the useful
    button stops being pressed.

    The job owns its own error handling and returns a success flag; a false answer is a
    job that ran and failed, not a request that broke, so it is a 200 carrying ``ok:
    false`` rather than a 500. The detail is in the logs the job itself wrote.

    The press is recorded before the job starts, so one that dies with the container still
    says who ran it; whether it worked is added when it ends (Batch 301).
    """
    job = job_by_key(key)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown job")

    # Charged per *slate walk*, not per press: the bucket was sized against one walk of
    # the thirty UK competitions, so discovery — which walks the whole horizon — costs
    # more than one. Charging it once would let an admin spend twice what the limit
    # permits, which is the same arithmetic error Batch 57 found on the pick path.
    bucket_key = per_user_key(request)
    if job.spends_budget and not all(
        consume_shared_limit(bucket_key, PROVIDER_SLATE_FETCH_LIMIT, PROVIDER_SLATE_FETCH_SCOPE)
        for _ in range(job.budget_units)
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                "That job spends the shared odds-api.io budget and this hour's share is "
                "gone. The scheduler's own runs come first."
            ),
        )

    admin_id = admin.id
    record = _audit(admin, ActionType.job_run_by_hand, "job_runs", None, {"job": key})
    db.add(record)
    await db.commit()
    ok = await job.run()
    record.changes = {"job": key, "ok": ok}
    await db.commit()
    log.info("job run by admin", job=key, admin_id=str(admin_id), ok=ok)
    return SyncRunResult(key=key, ok=ok)


# ---------------------------------------------------------------------------
# Results — pending rounds, manual entry and override (Batch 69)
# ---------------------------------------------------------------------------


class PendingFixture(BaseModel):
    """One fixture on a round that has not settled, and what is riding on it."""

    fixture_id: str
    provider_event_id: str
    home: str
    away: str
    competition: str
    kickoff_utc: UtcDatetime
    pending_picks: int


class PendingRound(BaseModel):
    league_slug: str
    league_name: str
    gameweek_id: str
    starts_on: date
    status: str
    locks_at_utc: UtcDatetime
    fixtures: list[PendingFixture]
    #: Batch 184. Why the settle guard refuses this round, or ``null`` when it can settle.
    #: A refused round never settles on its own or by hand; its way out is
    #: ``POST /results/{id}/void-non-scoring``. Defaulted so a client that predates it
    #: still parses the list.
    settle_refusal: str | None = None


class ManualResult(BaseModel):
    """One hand-entered result: a final score, or the fixture called off.

    A **score**, not a set of market verdicts. Both markets The Coupon offers follow from
    it, and asking an admin to say separately whether both teams scored is asking them to
    do arithmetic the code can do — and to get it wrong in a way nothing would catch.
    """

    fixture_id: uuid.UUID
    home_goals: int | None = Field(default=None, ge=0, le=99)
    away_goals: int | None = Field(default=None, ge=0, le=99)
    #: The fixture was never played. Every pick on it scores nothing and loses nothing.
    void: bool = False


class ManualResultsRequest(BaseModel):
    results: list[ManualResult]


class ManualResultsResponse(BaseModel):
    gameweek_id: str
    picks_resolved: int
    settled: bool


@router.get("/results/pending", response_model=list[PendingRound])
@limiter.limit("60/minute", key_func=per_user_key)
async def pending_results(request: Request, admin: AdminUser, db: Db) -> list[PendingRound]:
    """Every round past its lock with picks still pending, and the fixtures holding it up.

    The list the manual-entry screen works from. A round appears here because the odds
    provider has not resolved something, which is a state that does not clear itself —
    Batch 64's phantom round sat in it while the settle sweep ran three times a day.
    """
    now = _now()
    rounds = (
        await db.execute(
            select(Gameweek, League.slug, League.name)
            .join(League, League.id == Gameweek.league_id)
            .where(
                Gameweek.format == "legacy",
                Gameweek.status != GameweekStatus.settled,
                Gameweek.locks_at_utc <= now,
                League.deleted_at.is_(None),
            )
            .order_by(Gameweek.locks_at_utc)
        )
    ).all()
    # Batch 253: two-game weeks follow the legacy rounds, which keep their order.
    two_game = await _two_game_pending_rounds(db, now)
    if not rounds:
        return two_game

    gameweek_ids = [gameweek.id for gameweek, _, _ in rounds]
    fixture_rows = (
        await db.execute(
            select(Pick.gameweek_id, Fixture, func.count().label("pending"))
            .join(Fixture, Fixture.id == Pick.fixture_id)
            .where(Pick.gameweek_id.in_(gameweek_ids), Pick.status == PickStatus.pending)
            .group_by(Pick.gameweek_id, Fixture.id)
            .order_by(Fixture.kickoff_utc)
        )
    ).all()

    by_round: dict[uuid.UUID, list[PendingFixture]] = {}
    for gameweek_id, fixture, pending in fixture_rows:
        by_round.setdefault(gameweek_id, []).append(
            PendingFixture(
                fixture_id=str(fixture.id),
                provider_event_id=fixture.provider_event_id,
                home=fixture.home,
                away=fixture.away,
                competition=fixture.competition,
                kickoff_utc=fixture.kickoff_utc,
                pending_picks=pending,
            )
        )

    refusals: dict[uuid.UUID, str | None] = {}
    for gameweek, _, _ in rounds:
        refusal = await settle_refusal(db, gameweek)
        refusals[gameweek.id] = refusal.reason if refusal is not None else None

    return [
        PendingRound(
            league_slug=slug,
            league_name=name,
            gameweek_id=str(gameweek.id),
            starts_on=gameweek.starts_on,
            status=gameweek.status.value,
            locks_at_utc=gameweek.locks_at_utc,
            fixtures=by_round.get(gameweek.id, []),
            settle_refusal=refusals[gameweek.id],
        )
        for gameweek, slug, name in rounds
    ] + two_game


async def _two_game_pending_rounds(db: AsyncSession, now: datetime) -> list[PendingRound]:
    """Two-game weeks with a pending leg on a fixture that has kicked off. Batch 253.

    Settlement keeps asking the provider about these. A leg it never resolves (a match
    called off but still listed as pending) would otherwise hold its week open for ever,
    because nothing else on the Results screen can reach a two-game week. Only fixtures
    that have kicked off are listed: a result cannot be known before then, and voiding a
    match that might still be played is the mistake this keeps off the screen.
    """
    from src.config import settings
    from src.models.two_game import TwoGame, TwoGameRollout

    if not settings.two_games_enabled:
        return []
    weeks = (
        await db.execute(
            select(Gameweek, League.slug, League.name, func.min(TwoGame.locks_at))
            .join(League, League.id == Gameweek.league_id)
            .join(TwoGameRollout, TwoGameRollout.league_id == League.id)
            .join(TwoGame, TwoGame.week_id == Gameweek.id)
            .where(
                Gameweek.format == "two_game",
                Gameweek.status != GameweekStatus.settled,
                League.deleted_at.is_(None),
                TwoGameRollout.enabled.is_(True),
            )
            .group_by(Gameweek.id, League.slug, League.name)
            .having(func.min(TwoGame.locks_at) <= now)
            .order_by(func.min(TwoGame.locks_at), Gameweek.id)
        )
    ).all()
    if not weeks:
        return []
    counts: dict[tuple[uuid.UUID, uuid.UUID], int] = {}
    fixtures: dict[uuid.UUID, Fixture] = {}
    for model in (GroupPick, FantasyPick):
        for week_id, fixture, pending in (
            await db.execute(
                select(model.week_id, Fixture, func.count())
                .join(Fixture, Fixture.id == model.fixture_id)
                .where(
                    model.week_id.in_([week.id for week, *_ in weeks]),
                    model.status == "pending",
                    Fixture.kickoff_utc <= now,
                )
                .group_by(model.week_id, Fixture.id)
            )
        ).all():
            counts[(week_id, fixture.id)] = counts.get((week_id, fixture.id), 0) + pending
            fixtures[fixture.id] = fixture
    listed = []
    for week, slug, name, first_lock in weeks:
        held = sorted(
            (fixtures[fixture_id] for (week_id, fixture_id) in counts if week_id == week.id),
            key=lambda fixture: (fixture.kickoff_utc, fixture.home, fixture.id),
        )
        if not held:
            continue
        listed.append(
            PendingRound(
                league_slug=slug,
                league_name=name,
                gameweek_id=str(week.id),
                starts_on=week.starts_on,
                status=week.status.value,
                locks_at_utc=first_lock,
                fixtures=[
                    PendingFixture(
                        fixture_id=str(fixture.id),
                        provider_event_id=fixture.provider_event_id,
                        home=fixture.home,
                        away=fixture.away,
                        competition=fixture.competition,
                        kickoff_utc=fixture.kickoff_utc,
                        pending_picks=counts[(week.id, fixture.id)],
                    )
                    for fixture in held
                ],
            )
        )
    return listed


@router.post("/results/{gameweek_id}/settle", response_model=ManualResultsResponse)
@limiter.limit("20/hour", key_func=per_user_key)
async def settle_manually(
    request: Request,
    gameweek_id: uuid.UUID,
    body: ManualResultsRequest,
    admin: AdminUser,
    db: Db,
) -> ManualResultsResponse:
    """Settle a round from hand-entered results — the same path the scheduler settles on.

    The scores become :class:`~src.services.odds_provider.EventSettlement` values and go
    into :func:`~src.services.scoring.settle_gameweek` **unchanged**. That is the whole
    design: there is one scoring rule, and a hand-entered result and a provider-supplied
    one write byte-identical ``picks`` rows and award identical points. A second scoring
    path would be a second answer to "what did this pick score", and the failure mode is a
    leaderboard that disagrees with itself.

    Only *pending* picks are touched, because that is what ``settle_gameweek`` does. An
    already-scored pick is left alone, so this cannot silently rewrite a settled week; a
    genuine override means correcting the pick, which is a different act and is not this
    endpoint.

    Spends nothing upstream — the admin supplied the results — so it is not charged to the
    provider budget.

    A round this call finishes is announced to its league exactly as the evening sweep
    announces one (Batch 135): a round an admin settled is no less settled, and its
    members are owed the same message.
    """
    gameweek = (
        await db.execute(select(Gameweek).where(Gameweek.id == gameweek_id))
    ).scalar_one_or_none()
    if gameweek is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Round not found")
    if gameweek.format == "two_game":
        return await _settle_two_game_week(gameweek, body, admin, db)
    if gameweek.status == GameweekStatus.settled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That round has already settled.",
        )

    from src.services.two_game_settlement import (
        active,
        advance_generation,
        result_locks,
        settlement_locks,
    )

    mixed = await active(db)
    before: dict[uuid.UUID, uuid.UUID] = {}
    if mixed:
        await settlement_locks(db, [gameweek.league_id])
        before = {
            pick_id: fixture_id
            for pick_id, fixture_id in (
                await db.execute(
                    select(Pick.id, Pick.fixture_id).where(
                        Pick.gameweek_id == gameweek.id, Pick.status == PickStatus.pending
                    )
                )
            ).all()
        }
        await result_locks(db, set(before.values()))
        await db.refresh(gameweek, with_for_update=True)
        if GameweekStatus(gameweek.status.value) is GameweekStatus.settled:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="That round has already settled.",
            )
    wanted = {result.fixture_id for result in body.results}
    fixtures = (await db.execute(select(Fixture).where(Fixture.id.in_(wanted)))).scalars().all()
    event_ids = {fixture.id: fixture.provider_event_id for fixture in fixtures}
    missing = wanted - set(event_ids)
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{len(missing)} fixture(s) not found",
        )

    settlements = []
    for result in body.results:
        provider_event_id = event_ids[result.fixture_id]
        if result.void:
            settlements.append(voided_settlement(provider_event_id))
            continue
        if result.home_goals is None or result.away_goals is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="A result needs both scores, or void.",
            )
        settlements.append(
            settlement_from_score(provider_event_id, result.home_goals, result.away_goals)
        )

    resolved = await settle_gameweek(db, gameweek, settlements)
    if mixed and before:
        changed_fixtures = set(
            await db.scalars(
                select(Pick.fixture_id).where(
                    Pick.id.in_(before), Pick.status != PickStatus.pending
                )
            )
        )
        for changed_fixture in sorted(changed_fixtures):
            await advance_generation(db, changed_fixture, _now())

    # Re-read through the enum rather than off the attribute: the guard above narrowed
    # `gameweek.status` to "not settled", and `settle_gameweek` is exactly the call that
    # can have made it settled since.
    final_status = GameweekStatus(gameweek.status.value)
    league = await db.get(League, gameweek.league_id)
    db.add(
        _audit(
            admin,
            # No "results entered by hand" value exists and adding one is irreversible;
            # `league_updated` against the `gameweeks` table with an explicit note is the
            # nearest true thing, and the note is what a reader actually needs.
            ActionType.league_updated,
            "gameweeks",
            gameweek.id,
            {
                "action": "manual_settlement",
                # Batch 187 (FEAT-A14). The league's own log finds a row by its slug, and
                # this one named no league, so a league never saw its round settled by hand.
                "league_slug": league.slug if league is not None else None,
                "fixtures": len(settlements),
                "picks_resolved": resolved,
            },
        )
    )
    if mixed and final_status is GameweekStatus.settled:
        from src.services.two_game_events import stage_legacy_fact

        await stage_legacy_fact(db, gameweek, _now())
    await db.commit()
    log.info(
        "round settled by hand",
        gameweek_id=str(gameweek_id),
        admin_id=str(admin.id),
        fixtures=len(settlements),
        picks_resolved=resolved,
        settled=final_status is GameweekStatus.settled,
    )
    if not mixed and final_status is GameweekStatus.settled:
        # Last, after the commit and the log: it commits or discards its own work, never
        # raises, and nothing below reads a row it could have expired.
        await announce_round_settled(db, gameweek_id)
    return ManualResultsResponse(
        gameweek_id=str(gameweek_id),
        picks_resolved=resolved,
        settled=final_status is GameweekStatus.settled,
    )


async def _settle_two_game_week(
    gameweek: Gameweek, body: ManualResultsRequest, admin: Profile, db: AsyncSession
) -> ManualResultsResponse:
    """Hand-entered results for a two-game week's pending legs. Batch 253.

    Admin Results lists a two-game week once a leg on a fixture that has kicked off is
    still pending (``_two_game_pending_rounds``). This resolves only that week's legs on
    the fixtures entered, through ``settle_week_by_hand``, so the same scoring rule and the
    same result notices apply as when the provider reports. Each fixture must belong to the
    week with a pending leg and must have kicked off.
    """
    from src.models.two_game import TwoGameRollout
    from src.services.two_game_settlement import active, settle_week_by_hand

    rollout = await db.get(TwoGameRollout, gameweek.league_id)
    if rollout is None or not rollout.enabled or not await active(db):
        raise HTTPException(status_code=409, detail={"code": "UNSUPPORTED_FORMAT"})
    if gameweek.status == GameweekStatus.settled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="That week has already settled."
        )
    now = _now()
    wanted = {result.fixture_id for result in body.results}
    if not wanted:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Enter at least one result.",
        )
    fixtures = {
        fixture.id: fixture
        for fixture in await db.scalars(select(Fixture).where(Fixture.id.in_(wanted)))
    }
    missing = wanted - set(fixtures)
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{len(missing)} fixture(s) not found",
        )
    pending: set[uuid.UUID] = set()
    for model in (GroupPick, FantasyPick):
        pending.update(
            await db.scalars(
                select(model.fixture_id).where(
                    model.week_id == gameweek.id,
                    model.status == "pending",
                    model.fixture_id.in_(wanted),
                )
            )
        )
    for fixture in fixtures.values():
        if fixture.id not in pending:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"{fixture.home} v {fixture.away} has no pending picks in this week.",
            )
        if fixture.kickoff_utc > now:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"{fixture.home} v {fixture.away} has not kicked off yet.",
            )
    settlements = {}
    for result in body.results:
        provider_event_id = fixtures[result.fixture_id].provider_event_id
        if result.void:
            settlements[result.fixture_id] = voided_settlement(provider_event_id)
        elif result.home_goals is None or result.away_goals is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="A result needs both scores, or void.",
            )
        else:
            settlements[result.fixture_id] = settlement_from_score(
                provider_event_id, result.home_goals, result.away_goals
            )
    outcome = await settle_week_by_hand(db, gameweek, settlements, now)
    league = await db.get(League, gameweek.league_id)
    db.add(
        _audit(
            admin,
            ActionType.league_updated,
            "gameweeks",
            gameweek.id,
            {
                "action": "manual_settlement",
                "format": "two_game",
                "league_slug": league.slug if league is not None else None,
                "fixtures": len(settlements),
                "picks_resolved": outcome.resolved,
            },
        )
    )
    await db.commit()
    log.info(
        "two-game week settled by hand",
        gameweek_id=str(gameweek.id),
        admin_id=str(admin.id),
        fixtures=len(settlements),
        picks_resolved=outcome.resolved,
        settled=outcome.final,
    )
    return ManualResultsResponse(
        gameweek_id=str(gameweek.id), picks_resolved=outcome.resolved, settled=outcome.final
    )


class NonScoringVoid(BaseModel):
    """Why the operator is voiding a round that can never score. Batch 184."""

    reason: str = Field(min_length=3, max_length=500)


class NonScoringVoidResult(BaseModel):
    gameweek_id: str
    #: What the settle guard said about the round — the evidence the void was taken on.
    refusal: str
    picks_voided: int


@router.post("/results/{gameweek_id}/void-non-scoring", response_model=NonScoringVoidResult)
@limiter.limit("20/hour", key_func=per_user_key)
async def void_non_scoring_round(
    request: Request,
    gameweek_id: uuid.UUID,
    body: NonScoringVoid,
    admin: AdminUser,
    db: Db,
) -> NonScoringVoidResult:
    """Void every pick on a round the settle guard refuses, and settle it. Batch 184.

    Owner decision, 2026-09-30 (README decision 3): the picks on a round the guard will
    never settle are **void**, not left pending for ever. A window edit can leave two
    rounds in one football week, and Batch 121's guard scores only one of them; the other
    was refused at every sweep, its picks pending indefinitely and nobody told. Discovery
    no longer creates such a round and the pick path no longer takes picks on one, so this
    is for the rounds that already exist.

    **Only what the guard refuses.** A round that can still settle goes through manual
    settlement or the sweep, never here — this endpoint is not a way to cancel a week.
    Every pending pick becomes ``void`` at no points, which is the state a postponed match
    already leaves and every surface already reads ("void — no points"); the round flips to
    ``settled`` and is announced exactly as a settled round is (Batch 135), so each member
    hears what happened to their pick.

    **Never before the week's scoring round has settled.** Settling an *undeclared* round
    makes it a settled undeclared sibling, which is precisely what refuses the league's own
    round for the rest of time. So while an intentional round in the same week is still
    unsettled this refuses with ``WEEK_STILL_SCORING``, and the operator comes back once the
    week has scored. Nor before the round's own deadline: a round settles after it locks.

    One audit row, ``league_updated`` against ``gameweeks`` like manual settlement, naming
    the league's slug so it appears in that league's own log (Batch 94).
    """
    from src.services.two_game_settlement import (
        active,
        advance_generation,
        result_locks,
        settlement_locks,
    )

    mixed = await active(db)
    if mixed:
        candidate = await db.get(Gameweek, gameweek_id)
        if candidate is not None:
            await settlement_locks(db, [candidate.league_id])
            fixture_ids = set(
                await db.scalars(
                    select(Pick.fixture_id).where(
                        Pick.gameweek_id == gameweek_id, Pick.status == PickStatus.pending
                    )
                )
            )
            await result_locks(db, fixture_ids)
    gameweek = (
        await db.execute(
            select(Gameweek)
            .where(Gameweek.id == gameweek_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if gameweek is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Round not found")
    if gameweek.format == "two_game":
        raise HTTPException(status_code=409, detail={"code": "UNSUPPORTED_FORMAT"})
    if gameweek.status == GameweekStatus.settled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That round has already settled.",
        )
    if gameweek.locks_at_utc > _now():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="ROUND_NOT_LOCKED")
    refusal = await settle_refusal(db, gameweek)
    if refusal is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="ROUND_CAN_SCORE")
    if refusal.reason == UNDECLARED_SAME_WEEK_ROUND:
        still_scoring = await db.scalar(
            select(func.count())
            .select_from(Gameweek)
            .where(
                Gameweek.id.in_(refusal.intentional_gameweek_ids),
                Gameweek.format == "legacy",
                Gameweek.status != GameweekStatus.settled,
            )
        )
        if still_scoring:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="WEEK_STILL_SCORING")

    league = await db.get(League, gameweek.league_id)
    if league is None:  # pragma: no cover — the foreign key guarantees it
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="League not found")
    pending = (
        (
            await db.execute(
                select(Pick).where(
                    Pick.gameweek_id == gameweek.id, Pick.status == PickStatus.pending
                )
            )
        )
        .scalars()
        .all()
    )
    for pick in pending:
        pick.status = PickStatus.void
        pick.points_awarded = 0
    if mixed:
        for fixture_id in sorted({pick.fixture_id for pick in pending}):
            await advance_generation(db, fixture_id, _now())
    # Batch 205 (ADR 0009). A voided round cancels its dues for everyone, by reversing
    # entries attributed to this admin; the ledger is the record, so the audit row below
    # is unchanged.
    dues_reversed = await reverse_round_dues(
        db, [gameweek.id], note=NOTE_ROUND_VOIDED, actor_id=admin.id
    )
    gameweek.status = GameweekStatus.settled
    gameweek.settled_at = _now()
    db.add(
        _audit(
            admin,
            ActionType.league_updated,
            "gameweeks",
            gameweek.id,
            {
                "action": "non_scoring_round_voided",
                "league_slug": league.slug,
                "starts_on": gameweek.starts_on.isoformat(),
                "refusal": refusal.reason,
                "picks_voided": len(pending),
                "reason": body.reason,
            },
        )
    )
    if mixed:
        from src.services.two_game_events import stage_legacy_fact

        await stage_legacy_fact(db, gameweek, _now())
    refusal_reason = refusal.reason
    await db.commit()
    log.info(
        "non-scoring round voided by hand",
        gameweek_id=str(gameweek_id),
        admin_id=str(admin.id),
        refusal=refusal_reason,
        picks_voided=len(pending),
        dues_reversed=dues_reversed,
    )
    # After the commit, as manual settlement does: it commits or discards its own work and
    # never raises, so a dead push service cannot undo the void.
    if not mixed:
        await announce_round_settled(db, gameweek_id)
    return NonScoringVoidResult(
        gameweek_id=str(gameweek_id), refusal=refusal_reason, picks_voided=len(pending)
    )


class PickCorrection(BaseModel):
    """The true result of a settled pick's fixture, and why it is being corrected. Batch 134.

    A **score** or a void, as manual settlement takes, never a verdict. The pick is
    re-scored by :func:`~src.services.scoring.resolve_pick`, the one scoring rule every
    settlement already goes through, so a corrected pick and a provider-settled one cannot
    disagree about what the same result is worth. The reason is required because this
    rewrites a week members have already seen.
    """

    home_goals: int | None = Field(default=None, ge=0, le=99)
    away_goals: int | None = Field(default=None, ge=0, le=99)
    void: bool = False
    reason: str = Field(min_length=3, max_length=500)


class PickCorrectionResult(BaseModel):
    pick_id: str
    #: False when the pick already carried this result: the correction is idempotent, and
    #: a repeat writes nothing — not even an audit row.
    changed: bool
    status_before: str
    points_before: int | None
    status: str
    points: int | None


@router.post("/picks/{pick_id}/correct", response_model=PickCorrectionResult)
@limiter.limit("20/hour", key_func=per_user_key)
async def correct_pick(
    request: Request,
    pick_id: uuid.UUID,
    body: PickCorrection,
    admin: AdminUser,
    db: Db,
) -> PickCorrectionResult:
    """Re-settle one already-settled pick from its fixture's true result. Batch 134.

    Until this existed a mis-settled pick could only be put right by a script against
    production, which is how Batch 68's history was written in. :func:`settle_manually`
    deliberately refuses a settled round, and the refusal stands: settling is for what is
    still pending; *this* is the separate, audited act of changing what a member scored.

    **Nothing else needs recomputing.** Standings, form and every season figure are read
    from ``picks`` on each request, never stored, so the corrected row is the whole change
    and the next read of any table reflects it.

    Site admins only, one pick at a time, and the row is locked while it is rewritten so
    two admins correcting the same pick cannot interleave. The audit row records the result
    that was entered, both states and the reason. It is ``league_updated`` against
    ``picks``, as manual settlement records itself against ``gameweeks``: adding an
    ``ActionType`` is an ``ALTER TYPE`` that cannot be undone.
    """
    from src.services.two_game_settlement import (
        active,
        advance_generation,
        result_lock,
        settlement_locks,
    )

    mixed = await active(db)
    if mixed:
        candidate = await db.get(Pick, pick_id)
        if candidate is not None:
            await settlement_locks(db, [candidate.league_id])
            await result_lock(db, candidate.fixture_id)
    pick = (
        await db.execute(
            select(Pick)
            .where(Pick.id == pick_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if pick is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pick not found")
    if pick.status == PickStatus.pending:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That pick has not settled yet. Settle its round instead.",
        )
    fixture = await db.get(Fixture, pick.fixture_id)
    if fixture is None:  # pragma: no cover — the foreign key guarantees it
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fixture not found")

    if body.void:
        settlement = voided_settlement(fixture.provider_event_id)
        entered: dict[str, object] = {"void": True}
    elif body.home_goals is None or body.away_goals is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A correction needs both scores, or void.",
        )
    else:
        settlement = settlement_from_score(
            fixture.provider_event_id, body.home_goals, body.away_goals
        )
        entered = {"home_goals": body.home_goals, "away_goals": body.away_goals}

    resolution = resolve_pick(pick.market, pick.outcome, pick.odds_at_pick, settlement)
    if resolution is None:  # pragma: no cover — a score or a void settles every market
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="That result does not settle this pick's market.",
        )

    before = (pick.status, pick.points_awarded)
    result = PickCorrectionResult(
        pick_id=str(pick.id),
        changed=(resolution.status, resolution.points) != before,
        status_before=before[0].value,
        points_before=before[1],
        status=resolution.status.value,
        points=resolution.points,
    )
    if not result.changed:
        await db.rollback()  # release the row lock; nothing to write
        return result

    if mixed:
        await advance_generation(db, pick.fixture_id, _now())
    pick.status = resolution.status
    pick.points_awarded = resolution.points
    db.add(
        _audit(
            admin,
            ActionType.league_updated,
            "picks",
            pick.id,
            {
                "action": "pick_corrected",
                "league_id": str(pick.league_id),
                "gameweek_id": str(pick.gameweek_id),
                "result": entered,
                "before": {"status": result.status_before, "points": result.points_before},
                "after": {"status": result.status, "points": result.points},
                "reason": body.reason,
            },
        )
    )
    if mixed:
        from src.models.two_game import ProviderSnapshot
        from src.services.two_game_events import stage_legacy_corrections
        from src.services.two_game_settlement import result_key

        generation = await db.get(ProviderSnapshot, result_key(pick.fixture_id))
        assert generation is not None
        await stage_legacy_corrections(db, [pick.id], _now(), int(generation.payload["generation"]))
    await db.commit()
    log.info(
        "pick corrected",
        pick_id=str(pick_id),
        admin_id=str(admin.id),
        status_before=result.status_before,
        status=result.status,
    )
    return result


# ---------------------------------------------------------------------------
# Correcting a settled fixture, across every league (Batch 187)
# ---------------------------------------------------------------------------


#: How far back the correction screen lists settled fixtures. A wrong result is found the
#: weekend it happens or soon after; a season's worth would bury the one that matters.
SETTLED_FIXTURE_DAYS = 60

#: The most fixtures the list returns, newest first.
SETTLED_FIXTURE_LIMIT = 100


class SettledFixture(BaseModel):
    """A fixture with settled picks on it — what a result correction is made against."""

    fixture_id: str
    home: str
    away: str
    competition: str
    kickoff_utc: UtcDatetime
    #: Settled picks on it, across every live league.
    settled_picks: int
    #: The live leagues holding them, by name.
    leagues: list[str]


@router.get("/results/settled-fixtures", response_model=list[SettledFixture])
@limiter.limit("60/minute", key_func=per_user_key)
async def settled_fixtures(request: Request, admin: AdminUser, db: Db) -> list[SettledFixture]:
    """Recently settled fixtures, newest first — the list the correction is chosen from.

    FEAT-A13: the only correction tool took a pick id that no read available to a site
    admin returned, so using it needed a production database read. A fixture is what an
    admin actually knows is wrong, and it is the unit the correction now works on.
    """
    since = _now() - timedelta(days=SETTLED_FIXTURE_DAYS)
    resolved = union_all(
        *[
            select(model.id, model.fixture_id, model.league_id).where(model.status != "pending")
            for model in (Pick, GroupPick, FantasyPick)
        ]
    ).subquery("resolved_fixture_claims")
    rows = (
        await db.execute(
            select(Fixture, League.name, func.count(resolved.c.id))
            .join(resolved, resolved.c.fixture_id == Fixture.id)
            .join(League, League.id == resolved.c.league_id)
            .where(League.deleted_at.is_(None), Fixture.kickoff_utc >= since)
            .group_by(Fixture.id, League.name)
        )
    ).all()
    by_fixture: dict[uuid.UUID, tuple[Fixture, list[str], int]] = {}
    for fixture, league_name, count in rows:
        _, names, total = by_fixture.get(fixture.id, (fixture, [], 0))
        by_fixture[fixture.id] = (fixture, [*names, league_name], total + count)
    ordered = sorted(
        by_fixture.values(), key=lambda entry: (entry[0].kickoff_utc, entry[0].home), reverse=True
    )
    return [
        SettledFixture(
            fixture_id=str(fixture.id),
            home=fixture.home,
            away=fixture.away,
            competition=fixture.competition,
            kickoff_utc=fixture.kickoff_utc,
            settled_picks=total,
            leagues=sorted(names),
        )
        for fixture, names, total in ordered[:SETTLED_FIXTURE_LIMIT]
    ]


class FixtureCorrection(BaseModel):
    """The true result of a settled fixture, and why it is being corrected. Batch 187.

    A **score** or a void, as manual settlement and the per-pick correction take, never a
    verdict: both markets follow from a score, and asking an admin to restate them is
    asking for arithmetic the code can do.
    """

    home_goals: int | None = Field(default=None, ge=0, le=99)
    away_goals: int | None = Field(default=None, ge=0, le=99)
    void: bool = False
    reason: str = Field(min_length=3, max_length=500)


class CorrectedPick(BaseModel):
    pick_id: str
    league_slug: str
    status_before: str
    points_before: int | None
    status: str
    points: int | None


class UnpricedCorrectedPick(BaseModel):
    pick_id: str
    league_slug: str
    week_id: str
    game_id: str
    status_before: str
    status: str


class FantasyCorrectedPick(CorrectedPick):
    week_id: str
    game_id: str
    slot: int


class FixtureCorrectionResult(BaseModel):
    fixture_id: str
    #: Settled picks on the fixture across every live league — every one was re-scored.
    picks_checked: int
    #: The picks whose result moved. Empty on a repeat: the correction is idempotent.
    changed: list[CorrectedPick]
    #: The leagues whose audit log gained a row, one row each.
    leagues_audited: list[str]
    #: Members re-sent their settle line because their result changed.
    members_told: int

    group_changed: list[UnpricedCorrectedPick] | None = None
    fantasy_changed: list[FantasyCorrectedPick] | None = None
    delivery_pending: bool | None = None


@router.post(
    "/fixtures/{fixture_id}/correct",
    response_model=FixtureCorrectionResult,
    response_model_exclude_unset=True,
)
@limiter.limit("20/hour", key_func=per_user_key)
async def correct_fixture(
    request: Request,
    fixture_id: uuid.UUID,
    body: FixtureCorrection,
    admin: AdminUser,
    db: Db,
) -> FixtureCorrectionResult:
    """Re-score every settled pick on a fixture, in every league, from its true result.

    Owner decision, 2026-09-30 (README decision 4): a wrong result is corrected **per
    fixture, across every league**, from the admin Results screen. Batch 134's correction
    fixed one pick: after Bob's Draw was corrected to a 1-1, Alice's Arsenal pick on the
    same match still read "won 19", and the same fixture sits on every league's card
    (FEAT-A13). Here the score is entered once and every settled pick on the match is
    re-scored through :func:`~src.services.scoring.resolve_pick` — the one scoring rule —
    so a corrected pick and a provider-settled one are indistinguishable in ``picks``.

    **Idempotent.** Only a pick whose status or points move is written; a repeat changes
    nothing, writes no audit row and tells nobody. Pending picks are left to settlement.

    **Audited per league** (FEAT-A14): one ``league_updated`` row per league whose picks
    moved, against ``fixtures``, naming the league's slug so it appears in that league's
    own log, with the result entered, the reason and each pick's before and after. It is
    also what marks a pick ``corrected`` on the coupon — no column, so no migration.

    **The member is told** (CORR-22): each member whose result changed on a settled round
    is re-sent their settle line, tagged like the original so it replaces it in the tray.

    Nothing else needs recomputing: standings, results, form and career figures are read
    from ``picks`` on every request.
    """
    fixture = await db.get(Fixture, fixture_id)
    if fixture is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fixture not found")
    if body.void:
        settlement = voided_settlement(fixture.provider_event_id)
        entered: dict[str, object] = {"void": True}
    elif body.home_goals is None or body.away_goals is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A correction needs both scores, or void.",
        )
    else:
        settlement = settlement_from_score(
            fixture.provider_event_id, body.home_goals, body.away_goals
        )
        entered = {"home_goals": body.home_goals, "away_goals": body.away_goals}

    from src.services.two_game_settlement import active

    if await active(db):
        from src.services.two_game_corrections import CorrectionScopeChanged, correct_shared_fixture

        try:
            result = await correct_shared_fixture(db, fixture.id, settlement, _now())
        except CorrectionScopeChanged:
            raise HTTPException(status_code=409, detail={"code": "RESULT_SCOPE_CHANGED"}) from None
        if not result.checked:
            raise HTTPException(
                status_code=409, detail="That fixture has no settled picks to correct."
            )
        for (league_id, slug), changes in result.by_league.items():
            db.add(
                _audit(
                    admin,
                    ActionType.league_updated,
                    "fixtures",
                    fixture.id,
                    {
                        "action": "fixture_corrected",
                        "league_slug": slug,
                        "league_id": str(league_id),
                        "fixture": f"{fixture.home} v {fixture.away}",
                        "result": entered,
                        "reason": body.reason,
                        "picks": changes,
                    },
                )
            )
        response = FixtureCorrectionResult(
            fixture_id=str(fixture.id),
            picks_checked=result.checked,
            changed=[CorrectedPick(**row) for row in result.legacy],
            group_changed=[UnpricedCorrectedPick(**row) for row in result.group],
            fantasy_changed=[FantasyCorrectedPick(**row) for row in result.fantasy],
            leagues_audited=sorted(slug for _, slug in result.by_league),
            members_told=0,
            delivery_pending=bool(result.by_league),
        )
        await db.commit()
        return response

    # Locked while they are rewritten, so two admins correcting the same match — or this
    # and a per-pick correction — cannot interleave.
    rows = (
        await db.execute(
            select(Pick, League.slug)
            .join(League, League.id == Pick.league_id)
            .where(
                Pick.fixture_id == fixture.id,
                Pick.status != PickStatus.pending,
                League.deleted_at.is_(None),
            )
            .order_by(League.slug, Pick.id)
            .with_for_update(of=Pick)
        )
    ).all()
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That fixture has no settled picks to correct.",
        )

    changed: list[CorrectedPick] = []
    by_league: dict[tuple[uuid.UUID, str], list[dict[str, object]]] = defaultdict(list)
    changed_ids: list[uuid.UUID] = []
    for pick, league_slug in rows:
        resolution = resolve_pick(pick.market, pick.outcome, pick.odds_at_pick, settlement)
        if resolution is None:  # pragma: no cover — a score or a void settles every market
            continue
        before_status, before_points = pick.status, pick.points_awarded
        if (resolution.status, resolution.points) == (before_status, before_points):
            continue
        pick.status = resolution.status
        pick.points_awarded = resolution.points
        changed_ids.append(pick.id)
        changed.append(
            CorrectedPick(
                pick_id=str(pick.id),
                league_slug=league_slug,
                status_before=before_status.value,
                points_before=before_points,
                status=resolution.status.value,
                points=resolution.points,
            )
        )
        by_league[(pick.league_id, league_slug)].append(
            {
                "pick_id": str(pick.id),
                "gameweek_id": str(pick.gameweek_id),
                "before": {"status": before_status.value, "points": before_points},
                "after": {"status": resolution.status.value, "points": resolution.points},
            }
        )

    if not changed:
        await db.rollback()  # release the row locks; nothing to write
        return FixtureCorrectionResult(
            fixture_id=str(fixture_id),
            picks_checked=len(rows),
            changed=[],
            leagues_audited=[],
            members_told=0,
        )

    match = f"{fixture.home} v {fixture.away}"
    for (league_id, league_slug), picks in by_league.items():
        db.add(
            _audit(
                admin,
                ActionType.league_updated,
                "fixtures",
                fixture.id,
                {
                    "action": "fixture_corrected",
                    "league_slug": league_slug,
                    "league_id": str(league_id),
                    "fixture": match,
                    "result": entered,
                    "reason": body.reason,
                    "picks": picks,
                },
            )
        )
    leagues_audited = sorted(league_slug for _, league_slug in by_league)
    checked = len(rows)
    await db.commit()
    log.info(
        "fixture corrected",
        fixture_id=str(fixture_id),
        admin_id=str(admin.id),
        picks_checked=checked,
        picks_changed=len(changed),
        leagues=leagues_audited,
    )
    # After the commit, as every settle announcement is: it commits or discards its own
    # work and never raises, so a dead push service cannot undo a correction.
    told = await announce_corrected_results(db, changed_ids)
    return FixtureCorrectionResult(
        fixture_id=str(fixture_id),
        picks_checked=checked,
        changed=changed,
        leagues_audited=leagues_audited,
        members_told=told,
    )


# ---------------------------------------------------------------------------
# Two-game activation and suspension (Batch 231)
# ---------------------------------------------------------------------------
#
# Each action previews by default: the service runs every check inside the request's
# transaction and the route rolls it back unless ``apply`` is true. A refusal always rolls
# back and returns the service's own code and details. See
# :mod:`src.services.two_game_rollout_admin` for the rules; the operator command
# ``python -m src.two_game_rollout`` runs the same functions.


class TwoGameActivationRequest(BaseModel):
    first_week: date
    retire_untouched_legacy: bool = False
    open_at_activation: bool = False
    apply: bool = False


class TwoGameSuspensionRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    apply: bool = False


class TwoGameResumeRequest(BaseModel):
    confirm_reconciliation: bool = False
    apply: bool = False


class TwoGameRolloutResult(BaseModel):
    applied: bool
    result: dict[str, Any]


async def _finish(db: AsyncSession, apply: bool) -> None:
    if apply:
        await db.commit()
    else:
        await db.rollback()


@router.get("/leagues/{league_id}/two-game", response_model=TwoGameRolloutResult)
async def two_game_rollout_status(
    league_id: uuid.UUID, admin: AdminUser, db: Db
) -> TwoGameRolloutResult:
    """The league's rollout row, its games, obligations and any legacy round in reach."""
    try:
        status_ = await rollout_status(db, league_id, _now())
    except RolloutRefused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.body()) from exc
    return TwoGameRolloutResult(applied=False, result=status_)


@router.post("/leagues/{league_id}/two-game/activate", response_model=TwoGameRolloutResult)
@limiter.limit("20/hour", key_func=per_user_key)
async def activate_two_game(
    request: Request,
    league_id: uuid.UUID,
    body: TwoGameActivationRequest,
    admin: AdminUser,
    db: Db,
) -> TwoGameRolloutResult:
    """Write this league's rollout row for an untouched future Saturday. Batch 231."""
    # A rollback expires ORM state, so keep plain ids for the log.
    admin_id = admin.id
    try:
        activation = await activate_rollout(
            db,
            league_id=league_id,
            first_week=body.first_week,
            actor_id=admin_id,
            now=_now(),
            retire_untouched_legacy=body.retire_untouched_legacy,
            open_at_activation=body.open_at_activation,
        )
    except RolloutRefused as exc:
        await db.rollback()
        raise HTTPException(status_code=exc.status, detail=exc.body()) from exc
    await _finish(db, body.apply)
    log.info(
        "two-game activation",
        applied=body.apply,
        league_id=str(league_id),
        admin_id=str(admin_id),
        first_week=activation.first_week.isoformat(),
        retired_rounds=len(activation.retired),
        opened_at_activation=activation.opened_at_activation,
    )
    return TwoGameRolloutResult(applied=body.apply, result=activation.as_json())


@router.post("/leagues/{league_id}/two-game/suspend", response_model=TwoGameRolloutResult)
@limiter.limit("20/hour", key_func=per_user_key)
async def suspend_two_game(
    request: Request,
    league_id: uuid.UUID,
    body: TwoGameSuspensionRequest,
    admin: AdminUser,
    db: Db,
) -> TwoGameRolloutResult:
    """Stop new entries and openings; billing, settlement and history continue."""
    # A rollback expires ORM state, so keep plain ids for the log.
    admin_id = admin.id
    try:
        rollout = await suspend_rollout(
            db, league_id=league_id, actor_id=admin_id, now=_now(), reason=body.reason
        )
    except RolloutRefused as exc:
        await db.rollback()
        raise HTTPException(status_code=exc.status, detail=exc.body()) from exc
    result = {
        "league_id": str(league_id),
        "first_week": rollout.first_week.isoformat(),
        "suspended": True,
    }
    await _finish(db, body.apply)
    log.info(
        "two-game suspension",
        applied=body.apply,
        league_id=str(league_id),
        admin_id=str(admin_id),
    )
    return TwoGameRolloutResult(applied=body.apply, result=result)


@router.post("/leagues/{league_id}/two-game/resume", response_model=TwoGameRolloutResult)
@limiter.limit("20/hour", key_func=per_user_key)
async def resume_two_game(
    request: Request,
    league_id: uuid.UUID,
    body: TwoGameResumeRequest,
    admin: AdminUser,
    db: Db,
) -> TwoGameRolloutResult:
    """Lift a suspension once its reconciliation has been reviewed and confirmed."""
    # A rollback expires ORM state, so keep plain ids for the log.
    admin_id = admin.id
    if not body.apply:
        try:
            report = await reconciliation(db, league_id, _now())
        except RolloutRefused as exc:
            raise HTTPException(status_code=exc.status, detail=exc.body()) from exc
        return TwoGameRolloutResult(applied=False, result=report.as_json())
    try:
        report = await resume_rollout(
            db,
            league_id=league_id,
            actor_id=admin_id,
            now=_now(),
            confirm_reconciliation=body.confirm_reconciliation,
        )
    except RolloutRefused as exc:
        await db.rollback()
        raise HTTPException(status_code=exc.status, detail=exc.body()) from exc
    await db.commit()
    log.info(
        "two-game resumed",
        league_id=str(league_id),
        admin_id=str(admin_id),
        opened=len(report.opens_on_resume),
        locked_while_suspended=len(report.locked_while_suspended),
    )
    return TwoGameRolloutResult(applied=True, result=report.as_json())


# ---------------------------------------------------------------------------
# Monzo: starting a connect (Batch 293)
# ---------------------------------------------------------------------------


class MonzoConnectLink(BaseModel):
    """A link to the payments service's connect page that works once, for ten minutes."""

    url: str
    expires_at: UtcDatetime


@router.post("/monzo/connect-link", response_model=MonzoConnectLink)
@limiter.limit("10/hour", key_func=per_user_key)
async def mint_monzo_connect_link(request: Request, admin: AdminUser, db: Db) -> MonzoConnectLink:
    """Mint the one-time token every Monzo connect now starts from.

    The payments service's start page refuses a visit without it (SP286-04), so nobody but
    a site admin can begin a connect or displace one half-way through. Only the token's
    hash is stored, in the slot a pending connect uses, so minting a new one cancels any
    connect still waiting there. The token itself goes back to this admin alone.
    """
    token = secrets.token_urlsafe(32)
    now = _now()
    pending = {
        "oauth_state_hash": connect_token_hash(token),
        "oauth_state_expires_at": now + CONNECT_TOKEN_LASTS,
        "updated_at": now,
    }
    # An update of the pending-connect columns alone: the API never selects the sealed
    # token columns, even to write beside them.
    updated = await db.execute(
        update(MonzoConnection).values(**pending).returning(MonzoConnection.id)
    )
    if updated.scalar_one_or_none() is None:
        db.add(MonzoConnection(status=MonzoLinkStatus.not_connected, **pending))
    # That it was started and by whom. The token is this admin's alone and is not recorded.
    db.add(
        _audit(
            admin, ActionType.monzo_connect_started, "monzo_connections", None, {"scope": "site"}
        )
    )
    await db.commit()
    log.info("monzo connect link minted by site admin", admin_id=str(admin.id))
    return MonzoConnectLink(
        url=f"{PRODUCTION_ORIGIN}{CONNECT_PATH}?token={token}",
        expires_at=now + CONNECT_TOKEN_LASTS,
    )
