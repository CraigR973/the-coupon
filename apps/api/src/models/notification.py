import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, UUIDPrimaryKeyMixin


class ActorType(StrEnum):
    admin = "admin"
    player = "player"
    system = "system"


class ActionType(StrEnum):
    backup_failed = "backup_failed"
    backup_downloaded = "backup_downloaded"
    # Batch 101. The durable half of the football-data trigger — see `services/football_health.py`.
    # Also what the alert cooldown reads, so a ten-minute job cannot push every ten
    # minutes and a redeploy cannot restart the noise.
    football_provider_degraded = "football_provider_degraded"
    player_pin_reset = "player_pin_reset"
    # Batch 93. One row per member told that Batch 74 changed their sign-in name. All three
    # had been told by the time Batch 318 removed the notice; the rows stay as its record.
    display_name_changed = "display_name_changed"
    # League lifecycle (audit-logged by the leagues routers).
    league_created = "league_created"
    league_updated = "league_updated"
    league_deleted = "league_deleted"
    league_privacy_changed = "league_privacy_changed"
    league_join_code_rotated = "league_join_code_rotated"
    league_invite_created = "league_invite_created"
    league_invite_revoked = "league_invite_revoked"
    league_member_pin_reset = "league_member_pin_reset"
    # Membership lifecycle.
    member_joined = "member_joined"
    member_left = "member_left"
    member_removed = "member_removed"
    member_promoted = "member_promoted"
    member_demoted = "member_demoted"
    # Join-request lifecycle.
    join_request_created = "join_request_created"
    join_request_approved = "join_request_approved"
    join_request_rejected = "join_request_rejected"
    # Batch 301 (migration 035). A person moving a league's money, against the league.
    # ``balance_adjusted`` is also the row for a top-up moved to its member: the total never
    # changes, only two balances do.
    cash_payment_recorded = "cash_payment_recorded"
    cash_paid_out = "cash_paid_out"
    balance_adjusted = "balance_adjusted"
    payment_matched = "payment_matched"
    fixtures_refreshed = "fixtures_refreshed"
    # The site admin's own console, which until then left only a log line that the next
    # deployment threw away.
    account_unlocked = "account_unlocked"
    avatar_removed = "avatar_removed"
    season_calendar_changed = "season_calendar_changed"
    job_run_by_hand = "job_run_by_hand"
    monzo_connect_started = "monzo_connect_started"


class PushSubscription(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "push_subscriptions"
    __table_args__ = (Index("ix_push_subscriptions_user_id", "user_id"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    subscription: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    device_hint: Mapped[str | None] = mapped_column(String(100), nullable=True)
    failed_send_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)


class NotificationPreferences(Base):
    __tablename__ = "notification_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("profiles.id", ondelete="CASCADE"),
        primary_key=True,
    )
    global_mute: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    mute_pick_activity: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    mute_round_updates: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    mute_results: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    #: Batch 213. The two site-admin categories, and the member's own payments.
    mute_payment_queue: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    mute_monzo_link: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    mute_payments: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    quiet_hours_start: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False), nullable=True
    )
    quiet_hours_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=False), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default="now()"
    )


class MemberNotification(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "member_notifications"
    __table_args__ = (
        Index("ix_member_notifications_user_created", "user_id", "created_at"),
        Index("ix_member_notifications_created", "created_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    #: Batch 296 (migration 034): empty for a site-wide alarm's copy to a site admin.
    league_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leagues.id", ondelete="CASCADE"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default="now()"
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)


class NotificationSend(Base, UUIDPrimaryKeyMixin):
    """A notice that has gone out, once. Batch 213.

    ``(kind, subject)`` is unique: the subject is a ledger entry's id for the payment
    notices, or the outage a Monzo-link notice is about. A scheduler run claims the pair
    before it sends, so two runs overlapping a redeploy cannot both send it.
    """

    __tablename__ = "notification_sends"
    __table_args__ = (
        UniqueConstraint("kind", "subject", name="uq_notification_sends_kind_subject"),
    )

    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    subject: Mapped[str] = mapped_column(String(64), nullable=False)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default="now()"
    )


class AuditLog(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "audit_log"
    __table_args__ = (
        Index("ix_audit_log_actor_id", "actor_id"),
        Index("ix_audit_log_timestamp", "timestamp"),
        Index("ix_audit_log_action_type", "action_type"),
    )

    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    actor_type: Mapped[ActorType] = mapped_column(
        Enum(ActorType, name="actor_type", create_type=False),
        nullable=False,
    )
    action_type: Mapped[ActionType] = mapped_column(
        Enum(ActionType, name="action_type", create_type=False),
        nullable=False,
    )
    target_table: Mapped[str] = mapped_column(String(50), nullable=False)
    target_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    changes: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), server_default="now()", nullable=False
    )
