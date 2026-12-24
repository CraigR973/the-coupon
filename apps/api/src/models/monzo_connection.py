"""The one Monzo connection the payments service reads league payments through. Batch 208.

ADR 0009 option B. The owner connects once, in a browser and then in the Monzo app, and the
payments service keeps the result here: the tokens, encrypted with a key only that service
holds (``MONZO_TOKEN_ENCRYPTION_KEY``), and what it needs to keep reading unattended.

The API reads the *health* columns of this row for the organiser's payments screen. Its one
write is a connect token's hash (Batch 293): a site admin starts every connect from the
Payments screen, and the payments service accepts a connect only with that token. The API
never holds the key, so the two token columns are opaque to it, and to anyone else who can
read the database.

There is at most one row (``singleton``): one owner, one bank login, one live token, since
Monzo invalidates a client's previous token whenever a new one is issued.
"""

import hashlib
import uuid
from datetime import datetime, timedelta
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, UUIDPrimaryKeyMixin

#: How long Monzo honours the owner's approval in its app (Batch 214). After it, the token
#: still refreshes but every read is refused until the owner connects again.
APPROVAL_LASTS = timedelta(days=90)

#: How long a connect token minted on the Payments screen stays usable (Batch 293).
CONNECT_TOKEN_LASTS = timedelta(minutes=10)


def connect_token_hash(token: str) -> str:
    """What the row keeps of a connect token while it waits in ``oauth_state_hash``.

    Hashed under its own label, so a connect token can never pass as an OAuth ``state`` at
    the callback, nor a ``state`` as a connect token at the start.
    """
    return hashlib.sha256(f"connect-token:{token}".encode()).hexdigest()


class MonzoLinkStatus(StrEnum):
    """Where the connection is. Only ``connected`` reads anything.

    ``not_connected`` — nobody has finished connecting (a connect may be half-way through).
    ``awaiting_approval`` — the browser half is done; Monzo will not release account data
    until the owner also approves in the Monzo app. ``connected`` — reading.
    ``needs_reconnect`` — Monzo refused the refresh token, so only a fresh connect helps.
    """

    not_connected = "not_connected"
    awaiting_approval = "awaiting_approval"
    connected = "connected"
    needs_reconnect = "needs_reconnect"


class MonzoConnection(Base):
    __tablename__ = "monzo_connections"
    __table_args__ = (
        CheckConstraint("singleton", name="ck_monzo_connections_singleton"),
        CheckConstraint(
            "status IN ('not_connected', 'awaiting_approval', 'connected', 'needs_reconnect')",
            name="ck_monzo_connections_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    #: Always true, and unique: the database's own guarantee that there is one row.
    singleton: Mapped[bool] = mapped_column(
        Boolean, nullable=False, unique=True, server_default=text("true"), default=True
    )
    status: Mapped[MonzoLinkStatus] = mapped_column(
        Enum(
            MonzoLinkStatus,
            name="monzo_link_status",
            native_enum=False,
            create_constraint=False,
            length=30,
            values_callable=lambda kinds: [kind.value for kind in kinds],
        ),
        nullable=False,
        default=MonzoLinkStatus.not_connected,
    )
    #: The Monzo user whose account this reads: the owner's, set by the first connect and
    #: never replaced. A connect by any other Monzo user is refused in every state, a lapsed
    #: or refused link included (Batch 293).
    monzo_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    #: Fernet tokens, never the bearer tokens themselves.
    access_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    refresh_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    access_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False), nullable=True
    )
    #: Payments made before this instant are never counted automatically: the owner records
    #: them as opening balances (ADR 0009 launch step 8). Set by the first connect and kept
    #: through every reconnect by the same Monzo user.
    counting_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    #: The start of the last complete catch-up read. The next one reads from an hour before
    #: it, so a transaction Monzo lists late is still seen.
    read_through: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    webhook_registered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False), nullable=True
    )
    #: When the owner last approved the connection in the Monzo app: the first read that
    #: Monzo answered after a connect (Batch 214). The approval lapses ``APPROVAL_LASTS``
    #: later.
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    #: A half-finished connect, and when it stops being accepted. Either a connect token the
    #: API minted for a site admin (:func:`connect_token_hash`), until the payments service
    #: trades it for an OAuth ``state``; or the SHA-256 of that ``state``, until the callback
    #: uses it. One pending connect at a time, and only a site admin can start one.
    oauth_state_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    oauth_state_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False), nullable=True
    )
    #: Link health for the organiser's screen. ``last_error`` is a short code, never a
    #: response body.
    last_success_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), server_default=func.now(), nullable=False
    )


class MonzoPot(Base, UUIDPrimaryKeyMixin):
    """A pot a league's payment link files money into, as its link payments name it.

    Batch 214. The payments service learns these from the league's own link payments, and
    counts a top-up from the connected account into one of them as the owner's payment.
    One league per pot, so a top-up can never be counted towards two. A pot may be known
    by more than one identifier (its pot id and its pot account, say); each is a row.
    """

    __tablename__ = "monzo_pots"
    __table_args__ = (
        UniqueConstraint("pot_ref", name="uq_monzo_pots_pot_ref"),
        Index("ix_monzo_pots_league", "league_id"),
    )

    league_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leagues.id"), nullable=False
    )
    pot_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    #: A top-up made before this is never counted: the owner recorded it by hand.
    learned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), server_default=func.now(), nullable=False
    )
    #: The first top-up into this pot that was recognised. Until any pot has one, the
    #: service logs the shape of the pot moves it cannot place.
    first_top_up_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False), nullable=True
    )
