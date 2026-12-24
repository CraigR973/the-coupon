# Batch 285 — Code, architecture and test discipline review (December 2026 full review, pass R1)

**Pass R1** · reviewed SHA `057c19f` · lens: senior software engineer · read-only · paid calls:
none ($0) · no production access. Run Thu 24 Dec 2026 in a throwaway clone of the review
worktree, with scratch Postgres (`pgserver`) and the gate's own venv.

## 1. Summary

Grade **B+**. The code that makes the game's decisions is well built and well pinned. The gaps
are an error-path class fixed per site, one untested money guard, a CI signal that cries wolf,
and instructions that drift.

1. **Correct and safe?** Yes on the main paths. 8 of 9 risky fixes sampled fail their tests
   when reverted (`proved`). Two error paths answer 500 after the work has saved (CR285-01,
   `proved`), and the paid-up re-check under the lock is untested (CR285-02, `proved`).
2. **Honest with its user?** Mostly. CR285-01 is the exception: rarely, it tells someone a
   league or a join failed when it saved.
3. **Doing its job?** Growth bought two games, pay to pick, the payments service and the reserve:
   API source 27.6k → 50.1k lines (+82%), web 34.7k → 55.8k, API tests 35.4k → 64.5k. About
   4,000 lines of legacy game code and five jobs now serve no live league (CR285-05).
4. **Would a failure be noticed?** By the gate, yes: no skip or `.only` was added since 28 Sep,
   and the count ratchet holds. On `main`, no: 33 of 46 red runs are red by design (CR285-03).
5. **Cheap to run and change?** Yes for the two-game code, which the database keeps idempotent
   and isolated. Less so for the 57 hand-written format tests and for agents
   following stale instructions (CR285-04).

## 2. Findings (at most ten, Highs first)

No High or Med-High. Every risky fix sampled is pinned by a test that fails when it is
reverted, except one money guard (CR285-02). The defects are on error paths and in the
pipeline's signal, not in the game's core decisions.

### CR285-01 — Low-Med — Two "swallow the failure" paths read rows after a rollback, so a league created or an invite accepted answers 500 although it saved

- **Evidence:**
  - `proved` (a probe test in the throwaway clone, driving the real endpoints over HTTP
    against scratch Postgres):
    - **Create a league** with round population made to fail: the league, its admin
      membership and its audit row commit, then the handler rolls back and reads the league's
      id for its log line. The request raises `MissingGreenlet` instead of answering 201.
    - **Register through an invite** with the joined-league notice made to fail after its
      first statement (as a real notice fails, after writing): the account, membership, spent
      invite and refresh token commit, then the same read after rollback raises
      `MissingGreenlet`.
    - A notice that fails before touching the database does not trigger it, because the
      rollback then has nothing to undo. That is why ordinary tests never see it.
  - `implemented`: a third site has the same shape. The legacy pick save rolls back when
    recording a round's completion fails, then reads the league, round and member ids to
    schedule the fan-out. The pick has committed by then.
  - The class is known in this codebase: the pick save builds its response before the
    announcements "because a rollback expires every object", and the settlement announcer
    takes ids for the same reason. It was fixed per site, not as a class. This is the
    garmin-coach CR236-01 / CR327-02 pattern, found again.
- **What the user experiences:** a rare error that says the opposite of what happened. The
  organiser who creates a league sees a failure and may create it twice. An invited friend
  sees "something went wrong", then "that name is taken" on a retry, although they are
  already in the league. A member who completes a legacy round may read "it did not save".
  Triggers are rare: a failed round population, or a notice that fails mid-write.
