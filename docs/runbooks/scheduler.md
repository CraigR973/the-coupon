# Scheduler Runbook

The scheduler runs inside the single always-on Railway API process. The schedule below was
checked against `apps/api/src/scheduler.py` on 31 Dec 2026 (Batch 306); the code is the
authority if they ever differ.

## The jobs

| Job | When (London unless marked UTC) |
| --- | --- |
| `connection_warmup` (also the watch for silent jobs, below) | every 10 minutes |
| `prune_refresh_tokens` | 04:30 UTC daily |
| `prune_rate_limit_counters` (also old member notifications and job records) | 04:35 UTC daily |
| `discover_full_catalogue` | Sundays 04:05 |
| `offsite_backup` (only when `BACKUP_STORAGE` is set) | Mondays 04:00 |
| `discover_fixtures` | 06:05 daily |
| `sync_football_data` | 06:30 daily |
| `warm_odds_marker` | 07:05 daily |
| `cross_check_results` (only when `TWO_GAMES_ENABLED`) | 09:45 daily |
| `live_scores` | :02, :12, :22, :32, :42, :52 |
| `payment_notices` | :07, :17, :27, :37, :47, :57 UTC |
| `weekly_dues`, `two_game_settlement`, `two_game_discovery` (only when `TWO_GAMES_ENABLED`) | every minute |

The old single-pick game's five jobs (`refresh_slate`, `lock_gameweeks`, `open_gameweeks`,
`pick_reminders` and `settle_gameweeks`) are no longer scheduled since Batch 306. Each still
runs by hand, below or from the admin sync screen.

`cross_check_results` settles last week's Group and Fantasy legs again from the stored
results and pushes the site admins once for each fixture that disagrees (Batch 295). It asks
the provider nothing.

## Job records and the watch (Batch 296)

Every scheduled run writes one `job_runs` row: when it started and finished, `ok` or
`failed`, and the class of the error. A one-off run of a scheduled job, below, is recorded
under the same id. Rows are kept 7 days, and each job's newest row and newest `ok` row
always.

Every 10 minutes `connection_warmup` checks those rows and pushes the site admins, once per
silence and with an inbox copy, when:

- a job has not started for twice its interval (never less than 20 minutes);
- no off-site backup has worked for 8 days;
- a league playing the two-game format has no weekly dues by Monday 00:30 London.

`/api/v1/health/scheduler` answers 503 when no job at all has started for 20 minutes, or
while any job or the backup is overdue, and names the overdue jobs. If the scheduler itself
has stopped, nothing is left to push: only that route says so.

## Normal Operation

- Keep exactly one API replica.
- Keep sleep/serverless behavior disabled.
- Keep `SCHEDULER_ENABLED=true` on the scheduler-owning service.
- Check Railway logs for `fixtures discovered`. `slate refreshed`, `gameweeks locked`,
  `gameweeks settled` and `pick reminders sent` appear only after a run by hand.

## One-Off Commands

Run from the backend service environment (`python -m src.run_scheduled --help` lists every
job it can run):

```bash
python -m src.run_scheduled discover-fixtures
python -m src.run_scheduled refresh-slate
python -m src.run_scheduled remind
python -m src.run_scheduled lock
python -m src.run_scheduled settle
python -m src.run_scheduled sync-football
python -m src.run_scheduled football-backfill
```

The command exits non-zero when the job logs an internal failure.

`sync-football` does two things in order (ADR 0010):

1. Results, with `FOOTBALL_DATA_PROVIDER=oddsapi`: one request for each competition on the
   cards, about 30, or up to 52 on the first run. They come out of the **same allowance as
   members' prices**, capped at 60 an hour and 120 a day, and none is sent on a Saturday from
   10:00 to 15:00 London. The first refusal ends that part.
2. League tables, with `FOOTBALL_TABLES_PROVIDER=wikipedia`: one free request for all of them.
   A table is stored only when it agrees with the results. `league tables renewed` in the log
   gives the number taken and why each of the others was refused.

Running it again is safe: it repeats the same reads and stores the same rows. Admin → Sync runs
the same job. A press counts as two of the 2 an hour and 3 a day that the provider jobs share.

`FOOTBALL_DATA_PROVIDER` takes `oddsapi` or `none` (`fake` outside production). Since Batch 309
`fotmob` and `apifootball` stop the app starting, with a message that says what to set. A
rollback to an image from before then would still accept them.

Do not run `football-backfill` with the odds source. It asks for the whole season at once and
would stop at the daily cap.

## Fixture discovery vs slate refresh

Batch 11 split the two. `discover-fixtures` runs daily at 06:05 Europe/London and
walks the next `SLATE_HORIZON_WEEKS` Saturdays (default 2) into `fixtures`, so a
member picking on Tuesday already has a full card. `refresh-slate` catches postponements and
kick-off changes; it belonged to the single-pick game, so since Batch 306 it runs only by hand.

Neither job fetches odds. Prices are requested on demand and served from a cache
whose ceiling tightens as lock approaches; the price a member is actually scored
on is refreshed at submit time for that one fixture. `tests/test_request_budget.py`
holds the whole arrangement to the provider's quota (`STATUS.md`'s Live table).

## Settlement Retries

The two-game format settles every minute. Settlement is derived from the provider's
published score, so a fixture whose score lands late simply stays pending until it does. An
old single-pick round no longer settles by itself (Batch 306): run `settle` by hand.

## Staging lifecycle rehearsal

`scripts/agent/l3-staging-control.py` drives the deterministic L3 story using
the real scheduler functions and canned `FakeBetfair` markets. It refuses any
environment except staging and requires `ODDS_PROVIDER=fake`. Its output contains
counts and state only.

Use the exact staging Railway selectors with `railway run --no-local`, and keep
the synthetic PIN in a mode-`0600` local file or process environment. Never
place a PIN on the command line or in a log. The expected sequence is:

1. `reset-credentials`
2. complete the open-gameweek browser flow
3. `force-lock`
4. verify the locked browser flow
5. `settle-open` to prove an open market leaves picks pending
6. `settle-closed` to prove the retry resolves the canned winners
7. verify standings and the combined coupon

The control is for designated synthetic staging data only. It is not copied
into the production image and must never be used with a live odds provider.
