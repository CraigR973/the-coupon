# Forward recovery plan — migration 036 (two narrower database logins)

Batch 211 prepares this plan before its `/ship-prod`, as `docs/runbooks/migrations.md`
requires. The weekly off-site backup (Backblaze B2, Mondays 04:00 London) is a restore
point of last resort only: restoring it loses every pick, payment and result since.

| | |
| --- | --- |
| Revision | `036_database_logins` (`036`, revises `035`) |
| Shipped by | Batch 211 — *The payments service signs in to the database with its own login* |
| Release | midweek, never in the Saturday window |
| Applied | automatically, by the **API's** `alembic upgrade head` in its Railway start command, before uvicorn binds. The payments service never migrates: it refuses to start until the database is at `036`, so both services ship from the same commit |
| Contracting DDL | **none** — no table, column, row, or existing rule or grant changes |

## Statements and locks

Two `CREATE ROLE ... NOLOGIN` (skipped if they exist), one schema grant, and a grant and a
policy per table: 16 for the payments role, one per table (43) for the read-only one. Each is
a catalogue-only change that takes its table's lock for an instant, all in Alembic's one
transaction, well under a second together. A failure part-way leaves the database at `035`
with none of it applied.

## What starts happening when it lands

Nothing. The two roles have no password and no members, and both services still sign in as
before. The change of login was the owner's own later step, done on 1 Jan 2027
(`docs/runbooks/database-logins.md`), and is undone by putting one Railway variable back.

## Compatibility and recovery

Older code meets nothing new in the data. But a normal Railway rollback of the **API** to a
`035` image **cannot start** once `036` lands: its boot-time `alembic upgrade head` does not
know revision `036`. The payments service's `035` image refuses any revision but its own too.

So, in order:

1. **Fix forward** for any fault in the code: correct the image and ship both services from
   the same commit. This is the expected route.
2. **If the payments service is refused something it needs** after it has moved to its own
   login, put its `DATABASE_URL` back to `${{api.DATABASE_URL}}`. That is immediate, needs no
   release, and loses nothing: the next read starts from the last complete one. Then add the
   missing right in a new migration.
3. **Roll back only with a fresh, explicit owner decision**, with the payments service already
   back on the API's login and both services stopped: run `alembic downgrade 035` from the API
   image against production, then roll both services back to their `035` deployments (targets
   recorded in `STATUS.md`). It is rehearsed by
   `test_036_logins_round_trip_on_a_populated_database`. This route is **not** authorised by
   this note or by `/ship-prod`.

## Downgrade cost

No row is lost. Both roles lose every right in this database, so a login made from either can
sign in and do nothing. The empty roles stay, because roles belong to the whole server.

## Restoring a backup

An archive taken after `036` names both roles, so a **new** server needs them before the
restore, or it stops part-way. `backup-restore.md` has the line to run first.

## Checks after the upload

- `/api/v1/health` reports the shipped commit and migration `036`, on both services.
- `SELECT count(*) FROM pg_policies WHERE policyname = 'readonly_select'` is the number of
  tables, and `WHERE policyname LIKE 'payments_%'` is 16.
- `anon` and `authenticated` still have no grant on any table in `public`.
- The next Monzo read arrives as usual.
