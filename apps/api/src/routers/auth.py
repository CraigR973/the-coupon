"""Auth endpoints: login, refresh, logout, me, pin change, pin reset."""

import uuid
from datetime import UTC, datetime
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import bcrypt as _bcrypt
import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

import src.display_name as display_name_rules
from src.auth import (
    LOCKOUT_DURATION,
    MAX_FAILED_ATTEMPTS,
    REFRESH_TTL,
    WEAK_PIN_REFUSED,
    AdminUser,
    CurrentUser,
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    hash_pin,
    hash_pin_for,
    hash_token,
    is_weak_pin,
    must_choose_longer_pin,
    pin_refusal,
    verify_pin,
)
from src.config import settings
from src.database import get_db
from src.models.notification import ActionType, ActorType, AuditLog
from src.models.profile import OddsFormat, Profile, UserRole
from src.models.refresh_token import RefreshToken
from src.rate_limit import (
    ChargeLoginFailure,
    DurableLoginLimit,
    DurablePinResetRequestLimit,
    limiter,
    login_key,
    per_user_key,
    refresh_token_key,
)
from src.routers.league_memberships import stage_invite_claim
from src.services.avatar_storage import (
    ALLOWED_IMAGE_TYPES,
    AvatarRejected,
    AvatarStorage,
    AvatarStorageError,
    AvatarStorageUnavailable,
    avatar_storage,
    reencode_avatar,
    sniff_image_type,
)
from src.services.credentials import (
    STAGE_REQUESTED,
    STAGE_SET,
    notify_pin_set,
    pin_reset_audit,
    pin_reset_is_claimable,
    revoke_all_refresh_tokens,
)
from src.services.notification_triggers import notify_member_joined
from src.services.push_notification_service import send_notification

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

# Pre-computed dummy hash for constant-time login response when user not found.
_DUMMY_HASH: str = _bcrypt.hashpw(b"dummy-timing-guard", _bcrypt.gensalt()).decode()


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


#: A PIN somebody already holds, on any request that asks for it. Four digits for a member and
#: up to twelve for the site admin (Batch 303), and the same for every account: a narrower rule
#: for some would answer differently before a sign-in, and so say which account is which.
HELD_PIN = r"^\d{4,12}$"


class LoginRequest(BaseModel):
    display_name: str
    pin: str = Field(pattern=HELD_PIN)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    player: "PlayerInfo"


class PlayerInfo(BaseModel):
    id: str
    display_name: str
    role: str
    timezone: str
    odds_format: str
    # Where this member's picture lives, or ``null`` for the initials fallback (Batch 42).
    avatar_url: str | None = None
    #: True only for a site admin whose PIN is still short (Batch 303): the web asks for a
    #: longer one before anything else opens. Only the account itself is ever sent this shape.
    must_choose_longer_pin: bool = False


def _player_info(user: Profile) -> PlayerInfo:
    """One place the shape is built, so the four endpoints returning it cannot drift."""
    return PlayerInfo(
        id=str(user.id),
        display_name=user.display_name,
        role=user.role.value,
        timezone=user.timezone,
        odds_format=user.odds_format.value,
        avatar_url=user.avatar_url,
        must_choose_longer_pin=must_choose_longer_pin(user),
    )


class RefreshRequest(BaseModel):
    refresh_token: str


class AccessTokenResponse(BaseModel):
    access_token: str
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: str


class ChangePinRequest(BaseModel):
    current_pin: str = Field(pattern=HELD_PIN)
    #: Only the outer bounds. Which length this account may choose depends on its role, and is
    #: judged after the current PIN is checked (:func:`~src.auth.pin_refusal`).
    new_pin: str = Field(pattern=HELD_PIN)


class PinResetRequestBody(BaseModel):
    display_name: str


_PIN_RESET_GENERIC = {
    "message": "If that display name is registered, an admin will be notified to reset your PIN."
}

#: The ``detail`` a login carries when the account has no credential to check. A code
#: rather than a sentence because the client routes on it — ``lib/api.ts`` surfaces
#: ``detail`` verbatim, so a sentence here would be shown *and* unmatchable.
PIN_NOT_SET = "PIN_NOT_SET"


