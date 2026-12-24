# Batch 287 — Operations and reliability review (December 2026 full review, pass R3)

**Pass R3** · reviewed SHA `057c19f` (production `587ae33`, migration 033) · lens: site-reliability
engineer, operations half only (security is R2) · read-only · paid calls: none ($0) · no odds-api.io,
FotMob, Monzo or Supabase-API call · read on Thu 24 Dec 2026 (09:02 GMT by a server `Date` header).

## 1. Summary

Grade **B−**. The things that run, run: every weekly job has fired on time, the backup landed five
Mondays running, and no member-facing error appears in the logs. The weakness is noticing. Every
alarm is raised by the API process itself, to one person on one phone, and nothing watches the
process or keeps a record that a job ran. No defect is hurting members now, and no fast-lane item.

- **Correct and safe:** no 5xx in 217 requests since the last release, 0 error-level lines in the 6-hour log window; 0 of 19 database connections
  idle in a transaction; memory median 0.17 GB of the 0.5 GB limit, CPU 4% of 0.25 (`observed`).
- **Honest to the user:** a refused price, a stale table and a Monzo outage each say so to members or
  to the owner (table below). The gap is the quiet failures: a crashed dues job and a stopped
  scheduler say nothing to anyone (OP287-01).
- **Doing its job:** 5 of 5 Monday backups on time (04:00:02–04:00:03 UTC), newest 3 days old,
  2.15 MB; weekly dues and settlement on time every week since 23 Nov (`observed`).
- **Noticed:** alarms exist for most upstream failures, but all are raised by the API itself and
  reach one push route (OP287-01). Job history is not kept (OP287-02).
- **Cheap to run:** CPU averages 4% and memory a third of its limit; the two open figures are
  Supabase egress and Railway's bill, which only the owner can read (OP287-04). The release path
  rests on one Mac (OP287-05).

### Failure classes: who finds out, what members see

