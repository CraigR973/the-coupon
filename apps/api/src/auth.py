"""JWT creation/verification, bcrypt helpers, and FastAPI auth dependencies."""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import bcrypt
import jwt
import structlog
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.database import get_db
from src.models.profile import Profile, UserRole

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

_bearer = HTTPBearer(auto_error=True)

ACCESS_TTL = timedelta(hours=24)
REFRESH_TTL = timedelta(days=30)
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_DURATION = timedelta(minutes=15)

#: Four-digit PINs common enough that permitting them shrinks the keyspace to nothing.
#:
#: Published analyses of leaked four-digit PINs put roughly a quarter of all human choices
#: in about twenty values — `1234` alone is close to a tenth. Against that distribution a
#: nominal 10,000-value space behaves like a few dozen, and the durable five-attempt
#: lockout is doing all the work.
#:
#: Kept deliberately short. A long blocklist starts refusing PINs people chose for real
#: reasons and pushes them toward writing it down, which is a worse outcome than a weak
#: PIN behind a lockout. This is the head of the distribution and nothing else: the
#: obvious repeats, the obvious runs, and the handful of famous ones.
WEAK_PINS = frozenset(
    {
        "0000",
        "1111",
        "2222",
        "3333",
        "4444",
        "5555",
        "6666",
        "7777",
        "8888",
        "9999",
        "1234",
        "2345",
        "3456",
        "4567",
        "5678",
        "6789",
        "0123",
        "4321",
        "5432",
        "6543",
        "7654",
        "8765",
        "9876",
        "3210",
        "1212",
        "2121",
        "1122",
        "1313",
        "1010",
        "2020",
        "6969",
        "1004",
        "2000",
        "2001",
    }
)


def is_weak_pin(pin: str) -> bool:
    """True when a PIN is common enough that it is effectively no PIN at all.

    Four digits are judged by :data:`WEAK_PINS` alone. A longer PIN (Batch 303) is refused
    for its shape, because the same short list at six to twelve digits would be endless: one
    digit or a short block repeated (``111111``, ``121212``, ``123123``), or a straight run,
    each digit once or doubled up (``123456``, ``890123``, ``112233``). ``lib/pin.ts`` keeps
    the same rule so the web can say so before an attempt is spent.
    """
    if len(pin) == 4:
        return pin in WEAK_PINS
    size = len(pin)
    for block in range(1, size // 2 + 1):
        if pin[block:] == pin[:-block]:
            return True
        heads = pin[::block]
        if "".join(digit * block for digit in heads) == pin and _is_straight_run(heads):
            return True
    return False


def _is_straight_run(digits: str) -> bool:
    """Every step up by one, or every step down by one, with 9 and 0 next to each other."""
    steps = {(int(after) - int(before)) % 10 for before, after in zip(digits, digits[1:])}
    return steps in ({1}, {9})


# ---------------------------------------------------------------------------
# How long a PIN is, by role (Batch 303)
# ---------------------------------------------------------------------------

#: The site admin's account records money and resets other people's PINs, so its PIN is
#: longer than a member's (owner, 24 and 29 Dec 2026). League admins are members here.
SITE_ADMIN_PIN_MIN = 6
SITE_ADMIN_PIN_MAX = 12

SITE_ADMIN_PIN_REFUSED = "This account's PIN needs 6 to 12 digits."
MEMBER_PIN_REFUSED = "Choose a 4-digit PIN."
WEAK_PIN_REFUSED = "That PIN is too common — choose one that is not a run or a repeat."

#: How a stored hash says "this PIN met the site admin's rule when it was set".
#:
#: ``2a`` and ``2b`` name the same algorithm, and this library verifies both identically.
#: Every PIN has always been hashed as ``2b``, so ``2a`` is free to carry one fact beside the
#: credential it describes: no column to add, and nothing that can drift from the hash,
#: because replacing the hash replaces the fact. The cost is deliberately the same one. A
#: different cost would make this account's sign-in take a different time from everybody
#: else's, which would tell a stranger which account it is.
_PIN_ROUNDS = 12
_LONG_PIN_PREFIX = "2a"
_LONG_PIN_MARKER = f"${_LONG_PIN_PREFIX}${_PIN_ROUNDS}$"


def pin_refusal(role: UserRole, pin: str) -> str | None:
    """Why ``pin`` may not be set on an account with this role, or ``None`` when it may."""
    if role == UserRole.admin:
        if not _is_site_admin_length(pin):
            return SITE_ADMIN_PIN_REFUSED
    elif len(pin) != 4 or not pin.isdecimal():
        return MEMBER_PIN_REFUSED
    return WEAK_PIN_REFUSED if is_weak_pin(pin) else None


def _is_site_admin_length(pin: str) -> bool:
    return (
        pin.isascii() and pin.isdecimal() and SITE_ADMIN_PIN_MIN <= len(pin) <= SITE_ADMIN_PIN_MAX
    )


# ---------------------------------------------------------------------------
# Bcrypt helpers
# ---------------------------------------------------------------------------


def hash_pin(pin: str) -> str:
    return bcrypt.hashpw(pin.encode(), bcrypt.gensalt(_PIN_ROUNDS)).decode()


def hash_pin_for(role: UserRole, pin: str) -> str:
    """Hash a PIN being set on an account, marking a site admin's that meets the longer rule.

    The mark is earned by the PIN, not by the role: a short PIN on a site admin's account
    (the bootstrap seed writes one) is hashed like anybody's, and the account is then asked
    for a longer one.
    """
    if role == UserRole.admin and _is_site_admin_length(pin):
        salt = bcrypt.gensalt(_PIN_ROUNDS, prefix=_LONG_PIN_PREFIX.encode())
        return bcrypt.hashpw(pin.encode(), salt).decode()
    return hash_pin(pin)


def must_choose_longer_pin(user: Profile) -> bool:
    """True for a site admin whose stored PIN is not known to meet the longer rule.

    The one place this is decided. It fails closed: no hash, or any hash without the marker,
    counts as short. Always false for everybody else.
    """
    if user.role != UserRole.admin:
        return False
    return user.pin_hash is None or not user.pin_hash.startswith(_LONG_PIN_MARKER)


def refuse_short_site_admin_pin(user: Profile) -> None:
    """Turn a site admin away from anything the role allows until their PIN is long enough."""
    if must_choose_longer_pin(user):
        log.info("site admin refused — longer PIN not chosen yet", user_id=str(user.id))
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=SITE_ADMIN_PIN_REFUSED)