class PinSetRequest(BaseModel):
    display_name: str
    #: The outer bounds; the role decides inside a live reset, so nothing leaks outside one.
    pin: str = Field(pattern=HELD_PIN)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _notify_site_admins(
    db: AsyncSession,
    title: str,
    body: str,
    data: dict[str, str],
    tag: str,
) -> int:
    """Push one message to every active site admin. Returns how many were reached.

    Best-effort by design: a member's request must be recorded whether or not a push
    goes anywhere, so a failure here is logged and swallowed rather than raised. Push
    needs VAPID keys and an active subscription, and neither is guaranteed —
    ``send_notification`` already answers 0 when they are missing.
    """
    admins = (
        (
            await db.execute(
                select(Profile).where(
                    Profile.role == UserRole.admin,
                    Profile.deleted_at.is_(None),
                    Profile.is_active.is_(True),
                )
            )
        )
        .scalars()
        .all()
    )
    reached = 0
    for admin in admins:
        try:
            reached += await send_notification(
                db,
                admin.id,
                title,
                body,
                data=dict(data),
                tag=tag,
                timezone_name=admin.timezone,
            )
        except Exception:  # noqa: BLE001 — one bad subscription must not lose the record
            log.warning("admin notification failed", admin_id=str(admin.id))
    return reached


async def _notify_lockout(db: AsyncSession, user: Profile, until: datetime) -> int:
    """Tell a member their account has just locked. Returns how many devices were reached.

    Best-effort, like :func:`_notify_site_admins`: a push that cannot be delivered must
    not turn a refused login into a 500 on the endpoint an attacker is already probing.

    Worth sending even though the member may be the one mistyping. Display names are on
    every leaderboard and the lock is account-wide, so the member who cannot sign in is
    very often not the one who spent the attempts — and without this the only signal is
    a screen saying their own PIN is wrong.
    """
    try:
        return await send_notification(
            db,
            user.id,
            "Sign-in locked for 15 minutes",
            (
                "Five wrong PINs were entered for your account. "
                "If that was not you, nothing else is needed — sign-in opens again shortly."
            ),
            data={"type": "account_locked", "until": until.isoformat()},
            tag="account-locked",
            timezone_name=user.timezone,
        )
    except Exception:  # noqa: BLE001 — a refused login must still answer 401
        log.warning("lockout notification failed", user_id=str(user.id))
        return 0


async def _issue_token_pair(
    user: Profile,
    db: AsyncSession,
    device_hint: str | None = None,
) -> tuple[str, str]:
    """Create a new refresh token record and return (access_token, refresh_token)."""
    record_id = uuid.uuid4()
    refresh_jwt = create_refresh_token(user.id, record_id)

    token_record = RefreshToken(
        id=record_id,
        user_id=user.id,
        token_hash=hash_token(refresh_jwt),
        device_hint=device_hint,
        expires_at=_now() + REFRESH_TTL,
    )
    db.add(token_record)
    await db.commit()

    access = create_access_token(user.id, user.role)
    return access, refresh_jwt


# ---------------------------------------------------------------------------
# Endpoints — login / refresh / logout
# ---------------------------------------------------------------------------


