# Forward recovery plan — migration 033 (the Fantasy reserve)

Batch 283 prepares this plan before its `/ship-prod`, as `docs/runbooks/migrations.md`
requires. The weekly off-site backup (Backblaze B2, Mondays 04:00 London) is a restore
point of last resort only: restoring it loses every pick, payment and result since.

| | |
| --- | --- |
| Revision | `033_fantasy_reserve` (`033`, revises `032`) |
| Shipped by | Batch 283 — *A Fantasy reserve pick, in the API* |
| Applied | automatically, by the **API's** `alembic upgrade head` in its Railway start command, before uvicorn binds. The payments service never migrates: it refuses to start until the database is at `033` |
| Contracting DDL | **none** — no table, column or row is dropped or rewritten |

## Statements and locks

Revision `033` changes two small tables, all within Alembic's one transaction:

1. `fantasy_picks`: the slot check widens from 1–6 to 1–7 (slot 7 is the reserve); a nullable
   `covers_slot integer` column is added with a check that only slot 7 may carry it, and only
   1–6; the unique key `uq_fantasy_pick_slot (week_id, player_id, slot)` is recreated as
   `DEFERRABLE INITIALLY IMMEDIATE`, so it is still checked at once unless a swap defers it.
2. `two_game_operations`: the slot check widens from Fantasy 1–6 to 1–7.

Each statement takes a brief `ACCESS EXCLUSIVE` lock. Re-adding the checks scans the table
and recreating the unique key rebuilds its index; both tables hold a few hundred rows, so the
whole revision takes well under a second. A failure part-way leaves the database at `032`
with none of it applied.

## What starts happening when it lands

Nothing a member can see. With `FANTASY_RESERVE_FROM` unset every route answers as before,
and a save to slot 7 is refused `422 INVALID_SLOT` exactly as today. The planned value,
`2027-01-09`, set in the same `/ship-prod`, lets members save a reserve from the week of
9 Jan, which opens at Sat 2 Jan 12:00. Every week before it, including the open weeks of
26 Dec and 2 Jan, keeps six slots. Settlement and the reads add the reserve's keys only to a
reserve, so every existing week reads and hashes exactly as before and no finished week is
re-announced.

## Compatibility and recovery

The images serving `032` never name `covers_slot`, and SQLAlchemy emits explicit column
lists, so their reads and writes run unchanged against the `033` schema. But a normal Railway
rollback of the **API** to a `032` image **cannot start** once `033` lands: its boot-time
`alembic upgrade head` does not know revision `033`. The payments service's `032` image
refuses any revision but its own too.

So, in order:

1. **Switch the reserve off first** if it is misbehaving: set `FANTASY_RESERVE_FROM` to `none`
   on the API and redeploy (about 2 minutes; setting a variable with `--skip-deploys` or deleting
   it does not redeploy by itself). Do not delete the variable: `.railway/railway.ts` preserves it,
   and blank or `none` reads as off.
   Slot 7 is then refused again. Reserves already saved stay stored and still settle by the
   rules; nothing is lost.
2. **Fix forward** for any fault in the code: correct the image and ship both services from
   the same commit.
3. **Roll back only while no reserve exists.** Migration `033` has a real downgrade, rehearsed
   on a populated copy by `test_033_reserve_round_trips_on_a_populated_database`: it restores
   `032`'s exact schema and leaves every row as it was. It **refuses** (`undo-033 refused`)
   while any slot-7 pick or slot-7 receipt exists, so it can never drop a member's pick. With
   a fresh, explicit owner decision, and the API and payments stopped, run
   `alembic downgrade 032` from the API image against production, then roll both services back
   to their `032` deployments (API rollback target recorded in `STATUS.md`). This route is
   **not** authorised by this note or by `/ship-prod`.

Once members have saved reserves, the downgrade refuses by design. Do not delete reserves to
make it run: that removes members' picks and, after the lock, their points. Switch off (step 1)
and fix forward (step 2) instead.

## Downgrade cost

None while no reserve exists: the downgrade is lossless and rehearsed. After the first reserve
is saved, there is no rollback that keeps members' data; recovery is the switch and a forward
fix only.

## Checks after the upload

- `/api/v1/health` reports the shipped commit and `alembic_version` reads `033`.
- `uq_fantasy_pick_slot` reports `condeferrable = true`; `ck_fantasy_pick_slot` allows 1–7.
- With the switch unset the 26 Dec Fantasy view shows `reserve_available: false` and
  `reserve: null`; once set to `2027-01-09`, the 26 Dec and 2 Jan weeks still do.
- The read-only RLS and grants audit is unchanged (no new table, no new grant).
