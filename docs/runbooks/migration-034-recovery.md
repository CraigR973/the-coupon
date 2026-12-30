# Forward recovery plan — migration 034 (job records)

Batch 296 prepares this plan before its `/ship-prod`, as `docs/runbooks/migrations.md`
requires. The weekly off-site backup (Backblaze B2, Mondays 04:00 London) is a restore
point of last resort only: restoring it loses every pick, payment and result since.

| | |
| --- | --- |
| Revision | `034_job_runs` (`034`, revises `033`) |
| Shipped by | Batch 296 — *Job records, a scheduler heartbeat, alarms that cannot go missing* |
| Release | its own release, nothing else in it, as soon as it is ready and never in the Saturday window (owner, 27 Dec: "I want it as soon as the code is done"; first planned for Wed 6 Jan) |
| Applied | automatically, by the **API's** `alembic upgrade head` in its Railway start command, before uvicorn binds. The payments service never migrates: it refuses to start until the database is at `034`, so both services ship from the same commit |
| Contracting DDL | **none** — no table, column or row is dropped or rewritten |

## Statements and locks

Revision `034` runs in Alembic's one transaction:

1. `CREATE TABLE job_runs` (id, job, started/finished timestamps, result, error class,
   detail) with two checks and two indexes, then row-level security enabled and forced and
   every privilege revoked from `PUBLIC`, `anon` and `authenticated`, as 032 did for its
   tables. A new, empty table: no lock on anything a member touches.
2. `ALTER TABLE member_notifications ALTER COLUMN league_id DROP NOT NULL`. A catalogue-only
   change: it takes a brief `ACCESS EXCLUSIVE` lock and rewrites nothing. No existing row
   changes; only Batch 296's code writes a row with no league (a site-wide alarm's copy).

The whole revision takes well under a second. A failure part-way leaves the database at
`033` with none of it applied.

## What starts happening when it lands

- Every scheduled job writes one `job_runs` row per run: about 3 rows a minute while the
  two-game jobs run, kept 7 days (about 30,000 rows, a few MB).
- The ten-minute warmup checks for a job silent for twice its interval, a backup silent for
  8 days, and a league with no weekly dues by Monday 00:30, and pushes the site admins once
  for each, with an inbox copy in the bell.
- `/api/v1/health/scheduler` answers 200 while the scheduler runs and 503 when it has
  stopped or a job is overdue. Nothing points at it until the owner sets up the uptime
  monitor.

## Compatibility and recovery

The images serving `033` never name `job_runs`, and SQLAlchemy emits explicit column lists,
so their reads and writes run unchanged against the `034` schema — with one exception: a
`033` image reading the inbox would fail to validate a row with no league. But a normal
Railway rollback of the **API** to a `033` image **cannot start** once `034` lands: its
boot-time `alembic upgrade head` does not know revision `034`. The payments service's `033`
image refuses any revision but its own too.

So, in order:

1. **Fix forward** for any fault in the code: correct the image and ship both services from
   the same commit. This is the expected route; nothing here is behind a switch.
2. **A noisy alarm** is silenced without a release: a site admin mutes it from Settings
   (global mute), or the claim rows in `notification_sends` already stop it repeating.
3. **Roll back only with a fresh, explicit owner decision**, the API and payments stopped:
   run `alembic downgrade 033` from the API image against production, then roll both
   services back to their `033` deployments (API rollback target recorded in `STATUS.md`).
   The downgrade deletes only the site-wide inbox copies (rows with no league), restores
   `NOT NULL` and drops `job_runs`; no member's data is touched. It is rehearsed by
   `test_034_job_runs_round_trip_on_a_populated_database`. This route is **not**
   authorised by this note or by `/ship-prod`.

## Downgrade cost

The job history (at most 7 days, operational only) and the admins' alarm copies in the
bell. No pick, payment, result or member notification about a league is lost.

## Checks after the upload

- `/api/v1/health` reports the shipped commit and migration `034`, on both services.
- `/api/v1/health/scheduler` answers 200 with `newest_run_age_seconds` under 600 within ten
  minutes of the boot.
- `SELECT job, result, count(*) FROM job_runs GROUP BY 1, 2` shows the minute jobs `ok`.
- The read-only RLS and grants audit shows `job_runs` with RLS forced and no grant to
  `anon` or `authenticated`.