@router.post("/login", response_model=TokenResponse)
async def login(
    request: Request,
    body: LoginRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    # Batch 99. Was `@limiter.limit("5/15 minutes", key_func=login_key)`, whose counter
    # lived in process memory and started again at zero on every redeploy — five guesses,
    # wait for a deploy, five more. Same limit, same key, same 429; the count now sits in
    # Postgres and outlives the process. See `src.rate_limit.LOGIN_LIMIT`.
    _limit: DurableLoginLimit = None,
    # Batch 123, made to hold by Batch 180. Keyed by source address alone and spent only
    # by a wrong PIN, so one address cannot work a whole leaderboard five attempts at a
    # time: resolving it turns away an address whose allowance is already spent, before
    # the PIN is checked, and the handler charges it before a failure reaches the account.
    charge_failure: ChargeLoginFailure = None,  # type: ignore[assignment]
) -> TokenResponse:
    result = await db.execute(
        select(Profile).where(
            Profile.display_name == body.display_name,
            Profile.deleted_at.is_(None),
        )
    )

    user = result.scalar_one_or_none()

    if user is None:
        verify_pin(body.pin, _DUMMY_HASH)
        log.info("login failed — user not found")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    now = _now()
    if not user.is_active:
        verify_pin(body.pin, user.pin_hash)
        log.info("login failed — inactive profile", user_id=str(user.id))
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    # An admin cleared this member's PIN and they have not chosen a new one yet (Batch
    # 66). There is nothing to verify, so this is not "invalid credentials" — telling
    # them that would send a member whose PIN was reset *at their own request* round the
    # forgot-PIN loop for a second time. A distinct code sends them to `/set-pin`.
    #
    # The dummy verify keeps the response time in the same band as a wrong PIN, so the
    # code is the only difference an observer sees. Which is a disclosure — it says this
    # display name exists and is mid-reset — and an unavoidable one: the member has to be
    # told what to do next, and they arrive holding nothing but their name. It is bounded
    # instead: `PIN_RESET_CLAIM_WINDOW` closes the state, and it only exists because an
    # admin deliberately opened it.
    if user.pin_hash is None:
        verify_pin(body.pin, _DUMMY_HASH)
        log.info("login refused — pin cleared, not yet set", user_id=str(user.id))
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=PIN_NOT_SET)

    if user.locked_until is not None and user.locked_until > now:
        verify_pin(body.pin, user.pin_hash)
        log.info("login failed — profile locked", user_id=str(user.id))
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="Too many failed attempts. Try again later.",
        )

    if not verify_pin(body.pin, user.pin_hash):
        # Batch 180. The source allowance is charged *before* the failure reaches the
        # account, and a failure it refuses never does: the 429 raises out of here with
        # nothing written. Batch 123 charged after the commit below, so a source past its
        # fifteen still locked every member it named.
        #
        # The read is rolled back first — it holds nothing to write — so this request is
        # not sitting on one pooled connection while the limiter's session waits for
        # another. Rolling back forgets the account, so it is read again once the charge
        # has landed, which is also the freshest count the update below can start from.
        await db.rollback()
        await charge_failure()
        await db.refresh(user)

        # A lockout that has expired gives the counter back, not one attempt.
        #
        # `failed_login_count` used to reset only on a *successful* login, so once it
        # reached MAX_FAILED_ATTEMPTS the expiry of `locked_until` bought exactly one
        # guess: a wrong answer took the count to six, which is still >= the maximum, and
        # re-locked for another window. Forever, at one attempt per fifteen minutes. That
        # is punishing to an attacker and fatal to a member who has simply forgotten four
        # digits — and until this batch the "forgot PIN" path notified nobody, so there
        # was no way back. (The success path below clears both fields itself.)
        #
        # The window is what bounds brute force, and it is unchanged: five attempts per
        # fifteen minutes is 20/hour whatever this line does. A lock still running here
        # was set by a request racing this one, and is left to run.
        if user.locked_until is not None and user.locked_until <= now:
            user.failed_login_count = 0
            user.locked_until = None
        user.failed_login_count += 1
        just_locked = False
        if user.failed_login_count >= MAX_FAILED_ATTEMPTS:
            just_locked = user.locked_until is None
            user.locked_until = now + LOCKOUT_DURATION
        await db.commit()
        log.info("login failed — wrong pin", user_id=str(user.id))
        # Batch 123. The lock is account-wide, so the member finds out by being unable to
        # sign in — on a Saturday, that is the round. Tell them it happened, and that it
        # was not them, so they can wait it out rather than reset a PIN that works.
        if just_locked:
            await _notify_lockout(db, user, now + LOCKOUT_DURATION)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    if user.failed_login_count or user.locked_until is not None:
        user.failed_login_count = 0
        user.locked_until = None
    await db.commit()
    await db.refresh(user)

    device_hint = request.headers.get("User-Agent", "")[:100]
    access, refresh = await _issue_token_pair(user, db, device_hint)

    log.info(
        "login successful",
        user_id=str(user.id),
        role=user.role.value,
    )
    return TokenResponse(
        access_token=access,
        refresh_token=refresh,
        player=_player_info(user),
    )


# ---------------------------------------------------------------------------
# Endpoint — public registration
# ---------------------------------------------------------------------------


class RegisterRequest(BaseModel):
    display_name: str
    pin: str = Field(pattern=r"^\d{4}$")
    #: The browser's IANA zone, so a member's first coupon already shows times where
    #: they are. Optional because a client that does not know its zone must still be
    #: able to register; Settings can change it afterwards either way.
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    invite_token: str | None = Field(default=None, min_length=1, max_length=64)


class RegisterResponse(TokenResponse):
    joined_league_slug: str | None = None


class SignupStatus(BaseModel):
    open: bool


@router.get("/signup-status", response_model=SignupStatus)
async def signup_status(response: Response) -> SignupStatus:
    """Expose only the public registration switch, without the authenticated config."""
    response.headers["Cache-Control"] = "no-store"
    return SignupStatus(open=settings.public_signup_enabled)


#: The bound on how fast one address may mint accounts. Named rather than inlined for
#: the same reason as `PICK_SUBMIT_LIMIT` (Batch 57) — a limit that only exists inside a
#: decorator string cannot be asserted, and this is the one control standing between a
#: public write endpoint and a scripted name-squatting run. Five an hour still lets a
#: household sign up together behind one NAT.
REGISTER_LIMIT = "5/hour"