def verify_pin(pin: str, hashed: str | None) -> bool:
    """True when ``pin`` matches the stored hash.

    ``hashed`` is ``None`` for a member mid-reset (Batch 66), and that verifies
    **nothing** — an absent credential is not a blank one. Handled here as well as at
    the call site so a path that forgets to check cannot fall through to bcrypt with a
    ``None``; the login route still checks first, because "your PIN was cleared" and
    "your PIN is wrong" are different things to tell a member.
    """
    if hashed is None:
        return False
    return bcrypt.checkpw(pin.encode(), hashed.encode())


# ---------------------------------------------------------------------------
# Token helpers
# ---------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def create_access_token(user_id: uuid.UUID, role: UserRole) -> str:
    payload = {
        "sub": str(user_id),
        "role": role.value,
        "exp": _now() + ACCESS_TTL,
        "iat": _now(),
    }
    return jwt.encode(payload, settings.jwt_access_secret, algorithm="HS256")


def create_refresh_token(user_id: uuid.UUID, token_record_id: uuid.UUID) -> str:
    payload = {
        "sub": str(user_id),
        "jti": str(token_record_id),
        "exp": _now() + REFRESH_TTL,
        "iat": _now(),
    }
    return jwt.encode(payload, settings.jwt_refresh_secret, algorithm="HS256")


def hash_token(raw_token: str) -> str:
    """SHA-256 hex digest of a raw token string — stored in refresh_tokens.token_hash."""
    return hashlib.sha256(raw_token.encode()).hexdigest()


def generate_opaque_token() -> str:
    """32-byte URL-safe random token (used as the raw refresh token)."""
    return secrets.token_urlsafe(32)


_JOIN_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no I, O, 0, 1


def generate_join_code() -> str:
    """6-character human-typable league join code (unambiguous alphabet)."""
    return "".join(secrets.choice(_JOIN_CODE_ALPHABET) for _ in range(6))


def decode_access_token(token: str) -> dict[str, Any]:
    try:
        return jwt.decode(token, settings.jwt_access_secret, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")


def decode_refresh_token(token: str) -> dict[str, Any]:
    try:
        return jwt.decode(token, settings.jwt_refresh_secret, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token expired"
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )


# ---------------------------------------------------------------------------
# FastAPI dependencies
# ---------------------------------------------------------------------------


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(_bearer)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Profile:
    token = credentials.credentials

    try:
        payload: dict[str, Any] = jwt.decode(
            token, settings.jwt_access_secret, algorithms=["HS256"]
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")

    user_id = uuid.UUID(payload["sub"])
    result = await db.execute(
        select(Profile).where(
            Profile.id == user_id,
            Profile.deleted_at.is_(None),
            Profile.is_active.is_(True),
        )
    )
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    return user


async def require_admin(
    user: Annotated[Profile, Depends(get_current_user)],
) -> Profile:
    if user.role != UserRole.admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    refuse_short_site_admin_pin(user)
    return user


CurrentUser = Annotated[Profile, Depends(get_current_user)]
AdminUser = Annotated[Profile, Depends(require_admin)]
