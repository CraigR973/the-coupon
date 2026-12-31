"""Two narrower database logins: the payments service's own, and a read-only one. Batch 211.

Revision ID: 036
Revises: 035
Create Date: 2026-12-31

The payments service signed in with the API's login, which owns every table. This revision
writes down what each narrower login may touch, as two roles nobody can sign in as:

* ``coupon_payments`` — what the payments service's own code reads and writes, no more;
* ``coupon_readonly`` — every table, for checks by hand, less the columns that hold a secret.

The owner makes the logins themselves, with passwords this repository never sees, as members
of these roles (``docs/runbooks/database-logins.md``). Until then nothing changes: the roles
have no members, and the API's login keeps every right it has.

Every table in production has row-level security forced on, so a grant alone reads nothing.
Each grant therefore comes with a policy, for its own role only. No table, column or row
changes, and no existing policy or grant is touched.

Roles belong to the whole server, not to one database, so the downgrade takes back what this
revision gave them here and leaves the two empty roles behind.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "036"
down_revision: str | None = "035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PAYMENTS = "coupon_payments"
READONLY = "coupon_readonly"

#: What the payments service may do, table by table: the privilege, and the rows it covers.
#: ``tests/test_payments_login.py`` runs the service through a login that has only this.
PAYMENTS_ACCESS: tuple[tuple[str, str, str, str], ...] = (
    # Its boot check, that the database is at the revision it was built for.
    ("alembic_version", "SELECT", "SELECT", "USING (true)"),
    # Which league a payment link belongs to. Not its join code, name or members' rules.
    ("leagues", "SELECT", "SELECT (id, monzo_link_id, deleted_at)", "USING (true)"),
    ("league_memberships", "SELECT", "SELECT (id, league_id, player_id)", "USING (true)"),
    (
        "payer_mappings",
        "SELECT",
        "SELECT (league_id, player_id, monzo_user_id, normalised_name)",
        "USING (true)",
    ),
    # A league's earlier payment links, which only the audit log remembers (Batch 300).
    (
        "audit_log",
        "SELECT",
        "SELECT (action_type, target_table, target_id, changes, timestamp)",
        "USING (target_table = 'leagues' AND changes ? 'monzo_link_id')",
    ),
    ("ledger_entries", "SELECT", "SELECT", "USING (true)"),
    # Money from Monzo only. It can never write cash, a week's fee or a pay-out.
    (
        "ledger_entries",
        "INSERT",
        "INSERT",
        "WITH CHECK (monzo_transaction_id IS NOT NULL AND kind IN ('payment', 'adjustment'))",
    ),
    # ``SELECT ... FOR UPDATE`` asks for the right to update. The check lets no change through.
    ("ledger_entries", "UPDATE", "UPDATE (note)", "USING (true) WITH CHECK (false)"),
    # A declined payment nobody has been matched to leaves the queue.
    (
        "ledger_entries",
        "DELETE",
        "DELETE",
        "USING (kind = 'payment' AND player_id IS NULL AND monzo_transaction_id IS NOT NULL)",
    ),
    # Read by the trigger that refuses to delete an owed week, which runs as whoever deletes.
    # Without the policy it would see no rows and let the delete through.
    ("weekly_fee_obligations", "SELECT", "SELECT (ledger_entry_id)", "USING (true)"),
    ("monzo_connections", "SELECT", "SELECT", "USING (true)"),
    ("monzo_connections", "INSERT", "INSERT", "WITH CHECK (true)"),
    ("monzo_connections", "UPDATE", "UPDATE", "USING (true) WITH CHECK (true)"),
    ("monzo_pots", "SELECT", "SELECT", "USING (true)"),
    ("monzo_pots", "INSERT", "INSERT", "WITH CHECK (true)"),
    ("monzo_pots", "UPDATE", "UPDATE (first_top_up_at)", "USING (true) WITH CHECK (true)"),
)

#: Columns the read-only login cannot see: anything that signs somebody in or lets them join.
WITHHELD: dict[str, tuple[str, ...]] = {
    "profiles": ("pin_hash",),
    "refresh_tokens": ("token_hash",),
    "push_subscriptions": ("subscription",),
    "monzo_connections": (
        "access_token_encrypted",
        "refresh_token_encrypted",
        "oauth_state_hash",
    ),
    "invites": ("token",),
    "leagues": ("join_code",),
}


def _roles_exist() -> None:
    for role in (PAYMENTS, READONLY):
        op.execute(
            f"""DO $$ BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN
                    CREATE ROLE {role} NOLOGIN;
                END IF;
            END $$;"""
        )


def upgrade() -> None:
    _roles_exist()
    op.execute(f"GRANT USAGE ON SCHEMA public TO {PAYMENTS}, {READONLY}")
    for table, command, privilege, rows in PAYMENTS_ACCESS:
        op.execute(f"GRANT {privilege} ON TABLE public.{table} TO {PAYMENTS}")
        op.execute(
            f"CREATE POLICY payments_{command.lower()} ON public.{table} "
            f"AS PERMISSIVE FOR {command} TO {PAYMENTS} {rows}"
        )

    # Every table there is, so none is missed; a later migration that adds one says there
    # whether the read-only login sees it, and the test fails until it does.
    withheld = " ".join(
        f"WHEN '{table}' THEN ARRAY[{', '.join(repr(column) for column in columns)}]"
        for table, columns in WITHHELD.items()
    )
    op.execute(
        f"""
        DO $$
        DECLARE
            found record;
        BEGIN
            FOR found IN
                SELECT c.relname AS name,
                       string_agg(quote_ident(a.attname), ', ' ORDER BY a.attnum) AS readable
                FROM pg_class c
                JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
                WHERE c.relnamespace = 'public'::regnamespace
                  AND c.relkind = 'r'
                  AND a.attname::text <> ALL (
                      CASE c.relname {withheld} ELSE ARRAY[]::text[] END
                  )
                GROUP BY c.relname
            LOOP
                EXECUTE format('GRANT SELECT (%s) ON TABLE public.%I TO {READONLY}',
                               found.readable, found.name);
                EXECUTE format('CREATE POLICY readonly_select ON public.%I '
                               'AS PERMISSIVE FOR SELECT TO {READONLY} USING (true)', found.name);
            END LOOP;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        DO $$
        DECLARE
            found record;
        BEGIN
            FOR found IN
                SELECT tablename, policyname FROM pg_policies
                WHERE schemaname = 'public'
                  AND roles && ARRAY['{PAYMENTS}', '{READONLY}']::name[]
            LOOP
                EXECUTE format('DROP POLICY %I ON public.%I', found.policyname, found.tablename);
            END LOOP;
        END $$;
        """
    )
    op.execute(f"REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {PAYMENTS}, {READONLY}")
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {PAYMENTS}, {READONLY}")