#: The rules themselves moved to `src.display_name` in Batch 126, so the per-league
#: display-name override could reuse them rather than restate them. Nothing here
#: changed; these names remain because this module is where they have always been read
#: from, and existing profiles are untouched by any of it.
MIN_DISPLAY_NAME_LENGTH = display_name_rules.MIN_DISPLAY_NAME_LENGTH
MAX_DISPLAY_NAME_LENGTH = display_name_rules.MAX_DISPLAY_NAME_LENGTH
_DISPLAY_NAME_RE = display_name_rules.DISPLAY_NAME_RE
_normalise_display_name = display_name_rules.normalise_display_name


@router.post("/register", response_model=RegisterResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit(REGISTER_LIMIT)
async def register(
    request: Request,
    body: RegisterRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> RegisterResponse:
    """Create and sign in an account, optionally claiming an opaque league invite.

    Until this endpoint the product had no account-creation path at all — not in the UI
    and not in the API. Profiles were built by ``seeds.py`` on the server and PINs handed
    out of band, so sharing the app's URL sent a stranger to a sign-in form they could
    never satisfy. The owner's decision on 2026-08-22 was open self-serve signup.

    What that decision costs, stated plainly because it is now load-bearing:
    ``display_name`` is globally unique *and* is the login identifier, and there is no
    email or phone anywhere on ``Profile``. So the first person to claim a name owns it
    across every league, forever, and the only account recovery is
    ``pin/reset-request``, which pages a site admin. The three guards below are what
    stands in for the verification step this model does not have.

    Registration needs no audit row: ``profiles.created_at`` already records that an
    account was made and when, which is the same durable evidence an ``audit_log`` entry
    would carry. A dedicated ``ActionType`` is deliberately not added — ``ALTER TYPE ...
    ADD VALUE`` cannot be undone and production has no restore point (owner's 2026-07-30
    deferral), the same reasoning ``pin_reset_request`` records above.
    """
    if not settings.public_signup_enabled and body.invite_token is None:
        # The kill switch. A public write endpoint with no email verification needs a way
        # to be shut off that does not require a deploy, and this is it — set
        # PUBLIC_SIGNUP_ENABLED=false and existing members are wholly unaffected.
        log.info("registration refused — public signup disabled")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Sign-ups are closed right now. Ask a league admin for an invite.",
        )

    name = _normalise_display_name(body.display_name)

    if not (MIN_DISPLAY_NAME_LENGTH <= len(name) <= MAX_DISPLAY_NAME_LENGTH):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Display name must be {MIN_DISPLAY_NAME_LENGTH}-"
                f"{MAX_DISPLAY_NAME_LENGTH} characters."
            ),
        )
    if not _DISPLAY_NAME_RE.match(name):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Display name can use letters, numbers, spaces, and . _ ' - "
                "and must start with a letter or number."
            ),
        )
    if display_name_rules.is_reserved(name):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=display_name_rules.RESERVED_ERROR,
        )
    if is_weak_pin(body.pin):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=WEAK_PIN_REFUSED,
        )

    if body.timezone is not None:
        try:
            ZoneInfo(body.timezone)
        except (ZoneInfoNotFoundError, KeyError):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Invalid IANA timezone identifier",
            ) from None

    # Case-insensitive, where the database's constraint is not. Postgres would happily
    # hold "Dave" and "dave" side by side and login matches exactly, so both would work —
    # but on a leaderboard they are one person twice, which is precisely the impersonation
    # a public signup invites. Soft-deleted rows are *included*: `deleted_at` does not
    # release a name, and letting a stranger take the identity of a departed member would
    # be worse than making them pick another name.
    taken = await db.execute(
        select(Profile.id).where(func.lower(Profile.display_name) == name.lower())
    )
    if taken.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That display name is taken — try another.",
        )

    user = Profile(
        # Minted here rather than left to the column default, which SQLAlchemy applies at
        # flush. `_issue_token_pair` needs the id to sign a token *and* to write the
        # refresh row, so an id that only exists after a successful flush would make both
        # depend on flush ordering. Same reason that function mints its own `record_id`.
        id=uuid.uuid4(),
        display_name=name,
        pin_hash=hash_pin(body.pin),
        role=UserRole.player,
        timezone=body.timezone or "UTC",
        odds_format=OddsFormat.decimal,
        is_active=True,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        # `uq_profiles_display_name_lower` (migration 017) is the backstop for the check
        # above losing a race with a second registration for the same name. It is a
        # functional unique index on `lower(display_name)`, so it catches the *case-variant*
        # race too — "Dave" against "dave" — which the case-sensitive constraint it replaced
        # let through, defeating the whole point of comparing lowered above. Same answer
        # either way, so the loser is told to pick another name rather than shown a 500.
        await db.rollback()
        log.info("registration lost the uniqueness race", display_name=name)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That display name is taken — try another.",
        ) from None

    joined_league = None
    if body.invite_token is not None:
        joined_league = await stage_invite_claim(body.invite_token, user, db)

    device_hint = request.headers.get("User-Agent", "")[:100]
    access, refresh = await _issue_token_pair(user, db, device_hint)

    # Batch 302 (CR285-01): everything the answer and the logs need is read now. The notice
    # below rolls back on failure, and a rollback expires every object in the session, so a
    # read afterwards raised and answered 500 for a registration that had committed.
    user_id = str(user.id)
    response = RegisterResponse(
        access_token=access,
        refresh_token=refresh,
        player=_player_info(user),
        joined_league_slug=joined_league.slug if joined_league is not None else None,
    )

    if joined_league is not None:
        # The account, membership, spent invite and refresh token have committed together.
        # A failed push must not turn that completed registration into an HTTP failure.
        league_id = joined_league.id
        league_name = joined_league.name
        try:
            await notify_member_joined(db, user.display_name, league_name, league_id)
            await db.commit()
        except Exception:
            await db.rollback()
            log.warning("invite registration notification failed", league_id=str(league_id))

    log.info("registration successful", user_id=user_id)
    return response