| Failure | Detected by | Reaches the operator? | Members see |
|---|---|---|---|
| odds-api.io refuses a pick's price or has no calls left | Batch 217 hold and push, once per round and reason | Yes, but only when a member's pick hits it. 7,839 background refusals (23 Nov–10 Dec) raised nothing | the pick is refused with a reason; cards may stay unpriced |
| Wikipedia tables stop | overdue-table push (Batch 277), once per table | Yes, push only (no inbox copy) | tables older than 7 days lose position and form (Batch 276) |
| Football data stops | once-per-outage alert (Batch 269) | Yes, audit row and push. No outage since switch-on, so not exercised | form and last five go stale |
| Monzo stops or lapses | payments service writes the error; API job pushes admins after 1 hour; approval warning 7 days ahead | Yes, push and inbox, once per outage, owner only | the pay strip still says "owe £1" and picks are refused (R4, MN288-01) |
| A job crashes | `log.exception` only | No, except jobs with their own alarm (discovery silence, missing result, backup failed, tables, payments). **Weekly dues has none** | nothing |
| API process or scheduler dies | nothing | **No** | the app is down or silent |
| Backup fails | `backup_failed` row and push | Yes, push only. A **missed** run: no | nothing |
| Backup unrestorable | the gate rehearses a synthetic restore on every run | Real dump last restored 23 Nov (0.9 MB) | nothing |
| Web ahead of API | `check-deploy-drift.sh`, run by hand | Only when someone runs it. Now: in sync | possible broken screens |
| Database full | nothing | No (30 MB of Supabase's free 500 MB, if that is the plan) | writes fail |

## 2. Findings (Highs first)

### OP287-01 — Med-High — Nothing outside the API watches the API, and every alarm goes to one person on one phone

- **Evidence:**
  - `implemented`: the readiness check runs `SELECT 1` only, so a stopped scheduler still reads
    ready. Railway restarts the API on failure at most 3 times, then leaves it down. Each alarm is
    sent by the API process, so a dead process sends none. The launch decision records monitoring
    as platform logs only, Sentry omitted, spend $0 (`L0_PROJECT_IDENTITY.md`, item 7).
  - `observed`: one site admin; one active push subscription (last used 21 Dec 00:00 UTC); inbox
    all read (0 unread). That admin's second subscription died on 12 Sep after 3 failed sends, and
    nothing said so. The backup, discovery and table alarms have no inbox copy, so a missed push
    leaves no trace. The weekly dues pass has no alarm, and the scheduler ignores the pass's own
    success flag.
  - `observed`: the admin's inbox holds only game and payment notices (7 kinds); no ops alarm has
    landed there, so the inbox path for alarms has never been exercised.
- **What members and the owner experience:** if the API stops on a Friday night, nobody is told
  until a member messages the group chat. If the owner's phone subscription lapses again, every
  alarm still "sends" and none arrives. A dues pass that crashes lets unpaid members pick.
- **Fix and cost:**
  - Owner, zero code, 15 minutes: a free external uptime check on `/api/v1/health/ready` and on the
    payments `/health`, mailing the owner. Check that Railway's failed-deployment email reaches them.
  - Code (S, about half a day): a heartbeat the scheduler sends hourly only when its own job
    records are fresh, so a stopped scheduler is as loud as a stopped server; an inbox copy of the
    backup, discovery and table alarms; an alarm when no weekly dues are recorded by Monday 00:30.
  - Not recommended: a paid error tracker (the launch $0 line, and the volume is tiny).
- **Where it goes:** new row after OP287-02, in the same batch (they share the job record). The
  owner-only part can be done before Sat 26 Dec.

### OP287-02 — Medium — No job leaves a durable record, and the logs that would show one die with each deploy

- **Evidence:**
  - `observed`: of the last 60 API deployments (25 Oct to 23 Dec), 52 are removed, 7 failed and 1 is
    live; a removed deployment keeps no logs (P6). Durable proof exists for 5 job families (dues, settlement, open/lock/remind,
    payment notices, backup via the bucket). For the others only the latest run survives: today's
    06:30 sync left 349 standings stamped 06:30:50–06:31:11, but each run overwrites the last, and
    `matches` is stamped only when a row changes (06:30:00 on 21, 23 and 24 Dec; nothing on 22 Dec).
    "Did the sync run on 22 Dec?" cannot be answered. The two prunes show 0 expired rows left
    (consistent with running, not proof). This corrects the pack's "no durable row" only in part
    (R5 is right that the latest run is stamped).
  - `observed`, six-hour log window today: every job logs "executed successfully" with no duration;
    the scheduler discards the returned success flag, so a pass that returns failure reads the same.
    Pass durations had to be rebuilt from start and end lines: settlement p50 1.4 s, dues 0.27 s,
    discovery 2.2 s, payment notices 0.27 s, the 06:30 sync 72.7 s.
- **What the operator experiences:** after any incident the first question, "when did this last
  run?", has no answer older than the current deployment.
- **Fix and cost:** one small table with one row per job (name, last start, last finish, last
  result, last error class, run and failure counts), upserted by a wrapper around each job.
  Migration 034, additive; about 1 day. The same rows feed OP287-01's heartbeat and an "overdue"
  alarm (a job silent for twice its interval, the backup silent for 8 days). A weekly `backup_ok`
  row with key and size comes free.
- **Where it goes:** new row. Not before Sat 2 Jan; best midweek 5–6 Jan, before Monzo's
  re-approval (≈14 Jan) so the heartbeat already watches it. The migration touches data shape, so
  it needs the owner's go.

### OP287-03 — Low-Med — The weekly backup works, but a missed run is silent and restore is proven only at 0.9 MB

- **Evidence:**
  - `observed` (listing from inside the API container, listing only, no download): 9 objects,
    5 weekly: 23 Nov 04:00:02 (912,932 bytes), 30 Nov (1,621,147), 7 Dec (1,791,587), 14 Dec
    (1,942,606), 21 Dec (2,153,434), all at 04:00:02–04:00:03 UTC. Newest is 3 days 5 hours old.
    Growth is about 177 KB a week since the two games began (+708 KB the week they went live).
    OPS-13's proof gap is closed.
  - `implemented`: only failures write a row and a push. A run lost to a deploy or restart at 04:00
    Monday, or past its one-hour grace, writes nothing, and nothing checks the newest object's age.
    A deploy replaces the container the job runs in. STATUS records a restore check of the real
    13:51 dump on 23 Nov (0.9 MB; a claim, not re-run here); the gate rehearses a synthetic one
    every run.
- **What the owner experiences:** a lost Monday would be found on the day a restore is needed.
- **Fix and cost:** the "silent 8 days" alarm and `backup_ok` row from OP287-02 close it. Add a
  quarterly real restore of the newest dump into a scratch database (about 30 minutes; the dump is
  2.15 MB). Owner: confirm the bucket's lifecycle rule (hide at 90 days) is still set; read-only
  access cannot show it. The key's only copy is the sealed Railway variable (memory, 21 Nov).
- **Where it goes:** fold into OP287-02; the restore drill is an owner or runbook line.

### OP287-04 — Low-Med — The app's own reads are the largest known Supabase egress, and the owner's figure is still missing

- **Evidence:**
  - `computed` (a lower-bound estimate, not the provider's number): the top 8 statements by rows in
    `pg_stat_statements` (reset 31 Jul) returned about 65 M rows. At the catalog's average stored
    row sizes (180, 270, 80 and 56 bytes) that is about 11 GB over 146 days, 76 MB a day, about
    2.3 GB a month. Four of those statements read the fixtures list, the top one 168,227 times at 113 rows a
    call (about once a minute). The weekly dump adds about 30 MB a week.
  - `observed`: `exceed_egress_quota` has stood since 25 Aug (memory); the database still answers;
    30 MB stored. Railway's estimate for the period also lists 18.5 GB of outbound traffic, which I
    cannot attribute (Hypotheses).
- **What the user or operator experiences:** nothing now. If Supabase restricts the project, the
  database and its file storage go together (one Supabase project holds both).
- **Fix and cost:** owner asks first (section 5). If the figure is near the limit, narrow the
  minute-level fixture reads (a changed-since filter or a short in-process cache, S, no data
  change). If it is not, do nothing.
- **Where it goes:** defer (trigger: the owner's figure above 80% of the cycle's limit, or any
  Supabase restriction notice). It becomes Med-High if a restriction date exists.

### OP287-05 — Low-Med — Releases rest on one Mac's network; failures are harmless but unrecorded, and the remedy lives only in memory

- **Evidence:**
  - `observed`: of the last 60 API deployments, 7 FAILED (22 Nov, and six between 09:05 and
    09:17 UTC on 22 Dec); of 60 payments deployments, 1 (4 Dec). All failed at upload or build,
    none after traffic. Health stayed `ok` throughout. STATUS names none of them. Peak API memory
    was 0.54 GB in the hour of 15:00 UTC on 20 Dec, when three deployments landed in five minutes.
  - `implemented`: `ship-prod.md` has no `RAILWAY_HTTP_TIMEOUT` step; the fix for a slow uplink is
    in project memory only. No scheduled drift check exists. No image rollback past migration 033
    (STATUS), and every earlier deployment shows `REMOVED`, so a Railway rollback to one has never
    been tried.
- **What the user experiences:** nothing, as long as the old container keeps serving.
- **Fix and cost:** add the timeout and "record failed uploads" lines to `ship-prod.md` (XS). Run
  `check-deploy-drift.sh` from the heartbeat or a free scheduled GitHub job so a drift is found
  without a person (S).
- **Where it goes:** new row (doc), then fold the drift check into OP287-01's batch.

### OP287-06 — Low-Med — A red `Quality` run is routine, so red carries little signal

- **Evidence:** `observed` (`gh run list`, 362 `Quality` runs on `main` since 28 Sep). 46 did not
  succeed (44 failed, 2 cancelled; 12.7%). **33 of the 46 are owner-approval commits** ("approve
  Batch N test-line changes"), which fail the protected-file guard by design and are green on the
  next run (median 3 minutes, longest 81). Of the other 13, 11 fall between 30 Sep and 10 Oct while
  the gate was being rewritten; the rest are one runner failure on 25 Oct (the journey job; no
  commits followed, so `main` stayed red 5.8 days) and one real date-dependent test on 23 Nov (fixed
  in 12 hours). Since 11 Oct: 232 runs, 21 not green, 19 by design, 2 real. The 4 Playwright-install job failures were in 2 runs on 18 Nov. A green run takes a median 11.5 minutes (p90 17).
- **What the operator experiences:** the 12.7% in PIPE-12 overstates real trouble (3.6% are not
  by design) but also trains the eye to expect red. A genuine red on an approval commit looks the
  same as a routine one.
- **Fix and cost:** make the approval commit report a distinct, expected status (a separate job
  name or a neutral conclusion) so red means failure. S; touches the gate, so R1's lane and the
  owner's oracle rules apply.
- **Where it goes:** fold into R1's PIPE-12 row.

### OP287-07 — Low — Reads are slow on an idle service, and the one-minute jobs stall for about 60 seconds roughly hourly

- **Evidence:** `observed`, current deployment. 27 of 217 requests took over 2 s; repeated loads of one
  screen showed `GET …/games/fantasy` p50 2.6 s, `me/games` 1.6 s, each of 6 slot reads about
  1.1 s, saves 3.5–4.0 s (p95 over all requests 3.2 s), with CPU at 4%. In the same 6 hours the
  one-minute jobs hit 61–62 s six times (04:31, 05:36, 06:31, 06:56, 09:04 and 09:05) with no
  error logged. The old advisory-lock statement (mean 933 ms, max 91 s since 31 Jul) made 0 calls
  in 5 minutes, so it is history from the 23–24 Nov stalls, not today's cause.
- **What members experience:** a Saturday screen of eight reads takes several seconds each. The
  member cost is unmeasured under real Saturday load.
- **Fix and cost:** measure first: log each pass's duration (OP287-02) and sample `pg_locks` once
  between 12:30 and 14:30 on a Saturday (read-only). No change recommended until then.
- **Where it goes:** defer (trigger: the Saturday sample or a member complaint).

### OP287-08 — Low — The operations documents are out of date

- **Evidence:** `implemented`. The scheduler runbook says fixture discovery runs at 06:00 (code:
  06:05), refresh at Saturday 09:00 and 13:00 (code: hours from a setting at :05), settlement on
  Saturday to Monday (code: every day, 18:05, 20:05, 22:05), and lists none of the three two-game
  jobs, the backup or the prunes. The rollback runbook points at the staging file and names no
  production deployment id. STATUS omits the six failed uploads of 22 Dec.
- **Fix and cost:** one documentation batch, XS, with R1's PIPE-06 row.
- **Where it goes:** fold into PIPE-06.

## 3. Follow-through corrections

| Row | Pack says | Corrected to | Evidence |
|---|---|---|---|
| OPS-13 | fixed, proof gap | **Closed:** 5 weekly dumps present, on time, growing; no database record still | `observed` (listing) |
| PIPE-12 | 46 of 362 not green, no fall | True count; 33 are by design, 2 real since 11 Oct | `observed` |
| OPS-17 | misfire grace on every job | Accurate; no missed-run line in the 6-hour log window | `implemented`, `observed` |
| OPS-18 | top-of-hour jobs moved to :05 | Partly: settlement, refresh and discovery at :05; lock still :00, open :01. Passes run 0.07–0.5 s, so no overlap harm | `implemented`, `observed` |
| PERF-20 | database released before push fan-out | Accurate: prepare, commit, then deliver in payments and two-game events | `implemented` |
| PERF-21 | refresh shares the ceiling | Not re-derived; R5 owns the meter (97 of 100 at 08:52 UTC today, no cooldown) | `observed` |
| PERF-23 | check the live limit | Both exist: per league `50/hour;100/day`, installation `50/hour;211/day` | `implemented` |
| PERF-02 | accepted, one worker | Holds: one live league, CPU 4%. It is also OP287-01's single point | `observed` |
| OPS-15, OPS-19 | fixed | Not re-derived: the pack gives no original text | none |
| Lead: "`calendar` work open since 23 Nov" | a stuck item | A state marker read by `entry_state`; its payload, not a queue entry. Not a defect | `implemented` |
| Lead: "06:30 sync leaves no record" | none | R5's correction stands, but only the latest run | `observed` |

## 4. Queued and parked items, re-verified

| Item | Verdict |
|---|---|
| Batch 211 (payments database login, late Jan) | Accurate, and ops adds a reason: the API and payments share one login and one pooler, so a runaway read on either exhausts both. Timing after re-approval still fits |
| Batch 230 (CI on Ubuntu 26.04) | Decayed: its blocker is gone. Third-party copies of Playwright 1.61's notes list Ubuntu 26.04 support (the official page was not reachable by search); the repo is on 1.60.0 and the 3 jobs pin 24.04. Trigger now rests on GitHub retiring 24.04 (no date seen). Keep deferred |
| Season-calendar backfill | Not mine (R5) |

## 5. For reconsideration · Hypotheses · Limitations · Probe log

**Asks of the owner (not blocking).**
1. Supabase: this cycle's egress and storage as the dashboard shows them, the plan, and any restriction notice (OP287-04).
2. Railway: the plan and usage page, and whether failed-deployment emails reach you (OP287-01, -05).
3. Set a free uptime check on the API and payments health pages that emails you (OP287-01).
4. Open the app on your phone and send yourself a test push now; confirm it arrives.
5. Backblaze: confirm the bucket's lifecycle rule still hides at 90 days and deletes 30 days later (OP287-03).

**For reconsideration.** Launch decision, `L0_PROJECT_IDENTITY.md` item 7, "monitoring is platform logs,
Sentry omitted, spend $0". It was right for a free game with no money. Since 13 Oct real money is
read from a bank, and the free-tier watchers in OP287-01 keep the $0 line.

**Hypotheses (not findings).**
- Two schedulers run for seconds during every deploy: there is no cross-process job lock (the grep
  found none) and the hourly memory sample doubles at deploys. Claims and idempotency keys probably
  make it harmless. Test: log process ids with each pass during one deploy.
- Railway's "18.5 GB outbound" for the period is far above the app's own writes; it may count all
  traffic, or the weekly dump, or Monzo reads. Read the usage page.
- The 60-second stalls look like a connection timing out through the pooler; the logs do not say.
- A Railway rollback to a `REMOVED` deployment may not be possible. Not tested (it would change production).

**Limitations.** Application logs reached only 03:01–09:07 today (5,000-line cap); HTTP logs 20:38 23 Dec to
09:02 today. No Vercel, Supabase or Railway dashboard, no sealed variable, no restore (no download), no
Railway notification settings, no B2 lifecycle rule. Railway units for CPU and memory are as its API
labels them.

**Probe log (all read-only).**
- `railway deployment list`, API and payments, 60 each (about 40 KB).
- `railway ssh` into the API container: one bucket listing, 9 keys, names, sizes and dates only; no download.
- Production reads through the pooler (`dbq.py`, read-only transactions, rolled back): job cadence (about 40 rows), push, inbox and preference counts for the one admin (about 10 rows, counts only), `pg_stat_statements` top 8 and long-wait rows, row-size averages, provider work, Monzo status columns (times only), size and connection counts. One 5-minute delta sample of the lock statement (2 reads). 0 idle in transaction afterwards.
- `railway logs` application (5,000 lines) and HTTP (217 requests); `railway api` metrics (178 hourly samples) and estimated usage (4 numbers).
- `gh run list` (400 runs) and `gh run view` for 44 failed runs; one log read for each of 3 runs.
- One web search for Playwright 1.61's Ubuntu 26.04 support. No paid model call: $0.
