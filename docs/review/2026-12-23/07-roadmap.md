# Batches 292–307 — remediation roadmap (December 2026 full review)

Synthesised Thu 24 Dec 2026 (09:50 GMT by a server's `Date` header) from six passes at `057c19f`.
Production served `587ae33` at migration 033 throughout. Pass reports: `01-` to `06-`; scope:
`00-scope.md`; what happened to the September review: `08-follow-through.md`; front page:
`README.md`. Evidence labels as in the passes: `observed`, `computed`, `proved`, `implemented`.
Spend: $0 (no paid call).

## a. The verdict and the scorecard

**B−.** The game's decisions and its money are right: 260 of 260 picks re-settle the same and
the ledger reconciles to the penny. What surrounds them is weaker: a dependency with critical
advisories that a stranger can reach, platform keys nobody sealed, and alarms that only the API
itself raises, to one phone.

| Question | Grade | In one line |
|---|---|---|
| Correct and safe | B− | core rules right; one High exposure, two over-reaching keys |
| Honest with members | B | a Monzo lapse, a late match and an old debt have no words |
| Doing its job | B+ | every job on time; payments land in a median 1 s |
| Failure noticed | C | nothing outside the API watches it; no job record; a wrong result settles silently |
| Cheap to run and change | B | 4% CPU, $0; legacy code and hand-built money repairs cost the most |

| Pass | Grade | In one line |
|---|---|---|
| R1 code (285) | B+ | 8 of 9 risky fixes pinned; one money guard untested |
| R2 security (286) | C+ | the app's own access control holds; what surrounds it does not |
| R3 operations (287) | B− | everything runs on time; nobody would hear if it stopped |
| R4 money (288) | B | exact to the penny; the exception paths are unbuilt |
| R5 settlement (289) | B+ | every pick right; a late or wrong provider waits for the owner |
| R6 product (290) | B | accessible and plain; states it never names |

**Re-verified by the synthesis (24 Dec, 09:50–09:52 UTC):**

| Finding | Check | Result |
|---|---|---|
| SP286-01 High | public sign-up status | open (`observed`) |
| SP286-01 | code path to the library | reached by any signed-in account (`implemented`) |
| SP286-01 | OSV, pinned version | critical advisories, all fixed upstream (`computed`) |
| SP286-01 | advisory check in CI | none in any workflow or script (`implemented`) |
| SP286-02 Med-High | grants and key | `service_role` reads and writes 42 of 42 tables; Data API live; key unsealed (`observed`) |
| MN288-01 Med-High | approval date | approved 16 Oct 21:32:44 UTC, lapses **Thu 14 Jan 21:32 UTC** (`observed`) |
| MN288-01 | refused read | a 403 leaves the link "connected"; only a refused refresh asks for reconnect (`implemented`) |
| OP287-01 Med-High | readiness and restarts | readiness runs `SELECT 1`; 3 restarts then down; 1 admin, 1 push route (`implemented`, `observed`) |

Every pass's headline number was checked for what it counts. Two needed a note: R2's "86 GHSAs"
counts all 9 flagged packages, not only the one on the reachable path; R1 and R3's "46 red runs"
include 33 approval commits that are red by design.

## b. Happening now, and before Sat 9 Jan

- **No defect is hurting a member today.** No paid member has been refused; no pick is wrong.
- **The High is open.** Production's sign-up is open and the fix is a dependency bump (row 292).
  The owner declined switching sign-up off in the meantime (24 Dec).
- **Sat 26 Dec and Sat 2 Jan:** quiet windows, 10:00–19:00 GMT. Nothing ships on either day.
  Members can first save a reserve at 12:00 on Sat 2 Jan.
- **Thu 7 Jan, about 21:32 UTC:** Monzo's approval warning reaches the site admin.
- **Sat 9 Jan:** the first reserve week, and probably the FA Cup third round. A called-off match
  and an extra-time tie both wait for the owner today (rows 294, 295).
- **Sun 10–Wed 13 Jan:** the owner re-approves Monzo. **Thu 14 Jan 21:32 UTC** it lapses
  otherwise, and on **Sat 16 Jan** members who pay would be refused with no reason.

**Releases.** The API ships only on `/ship-prod`; the web ships on every close-out push.

| Release | Rows | When |
|---|---|---|
| A | 292 | Tue 29–Wed 30 Dec |
| B | 293, 294, 295 | Tue 5 Jan |
| C | 296 with migration 034 | Wed 6 Jan |

Capacity: each Opus 5.5 · high batch costs about 10–15% of a week's limit, so A and B fit the
week from Sun 27 Dec and C the week from Sun 3 Jan.

## c. How the app works now

```
Members' phones (web app, Vercel)
   │ 4-digit PIN → token
   ▼
API (Railway, 1 replica)
 ├ routes: picks, money, admin
 ├ scheduler in the same process:
 │  open/lock, settle, dues, 06:30 sync,
 │  Monday backup → Backblaze B2
 ├ odds-api.io (100 calls/h, shared)
 └ Wikipedia tables
   │ one Postgres login, bypasses RLS
   ▼
Supabase Postgres (London)
   ▲
payments (Railway) ── reads the owner's
                       Monzo every ~5 min
Alarms: API process → push → 1 phone
```

The API is the only thing that notices anything. It settles from one provider feed, refuses a
pick from the ledger alone, and raises every alarm itself. The payments service is the only
holder of the Monzo key and only reads.

| Doc says | Code or production says |
|---|---|
| RLS forced on 42 tables | true, but both app logins bypass it (SP286-02) |
| Bet365 prices production (AGENTS.md) | Betfair Sportsbook since 31 Oct |
| two games "inactive, local build only" (BUILD_PLAN) | live since 23 Nov |
| second league "stays legacy" (STATUS) | deleted 11 Dec; one live league |
| scheduler runbook times | discovery 06:05, settlement daily; three jobs missing (OP287-08) |

## d. Work packages

Dispositions: **do now** (292–296), **next** (297–299), **after 16 Jan** (300–307),
**decision-gated** (294, 303, 306), **owner job**, **defer with trigger**. Sizes: XS under an
hour, S half a day, M a day, L more.

| Row | Fixes | Deadline |
|---|---|---|
| 292 | SP286-01 | ships by Wed 30 Dec |
| 293 | MN288-01, SP286-04, UX290-02, CR285-02 | live by Thu 7 Jan |
| 294 | SX289-01, UX290-01, SX289-06 | live by Thu 7 Jan |
| 295 | SX289-02, SX289-03 | live by Thu 7 Jan |
| 296 | OP287-01, -02, -03 | Wed 6 Jan |
| 297 | CR285-03, -04, OP287-05, -06, -08, SP286-07 | quiet midweek |
| 298 | MN288-06, UX290-04 to -08 | none; with 294 if same week |
| 299 | UX290-03 | none |
| 300 | MN288-02, -03 | after 16 Jan |
| 301 | SP286-06, -08 | late Jan, with Batch 211 |
| 302 | CR285-01 | after 9 Jan |
| 303 | SP286-05 | after 16 Jan |
| 304 | SX289-04 | after 9 Jan |
| 305 | SX289-05 | none |
| 306 | CR285-05, MN288-05 | after 16 Jan |
| 307 | MN288-04 | after 16 Jan, low |

### 292 — Bump the flagged dependencies and watch advisories in CI (High)
- **Fixes:** SP286-01; SEC-30 (decayed). `computed`, `implemented`, `observed`.
- **What:** bump the 9 Python pins that carry advisories (at least one is a major-version
  step); add an early refusal on the affected route (detail withheld in scratch until
  shipped); add an advisory workflow that runs OSV over
  `requirements.txt` and the pnpm lockfile on every push and weekly, failing on critical.
  The web's two shipped npm advisories ride with 297, because the web's package file is protected.
- **Size, model:** S–M · Opus 5.5 · high. **Depends on:** nothing.
- **Deadline:** shipped by Wed 30 Dec (Release A), before Sat 2 Jan.
- **Needs:** no migration · `/ship-prod` · no protected file (a new workflow; `ci.yml` untouched).
- **If it slips past Thu 31 Dec:** switch public sign-up off until it ships (decision 2).

### 293 — Monzo: guard the reconnect, and say the lapse in words (Med-High)
- **Fixes:** MN288-01 (b, c), SP286-04, UX290-02, CR285-02. `proved`, `implemented`.
- **What:** refuse any Monzo user but the owner's, in every link state; start a connect only
  from a one-time token minted on a site-admin route; the owner's Payments card advises "record
  cash only for money nobody paid through the link"; a member line on the pay strip while the
  link is failing, from a flag on the API; a runbook line for reversing double credit after a
  gap; one test per game for the paid-up re-check under the lock.
- **Size, model:** M · Opus 5.5 · high. **Depends on:** nothing.
- **Deadline:** live by Thu 7 Jan (Release B), before the re-approval window opens Sun 10 Jan.
- **Needs:** no migration expected (check at batch-start) · `/ship-prod`, both services ·
  your exact-line approval if a pinned copy line changes.

### 294 — Called-off matches: a written void rule the app applies (Med)
- **Fixes:** SX289-01, UX290-01, SX289-06. `implemented`, `observed`.
- **What:** the rule from decision 3 on About, the reserve tile and the runbook; Monday 00:00
  voids any leg still pending on an unplayed match and pushes the admins, and a later result for
  a match played on the day comes in as a correction; "A result is late. The organiser has been
  told." on Home and both games once a locked pick waits 4 h past kick-off; an unused reserve
  stops holding the league's week open once every starter is settled and none is void.
- **Size, model:** M · Opus 5.5 · high. **Depends on:** decision 3.
- **Deadline:** live by Thu 7 Jan (Release B). Fallback for 9 Jan: the owner voids by hand from
  Admin → Results; the runbook line can land on its own.
- **Needs:** no migration · `/ship-prod` · exact-line approval for pinned Home and About phrases.

### 295 — Results that disagree, or include extra time, wait for a person (Med)
- **Fixes:** SX289-02, SX289-03. `computed`, `implemented`.
- **What:** a finished tie with extra time but no 90-minute score stays pending and pushes the
  admins; a daily read-only job after the 06:30 sync re-settles last week's legs against the
  stored past results and pushes the admins on any disagreement, with no provider call.
- **Size, model:** S–M · Opus 5.5 · high. Adds caution only, so the fast lane may take it.
- **Deadline:** live by Thu 7 Jan (Release B), before the first January cup weekend.
- **Needs:** no migration · `/ship-prod` · no protected file.

### 296 — Job records, a scheduler heartbeat, alarms that cannot go missing (Med-High)
- **Fixes:** OP287-01 (code half), OP287-02, OP287-03; OP287-05's drift check. `observed`, `implemented`.
- **What:** one row per job (last start, finish, result, error class, counts), written by a
  wrapper; the scheduler honours each pass's success flag; a scheduler-freshness health route
  for the owner's uptime check; alarms when a job is silent twice its interval, the backup is
  silent 8 days, or no weekly dues exist by Monday 00:30; inbox copies of the backup, discovery
  and table alarms; the deploy-drift check run on a schedule (a new workflow).
- **Size, model:** M · Opus 5.5 · high. **Depends on:** the owner's uptime monitor (owner job).
- **Deadline:** Wed 6 Jan (Release C), so the heartbeat watches the re-approval.
- **Needs:** **migration 034** (additive; decision 4) · `/ship-prod` · no protected file.

### 297 — Gate and instructions that stay true (protected files)
- **Fixes:** CR285-03, CR285-04, OP287-05 (doc lines), OP287-06, OP287-08, SP286-07; P3, P7,
  PIPE-06 (regressed); 292's npm half. `observed`, `implemented`, `computed`.
- **What:** move the approval table out of the guard script into a data file read from `main`,
  so approval commits stop turning `main` red; drop the test counts from the instructions and
  point to the count file; name the odds provider once; refresh STATUS's live table, the
  BUILD_PLAN heading, the scheduler and rollback runbooks; add the upload timeout and "record
  failed uploads" to `ship-prod.md`; point AGENTS.md at the review procedure; add a note on
  reading ids before a rollback (CR285-01's class); redact the two names in the tree (and three
  member profile ids the synthesis found in old code and notes, `computed`), and add a gate step
  that checks staged text against a gitignored name list; bump the two npm advisories.
- **Size, model:** S–M · Opus 5.5 · high. **Depends on:** decision 5.
- **Deadline:** any quiet midweek, best after Release B.
- **Needs:** no migration · no `/ship-prod` · **protected:** AGENTS.md, the guard script,
  `ci-local.sh`, `phase-closeout.md`, the web's package file.

### 298 — Copy: About, the Group screen, money words, the iPhone hint, saved-pick notices
- **Fixes:** MN288-06 with UX290-05, UX290-04, -06, -07, -08; DES-11's void guard. `implemented`, `observed`, `proved`.
- **What:** "Pay what you owe, including any earlier weeks, before you pick in either"; a Prize
  paragraph from the money card; "Didn't pick:" after the lock and a plain footer; one money
  format, "credit", "Round", 2 dp accessible names; the installed app's notification path;
  saved-pick notices that clear after about 3 s; replace DES-11's guard test with one that fails.
- **Size, model:** S · Sonnet 5.5 · high. Web only.
- **Depends on:** the owner's iPhone label check (UX290-04). **Deadline:** none.
- **Needs:** exact-line approval for pinned phrases · no `/ship-prod`.

### 299 — Home and the week bar agree on what is due
- **Fixes:** UX290-03 (`observed`, `computed`). Revisits Batches 239 and 243 ("Fantasy wants all six").
- **What:** "Fantasy open" rather than "Pick required" when only Fantasy is short; count down to
  the unfinished game; "Opens Sat 03:00" for a Group game not yet open.
- **Size, model:** S · Sonnet 5.5 · high. Web only. **Deadline:** none, not Sat 2 Jan.
- **Needs:** exact-line approval for Home test phrases.

### 300 — Payments through an old link; refunds and reversals
- **Fixes:** MN288-02, MN288-03 (`proved`). Queue a payment through a league's earlier link for
  the owner; write a reversing adjustment when a recorded payment turns declined or reversed.
- **Size, model:** S–M · Opus 5.5 · high. **Deadline:** after Sat 16 Jan (keep the reader still
  across the re-approval); trigger: any link change. **Needs:** migration only if earlier link
  ids need a column (check at batch-start) · `/ship-prod`, payments.

### 301 — An audit row for every money and admin action; no deleting a league that holds money
- **Fixes:** SP286-06, SP286-08 (`observed`, `implemented`).
- **Size, model:** M · Opus 5.5 · high. **Deadline:** late Jan, beside Batch 211.
- **Needs:** **migration 035** (new action types; owner go) · `/ship-prod`.

### 302 — Errors that say "failed" after the work saved
- **Fixes:** CR285-01 (`proved`). Read ids before the `try` at three sites; one test each.
- **Size, model:** S · Sonnet 5.5 · high. **Deadline:** after 9 Jan. **Needs:** `/ship-prod`.

### 303 — A stronger sign-in for the site admin only
- **Fixes:** SP286-05 (`implemented`, `computed`). A 6+ digit PIN for the site-admin role;
  members keep 4 digits. **Depends on:** decision 2.
- **Size, model:** M · Opus 5.5 · high. **Deadline:** after 16 Jan. **Needs:** `/ship-prod`.

### 304 — Corrections stop reporting a reserve change that never happens
- **Fixes:** SX289-04. S · Sonnet 5.5 · high. After 9 Jan. `/ship-prod`.

### 305 — Stop serving eight stale competitions as current
- **Fixes:** SX289-05. S · Sonnet 5.5 · high. No date. `/ship-prod`.

### 306 — The old single-pick game: freeze it, or name its filter
- **Fixes:** CR285-05, MN288-05, UX290-08's legacy panel. **Depends on:** decision 6.
- **Frozen:** stop its five jobs, keep its history readable, retire two old football adapters
  (M, two or three batches). **Kept:** one named check instead of 57 hand-written ones, and the
  fee fixed at £1 while two games are on (S). Opus 5.5 · high. After 16 Jan. `/ship-prod`.

### 307 — Reassign an owner top-up in one step
- **Fixes:** MN288-04 (`observed`). M · Opus 5.5 · high. Low priority, after 16 Jan. `/ship-prod`.

### Owner jobs, deferrals and queued items
- **Owner jobs:** SP286-02 (close the Data API), SP286-03 (seal keys), SP286-09 (delete the July
  spike folder and client), PIPE-01, MN288-01's re-approval, OP287-01's uptime monitor. See README.
- **Defer — OP287-04** (egress): trigger, the owner's figure above 80% of the cycle, or any
  restriction notice; then narrow the minute-level fixture reads (S).
- **Defer — OP287-07** (slow reads, hourly 60 s stalls): trigger, a member complaint, or 296's
  durations plus one read-only lock sample on a Saturday.
- **Batch 211:** accurate, case stronger; add a read-only operator login (SP286-03). Late Jan.
- **Batch 230:** keep deferred; the Playwright blocker may be gone; trigger, GitHub retiring 24.04.
- **Season-calendar backfill:** close it; moot with no legacy league.

## e. Coverage, guards, reconsideration

**Coverage:** 42 findings. 37 sit in rows 292–307, 3 are owner jobs only (SP286-02, -03, -09;
-03's login half folds into Batch 211), 2 are deferred with a trigger (OP287-04, -07). None is
unplaced. After merging the same problem found twice, 34 distinct problems remain:

| Merged problem | Finding ids | Row |
|---|---|---|
| The void rule | SX289-01, UX290-01 | 294 |
| The Monzo lapse | MN288-01, SP286-04, UX290-02 | 293 |
| Protected files | CR285-03, CR285-04, OP287-06, OP287-08 | 297 |
| Silent failure | OP287-01, OP287-03 | 296 |
| The About page | MN288-06, UX290-05 | 298 |

CR285-02 (the money guard test) is its own finding and rides in the money row, 293.

**Guards** (what stops each class coming back):

| Row | Standing check |
|---|---|
| 292 | advisory workflow on every push and weekly; a test that the route refuses early |
| 293 | tests: another Monzo user refused in each state; a start without a token refused; 402 under the lock |
| 294 | tests: Monday voids an unplayed leg; a late result corrects; reserve settles out |
| 295 | the daily result cross-check job itself |
| 296 | overdue alarms (job, backup, dues); external uptime check; scheduled drift check |
| 297 | the name-list gate step; approval commits report their own status |
| 298–299 | vitest pins the new phrases; DES-11's replacement test |
| 300 | tests: unknown-link payment queued; declined update reversed |
| 301 | a route walk that fails when a money or admin route writes no audit row |
| 302 | one test per site, failing step patched after a write |
| 303–307 | each row's own test (PIN length, correction idempotency, table bounds, legacy jobs, paired entries) |

**For reconsideration** (settled decisions with new evidence, all in the decisions):
open self-sign-up (22 Aug; declined interim switch-off 24 Dec) and 4-digit PINs (decision 2);
ADR 0009's "the owner never tops up for others" (three exceptions; row 307); the launch's
"platform logs only" monitoring line (row 296 keeps $0).

**Settled and not re-raised:** the 5 Dec extra-time legs (owner, 20 Dec: those points stay; R5
found two more legs under the same decision); the prize-fund gap (owner decision 4, 14 Dec);
names in history (owner, 22 Sep: tree only).

**Hypotheses:** two schedulers overlap for seconds at each deploy (R3); a provider "suspended"
for a brief stoppage would void at once (R5); an old installed app shows a reserve as a seventh
pick (R1, cosmetic, moot by 2 Jan).

**Limitations:** see README, "What wasn't covered".

## f. Decisions for the owner

Seven, numbered in `README.md` with a recommendation, the reason and the cost each. In short:
1 go for 292 now · 2 sign-up and the admin PIN · 3 the void rule · 4 migration 034 ·
5 protected-file approval · 6 the old single-pick game · 7 which rows to build.

## g. Draft ledger rows

The sixteen packages in section d are the draft rows. `/review-wave rows` writes them into
`docs/BUILD_PLAN.md` only after the owner's go, with corrections to Batches 211 and 230 and the
backfill's closure where their own batch-start reads them.
