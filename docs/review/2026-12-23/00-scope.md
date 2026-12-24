# Batches 285–291 — full-app review, December 2026

Opened Wed 23 Dec 2026 (23:32 GMT by a server's clock). Reviewed SHA `057c19f` (`main`, equal
to `origin/main`). At check-in production served it: API and payments both report `587ae33` at
migration `033`, and the three later commits reach neither image (drift check exit 0). The web
serves Batch 284's bundle `index-B0FVvRxW.js`, with production deployments for `a23d301` and
`057c19f`.

Since the last review (`eb18bcb`, 28 Sep 2026, `docs/review/2026-09-28/`): 495 commits on
`main`, Batches 169–284. Migrations 027–033. API source +23.5k lines, web source +22.6k. Tests:
backend 1,350 → 2,502, web 1,204 → 1,773, journey 1. A second service (`payments`) reads the
owner's Monzo account.

Built since then and never reviewed:

- two games a week (Group and Fantasy);
- pay to pick, with £1 weekly dues and the Monzo-backed payments service (ADR 0009);
- free football sources: odds-api.io past results and Wikipedia tables (ADR 0010);
- the Fantasy reserve (Batches 283–284). Members can first save a reserve on Sat 2 Jan 2027, and the first reserve week is Sat 9 Jan.

This review runs the review-wave procedure (`docs/agent-commands/review-wave.md`). Each pass is
its own resumable session, followed by a synthesis and a remediation roadmap. It is read-only.

## The app, in one screen

- **Who:** about a dozen friends in one live league. Every Saturday they play two games for a
  season pot of £1 a week each:
  - **Group:** one unique whole-fixture pick each, with no odds or points.
  - **Fantasy:** up to six priced picks, plus a reserve from 9 Jan.

  A second league stays on the legacy single-pick format. Members talk in a group chat, which
  the app cannot post to.
- **Core decision:** settle each pick on the score after 90 minutes (win, lose or void), and
  score a winner `round(frozen odds × 10)`. From 9 Jan, bring in the reserve for one void
  starter. Refuse a pick from a member whose dues are unpaid.
- **What it changes outside itself:**
  - It reads the owner's Monzo account (link payments and top-ups into the league's pot) and
    never moves money.
  - It sends web pushes to members and site admins.
  - It reads odds-api.io: 100 requests an hour and 500 a day for the whole deployment, shared
    between the scheduler and picks.
  - It reads league tables from Wikipedia.
- **Data:** display names, PIN hashes, push subscriptions, and payment records (payer names,
  amounts, Monzo ids). It also holds an OAuth token for the owner's personal Monzo account.
- **AI models:** none.
- **Where it runs:**
  - Railway, `europe-west4`, one replica each: the API and `payments`;
  - Supabase Postgres in London, in one project that also holds file storage;
  - Vercel for the web, which deploys every push to `main` (the API moves only on `/ship-prod`).

  Weekly `pg_dump` backups go to Backblaze B2 (EU).
- **What went wrong since September:**
  - Bet365 went paid-only in the middle of a round (31 Oct).
  - FotMob blocked the app (401 from 4 Dec, then a bot check).
  - The odds budget counter only ever fell (Batch 258).
  - Job passes waited on league locks and the connection pool (Batches 237 and 240).
  - The new source listed matches twice and stored clubs twice (279, 281).
  - Last season's cup ties were stored as this season (282).
  - A member's money was booked as the owner's, and cash was recorded for money nobody paid.
  - Two release uploads were cut off by the operator Mac's network.

## The panel