- **Fix and cost:** S. At each of the three sites, read the ids into locals before the
  `try`, and add one test per site with the failing step patched to fail after a write (the
  probe's shape). As a class: a guard rule that refuses an ORM attribute read after
  `rollback()` in the same function is hard to write well; a short note in the agents'
  instructions plus the three tests is proportionate.
- **Where it goes:** new row after the reserve work; not before 2 Jan, no member is hurt now.

### CR285-02 — Low-Med — The paid-up re-check under the league lock has no test in either game

- **Evidence:** `proved` (revert-the-fix in the throwaway clone):
  - Making the shared paid-up refusal a no-op, together with the legacy one, fails 7 tests
    (Group 2, Fantasy 1, legacy pay-to-pick 4). The first check is pinned.
  - Removing only the **second** check, the one each two-game save makes again under the
    league lock just before it writes, fails **0 of 172** tests across the Group, Fantasy,
    reserve and weekly-fee suites.
  - That second check is the one R4 relies on ("checked again under the league lock at
    save", `04-money-ledger.md` §1). The first runs in its own transaction before a fresh
    price is fetched, so whatever changes the balance in between is caught only by the second.
- **What the user experiences:** nothing today; the check is in the code and correct. The
  risk is a future refactor of the save path dropping it with every test green, after which a
  member whose balance changed mid-save (an adjustment, a new week's due) could pick unpaid.
- **Fix and cost:** XS–S. One test per game: patch the quote fetch to record a −£1
  adjustment for the member, then expect 402 and no pick.
- **Where it goes:** fold into R4's money rows (MN288-01's row touches the same refusal).

### CR285-03 — Low-Med — `main`'s CI is red by design after every approval, so red carries no signal

- **Evidence:** `observed` (GitHub's run list for `main`, 28 Sep–23 Dec) and `computed`:
  - 361 `Quality` runs: 315 green, 44 failed, 2 cancelled (12.7%, as the pack found).
  - **33 of the 46** non-green runs are commits titled "approve … test-line changes", "gate
    maintenance" or "attest … approval". They fail by construction: the approval table lives
    inside the guard script, and the guard refuses any commit that edits the gate. The latest,
    23 Dec 12:03, failed with exactly that message.
  - Of the other 13, seven are the 30 Sep–1 Oct roll-out of the CI wait itself. The six since
    2 Oct are real: a rate-limit status race (3 Oct), a season-calendar insert (5 Oct), the
    seeded journey's timing (9 and 10 Oct, and the header race of 25 Oct, fixed in Batch 265),
    and a date-dependent weekly-fee test (23 Nov). Each of the three I traced was followed by
    a green fix before its batch closed out. **No close-out was pushed on red** in that sample.
- **What the operator experiences:** a red `main` roughly once per batch that changes a test
  line, which is normal and ignored. A real failure on `main` looks the same. The release path
  and close-out wait for green on the batch's own SHA, which is what saves it today.
- **Fix and cost:** S, but it is gate maintenance on a protected file, so it needs the owner's
  approval. Move the approval table out of the guard script into a data file the guard reads
  from `main`, so recording an approval no longer counts as "this batch changes its own gate".
- **Where it goes:** new gate-maintenance row; any quiet midweek.

### CR285-04 — Low — The agents' instructions are stale again (P3, PIPE-06 recurring)

- **Evidence:** `implemented`, read at `057c19f`:
  - `AGENTS.md`: odds "priced by Bet365 in production" (Betfair Sportsbook since 31 Oct);
    "550 Postgres-backed tests" and "800 passed, 550 skipped … at 1,350 tests" (the backend
    count is 2,502); "Eleven checks" (the gate has twelve since Batch 200); and it still hands
    out app-starter's venv for single-file runs, which its next paragraph says cannot collect
    the suite.
  - `docs/agent-commands/batch-verify.md` and `phase-closeout.md` repeat the 800/550 figure.
  - `STATUS.md`'s "Next" names Batch 275 (closed 23 Dec); `docs/BUILD_PLAN.md` still heads
    the two-game section "inactive, local build only" (live since 23 Nov).
  - The count file's own header says "exact counts through Batch 260" above a value set by 284.
  - PIPE-06 (28 Sep) had no batch; the figures drifted again as the 28 Sep review predicted.
- **What it costs:** an agent that trusts the instructions runs the wrong venv, quotes the
  wrong provider, or reads a green skipped run as meaningful. Memory notes already warn
  against all four, which is a sign the instructions are not doing their job.
- **Fix and cost:** XS. Delete the numbers rather than refresh them (point to
  `scripts/ci-test-counts.env`), name the provider once in STATUS only, drop the app-starter
  path. `AGENTS.md` is protected (P7), so it rides the same owner-approved gate maintenance
  as CR285-03.
- **Where it goes:** with CR285-03.

### CR285-05 — Low — The legacy single-pick game still runs for no live league, and keeping it costs every new query a filter

- **Evidence:**
  - `observed` (the pack, 23 Dec): one live league, on the two-game format; the last legacy
    round with picks settled 21 Nov; the other legacy league was deleted 11 Dec.
  - `computed` (line counts at `057c19f`): the legacy round, pick and settlement code is about
    4,000 lines in its main modules alone, a few shared helpers among them (round service
    1,890, pick router 1,075, round router 538, accumulator and completion 479), and the FotMob and API-Football adapters kept as
    fallbacks are another 1,700. Five scheduled jobs (open, lock, slate refresh, evening
    settlement, reminders) keep running for it.
  - `implemented`: every legacy read must say `format == "legacy"` itself, as a string
    literal. The code tests the week's format by hand 57 times in 18 modules (legacy and
    two-game filters together). Writes are safe either way, because migration 032's
    triggers refuse a legacy pick or round fixture on a two-game week (a sound fence).
  - R4's MN288-05 (the league fee setting no longer decides the weekly fee) is the same
    two-formats-at-once residue.
- **What it costs:** nothing a member sees. It is the main reason the API grew 82% since
  September while the product is one game for twelve people, and a forgotten filter on a new
  read would show a two-game week as a legacy round.
- **Fix and cost:** an owner decision first: keep legacy as a format a new league can choose,
  or freeze it as a read-only archive. If frozen: stop its jobs, keep its history reads, retire
  the FotMob and API-Football adapters (M, two or three batches). If kept: one named predicate
  instead of the string literals (S).
- **Where it goes:** for the owner's decision list; no date pressure.

### Grade basis

Grade **B+**. The two-game build is better engineered than the legacy code it sits beside:
fresh sessions per phase, idempotency and isolation enforced by the database, an additive
contract, and tests that fail when the risky fixes are reverted (8 of 9). Against that:
an error-path class fixed per site (CR285-01), one untested money guard (CR285-02), a CI
signal drowned by its own approvals (CR285-03), and stale instructions (CR285-04).

### Revert-the-fix results (question 3)

Each fix's core lines were reverted in a throwaway clone (`git clone --shared` of the review
worktree, never the shared checkout), its own tests run, and the clone restored.

| Fix (batch) | Reverted | Result |
|---|---|---|
| PERF-19 decimal context (183) | the raised precision | fails 1 of 8 — pinned |
| Paid-up refusal, both games + legacy (205, 222) | the refusal | fails 7 — pinned |
| Paid-up re-check under the lock (222, 224) | only the second check | **passes 172 — gap (CR285-02)** |
| 90-minute rule for cup ties (278) | read the headline score | fails 4 — pinned |
| A match listed twice counts once (279) | the twin check | fails 5 — pinned |
| One club in league and cups (281) | the exact-name join | fails 3 — pinned |
| Reserve recompute (283) | skip it before summing | fails 7 — pinned |
| Fantasy hidden until the lock (252, 270) | each of 3 gates, one at a time | fails 2, 2, 1 — each pinned |

Not run: SEC-32's route removal (R2 ran the access matrix), the Monzo matcher (R4 drove it),
DES-11's Tailwind test (needs the web's dependencies, which the worktree lacks and the shared
checkout must not lend), and the gate's trust anchor (a shell line, read instead).