@router.post("/refresh", response_model=AccessTokenResponse)
@limiter.limit("60/hour", key_func=refresh_token_key)
async def refresh(
    request: Request,
    body: RefreshRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AccessTokenResponse:
    payload = decode_refresh_token(body.refresh_token)
    jti = uuid.UUID(payload["jti"])
    user_id = uuid.UUID(payload["sub"])

    token_hash = hash_token(body.refresh_token)
    result = await db.execute(
        select(RefreshToken).where(
            RefreshToken.id == jti,
            RefreshToken.user_id == user_id,
            RefreshToken.token_hash == token_hash,
            RefreshToken.revoked_at.is_(None),
        )
    )
    token_record = result.scalar_one_or_none()
    if token_record is None:
        # Nothing live matched. Distinguish "never existed / already expired" from a
        # *replay* of a token this app issued and has since rotated away, because the
        # second is the signature of theft: rotation means a refresh token is used once,
        # so a second use is either the victim or the thief, and there is no way to tell
        # which. OAuth 2 Security BCP §4.13.2 says revoke the family; without lineage on
        # the rows, the family is every token this member holds.
        #
        # Both parties are logged out and have to sign in with the PIN — which the thief
        # does not have. Before this, the two simply raced and whoever refreshed second
        # was quietly signed out with nothing recorded anywhere.
        replayed = (
            await db.execute(
                select(RefreshToken).where(
                    RefreshToken.id == jti,
                    RefreshToken.user_id == user_id,
                    RefreshToken.token_hash == token_hash,
                    RefreshToken.revoked_at.is_not(None),
                )
            )
        ).scalar_one_or_none()
        if replayed is not None:
            revoked = await revoke_all_refresh_tokens(db, user_id)
            await db.commit()
            log.warning(
                "refresh token reuse detected — revoking every session for this member",
                user_id=str(user_id),
                jti=str(jti),
                sessions_revoked=revoked,
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )
    if token_record.expires_at < _now():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )

    token_record.revoked_at = _now()
    await db.commit()

    user_result = await db.execute(
        select(Profile).where(Profile.id == user_id, Profile.deleted_at.is_(None))
    )
    user = user_result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

    device_hint = token_record.device_hint
    access, new_refresh = await _issue_token_pair(user, db, device_hint)

    log.info("tokens refreshed", user_id=str(user_id))
    return AccessTokenResponse(access_token=access, refresh_token=new_refresh)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    body: LogoutRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    try:
        payload = decode_refresh_token(body.refresh_token)
        jti = uuid.UUID(payload["jti"])
        token_hash = hash_token(body.refresh_token)
        result = await db.execute(
            select(RefreshToken).where(
                RefreshToken.id == jti,
                RefreshToken.token_hash == token_hash,
                RefreshToken.revoked_at.is_(None),
            )
        )
        token_record = result.scalar_one_or_none()
        if token_record:
            token_record.revoked_at = _now()
            await db.commit()
            log.info("logout — token revoked", jti=str(jti))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Endpoints — me, pin change, pin reset
# ---------------------------------------------------------------------------


@router.get("/me", response_model=PlayerInfo)
async def me(user: CurrentUser) -> PlayerInfo:
    return _player_info(user)