| Batch | Pass | Lens | Deliverable | Prefix | Model · effort |
|---|---|---|---|---|---|
| 285 | R1 | Code, architecture and test discipline | `01-code-architecture.md` | CR | Opus 5.5 · high |
| 286 | R2 | Security, privacy and the public repo | `02-security-privacy.md` | SP | Opus 5.5 · high |
| 287 | R3 | Operations and reliability | `03-operations.md` | OP | Sonnet 5.5 · high |
| 288 | R4 | Money, the ledger and member protection | `04-money-ledger.md` | MN | Opus 5.5 · high |
| 289 | R5 | Settlement, odds and football data | `05-settlement-data.md` | SX | Opus 5.5 · high |
| 290 | R6 | Product, UX and the member scorecard | `06-ux-scorecard.md` | UX | Sonnet 5.5 · high |
| 291 | — | Synthesis | `07-roadmap.md`, `08-follow-through.md`, `README.md` | — | Opus 5.5 · extra-high |

The pack (digest, live snapshot, follow-through and lens briefs) is built by Sonnet 5.5 · high
in the scratch folder and is not committed. Finding ids are prefix, batch and number, for
example `MN288-03`. Earlier ids (SEC-, CORR-, UX-, PERF-, OPS-, FEAT-, DES-, PIPE-) keep their
names in the follow-through.

### Why each lens is here, and what it asks

**R1 — Code, architecture and test discipline (CR).** The API and the web each grew by about
23k lines, and two formats run side by side with legacy rounds.

- What did the growth buy? Where are the overgrown modules, and which rules are duplicated
  between the legacy and two-game paths?
- Are the dues, settlement and reserve jobs idempotent across retries, redeploys and the
  clock?
- Would the tests fail if the ten riskiest fixes since 28 Sep were reverted?
- Does an older installed web client break against a newer API?
- Did any batch weaken a test or the gate? Are the agents' own instructions still true?

It reads and runs:

- size growth since `eb18bcb`;
- revert-the-fix in a throwaway copy, never the shared checkout, with the backend suite run once there;
- migrations 027–033 read for reversibility;
- the web's API schemas checked against real responses.

No production access.

**R2 — Security, privacy and the public repo (SP).** The repo is public, login is a 4-digit
PIN, and a service holds a token to the owner's bank account.

- Can any role reach a route or row it should not? This covers the new payments, two-game,
  member-weeks and reserve routes.
- Can a site admin who also plays read Fantasy picks before the lock?
- Is the Monzo token encrypted, scoped and never logged, and what would its theft expose?
- What do the public repo and its history reveal about members or money?
- Do row-level security, grants and secrets still hold on every host?

It runs the access matrix against a local scratch API (scratch Postgres, fake odds), a secret
and identity scan of every commit since `eb18bcb` and of the current tree, and dependency
advisories (OSV). In production it runs only the read-only security and grants audit, and reads
Railway variable names, never values.

**R3 — Operations and reliability (OP).** Saturday is the product, and it rests on one operator
Mac, one replica each and a shared budget of 100 requests an hour.

- For each failure class, who finds out and what do members see? The classes:
  - odds-api.io refused or out of calls;
  - Wikipedia down;
  - Monzo lapsed;
  - a crashed job;
  - a full database;
  - a failed or unrestorable backup;
  - the web ahead of the API.
- Did every job run on time since September?
- Is the latest backup recent and restorable?
- Is the release path safe?
- How do Supabase egress, Railway and B2 compare with their limits?

It reads the alert code against what the push rules really do, and job history from audit rows.
In production it reads Railway logs and the deployment list, read-only job and audit rows, and
the latest backup's listing, with no download.

**R4 — Money, the ledger and member protection (MN, new lens).** The professional is a
financial controller with a consumer-protection eye. £1 a week buys the right to pick, and the
app decides who has paid from the owner's Monzo feed.

- Does each member's ledger reconcile, week by week, with what reached the pot?
- Can a member who paid be refused a pick? The cases are matching lag, an unmatched card payer,
  a link change and Monzo's lapse.
- Can a member pick without paying?
- Is every money write applied exactly once, across the webhook, the five-minute read and the
  re-reads?
- Do screens and pushes about money agree with the ledger?
- Do ADR 0009's four rules still hold in code after two games and the reserve?

