"""Names for the money and admin actions that left no record. Batch 301.

Revision ID: 035
Revises: 034
Create Date: 2026-12-31

SP286-06. ``action_type`` gains ten values, one for each thing a person could do to a
league's money or from the site console that wrote no ``audit_log`` row: cash recorded, cash
paid out, a balance adjusted, a payment matched, a league's fixtures refreshed, an account
unlocked, a picture taken down, the season's dates changed, a job run by hand and a Monzo
connect started. No table, column or row changes.

``ALTER TYPE ... ADD VALUE`` inside a transaction is permitted from PostgreSQL 12 provided
the value is not *used* in the same one; this only defines them, as 019 and 020 did.

The downgrade rebuilds the type without them, because PostgreSQL has no ``DROP VALUE``. A
row that holds one becomes ``league_updated``, the value the app stored such actions under
before, and keeps what it recorded in ``changes``. The name it had goes in there too, under
``recorded_as``, so nothing is lost.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "035"
down_revision: str | None = "034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_VALUES = (
    "cash_payment_recorded",
    "cash_paid_out",
    "balance_adjusted",
    "payment_matched",
    "fixtures_refreshed",
    "account_unlocked",
    "avatar_removed",
    "season_calendar_changed",
    "job_run_by_hand",
    "monzo_connect_started",
)

#: The type exactly as 034 left it, in its own order.
VALUES_034 = (
    "backup_failed",
    "backup_downloaded",
    "player_pin_reset",
    "league_created",
    "league_updated",
    "league_deleted",
    "league_privacy_changed",
    "league_join_code_rotated",
    "league_invite_created",
    "league_invite_revoked",
    "league_member_pin_reset",
    "member_joined",
    "member_left",
    "member_removed",
    "member_promoted",
    "member_demoted",
    "join_request_created",
    "join_request_approved",
    "join_request_rejected",
    "football_provider_degraded",
    "display_name_changed",
)


def upgrade() -> None:
    for value in NEW_VALUES:
        op.execute(f"ALTER TYPE action_type ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    new = ", ".join(f"'{value}'" for value in NEW_VALUES)
    old = ", ".join(f"'{value}'" for value in VALUES_034)
    op.execute(f"""
        UPDATE audit_log
        SET changes = coalesce(changes, '{{}}'::jsonb)
            || jsonb_build_object('recorded_as', action_type::text)
        WHERE action_type::text IN ({new})
    """)
    op.execute("ALTER TYPE action_type RENAME TO action_type_old")
    op.execute(f"CREATE TYPE action_type AS ENUM ({old})")
    op.execute(f"""
        ALTER TABLE audit_log
            ALTER COLUMN action_type TYPE action_type
            USING (
                CASE WHEN action_type::text IN ({new}) THEN 'league_updated'
                    ELSE action_type::text
                END
            )::action_type
    """)
    op.execute("DROP TYPE action_type_old")