class ProfileUpdateRequest(BaseModel):
    """Both fields are optional so a client can change one without resending the other.

    ``timezone`` was required until Batch 9 added ``odds_format`` alongside it;
    callers that still send only a timezone are unaffected.
    """

    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    odds_format: OddsFormat | None = None


@router.patch("/me", response_model=PlayerInfo)
async def update_profile(
    body: ProfileUpdateRequest,
    user: CurrentUser,
    db: AsyncSession = Depends(get_db),
) -> PlayerInfo:
    """Update the authenticated user's mutable profile fields."""
    values: dict[str, object] = {}
    if body.timezone is not None:
        try:
            ZoneInfo(body.timezone)
        except (ZoneInfoNotFoundError, KeyError):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Invalid IANA timezone identifier",
            )
        values["timezone"] = body.timezone
    if body.odds_format is not None:
        values["odds_format"] = body.odds_format

    if values:
        await db.execute(update(Profile).where(Profile.id == user.id).values(**values))
        await db.commit()

    # Built from `body` rather than through `_player_info`, because the bulk `update()`
    # above does not refresh the in-memory `user` — reading it back would report the
    # pre-update values. `avatar_url` is untouched here, so it comes off `user`.
    return PlayerInfo(
        id=str(user.id),
        display_name=user.display_name,
        role=user.role.value,
        timezone=body.timezone if body.timezone is not None else user.timezone,
        odds_format=(body.odds_format or user.odds_format).value,
        avatar_url=user.avatar_url,
        must_choose_longer_pin=must_choose_longer_pin(user),
    )