It drives the matcher, the dues pass and the paid-up check with crafted transactions in scratch
Postgres, and rehearses a Monzo lapse. In production it reads ledger, dues and payment rows
read-only, projected to the columns it needs; the reconciliation stays in the scratch folder.
It makes no Monzo call. If it needs the pot's balance, it asks the owner to read it from their
app.

**R5 — Settlement, odds and football data (SX, new lens).** The professional is a bookmaker's
settlement analyst. Settlement is the core decision, and since September its inputs have come
from free sources that list matches twice and mislabel seasons.

- Is every pick settled since 28 Nov right when re-derived from stored results?
- Do void, postponement, abandonment and the 90-minute rule match a bookmaker's standard rules
  and the About screen?
- Is the price a member sees the price stored and scored (2 dp shown, 4 dp kept, rounding)?
- Does the reserve come in exactly by its four rules, including two voids and a late
  postponement?
- Is a wrong result or a duplicate fixture caught before it scores?

It drives settlement, scoring and the reserve with crafted fixtures in scratch Postgres. In
production it reads picks, fixtures and results since 28 Nov read-only and re-settles them by
script. It may read public Wikipedia pages for a sample of tables. It makes no odds-api.io call.

**R6 — Product, UX and the member scorecard (UX, last).** Members live on their phones and in
the group chat, and the redesign and two games changed nearly every screen.

- Do Home, both games, pushes, the payment strip and About tell one story?
- Is every state said in words: unpaid, unpriced, results late, a data source off, Monzo
  lapsed?
- How does every line added since September read on a phone?
- Is it accessible in light and dark?
- The members' own words since September: fixed, partly fixed, or not?

