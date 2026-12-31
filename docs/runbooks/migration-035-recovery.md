# Forward recovery plan — migration 035 (names for recorded actions)

Batch 301 prepares this plan before its `/ship-prod`, as `docs/runbooks/migrations.md`
requires. The weekly off-site backup (Backblaze B2, Mondays 04:00 London) is a restore
point of last resort only: restoring it loses every pick, payment and result since.

| | |
| --- | --- |
| Revision | `035_audit_action_types` (`035`, revises `034`) |
| Shipped by | Batch 301 — *An audit row for every money and admin action; no deleting a league that holds money* |
| Release | with nothing else that changes money, midweek, never in the Saturday window |
| Applied | automatically, by the **API's** `alembic upgrade head` in its Railway start command, before uvicorn binds. The payments service never migrates: it refuses to start until the database is at `035`, so both services ship from the same commit |
| Contracting DDL | **none** — no table, column or row is dropped or rewritten |

## Statements and locks

Ten `ALTER TYPE action_type ADD VALUE IF NOT EXISTS` statements in Alembic's one
transaction, the same form as 019 and 020. Each is a catalogue-only change: no table is
locked for longer than the statement, nothing is rewritten and no existing row changes. The
whole revision takes well under a second. A failure part-way leaves the database at `034`
with none of it applied.

## What starts happening when it lands

- Recording cash, paying cash out, adjusting a balance, matching a payment and moving a
  top-up each write one `audit_log` row in the same transaction as the ledger entry.
- So do unlocking an account, taking down a picture, changing the season's dates, starting a
  Monzo connect and refreshing a league's fixtures. A job run by hand writes its row before
  the job starts, and adds whether it worked when it ends.
- Deleting a league with a fee or any ledger entry is refused for everybody.

## Compatibility and recovery

`action_type` is read back through a fixed list of names. A `034` image that meets a row
holding one of the ten new names cannot read it, so its Activity and admin dashboard screens
would fail. Picks, payments, results and settlement never read that column, except to look
for `league_updated`, which is unchanged.

A normal Railway rollback of the **API** to a `034` image **cannot start** once `035` lands:
its boot-time `alembic upgrade head` does not know revision `035`. The payments service's
`034` image refuses any revision but its own too.

So, in order:

1. **Fix forward** for any fault in the code: correct the image and ship both services from
   the same commit. This is the expected route.
2. **If recording itself blocks a money action**, the fix is to correct or withdraw that one
   record in a new image. The ledger entry and its record are one transaction, so a failed
   record leaves no half-written entry behind: the action can simply be repeated.
3. **Roll back only with a fresh, explicit owner decision**, the API and payments stopped:
   run `alembic downgrade 034` from the API image against production, then roll both
   services back to their `034` deployments (targets recorded in `STATUS.md`). The downgrade
   rebuilds the type, which takes an `ACCESS EXCLUSIVE` lock on `audit_log` and rewrites it
   (a few hundred rows, well under a second). It is rehearsed by
   `test_035_action_types_round_trip_on_a_populated_database`. This route is **not**
   authorised by this note or by `/ship-prod`.

## Downgrade cost

No row is lost. A row holding one of the ten names becomes `league_updated`, which an older
image shows as "Settings changed", and its real name is kept in the row under `recorded_as`.

## Checks after the upload

- `/api/v1/health` reports the shipped commit and migration `035`, on both services.
- `SELECT unnest(enum_range(NULL::action_type))` lists the ten names after the older 21.
- The league's Activity screen and the admin dashboard open.
- The next cash entry or adjustment leaves one row: `SELECT action_type, timestamp FROM
  audit_log ORDER BY timestamp DESC LIMIT 1`.
