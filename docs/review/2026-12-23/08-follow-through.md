# What happened to the 28 Sep 2026 review's findings

The 28 Sep review (`docs/review/2026-09-28/`, reviewed SHA `eb18bcb`) registered 99 finding ids.
Batches 169–204 were built from it. This file gives each id's status at `057c19f`
(24 Dec 2026), with the six passes' corrections first. Evidence labels: `observed`
(production), `computed`, `proved` (a test that fails when the fix is reverted, or the real
function driven), `implemented` (read in code), `claimed` (a close-out note only).

## 1. In five lines

- **99 ids:** fixed 88 · open 1 (PIPE-01) · regressed 1 (PIPE-06) · decayed 1 (SEC-30) ·
  shipped differently 5 · accepted 3.
- **Corrected by this review's passes:** 10 ids and 2 leads (section 2). Two turned for the
  worse (SEC-30, PIPE-06), one guard was proved empty (DES-11), three were closed for good
  (SEC-29, OPS-13, PERF-19).
- **Evidence:** the pack counted 70 of 99 as `claimed` only. This review moved three of those to
  `proved` or `observed` (SEC-27, DES-11, OPS-13) and proved PERF-19. Most fixes are still taken
  on their close-out note.
- **Earlier Highs:** SEC-32, PERF-19, OPS-13 and DES-10 hold. DES-11 holds but its test no longer
  guards it. PIPE-01, the owner's local agent settings, is still open after five months.
- **The coverage claim** of 28 Sep ("every surviving finding has a batch, an owner action or an
  acceptance") was false for one id (PIPE-06) and held only by overlap for three (DES-01, DES-05,
  PIPE-02). This review's own claim is checked in `07-roadmap.md` section e: 42 of 42 placed.

## 2. The passes' corrections

| Id | Pack said | Now | Evidence |
|---|---|---|---|
| SEC-29 | data step status unknown | **resolved:** 0 of 20 memberships carry a name override | `observed` (R2) |
| OPS-13 | fixed, no proof a backup runs | **closed:** R3's bucket listing shows 5 Monday dumps, all at 04:00, growing to 2.15 MB | `observed` (R3) |
| DES-11 | fixed, claimed | **fixed, but its guard no longer guards:** with the fix reverted, the test still passes, because Tailwind 4 makes an opacity rule for any colour. Colours render right. Row 298 replaces the test | `proved` (R6) |
| PIPE-01 | open | **still open, and wider:** a blanket shell allow, another product's SQL tool allowed, its server enabled with no project pin | `observed` (R2) |
| PIPE-06 | open, no batch | **regressed:** the figures drifted again as predicted, and three new stale items joined (a venv path, "Eleven checks", the count file's header). Row 297 | `implemented` (R1) |
| SEC-30 | fixed; no npm advisory | **decayed:** 9 of 68 Python pins now carry advisories (7 critical), one of them reachable (SP286-01); npm has 22 (2 critical, dev tooling) | `computed` (R2) |
| PERF-19 | fixed, implemented | **fixed, proved:** its test fails when the fix is reverted | `proved` (R1) |
| PIPE-12 | shipped differently; red rate unchanged | **true count, wrong reading:** 33 of 46 red runs are approval commits, red by design; 2 real reds since 11 Oct; none closed out on red. Row 297 | `observed` (R1, R3) |
| DES-13, DES-14 | first price at 427 px | **shipped differently:** competitions start folded (Batch 259, the owner's choice), so the first price is a tap away | `observed` (R6) |
| "06:30 sync leaves no record" | no durable evidence | **it does leave evidence:** 18 tables stamped 06:30–06:31 on 24 Dec. But each run overwrites the last, so only the latest run is provable (row 296) | `observed` (R5, R3) |
| "`calendar` work stuck since 23 Nov" | a stuck job | **a state marker,** read by the entry-state code; not a queue item and not a defect | `implemented` (R3) |

Smaller confirmations: SEC-27 `proved` by R2's route walk; SEC-32 and SEC-28 accurate in code;
UX-25 holds on both games (`observed`, R6); UX-31 and DES-17 hold offline (`observed`); DES-10
holds at 20.5:1 in dark (`computed`); PERF-23's two limits are both real; OPS-18 moved three of
five top-of-hour jobs to :05; CORR-25's backfill is still unrun and now moot; CORR-13, 20, 21
and 23 are legacy-only and inert.

## 3. Status by family

### Security (SEC)
- **Fixed (9):** SEC-32 (High), SEC-27, SEC-28, SEC-29, SEC-31, SEC-22, and SEC-15, 18, 20 via
  their successors.
- **Decayed (1):** SEC-30 → SP286-01, row 292.
- **Accepted (1):** SEC-14.

### Correctness (CORR)
- **Fixed:** CORR-13, 19, 20, 21, 22, 23, 24, 25, 26, 27; CORR-14 and 15 via successors.
- **Accepted:** CORR-16 (the July season-label split). R5: 0 matches disagree with their label.

### Performance and operations (PERF, OPS)
- **Fixed:** PERF-16, 17, 18, 19 (High, proved), 20, 21, 22, 23; OPS-13 (High, observed),
  OPS-15, 17, 18, 19.
- **Accepted:** PERF-02 (one worker). It still holds at one live league, and it is also
  OP287-01's single point of failure.

### Product, UX, design (UX, DES, FEAT)
- **Fixed:** DES-10 (high), DES-11 (high; guard empty), DES-02, 03, 06, 08, 12, 15, 16, 17, 18,
  19, 20, 21, 22, 23; UX-14, 15, 18, 20, 21 to 33; FEAT-A10, A12, A13, A14, A15, B09, B10, B11, B12.
- **Shipped differently:** DES-01, DES-05 (no row named them; not measured again), DES-13,
  DES-14 (folded competitions).
- **Not re-driven by R6:** DES-12 (desktop leaderboard), FEAT-B09 (no season data on the rig),
  DES-18 (no iPhone), FEAT-A13 (admin screens).

### Pipeline (PIPE)
- **Fixed:** PIPE-02 (by overlap), 04, 05, 10, 11, 13, 14, 15, 16, 17, 18, 19.
- **Shipped differently:** PIPE-12 (close-out waits for green on the exact SHA; `main` red by
  design after approvals).
- **Regressed:** PIPE-06 → row 297.
- **Open:** PIPE-01 → owner job.

## 4. What the September review could not have seen

Batches 205–284 (80 rows) were specified outside any review: two games, pay to pick, the
payments service, free football sources and the reserve. This review is their first. Its 42
findings are in the six reports, merged into 34 problems and placed in `07-roadmap.md`.

## 5. Lessons for the follow-through itself

- A fix's test can outlive the reason it fails: DES-11's guard went empty with a toolchain
  upgrade (Batch 202) and nobody noticed. Revert-the-fix is the only proof.
- An advisory-free dependency set decays with time, not with commits: SEC-30 was true on 7 Oct
  and false by 24 Dec with no code change. Row 292's weekly check answers that.
- A queued owner action can sit for months: PIPE-01 since 30 Jul. The README lists it as an
  owner job with its exact steps.