@router.put("/me/pin", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("3/hour", key_func=per_user_key)
async def change_pin(
    request: Request,
    body: ChangePinRequest,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Change the caller's PIN and end every session opened with the old one.

    A member changes their PIN when they think somebody else knows it. Writing the new
    hash and stopping there left every already-issued refresh token live for its full
    thirty days, renewing itself, so the session the member was trying to shut out
    outlived the credential it was opened with. Rotation that does not revoke is theatre.

    The caller's own session ends too — see
    :func:`~src.services.credentials.revoke_all_refresh_tokens`. The
    24-hour access token cannot be recalled (it is stateless by design), so the practical
    effect is that the old session keeps working until that token expires and is then
    refused at refresh. Shortening the access TTL is a separate decision; revoking what
    *can* be revoked is not.

    Lockout state is cleared with it. A member who mistyped their way into a lockout and
    then changed their PIN has proved they know the current one; leaving them locked out
    afterwards would be perverse.
    """
    if not verify_pin(body.current_pin, user.pin_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Current PIN is incorrect"
        )
    # Checked after the current PIN, so the endpoint cannot be used to probe the
    # blocklist, or the length this account needs, without already holding the account.
    refused = pin_refusal(user.role, body.new_pin)
    if refused is not None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=refused)
    user.pin_hash = hash_pin_for(user.role, body.new_pin)
    revoked = await revoke_all_refresh_tokens(db, user.id)
    user.failed_login_count = 0
    user.locked_until = None
    await db.commit()
    log.info("pin changed", user_id=str(user.id), sessions_revoked=revoked)


@router.post("/pin/reset-request")
async def pin_reset_request(
    request: Request,
    body: PinResetRequestBody,
    db: Annotated[AsyncSession, Depends(get_db)],
    # Batch 99, as above: `@limiter.limit("3/hour")` moved to Postgres. This one pages
    # every site admin, so a reset of its counter is a reset of the only thing standing
    # between one caller and an unbounded stream of push notifications.
    _limit: DurablePinResetRequestLimit = None,
) -> dict[str, str]:
    result = await db.execute(
        select(Profile).where(
            Profile.display_name == body.display_name,
            Profile.deleted_at.is_(None),
        )
    )
    user = result.scalar_one_or_none()

    if user is None:
        return _PIN_RESET_GENERIC

    # Until this batch the endpoint wrote one `log.info` and returned "an admin will be
    # notified" — which was not true. No row, no message, nothing an admin could act on;
    # the only trace was a Railway log line, and `railway logs` caps at 500. Since this
    # is the *only* account-recovery path a member has, the message being false meant a
    # forgotten PIN was a lost account.
    #
    # Two things now happen, because they answer different questions. The audit row is
    # the durable record — it survives, it is queryable, and it is where "who asked, and
    # when" lives. The push is what actually reaches a person; `audit_log` has no reader
    # anywhere in the app, so writing only there would have reproduced the same silence
    # in a new table.
    db.add(pin_reset_audit(user, user, STAGE_REQUESTED))
    await db.commit()

    reached = await _notify_site_admins(
        db,
        title="PIN reset requested",
        body=f"{user.display_name} cannot sign in and has asked for a PIN reset.",
        # Batch 56 sent the admin to their own settings page, because there was nowhere
        # else to send them: the notification was real and the action behind it did not
        # exist. Batch 66 built the screen, so the push now lands on the member.
        data={"url": f"/admin/players?player={user.id}", "player_id": str(user.id)},
        tag=f"pin-reset-{user.id}",
    )

    log.info(
        "pin reset requested — admins notified",
        user_id=str(user.id),
        admins_reached=reached,
    )
    return _PIN_RESET_GENERIC


_PIN_SET_REFUSED = "That reset is no longer available. Ask an admin to reset your PIN again."


@router.post("/pin/set", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("5/hour", key_func=login_key)
async def set_pin_after_reset(
    request: Request,
    body: PinSetRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Choose a PIN for an account an admin has cleared. The far end of the reset journey.

    Unauthenticated, because the member has nothing to authenticate with — that is the
    whole state. What bounds it is not a secret but the state itself: this succeeds only
    while ``pin_hash IS NULL``, which only an admin can cause, and only inside
    :data:`~src.services.credentials.PIN_RESET_CLAIM_WINDOW` of them causing it. Setting
    a PIN closes the window by making the condition false, so it is single-use without
    needing to be marked as used.

    It issues **no session**. Login stays the one place a token pair is minted, and the
    member signs in with the PIN they just chose — one extra round trip in exchange for
    not having an unauthenticated endpoint that hands out credentials.

    Every refusal is the same message and the same status, so the endpoint cannot be used
    to sort display names into "mid-reset" and "not". A caller who genuinely is mid-reset
    already learned that from ``/login``.

    Whoever sets it, the member's devices are pushed once it has committed (Batch 179):
    the member who chose it reads a receipt, and a member who did not is told while there
    is still something to do about it.
    """
    refusal = HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=_PIN_SET_REFUSED,
    )
    user = (
        await db.execute(
            select(Profile).where(
                Profile.display_name == body.display_name,
                Profile.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if user is None or not user.is_active or user.pin_hash is not None:
        raise refusal
    if not await pin_reset_is_claimable(db, user, _now()):
        log.info("pin set refused — reset window closed", user_id=str(user.id))
        raise refusal
    # After the window check, so neither the blocklist nor the length this account needs can
    # be probed by anyone who is not already inside a live reset — the ordering `change_pin`
    # uses for the same reason.
    refused = pin_refusal(user.role, body.pin)
    if refused is not None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=refused)

    user.pin_hash = hash_pin_for(user.role, body.pin)
    user.failed_login_count = 0
    user.locked_until = None
    user.updated_at = _now()
    # Belt and braces: the reset already revoked everything, but a token minted between
    # the two would otherwise survive a credential it never saw.
    revoked = await revoke_all_refresh_tokens(db, user.id)
    db.add(pin_reset_audit(user, user, STAGE_SET))
    await db.commit()
    log.info("pin set after reset", user_id=str(user.id), sessions_revoked=revoked)
    await notify_pin_set(db, user)


# ---------------------------------------------------------------------------
# Endpoints — profile picture (Batch 42)
# ---------------------------------------------------------------------------


async def _read_capped(request: Request, cap: int) -> bytes:
    """The request body, refused as soon as it passes ``cap`` rather than after.

    Streamed rather than ``await request.body()`` so an oversized upload is rejected
    while it arrives instead of being buffered whole first — the cap is there to bound
    what the process holds, and reading everything before checking would defeat it.
    """
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > cap:
            raise HTTPException(
                # `HTTP_413_CONTENT_TOO_LARGE` since Batch 61 raised starlette to 1.6.0.
                # The reverse of this used to be the trap: on the old starlette==0.37.2
                # pins only `HTTP_413_CONTENT_TOO_LARGE` existed, so following the
                # dev venv's deprecation warning turned a local warning into an
                # AttributeError in CI and production. Both names resolve on 1.6.0 and the
                # old one now raises StarletteDeprecationWarning, so the rename could only
                # land *with* the upgrade — never before it.
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"Avatar must be under {cap // 1024} KB",
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/me/avatar", response_model=PlayerInfo)
@limiter.limit("6/hour", key_func=per_user_key)
async def upload_avatar(
    request: Request,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
    storage: Annotated[AvatarStorage, Depends(avatar_storage)],
) -> PlayerInfo:
    """Replace the caller's profile picture.

    Answers 503 wherever ``AVATAR_STORAGE`` is unset, which is every environment until a
    bucket is provisioned (``docs/runbooks/avatar-storage.md``). Failing closed there is
    the point rather than an omission, and ``GET /api/v1/config`` says which it is so the
    web app does not offer a control that cannot work.

    The image is the **raw request body**, typed by ``Content-Type`` — not a multipart
    form. One file needs no envelope, multipart would add ``python-multipart`` as a
    dependency for nothing, and this way the declared type arrives on the header the
    validation already has to read. ``fetch(url, {method: 'POST', body: file})`` sends
    exactly this shape.

    Five gates, cheapest first: a content-type allowlist, a configured backend (Batch 292),
    a size cap enforced as the body arrives, a magic-byte check that the bytes begin as the
    type they claim, and then :func:`reencode_avatar`, which is the only one that inspects
    the payload rather than the header. What reaches storage is a WebP this process wrote
    from decoded pixels — never the bytes that were uploaded.

    The backend check sits before the body is read. With no backend there is nowhere to
    put a picture, so there is no reason to read, sniff or decode a caller's bytes only to
    answer 503 afterwards; the answer is the same and the parsers are never reached.
    """
    declared = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if declared not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Avatar must be one of: {', '.join(sorted(ALLOWED_IMAGE_TYPES))}",
        )

    if not storage.enabled:
        log.info("avatar upload refused — no storage backend", user_id=str(user.id))
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Profile pictures are not enabled yet",
        )

    data = await _read_capped(request, settings.avatar_max_bytes)
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Avatar is empty")

    sniffed = sniff_image_type(data)
    if sniffed is None or sniffed != declared:
        # A declared content-type is a claim; the leading bytes are evidence, and a
        # mismatch between them is the shape of someone trying it on.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Avatar content does not match its declared type",
        )

    try:
        stored = reencode_avatar(data)
    except AvatarRejected:
        # The header said one thing and the payload was another, or was not decodable at
        # all. Same 400 as a magic-byte mismatch: from a member's side it is one message
        # about one file, and the difference is only interesting in the log.
        log.info("avatar rejected by the re-encoder", user_id=str(user.id), declared=declared)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="That file could not be read as an image",
        ) from None

    try:
        url = await storage.put(player_id=str(user.id), data=stored, media_type=declared)
    except AvatarStorageUnavailable:
        log.info("avatar upload refused — no storage backend", user_id=str(user.id))
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Profile pictures are not enabled yet",
        ) from None
    except AvatarStorageError:
        # A configured backend that would not take it — the member can try again, and
        # `storage.put` has already logged what the store said.
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not store that picture — try again",
        ) from None

    user.avatar_url = url
    await db.commit()
    log.info("avatar set", user_id=str(user.id))
    return _player_info(user)


