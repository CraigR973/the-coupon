"""A row per scheduled job run, and site-wide inbox copies. Batch 296.

Revision ID: 034
Revises: 033
Create Date: 2026-12-25

Additive. ``job_runs`` holds one row per run of a scheduled job: when it started and
finished, whether it worked, the class of any error it logged and a few counts. The watch
pass reads it to say when a job has gone silent, and ``/api/v1/health/scheduler`` reads it
to say whether the scheduler is alive at all.

``member_notifications.league_id`` becomes nullable so a site-wide alarm (a failed backup,
a silent job) can leave an inbox copy for each site admin without naming a league. Every
row written before this revision has a league, so no row changes.

The downgrade deletes only the site-wide inbox copies (rows with no league, which only this
revision's code writes), restores ``NOT NULL`` and drops ``job_runs``.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "034"
down_revision: str | None = "033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = (
    """
    CREATE TABLE job_runs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        job varchar(64) NOT NULL,
        started_at_utc timestamp without time zone NOT NULL,
        finished_at_utc timestamp without time zone,
        result varchar(12) NOT NULL DEFAULT 'running',
        error_class varchar(120),
        detail jsonb,
        CONSTRAINT ck_job_runs_result CHECK (result IN ('running', 'ok', 'failed')),
        CONSTRAINT ck_job_runs_finished CHECK ((result = 'running') = (finished_at_utc IS NULL))
    )
    """,
    "CREATE INDEX ix_job_runs_job_started ON job_runs (job, started_at_utc DESC)",
    "CREATE INDEX ix_job_runs_started ON job_runs (started_at_utc)",
    "ALTER TABLE member_notifications ALTER COLUMN league_id DROP NOT NULL",
)

DOWNGRADE = (
    "DELETE FROM member_notifications WHERE league_id IS NULL",
    "ALTER TABLE member_notifications ALTER COLUMN league_id SET NOT NULL",
    "DROP TABLE job_runs",
)


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)
    op.execute("ALTER TABLE public.job_runs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.job_runs FORCE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL PRIVILEGES ON TABLE public.job_runs FROM PUBLIC")
    for role in ("anon", "authenticated"):
        op.execute(f"""DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN
                REVOKE ALL PRIVILEGES ON TABLE public.job_runs FROM {role};
            END IF;
        END $$;""")


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
