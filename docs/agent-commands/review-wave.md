# /review-wave — full-app and delta reviews

The Coupon's own copy of the review-wave procedure, so that any agent follows the same steps:
Claude Code through its `review-wave` skill, and Codex, which reads `AGENTS.md` and this
folder. First written for the December 2026 review (`docs/review/2026-12-23/`).

## Cadence

- **Always on:** standing checks in CI and scheduled jobs, added from earlier reviews' findings
  (the "guards").
- **Monthly:** a delta review of what shipped since the last review, with 2–3 lenses chosen by
  what changed.
- **Occasionally:** the full panel, after a major phase or every 6–8 weeks.

A full panel should find design problems, not regressions a standing check could catch. So
every synthesis names which findings become guards.

## Where a review lives

- **Committed outputs:** `docs/review/<YYYY-MM-DD>/`, dated by the check-in day from a server's
  clock. Use numbered files: `00-scope.md`, one file per pass, then the roadmap, the
  follow-through and a `README.md` index.
- **Branch:** `chore/review-<date>`, in its own worktree under `.claude/worktrees/`. The shared
  checkout stays on `main`, because a release ships whatever it holds. One PR, opened by the
  synthesis and merged only on the owner's word.
- **Scratch and state:** `.local/review-<date>/` inside the review worktree (gitignored). It
  holds `STATE.md`, the pack, data extracts, captures and anything that shows how to break in
  or game the pot. Never a temporary system folder, which can be wiped mid-review.

## Hard rules

- **Read-only.** No code change, production write, deploy, credential or account. The only
  writes are the review's files on its branch and its scratch folder.
- **The repo is public.** Committed files carry roles ("member A", "the owner") and counts. No
  names, payment details, Monzo ids, screenshots or data extracts. An exploit recipe stays in
  scratch until the defect is fixed.
- **Production reads:**
  - through `railway` with the explicit production project, environment and service
    selectors (the CLI's default link is staging);
  - the database through the London session pooler, in read-only transactions,
    column-projected and windowed, with a watchdog on every script;
  - never `psql` with the connection string;
  - never a Monzo, odds-api.io or FotMob call without the owner's explicit OK, and never a
    Monzo token refresh. odds-api.io's 100 requests an hour are shared with the scheduler;
  - never the Supabase MCP, which is bound to a different product.
- **Quiet windows:** no production reads on a lock Saturday from 10:00 to 19:00 London time.
  Nothing a review recommends lands inside a protected window except through the fast lane.
- **Evidence labels on every finding:**
  - `observed`: production rows or logs;
  - `computed`: derived from production data by a script you ran;
  - `proved`: the real function driven with crafted inputs, or a test that fails when the fix
    is reverted;
  - `implemented`: read in the code.

  Unverified ideas go under Hypotheses. A ledger row, STATUS line or close-out note is a claim,
  not evidence.
- **Settled decisions** (ADRs and owner decisions in `docs/BUILD_PLAN.md`) are not re-argued.
  Cite them, with new evidence, under "For reconsideration".
- **Queued and parked rows** that cover a problem are re-verified against the code, not
  reported again.
- **Probe the real functions** from scratch scripts outside the app's source. Revert-the-fix
  tests run in a throwaway copy of the whole repository (`migrations/` sits at the root), never
  in the shared checkout.
- **Local browser checks:** override `apps/web/.env.local` first, because it targets another
  product's API. No Playwright spec anywhere under `apps/web` outside `e2e/`, including
  `.local/`. Vitest collects them and fails the gate.
- **Shell and dates:** never `cd`. Check the date against a server before stamping any record;
  the operator Mac's clock has moved backwards before.
- **Pacing:** at most two pass sessions at once. Write as you go, findings first. Resume from
  disk and never restart finished work. Stop every process you start.

## Steps

1. **Panel.** Write a one-screen app profile:
   - who uses the app;
   - its core decision;
   - what it changes outside itself;
   - its data;
   - whether it calls models;
   - where it runs;
   - what went wrong before.

   Choose about six lenses. Each earns its place by naming a harm no other lens would catch.
   For each, give its role and finding prefix, why it is here, 3–5 questions, what it reads and
   probes, and its model and effort. List the lenses rejected. The owner confirms.
2. **Check-in.**
   - Confirm `main` equals `origin/main` and that production serves it
     (`scripts/check-deploy-drift.sh`, and the live web bundle).
   - Read the last review and every one since, plus STATUS, the ADRs and the open head of
     BUILD_PLAN.
   - Check live state that could gate a pass.
   - Post the plan, then ask for production access, a paid-call cap and a batch number per
     pass. Wait for the go.
   - Create the branch and worktree, and commit `00-scope.md`.
3. **Pack.** In a new session on a cheaper model, write to `.local/review-<date>/pack/`:
   - `DIGEST.md` (≤ ~400 lines): the architecture now, decisions since, shipped work, queued
     items and open owner asks.
   - `LIVE.md`: a read-only live snapshot with the SHA and date.
   - `followthrough.md`: every earlier finding with its status and evidence, every earlier High
     checked in the code, and the last roadmap's coverage claim checked.
   - `data/`: shared extracts.
   - `COMMON_BRIEF.md`, one `lenses/R<n>.md` per pass, and each pass's launch line in
     `STATE.md`.
4. **Passes.** One new session each, at most two at once. Run mechanism lenses first and the
   UX lens last, unless dated work needs a lens sooner. Each reads the rules, the common brief,
   the pack and its brief, and nothing else up front. It writes at most ten findings in about
   200 lines, findings first, and commits only its own report.
5. **Fast lane.** If a pass confirms a defect hurting members now, re-check it against
   production and tell the owner with one recommended action. A fix that only adds caution may
   ship mid-review as its own batch through the normal gate, on the owner's yes. Anything that
   touches money, auth or data, or removes caution, waits for the roadmap.
6. **Synthesis.** In a new session on the strongest model:
   - re-verify every High and every headline number (and what each number counts);
   - write the roadmap (verdict and scorecard, how the app works now, work packages, coverage,
     guards, decisions) and the follow-through;
   - open the PR;
   - send the owner the roadmap as a file;
   - prepend one dated line to STATUS on the review branch.

   Decisions separate choices (judgement) from owner jobs and from what is already settled.
7. **Rows.** After the owner's go, write BUILD_PLAN rows from the roadmap, not from the passes.
   Group them in date order and give each a model and effort.

## The delta review

Scope is everything merged since the last review's SHA, plus the live state. Map the changed
paths to the 2–3 lenses with the most change or risk, and re-run the standing guards. Use one
session if the delta is small, two if not, with no pack. The output is one short report,
`docs/review/<date>-delta.md`, with at most ten findings. Escalate to a full panel if it finds
a High in a lens it did not run, or if the change touched settlement or money rules.