It runs the production build against a local seeded stack (the project's end-to-end harness),
in Chromium at phone size, in both themes. Its scratch spec stays outside `apps/web`,
`apps/web/.env.local` is overridden, and nothing is created on production. Any member-level
scorecard stays in the scratch folder.

### Considered and rejected

- **AI and LLM engineering:** the app calls no model (no client in `apps/api/src` or `apps/web/src`).
- **A separate legal lens:** ADR 0009 settled licensing as a managed judgement. R4 re-checks
  its four rules in code and raises only new evidence, under "For reconsideration".
- **Statistics, or prices and deals:** the app tells members no measured effect and calls
  nothing a deal. Odds integrity sits in R5.
- **Performance:** a dozen members. Job timings go to R3; bundle size and first open go to R6.
- **The delivery pipeline:** split between R1 (test discipline, the agents' instructions) and
  R3 (the release path).

## The five questions

1. Is it correct and safe?
2. Is it honest with its user: does what they read match what the app decided and what the
   data shows?
3. Is it doing its job for the user?
4. Would a failure be noticed, by the app, the operator and the user?
5. Can it be run and changed cheaply?

**Weight most:** money, security and data integrity (real money flows through the app); the
four features never reviewed; anything that must be right before Sat 2 Jan 12:00, when members
can first save a reserve, or before Monzo's re-approval falls due (~14 Jan).

## Decisions at scoping (the owner, 23 Dec 2026, "Yes, go" to all five)

1. **Panel:** the six lenses above.
2. **Stages:** two, split at the weekly usage reset (Sun 27 Dec, 17:00 UTC).
   - Stage 1: check-in, pack, R2 and R4. It stops at 70% of the week or at Sat 26 Dec 10:00
     GMT, whichever comes first.
   - Stage 2: R5, then R1 and R3 together, then R6, then the synthesis. Decisions go to the
     owner by Wed 30 Dec.
3. **Production access:** read-only.
   - Railway logs, the deployment list and variable names, always with explicit selectors.
   - The database through the London session pooler: read-only transactions, column-projected
     and windowed, with a watchdog on every script.
   - No Monzo, odds-api.io or FotMob call, no token refresh, no Supabase MCP, and no write of
     any kind.
   - Paid calls: $0, because the app calls no model.
4. **Public repo:** the reports are committed. Anything that shows how to break in or game the
   pot stays in the gitignored scratch folder until it is fixed. Nothing is pushed before the
   synthesis, and the PR is merged only on the owner's word.
5. **Batch numbers:** 285–291 are reserved here only, with nothing written on `main`.
   Remediation rows start at 292 and are renumbered at synthesis if another session takes a
   number first.

## Live constraints

- **Quiet windows:**
  - Sat 26 Dec: Fantasy locks 12:00, Group 14:30, and results come from about 17:10. No production reads from 10:00 to 19:00 GMT.
  - Sat 2 Jan: the same quiet window. It is also when the reserve opens for saving, at 12:00.
  - Sat 9 Jan: the first reserve week scores.
- **Monzo:** the payments service's approval lapses around 14 Jan 2027, with a warning to site
  admins a week before.
- **Queued work:** Batch 211, a least-privilege database login for `payments`, is deferred to
  late January, after the re-approval. Batch 230, moving CI back to the newer Ubuntu image, is
  deferred. R2 and R3 re-verify both rather than re-report them.
- **Quotas:** odds-api.io is shared with the scheduler, so the review makes no call to it. The
  Supabase project's storage egress was over quota from 25 Aug; R3 re-checks it.
- **The repo has been public since it was created on 26 Jul 2026.**
- **The operator Mac:** about 6.7 GB of disk is free at check-in. Sessions stop when its lid
  closes.

## Guardrails

- The skill's `RULES.md` applies in full.
- **The review is read-only.** No code change, commit to `main` or deploy. The only writes are
  this folder on `chore/review-2026-12-23`, in the review worktree
  (`.claude/worktrees/review-2026-12-23`), and the gitignored scratch folder
  `.local/review-2026-12-23/` inside it. The shared checkout stays on `main`, because a release
  ships whatever it holds.
- **Production reads:**
  - read-only, projected and windowed, through `railway` with the explicit production
    selectors;
  - never `psql` with the connection string, which echoes the password when it fails;
  - never refresh the Monzo token.
- **Local browser checks:** override `apps/web/.env.local` first, because it points at a
  different product's API. No Playwright spec anywhere under `apps/web` outside `e2e/`,
  including `.local/`.
- **Shell and dates:** never `cd`. Check the date against a server before stamping any record.
- **Nothing personal in committed files:** no member names, payment details, screenshots or
  data extracts. Use roles ("member A", "the owner") and counts.
- **Pacing:** at most two passes at once. Each writes findings first, as it goes, and resumes
  from its own report after a usage stop. Stop every process you start.

## Pre-review findings (each seeded into a pass)

| Id | Label | Finding | Pass |
|---|---|---|---|
| P1 | observed | The GitHub repo has been public since 26 Jul 2026; no project record says so | R2 |
| P2 | observed | Untracked local agent settings still allow the Supabase server bound to another product, including its SQL tool, and a blanket shell allow (PIPE-01, open since September) | R2 |
| P3 | implemented | The agents' instructions are stale. AGENTS.md says Bet365 prices production (Betfair Sportsbook since 31 Oct) and counts 550 database tests (2,502 now). BUILD_PLAN calls the two-game format "inactive, local build only" (live since 23 Nov). STATUS dates its live table 10 Oct and its league data 24 Sep, and its open-batches and next lines name finished batches | R1 |
| P4 | implemented | Monzo's approval lapses around 14 Jan. What the paid-up check does to members who pay after the lapse, if re-approval slips past a Saturday | R4 |
| P5 | implemented | The old Monzo spike's leaked client secret still refreshed on 24 Oct; deleting that client is still on the owner's list | R2 |
| P6 | observed | `railway logs --since 24h` returned only the current deployment's lines (from 20:38 UTC on 23 Dec). Job history since September has to come from earlier deployments' logs or from audit rows | R3, pack |
| P7 | implemented | AGENTS.md is a protected file, so its pointer to this review's procedure waits for owner-approved gate maintenance | synthesis |

## Paid-call log

| When (UTC) | Pass | Purpose | Model | Tokens in / out | Cost |
|---|---|---|---|---|---|
| — | — | none | — | — | $0 |