@router.delete("/me/avatar", response_model=PlayerInfo)
async def clear_avatar(
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
    storage: Annotated[AvatarStorage, Depends(avatar_storage)],
) -> PlayerInfo:
    """Remove the caller's own profile picture.

    Works whether or not a backend is configured: clearing is a null on a column, and
    ``UnconfiguredAvatarStorage.delete`` is a no-op. A member must always be able to take
    their own picture down, including in the window where uploading is disabled.
    """
    await storage.delete(player_id=str(user.id))
    user.avatar_url = None
    await db.commit()
    log.info("avatar cleared", user_id=str(user.id))
    return _player_info(user)


@router.delete("/players/{player_id}/avatar", status_code=status.HTTP_204_NO_CONTENT)
async def remove_player_avatar(
    player_id: uuid.UUID,
    admin: AdminUser,
    db: Annotated[AsyncSession, Depends(get_db)],
    storage: Annotated[AvatarStorage, Depends(avatar_storage)],
) -> None:
    """Take down another member's picture — moderation, not self-service.

    A **site** admin rather than a league admin, deliberately. An avatar is a profile
    field, not a membership one: it follows the member into every league they play in, so
    removing it reaches beyond any one league's admin remit. A league admin who wants a
    picture gone asks a site admin, which is the same escalation the product already uses
    for a PIN reset.

    Idempotent — clearing a member who has no picture is a success, so a moderator acting
    on a stale report is not told they failed.
    """
    result = await db.execute(
        select(Profile).where(Profile.id == player_id, Profile.deleted_at.is_(None))
    )
    target = result.scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Player not found")

    had_picture = target.avatar_url is not None
    await storage.delete(player_id=str(target.id))
    target.avatar_url = None
    db.add(
        AuditLog(
            actor_id=admin.id,
            actor_type=ActorType.admin,
            action_type=ActionType.avatar_removed,
            target_table="profiles",
            target_id=target.id,
            changes={"scope": "site", "had_picture": had_picture},
        )
    )
    await db.commit()
    log.info("avatar removed by admin", user_id=str(target.id), admin_id=str(admin.id))