### Near-optimal (no change recommended)

- **Two-game isolation and idempotency live in the database.** Migration 032 adds 15 unique
  constraints (one fee per member-week, one Group pick per member and per fixture, one Fantasy
  pick per slot and per fixture, versioned events, one operation per request target) and
  eight trigger functions on nine tables that refuse cross-format writes and edits to money rows. Jobs run with
  `coalesce` and one instance each. A retry or a redeploy cannot double-write.
- **One chokepoint for results.** Settlement, hand-entered results and corrections all go
  through one recompute, which applies the reserve before anything is summed.
- **Fresh sessions per phase.** The two-game save paths open a new session for each phase and
  re-check everything under the lock, so they do not carry CR285-01's risk.
- **The contract is additive.** The web takes JSON as typed data with no strict parsing, the
  API leaves the reserve keys out entirely when unset, and the service worker takes over at
  once (`skipWaiting`, `clientsClaim`). An older installed client ignores new keys; the worst
  case found is cosmetic (Hypotheses).
- **Migrations 027–033** each have a downgrade or, for 032, a deliberate forward-only refusal
  with a recovery runbook.
- **Test discipline holds.** No `skip`, `xfail` or `.only` was added to a test since 28 Sep (the
  guard refuses them); the largest test deletion (166 lines) removed tests for a removed
  feature (per-league names); the count ratchet stands at backend 2,502, web 1,773, journey 1.

