"""A Fantasy reserve: slot 7, and the starter it came in for. Batch 283.

Revision ID: 033
Revises: 032
Create Date: 2026-12-23

Additive. Slot 7 is a member's reserve, so ``fantasy_picks`` and ``two_game_operations``
accept slots 1-7; ``fantasy_picks.covers_slot`` names the void starter a reserve came in
for, and only a reserve may carry it. The slot key becomes DEFERRABLE (still checked at
once unless a transaction defers it) so a swap of the reserve with a starter can exchange
the two rows' slots in one transaction while each pick keeps its id. No row changes.

The downgrade restores 032's shape and refuses while any reserve exists, so it can never
drop a member's pick.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "033"
down_revision: str | None = "032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = (
    "ALTER TABLE fantasy_picks DROP CONSTRAINT ck_fantasy_pick_slot",
    "ALTER TABLE fantasy_picks ADD CONSTRAINT ck_fantasy_pick_slot CHECK (slot BETWEEN 1 AND 7)",
    "ALTER TABLE fantasy_picks ADD COLUMN covers_slot INTEGER",
    "ALTER TABLE fantasy_picks ADD CONSTRAINT ck_fantasy_pick_covers CHECK "
    "(covers_slot IS NULL OR (slot = 7 AND covers_slot BETWEEN 1 AND 6))",
    "ALTER TABLE fantasy_picks DROP CONSTRAINT uq_fantasy_pick_slot",
    "ALTER TABLE fantasy_picks ADD CONSTRAINT uq_fantasy_pick_slot "
    "UNIQUE (week_id, player_id, slot) DEFERRABLE INITIALLY IMMEDIATE",
    "ALTER TABLE two_game_operations DROP CONSTRAINT ck_two_game_operations_slot",
    "ALTER TABLE two_game_operations ADD CONSTRAINT ck_two_game_operations_slot CHECK "
    "((game_kind = 'group' AND slot = 0) OR (game_kind = 'fantasy' AND slot BETWEEN 1 AND 7))",
)

DOWNGRADE = (
    """
    DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM fantasy_picks WHERE slot = 7)
           OR EXISTS (
               SELECT 1 FROM two_game_operations WHERE game_kind = 'fantasy' AND slot = 7
           ) THEN
            RAISE EXCEPTION 'undo-033 refused: a Fantasy reserve exists';
        END IF;
    END
    $$
    """,
    "ALTER TABLE two_game_operations DROP CONSTRAINT ck_two_game_operations_slot",
    "ALTER TABLE two_game_operations ADD CONSTRAINT ck_two_game_operations_slot CHECK "
    "((game_kind = 'group' AND slot = 0) OR (game_kind = 'fantasy' AND slot BETWEEN 1 AND 6))",
    "ALTER TABLE fantasy_picks DROP CONSTRAINT uq_fantasy_pick_slot",
    "ALTER TABLE fantasy_picks ADD CONSTRAINT uq_fantasy_pick_slot UNIQUE (week_id, player_id, slot)",
    "ALTER TABLE fantasy_picks DROP CONSTRAINT ck_fantasy_pick_covers",
    "ALTER TABLE fantasy_picks DROP COLUMN covers_slot",
    "ALTER TABLE fantasy_picks DROP CONSTRAINT ck_fantasy_pick_slot",
    "ALTER TABLE fantasy_picks ADD CONSTRAINT ck_fantasy_pick_slot CHECK (slot BETWEEN 1 AND 6)",
)


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