## 3. Follow-through corrections (rows of the pack's table in this lens)

| Row | Pack says | Corrected to | Evidence |
|---|---|---|---|
| PERF-19 | fixed, implemented | fixed, **proved** (its test fails when reverted) | revert run |
| PIPE-12 | shipped differently; base rate did not fall (46 of 362) | 33 of the 46 are approval commits red by design; 6 real reds since 2 Oct, each fixed before its close-out in the 3 traced; none closed out on red. Signal problem, not a push-on-red problem (CR285-03) | GitHub runs, observed |
| PIPE-06 | open, no batch | open, recurred; widened to the app-starter venv path, "Eleven checks" and the count-file header (CR285-04) | implemented |
| PIPE-10 | fixed, implemented | confirmed: the full gate pipes `main`'s guard script into bash | implemented |
| PIPE-13 | fixed, claimed | fixed, implemented: the journey count (1) is in the ratchet file and the gate | implemented |
| DES-11 | fixed, claimed; R1 to revert | still claimed: the test exists (web suite), not reverted (no web dependencies in the worktree) | — |
| CORR-19 / CR236 class | "fixed as a class?" | the rollback-then-read class is **not** fixed as a class: 2 sites proved, 1 implemented (CR285-01) | proved |

PIPE-02, PIPE-14–17, PIPE-19 and UX-31 were not re-driven; the pack's labels stand.

## 4. Queued and parked items in this lens, re-verified

| Item | Verdict |
|---|---|
| Batch 230 (CI back to Ubuntu 26.04) | accurate: all three CI jobs pin `ubuntu-24.04`; Playwright is `^1.60.0`, below the 1.61 the row waits for |
| Batch 241 (two tests depended on run order) | closed 15 Dec; the full suite in the clone ran in the default order (result in section 5) |
| Batch 211 (payments login) | R2's; not re-checked here |

## 5. For reconsideration · Hypotheses · Limitations · Probe log

**For reconsideration.** None of the settled decisions is re-argued. CR285-05 asks a new
question (keep legacy as a live format or freeze it); it was never decided, because the second
league's deletion on 11 Dec is what made it askable.

**Hypotheses (not verified).**

- An installed app still running a bundle from before 23 Dec 20:38 UTC would list another
  member's reserve as a seventh pick in the after-lock week list (it carries slot 7 and a
  flag the old screen does not read). Cosmetic; the first reserves are saved on 2 Jan, by
  when any reopened app has Batch 284.
- The six failed API deployments of 22 Dec (pack, `LIVE.md` §1): nothing in the gate or the
  migrations at those SHAs explains them from the code side; R3 owns the release path.

**Limitations.**

- No production access (none needed). No web test was run: the worktree has no web
  dependencies and borrowing the shared checkout's would let the test runner write there.
- The CR285-01 probes and the reverts ran in a throwaway clone under shared load (load
  average 3–20 during the run). The full suite at `057c19f` below is the unreverted baseline
  for every revert; PERF-19's file was also re-run unreverted.
- "No close-out on red" was traced for 3 of the 6 real reds, not all 6.

**Full backend suite, once, in the clone at `057c19f`.** 2,502 passed, 0 failed, 0 skipped, in 21.5 minutes under
shared load: equal to the ratchet's 2,502, with every Postgres-backed test executing.

**Probe log.** No production query. GitHub: one `gh run list` (361 runs on `main` since 28 Sep)
and 7 `gh run view --log-failed` reads. Local only: 2 rollback probe runs, 10 revert runs (3 more
aborted on a wrong test-file name, nothing run), 1 baseline run and the full suite, each against its own throwaway `pgserver` cluster. Paid calls:
none ($0).
