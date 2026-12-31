# The Coupon — build plan

## Product contract

The Coupon is a private weekly football game for friends. A member may play in
several leagues at once; each league owns its games, rules and payment credit.

### Legacy format — currently live

The following contract remains the default and preserves existing rounds:

- A league owns its rounds. Each round covers that league's weekly fixture
  window — a range in Europe/London, defaulting to the single Saturday 15:00
  kick-off the product started with.
- Each member of a league claims one selection per round.
- A claim is unique within its league. Under `selection` scope it takes one
  `(fixture, market, outcome)`; under `fixture` scope it takes the whole game.
- A league offers `MATCH_ODDS`, `BOTH_TEAMS_TO_SCORE`, or both, across all UK
  competitions or an explicit subset of them.
- Picks lock `lock_offset_minutes` before the window opens — 14:30 under the
  defaults — and open `pick_open_offset_minutes` before it, or as soon as the
  round is discovered when the league announces no opening.
- Odds are read from the configured provider and frozen when the pick is
  submitted.
- A winning pick scores `round(odds × 10)`; a losing pick scores zero; a void
  pick scores nothing rather than counting as a loss.
- Both markets settle on the score after 90 minutes and stoppage time, which is what
  the odds are for. Extra time and penalties never count, in either format (owner,
  20 Dec 2026; Batch 278).
- Standings are the season sum of settled pick points within a league. Across
  leagues, points and win rate aggregate; rank does not.
- The combined coupon multiplies every member's frozen odds for one league's
  round.
- The product is for points and fun and never places a wager. One bounded exception
  (ADR 0009): a league may require a per-round entry fee towards a season prize. Fees are
  paid to the organiser's Monzo payment link. The app records them and refuses an unpaid
  pick, and it never holds or moves money.

### Two-game format — live since 23 Nov 2026

The approved future format has one football-week parent, labelled by Saturday,
with independent group and fantasy children. The parent format is immutable;
legacy picks, deadlines, fees, results and points are never reinterpreted.
Concrete methods, snake_case fields, refusal codes and F/C/Q acceptance mapping:
`docs/two-games-per-week-api-contract.md` (Batch 219).

- Group: Saturday 15:00 London fixtures only; 14:30 lock; one contribution/member
  and one whole fixture across the group. No odds or points. Voids are neutral;
  all-void is void; zero picks is “No coupon”; incomplete participation is valid.
- Fantasy: Saturday 12:30 through Monday 00:00 exclusive, London; Saturday noon
  lock; up to six independently saved different fixtures/member. Members may
  overlap and either game may use the same selection. Partial entries count.
  Each winning leg adds the existing rounded frozen-odds × 10 points; losses
  and voids add zero. Existing season points continue exactly once.
- Fantasy also draws from the Spanish, Italian, German and French top flights,
  whatever a league's British competition list says; Group and legacy rounds
  stay British (owner, 26 Nov 2026; Batch 255).
- Next fantasy opens at the preceding eligible Saturday noon, using London
  calendar arithmetic across DST. Confirmed breaks require recorded schedule
  evidence; empty provider data alone proves no break. Home exposes every
  actionable game, current results and next entry, including mixed legacy/new.
- Every active member owes £1 each Monday-to-Monday London calendar week,
  labelled by its Saturday, regardless of entries, fixtures, skips, results or
  suspension. Joining is inclusive and departure exclusive. Early entry owes
  through its target, including intervening weeks; unique weekly obligations
  share existing pooled FIFO credit. Preserve already-owed and legacy fees.
- Default-disabled installation and exact league/week gates precede all new
  games, billing, notices and provider workers. Suspension stops entries and
  openings, retaining settlement, corrections, history and weekly billing.
  Local acceptance, production shipment and exact-week activation are separate.

## Architecture

The FastAPI backend owns auth, leagues, the weekly slate, pick uniqueness,
settlement, standings, notifications, and scheduled jobs. PostgreSQL is the
source of truth. The React PWA consumes snake_case `/api/v1/` JSON.

```text
React PWA / invite / inbox
  └─ [INACTIVE: exact server-enabled game cards]
     Home: date hero + one slim totals row; one card per league (summary order)
       two-game card: one week, the earliest not final (/me/games): countdown, Fantasy
       and Group rows, £1 chip, one button; next week's open Fantasy as one line;
       then last result, standings, archive (cross-league summary)
       single-game league: its old card
     Game screens: week bar (Home · ‹ week › · archive; dot = next Fantasy open), then
       Group | Fantasy for that week; one status line, rules line + How it works sheet
     Games tab and links without a week: Home's week (this week until final)
     Fixture rows, both games: clubs with position and form, kick-off between, then
       Home | Draw | Away buttons (Group: + both-score sheet); competitions open under
       sticky headers with jump chips; unpriced Fantasy fixtures fold into one row
     Group: status card (your pick first, Change; a dot per member, who's still to pick),
       then one coupon card (fold, legs with initials, copy for the chat in its header)
     Fantasy picks: one card of six tiles (tap a held one to remove; "+ Pick" to the
       fixtures); slim bar: n of 6 · up to N pts · Review
     Fantasy slip: tapped price → held fixture's slot, else first free slot
     own price tapped again, or a slot's Remove → replayable DELETE (revision + operation id)
     archive: the list behind the week bar / retained results
     authenticated shell → member-bound per-target operation queue
     exact readback → same operation PUT → authoritative refresh → ready
     fresh named-price consent → new operation; per-slot results poll
     canonical season table retains legacy points + Fantasy legs once
     route changes retain pending choices; logout discards member queue
           ↓ /api/v1, explicit league + week + game + slot
FastAPI + scheduler ─────────────────── payments service
           ↓                            Monzo reads only
PostgreSQL ← pooled ledger / FIFO credit ────────┘
  ├─ legacy gameweeks → legacy picks → existing results / points
  └─ [INACTIVE: installation + exact league/week gates]
     site admin / operator command → audited rollout row · suspend · resume
       untouched check → untouched legacy rounds retired in the same commit
     football-week parent (immutable format)
       ├─ group child → exact UUID / revision / accepted-operation replay
       │  short validation → independent fee commit → atomic unpriced claim
       │  Fixture SHARE + final deadline → group result
       ├─ fantasy child → six addressed slots / revision / operation replay
       │  short auth + validation → independent fee → lazy fresh quote
       │  actual source/bookmaker + exact price ≤60s → atomic slot
       │  final deadline / Fixture SHARE → leg / week / season points
       └─ membership intervals → Monday catch-up / early entry → £1 due
          independent financial commit → same ledger / pooled FIFO
     member deletion barrier → sorted league locks → exclusive departure
     batched repeatable-read / read-only target cards → no browsing due
     game reads: one read-only snapshot, no league lock; saves keep the lock
     all actionable children + parent-key archive → exact destinations
     member/week form (aggregate then limit) / shared season totals
     API-only payment receipt context → same FIFO / one receipt per payment
     rolling attempt admission → commit → HTTP (all callers / retries)
     paginated shared census → snapshots / real fixtures
     discovery setup: short batched transactions, league lock only for a new parent
     settlement finalise / lifecycle: a league's lock only when it has work due
     short token-fenced leases → refresh-owner-only client / shared quotes
     DB-only quote browse → caller session / no provider acquisition
     distinct picked fixture → leased result chunk → independent commit
     league locks → generation / token / Fixture SHARE → accepted results
     legacy + fantasy leg UNION ALL → continuous season totals
     game/week/version + sequenced legacy facts → policy / inbox / claim commit
     closed DB session → allowed push → recorded outcome (receipt unproven)

API boot migrates; payments never migrates and requires matching image head.
Local build → tested recovery point → API/payments same-head shipment (off)
            → web release → separately approved exact-week activation
```


The public preview exposes only league name, inviter name and active member
count for a valid unspent token. Registration or an authenticated claim creates
the membership; the preview never does. The join page continues without the
preview while the new API route is unavailable.

League events are copied once per eligible member into the inbox even without a
push subscription or during quiet hours. Global, league and kind mutes suppress
both channels. A daily retention pass removes messages older than 30 days.



Pay to pick (ADR 0009, Batch 205) is a per-league ledger, `ledger_entries`, of
signed pence: payments (cash, or through the league's payment link and queued
until a site admin assigns them, with `payer_mappings` remembering the payer),
one round due per member per round, due reversals, cash-outs and adjustments.
Entries are permanent; a correction is another entry with its author. Dues are
recorded inside the existing round-opening step, the paid-up check sits in
`submit_pick` between the market check and the odds budget charge, and only a
site admin sets a league's fee and link. A league without a fee runs none of it.



The payments service (Batch 207) is the second Railway process, built from the same
repository and image, and the only one that will hold Monzo credentials (Batch 208). It
shares no secrets with the API: `.railway/railway.ts` seals `MONZO_*` on `payments` alone
and the API's credentials on `api` alone. It never runs Alembic and refuses to start unless
the database is at exactly the head bundled in its image, so `/ship-prod` ships the API
first and both from the same commit. `scripts/check-deploy-drift.sh` asks both the same
question. It was declared switched off in both projects (owner decision, 2026-10-14);
the owner created production's and switched it on, with its origin recorded, on 2026-10-15.
Staging's stays off.

Batch 208 gives it the Monzo reading. The owner connects once; the tokens live in the
one-row `monzo_connections` table, sealed with a key only this service holds, and are
refreshed (rotating the refresh token) by its single replica. A webhook at a secret path is
only a nudge to re-read one transaction. If Monzo refuses that individual read with
`400 bad_request.app_version_outdated`, Batch 215 looks for that exact id in the last
hour's authenticated account feeds, never before the counting start and capped at three
list pages across all open accounts per attempt (one 401 refresh/retry is allowed).
Nothing else in the unsigned webhook body is used;
other listed transactions are never ingested. A missing id or exhausted cap waits for the
unchanged catch-up, which every five minutes reads everything since the last complete
read. Only payments carrying a league's `monzo_link_id`
(`unipaylink_…`, set by a site admin) and made after the connect count. App payers are
matched by Monzo user id, card payers by normalised name, and anyone else is queued for the
organiser. Its Monzo calls are allow-listed (token, accounts, transactions, webhooks). The
API reads only the row's health columns, for the organiser's payments screen.

Batch 214 adds the owner's own top-ups (ADR 0009's 24 Oct amendment). A league's link
payments name the pot Monzo files them into, and the service keeps each such pot in
`monzo_pots`, one league per pot; a process that starts without a league's pot reads back
to the counting start once to learn it. A move from the connected account into a learned
pot, made after it was learned, is a payment from the Monzo user who moved it, matched
through the payer map like an app payer. Until the first top-up is recognised, the service
logs a structure-only line for each pot move it cannot place. The connection records when
Monzo approved it (`approved_at`); the API warns site admins a week before the 90-day
approval lapses. Since Batch 216 a league's pot is known by both its names: the
`collectionpot_…` its link payments carry, and the `pot_…` that pot deposits use, learned
from the deposit Monzo makes to file each link payment (`trigger=collection_pot`), tied to
that payment by amount, time and payer. A filing is never a payment.

Odds sit behind the provider-neutral `OddsProvider` port
(`services/odds_provider.py`). `OddsApiProvider` is production — odds-api.io
priced by its configured bookmaker, per ADR 0002 — with `BetfairAdapter` / `Betfair` retained as a
fallback and `FakeBetfair` supplying deterministic catalogue and market-book
shapes for tests (`ODDS_PROVIDER=fake`). Football tables and results come through
a second port, `FootballDataProvider`. `FotMobProvider` is production per ADR 0007
(`FOOTBALL_DATA_PROVIDER=fotmob`) — the only free source carrying the current
season across all six English step 6-7 divisions the card needs; `ApiFootballProvider`
is retained as an alternate, and `FakeFootballData` is canned for tests.

## Build batches

This checklist is the batch source of record. A green `/batch-start <N>` runs
close-out automatically and ticks that batch; `/phase-closeout <N>` remains
available as a direct command for an already verified batch.

**Open rows come first, in batch order; every closed row is under `## Closed batches`
at the end of this file, in the order it was written.** Read from the top down to that
heading to see everything still to do. A row stays where it is when it is ticked, so
ticked rows can collect here until someone moves them below.

### Open batches

Batches 169-203 were specified by the 2026-09-28 review (`docs/review/2026-09-28/`,
grouped in its `08-sequencing.md`, model and effort in `09-prompts.md`). Every owner decision they needed was answered on 2026-09-30 ("yes to all") and is
recorded in its row; none has started. They run as `/batch-start 169`, then `/group-start` AG,
AA, AC, AD, AE, AB, AF and AH, in that order (manifest in `docs/agent-commands/group-start.md`).

- [x] **Batch 169 — Every toast is unreadable in dark mode, the default theme** ✅ 2026-09-30
  — specified from `docs/review/2026-09-28/06-premium-design.md`, DES-10 (high impact, live,
  verified). `AppToaster.tsx` renders sonner with `richColors` and no `theme`, so sonner
  draws its *light* pale fills whatever the app's theme; Batch 149's last commit (`4121cf0`,
  `index.css:430-434`) then forced every title to `var(--text-primary)`, which is near-white in
  dark mode. Title contrast measured **1.01-1.07:1** — the lost-claim warning, the price-moved
  prompt and every failure are illegible in the theme most members use. Shipped by an
  automatic close-out on 28 Sep.

  Theme the toaster from the app (`theme={resolvedTheme}`), drop `richColors`, and style the
  five variants on existing tokens — surface-overlay fill, `--text-primary` title, a 3 px
  left edge and icon in `--success-ink` / `--warning-ink` / `--error-ink` / `--primary-ink`,
  action button `bg-primary text-on-primary`; delete `index.css:430-434`. Split each message
  into a title that says what happened and a body that says what to do (`pickErrorMessage`
  already holds the body text). Values and contrast table: 06, top-ten #1; mockup
  `notes/06-design/mockups/toasts.html`.

  Verification: rendered-pixel contrast of title (≥4.5:1), body (≥4.5:1) and edge/icon (≥3:1)
  for all five variants in both themes at 390 and 1280; the role="alert"/"status" split from
  Batch 167 unchanged; a vitest that fails if the toaster renders without a theme.

  Scope boundary: toast styling and copy structure. No change to when toasts fire.
  **Web-only — ship first; it reaches members on its own close-out push.**

- [x] **Batch 170 — The tab bar marks the wrong tab, crushes an icon, and the home figures lose their labels** ✅ 2026-10-03
  — specified from `docs/review/2026-09-28/03-ux-accessibility.md`, UX-26, UX-24, UX-32 and
  UX-27 (LOW, design med, live, verified). The tab bar's "current" marker sits two tabs to the
  right on every phone screen because the sliding indicator (Batch 164) is `absolute top-0`
  with no `left-0` (`TabBar.tsx:173`; check `ui/tabs.tsx`, which uses the same hook). "Football
  Stats" wraps and squashes its icon to 20×8 at 390. Home's stat labels cut off ("PICKS …",
  "WIN RA…") at 390 and the standings `<h1>` at 320. At 200% zoom on a 1280 viewport the header
  overflows by 79 px and pushes the account menu off-screen (Batch 168).

  Anchor the indicator; label the tab "Football" with a fixed 20×20 icon; let the stat labels
  read "Points / Won / Win %" or wrap; let the zoomed header wrap or collapse its secondary
  items.

  Verification: indicator x equals the active tab's x on every tab at 390 and 1280; icon box
  20×20; no clipped text at 320 and 390 under the text-spacing override; at 1280 @ 200% the
  account menu is reachable and the header does not overflow.

  Scope boundary: the tab bar, home's stat labels, the header at zoom. **Web-only.**

- [x] **Batch 171 — Every translucent colour in the app compiles to nothing, so the header and tab bar have no fill** ✅ 2026-10-07
  — specified from `docs/review/2026-09-28/06-premium-design.md`, DES-11 (high impact, live,
  verified against production's stylesheet). The Tailwind colours are `var(--…)` hex tokens
  with no `<alpha-value>`, so all **53 opacity-modified utilities (126 uses in 40 files)** —
  `bg-primary/15`, `border-error/40`, `bg-surface/95` … — are silently dropped: none is in the
  built CSS (checked against production's `index-*.css`). The header and tab bar are
  transparent, error panels have no tint, and Batch 138's contrast reasoning assumed chips
  whose tint never rendered. Switching them on as written would fail AA in 13 places.

  First give `TopBar.tsx:110` and `TabBar.tsx:157` a solid `bg-surface`. Then add RGB channel
  tokens beside each hex in `index.css` and `rgb(var(--x-rgb) / <alpha-value>)` colours in
  `tailwind.config.ts`, and in the same batch rewrite the 126 uses to the AA-safe caps in 06's
  top-ten #3 (text on a tint is `--text-primary`; ink moves to border/icon; tint `/8` light,
  `/15` dark; chrome `/95`). Add a check that fails when a utility in `src` produces no CSS
  (a vitest over the built stylesheet is enough — no protected file needed).

  Verification: every opacity utility present in the built CSS; axe `color-contrast` clean in
  both themes at both widths on every route; rendered contrast of the 13 pairs 06 lists;
  before/after captures of the header over scrolled content.

  Scope boundary: colour tokens and their utilities. No layout change. **Web-only.**

- [x] **Batch 172 — Offline, loading and failure states that tell members the wrong thing** ✅ 2026-10-02
  — specified from `docs/review/2026-09-28/03-ux-accessibility.md` UX-31 and UX-25 (MED, live,
  verified) and `06-premium-design.md` DES-17 (med); DES-16 is UX-31. **Offline:** with the app
  open and the connection gone, tapping a pick gives an endless spinner, every selection
  disabled, no message and zero requests — TanStack Query's default `networkMode: 'online'`
  pauses the mutation, so Batch 90's offline branch in `usePickEditor.ts` never runs. The pick
  lands on reconnect, but the member is never told it is queued. **Failure as empty:** six
  screens render a 500 as empty, blank or loading — the coupon shows "No coupon this week yet"
  with the raw text "Internal Server Error" (`CurrentRoundPage.tsx:459-467`), My Leagues and
  league members show nothing, league activity and site-admin players look empty, the admin
  dashboard's skeletons never resolve. **Loading as first run:** home tells a member who has
  leagues "together when your first league begins" while it loads or fails
  (`DashboardPage.tsx:334`).

  Set `networkMode: 'always'` on the pick mutation (or route the offline case explicitly) so
  the queued message shows; use `QueryErrorState` with a retry on the round page first, then
  the other five; give home a neutral subtitle until the summary resolves.

  Verification: Chromium offline mid-session → tap → "queued" message, then reconnect → one
  POST, the Batch 90 lost-race message still correct; each of the six screens with its main
  request forced to 500 shows an error with a working retry, distinct from its true empty
  state (hash-compared); home's loading capture shows no first-run copy.

  Scope boundary: these states. No data-layer redesign. **Web-only.**

- [x] **Batch 173 — A settled round still reads as a price board, and its losers are dimmed below AA** ✅ 2026-10-03
  — specified from `docs/review/2026-09-28/06-premium-design.md` DES-15 and DES-20,
  `03-ux-accessibility.md` UX-18 (MED, carried from 2026-09-13 and never batched) and UX-21
  (MED), and `02-correctness.md` CORR-26 (LOW). A lost pick is `opacity-60` on the settled
  coupon (`PickRow.tsx:238`, 2.39-3.24:1) and on the player profile
  (`PlayerProfilePage.tsx:160`, 2.24-2.8:1). A lost coupon's headline is the price, the slate
  still shows potential points on lost and void picks, and the header reads "4 of 3" once a
  member who picked has left or been erased (`CouponSection.tsx:130` counts today's roster). An
  erased member appears as "Former" — "taken by Former" — because first-word shortening is
  applied to "Former member". And a member whose only settled picks were void has a `null` win
  rate (Batch 131), which `PlayerProfilePage.tsx:98-101` explains as "Nothing has settled yet" —
  false for them; Batch 131's session log named it and left it (07, PIPE-15).

  Remove the opacity and mark state with ink and text instead; headline a settled coupon with
  its result ("Coupon lost · 3 of 8 landed") and strike the price; mark settled selections
  "Won · N pts" / "Lost" / "Void" with no potential points; head a settled coupon with its leg
  count, not today's roster; never shorten "Former member"; say "Only void picks so far — no win rate yet" when that is
  the case. Values: 06 top-ten #7, mockup
  `mockups/settled.html`.

  Verification: axe `color-contrast` clean on the settled coupon and profile in both themes;
  a settled coupon with a void leg, a departed member and an erased member captured at 390
  and 1280 reading correctly; the share text unchanged except where it read "N of M".

  **Oracle changes approved (owner, 2026-10-03):** this batch may replace only the seven
  existing oracle lines fingerprinted in trusted main, and only in
  `apps/web/src/test/CouponSection.test.tsx` and `apps/web/src/test/PickRow.test.tsx`.
  Stronger coverage remains required; this is not a file-wide or reusable waiver.

  Scope boundary: the settled presentation. No scoring change. **Web-only.**

- [x] **Batch 174 — Keyboard focus hides behind the chrome and falls to the top of the page** ✅ 2026-10-03
  — specified from `docs/review/2026-09-28/03-ux-accessibility.md`, UX-28, UX-30, UX-22 (MED)
  and UX-29, UX-33, UX-23 (LOW), all live and verified. Focus lands behind the tab bar and the
  sticky header, so on a phone the focused selection buttons are fully hidden (WCAG 2.2
  2.4.11). Escape on five dialogs (leave league ×3, delete league, delete player) drops focus
  to `<body>`. The phone install gate is outside any landmark and every Tab stop is on the
  sign-in form hidden behind it. The focus ring is never drawn on "How scoring works" and is
  clipped in horizontal scroll strips. Claiming a pick drops focus to the page body. The two
  profile pages have no `<h1>` while loading or failed.

  `scroll-padding` for the sticky chrome; return focus to the trigger on every dialog, copying
  the More sheet (Batch 167); make the install gate a landmark and `inert` the form behind it;
  draw the ring on those controls and inset it in scroll strips; keep focus on the claimed
  selection; a stable `<h1>` on both profiles in every state.

  Verification: a keyboard walk sign-in → pick at 390 and 1280 with every focused element
  fully visible (bounding box not under the chrome); Escape on each of the five dialogs returns
  focus to its trigger; axe `landmark-one-main`/`region` clean on the install gate; keystroke
  count recorded (32 today).

  Scope boundary: focus management and landmarks. **Web-only.**

- [x] **Batch 175 — The pick screen hides the prices below the fold and sets them at caption size** ✅ 2026-10-08
  — specified from `docs/review/2026-09-28/06-premium-design.md`, DES-13 (high) and DES-14
  (med); closes the rest of 2026-09-13 DES-02. Every league screen spends most of the first
  phone screen on navigation — breadcrumb, league switch strip, sub-nav pills — so on the round
  the first price sits at y=1134 against a visible 783. The price, the number the game is
  about, is 12 px like the small print around it.

  Replace the breadcrumb, `LeagueSwitchStrip` card and `CouponSubNav` row on the round with one
  48 px context row; on phones move the coupon accordion below the slate; `TopBar` 52 px and
  drop the extra `+1rem` at `TopBar.tsx:111`. In `PickCard.tsx` `SelectionButton`: label
  `text-label` (14/18), price `text-price` (17/20, 600, tabular), one caption meta line,
  `min-h-[56px]`; add both sizes to `tailwind.config.ts`. Values and contrast: 06 top-ten #4
  and #5; mockup `mockups/round.html`.

  Verification: first price ≤480 px from the top at 390 in both themes; at 1280 the slate and
  the status/coupon column side by side; target sizes ≥24 px (44 px on the selection buttons);
  axe clean; layout shift on load re-measured (0.247 today).

  **Oracle changes approved (owner, 2026-10-07):** this batch may replace only the six
  coupon-first order assertions and six associated test titles fingerprinted in trusted main,
  only in `apps/web/src/test/CurrentRoundPage.test.tsx`; the desktop column assertion in
  `apps/web/e2e/coupon-flow.spec.ts` may switch to proving slate left of coupon. The
  replacement must prove slate first in DOM, keyboard and phone visual order, keep the coupon
  deep link, and retain the existing pick, phase and navigation checks. This is not a file-wide
  waiver.

  **Oracle changes approved (owner, 2026-10-07; full-gate correction):** the three old mobile
  header oracle lines fingerprinted in trusted main may also be replaced, only in
  `apps/web/src/test/TopBar.test.tsx`: the test title requiring extra iPhone clearance and
  its two assertions requiring the extra `+1rem` padding and 64 px row. The replacement must
  prove safe-area padding and a 52 px mobile row while retaining the centred home brand check.
  Every other TopBar test and assertion remains protected.

  Scope boundary: the round screen's chrome and selection button. Other league screens adopt
  the context row in a follow-up. **Web-only.**

- [x] **Batch 176 — At desktop width a ranking reads in Z order** ✅ 2026-10-08
  — specified from `docs/review/2026-09-28/06-premium-design.md`, DES-12 (med, live). Batch
  140 made standings and results two-column grids at 1280, so rank 1 sits beside rank 2 and a
  ranking reads left-right-left.

  One column at every width: 52 px rows at 390 (rank · name + form · points 17/600), columns for
  played / won / average odds at 1280, a 3 px medal bar on ranks 1-3, the member's own row
  tinted. Same rule for results. Values: 06 top-ten #6; mockup `mockups/standings.html`.

  Verification: captures at 390 and 1280 in both themes; axe clean; the season selector and
  the Batch 165 query keys unchanged.

  **Oracle changes approved (owner, 2026-10-08):** this batch may replace only the
  two desktop two-column assertions fingerprinted in trusted main in
  `apps/web/e2e/coupon-flow.spec.ts`: the standings side-by-side check and the results
  grid-column count. Replacements must prove one ordered column at 390 and 1280 in both
  themes while preserving the existing season, navigation, axe and contrast checks.
  Every other browser assertion remains protected.

  Scope boundary: the standings and results layouts. **Web-only — needs Batch 171's tint
  tokens for the own-row tint.**

- [x] **Batch 177 — Small consistency and web-performance residue** ✅ 2026-10-08
  — specified from `docs/review/2026-09-28/06-premium-design.md` DES-08 (residue), DES-19,
  DES-21, DES-22 (low) and `04-performance-operations.md` PERF-16 (partial) and PERF-17 (not
  fixed). Home draws the statistic figure white where profiles draw it green; Football Stats
  opens with every table collapsed; the offline banner is off-palette and scrolls away;
  site-admin tab labels overlap at 390; 42 query keys remain inline outside the Batch 165
  factory; `/login` still downloads three font files (48.8 KiB, one preloaded).

  Drop home's colour override; open the first football table; a sticky, token-based offline
  banner; a scrolling admin tab strip; move the remaining keys into `queryKeys`; load only the
  sign-in screen's one face up front.

  Verification: captures of each; no inline `queryKey: [` left in `src`; cold `/login` font
  bytes measured before and after.

  **Oracle changes approved (owner, 2026-10-08):** this batch may replace only the
  old all-collapsed test title fingerprinted in trusted main in
  `apps/web/src/test/FootballPage.test.tsx`. The replacement must prove the first
  table opens by default, other tables stay closed, and the member can collapse the
  first table again. The existing collapsed-state assertion remains protected.

  Scope boundary: these six. **Web-only.**

- [x] **Batch 178 — The installed app does not look like the app** ✅ 2026-10-08
  — specified from `docs/review/2026-09-28/06-premium-design.md`, DES-18 (med; files and
  geometry verified, on-device rendering plausible — no WebKit here). The manifest and splash
  are navy `#071A3D` with paper and gold while the app is near-black with emerald; the
  "maskable" icon is identical to the plain one, so launchers crop it; `theme-color` is one
  value for both schemes; installed mode shows a 140 px header; `vite.config.ts` still lists
  the font Batch 164 deleted.

  **Owner decision, 2026-09-30: option (a)** — move the icon, splash and status bar to the app's palette (`#0B0E13` plate, emerald ticket); no navy token.

  **Gate maintenance approved (owner, 2026-09-30):** this batch may change these protected
  files and no others — `apps/web/vite.config.ts`. Recorded in `scripts/assert-quality-guardrails.sh` by the
  2026-09-28 review branch.

  Owner decision first (brand colour, 06 decision 1). Then: manifest `theme_color` /
  `background_color`, `id: '/'`, screenshots; two `theme-color` metas by colour scheme kept in
  step by `ThemeContext`; a real maskable icon (content inside the safe circle) from
  `generate-icons.mjs`; `apple-mobile-web-app-status-bar-style` `default`; remove the stale
  font entry.

  Verification: the maskable icon rendered inside circle and squircle masks; manifest
  validated; standalone captures with a real safe-area inset in both themes.

  Scope boundary: the PWA shell. **Web-only — brand colour decided 2026-09-30.**

- [x] **Batch 179 — A league admin can take over any member of their league, and every other league that member plays in** ✅ 2026-10-03
  — specified from `docs/review/2026-09-28/01-security.md` (SEC-15 partial, SEC-27 MED) and
  the lead's SEC-32 (HIGH, live, verified; `10-reconciliation.md`). Batch 122 refuses a
  league-scoped reset only when the target is a site admin or a *current* league admin.
  Everyone else is unchanged: a league admin clears the PIN and for 24 hours the
  unauthenticated `/auth/pin/set` accepts a new PIN for that name from anyone. Reproduced to a
  signed-in session as an ordinary member (Carol) and as a co-admin demoted first (SEC-27:
  demote → reset → set → login). The session is the victim's whole account, so the attacker
  also acts in the victim's *other* leagues, where they hold no role. The victim is told
  nothing (`credentials.clear_pin` sends no notice) and is simply signed out — and the attacker,
  holding the PIN they chose, could then erase the account through `POST /me/delete`. The guard's own
  comment (`league_memberships.py:625-628`) states the invariant it misses: no league admin
  may open the window "on an account whose privileges reach beyond an ordinary membership in
  this league". No web screen calls this route (05, FEAT-A15), yet the register screen tells a
  member "a league admin has to set you a new one".

  **Owner decision, 2026-09-30: option (a)** — retire the league-scoped reset route so every reset goes through the site console; correct the register copy; notify the member on reset and on PIN set.

  Decided 2026-09-30 (README decision 1): retire the league-scoped reset
  route so every reset goes through the site console the owner already uses, correct the
  register screen's copy, and notify the member (push, plus an in-app notice on next sign-in)
  when a reset is issued and when a PIN is set. (Rejected: 01's options 2 + 4, which kept the
  route for members in no other league.)

  Verification: the league-scoped reset route is gone (404) and no web code calls it; a test
  that the member is notified on reset and on set; the site-console reset and its
  audit unchanged; the register copy names a path that exists.

  **Oracle changes approved (owner, 2026-10-03):** this batch may replace only the nine
  existing oracle lines fingerprinted in trusted main, and only in
  `apps/api/tests/test_admin_console.py` — the retired route's success test and the two
  `403 SITE_ADMIN_RESET_REQUIRED` checks, which become 404. Stronger coverage remains
  required; this is not a file-wide or reusable waiver.

  Scope boundary: the league-scoped reset and reset notifications. No change to the claim
  window or the site console. **API + web (copy only; safe before the API ships).**

- [x] **Batch 180 — One address can still lock any number of members out of sign-in** ✅ 2026-10-03
  — specified from `docs/review/2026-09-28/01-security.md`, SEC-28 (MED, live, verified; SEC-18
  partial). Batch 123's per-source budget (15 wrong PINs per 15 minutes) is charged by a
  callable the handler invokes only after the wrong PIN has been counted, the account locked
  and the transaction committed (`routers/auth.py:329-344`, `rate_limit.py:330-351`); nothing
  consults it first. From one address, five members were locked; the fourth and fifth got 429
  and were locked anyway. The batch's test asserts only that some 429 appeared
  (`tests/test_durable_rate_limit.py:443-463`).

  Peek at the source bucket before verifying the PIN and refuse with 429 when it is spent;
  keep charging only on failure, so a correct sign-in from a shared address costs nothing.

  Verification: a test that after the source budget is spent the next victim's
  `failed_login_count` and `locked_until` are unchanged; a test that a correct PIN from that
  address still signs in; the per-(name, address) limit and the account lock unchanged.

  Scope boundary: the login source limit. No change to the account lock. **API-carrying.**

- [x] **Batch 181 — A per-league name can copy someone outside the league, and no screen sets one** ✅ 2026-10-03
  — specified from `docs/review/2026-09-28/01-security.md` SEC-29 (LOW-MED, live, verified) and
  `05-feature-gaps.md` FEAT-A15 (LOW). Batch 126 checks an override only against the league's
  *current* members (`league_memberships.py:364-390`); nothing re-checks on join. Bob took the
  name "Erin" (in another league) and "Sam" (the site admin's); Erin then joined and the roster
  showed two "Erin"s. The route has no web caller at all.

  **Owner decision, 2026-09-30: remove the per-league name route** and clear existing overrides with a counted data step.

  Decided 2026-09-30 (README decision 5): remove the per-league name route and its
  override column's writers, since nothing in the app uses it (hardening it instead was the
  rejected option).

  Verification: the route 404s; existing overrides are cleared by a data step that reports its
  count; the roster, standings and coupon render global names only.

  **Oracle changes approved (owner, 2026-10-03):** this batch may replace only the twenty-six
  existing oracle lines fingerprinted in trusted main, and only in
  `apps/api/tests/test_league_display_name.py` (the removed route's eight tests) and
  `apps/api/tests/test_league_write_access.py` (the two that used it as their example write).
  Stronger coverage remains required; this is not a file-wide or reusable waiver.

  Scope boundary: the per-league name. **API-carrying.**

- [x] **Batch 182 — Input bounds and policy hygiene** ✅ 2026-10-03
  — specified from `docs/review/2026-09-28/01-security.md`, SEC-31 (LOW) and the CSP notes
  (INFO). `display_name_hint` on league invites has no `max_length` against a `String(100)`
  column, so a 150-character hint is a 500 (`league_memberships.py:438`); a league
  `description` is unbounded. Production's web CSP allows the *staging* API in `connect-src`
  and any `*.supabase.co` in `img-src`, because one `vercel.json` serves both environments.
  `config.py:113-114`'s comment says the manual allowance brings the budget to "460 of 500";
  it is 481.

  `Field(max_length=100)` on the hint and a bound (500) on the description; split the CSP per
  environment and narrow `img-src` to the project's storage host; correct the comment.

  Verification: 150-character hint → 422; production headers after the push carry only the
  production API; the prod-bundle CSP smoke still passes.

  **Oracle changes approved (owner, 2026-10-03):** this batch may replace only the one
  existing oracle line fingerprinted in trusted main, and only in
  `apps/web/src/test/csp.test.ts` — production's policy allowing the staging API, which flips
  to not allowing it. Stronger coverage remains required; this is not a file-wide or reusable
  waiver.

  Scope boundary: these bounds, the CSP and one comment. **API + web.**

- [x] **Batch 183 — A big league's home screen and results history break once the accumulator passes 10^26** ✅ 2026-10-04
  — specified from `docs/review/2026-09-28/04-performance-operations.md`, PERF-19 (HIGH, live,
  verified by the lens and re-run by the lead). `combined_odds` (`services/coupon.py:30-40`)
  quantizes the product to 2 dp under Python's default 28-digit context; at about 10^26 it
  raises `decimal.InvalidOperation`, uncaught at all four call sites (home summary
  `me.py:469, :552`, coupon `coupon.py:179`, results `scoring.py:773`). 30 legs fail at an
  average price of 7.36, 40 at 4.47, 50 at 3.32; `max_members` allows 50. At the stress shape
  the home summary and results returned 500 for every member of the big league — permanently
  for results, since history does not change. Not reachable at today's 13 members.

  Quantize inside `decimal.localcontext()` with enough precision, and decide how an absurd
  price displays (full, or capped with a marker) — the share text too.

  Verification: a 50-leg test at realistic prices through all four call sites; the home
  summary and results return 200 at the stress shape; existing coupon tests unchanged.

  Scope boundary: the combined-odds arithmetic and its display. **API-carrying — first in its
  group.**

- [x] **Batch 184 — After a window change, a round that can never settle still takes picks, and shares a label** ✅ 2026-10-04
  — specified from `docs/review/2026-09-28/02-correctness.md`, CORR-20 (MED, live, verified)
  and CORR-13 (MED, carried — not fixed by Batch 121). Batch 121's settle guard
  (`scoring._same_week_round_may_settle`) is right about scoring, but nothing on the offering
  side knows it: discovery still creates the round, the list shows it, and the pick path checks
  only status and time. Reproduced two ways — a kept stray Saturday round accepted a new pick
  after a Saturday→Friday edit; a Friday league moved to Saturday after its week settled got a
  new Saturday round, labelled like the settled one, that both members picked — and both rounds
  are refused at every settle sweep for ever, their picks pending, with no member told. Both
  rounds in one football week still render the same bare label.

  **Owner decision, 2026-09-30: void** the picks on any round the settle guard refuses, and stop offering such rounds.

  Decided 2026-09-30 on picks already stranded (README decision 3): void them.
  Then: `sync_slate` does not create a round in a football week where the league already holds
  a settled round or a kept stray; the pick path refuses (`409 ROUND_NOT_SCORING`) any round the
  guard would refuse; an operator path voids a refused round's picks; the second round in a
  week takes a distinct label.

  Verification: both reproductions leave no pickable non-scoring round and one label per week;
  an already-stranded round's picks void with one audit row and a settle notification; Batch
  112 and 121's tests unchanged.

  Scope boundary: round offering, the pick refusal, the void path, the label. No change to
  scoring. **API-carrying.**

- [x] **Batch 185 — A member who leaves or deletes their account keeps blocking the round they walked away from** ✅ 2026-10-04
  — specified from `docs/review/2026-09-28/02-correctness.md`, CORR-19 (MED) and CORR-27 (LOW),
  live, verified. Self-service deletion (`me.py:625`, Batch 136) never calls
  `settle_completion_after_roster_change`, which leave, remove and site-admin delete all call
  (Batch 130): when the last outstanding picker deletes their account the round completes
  silently and the next pick change is announced as the completing pick. Separately, a
  departed member's pick on a round that has not locked stays claimed, so that selection or
  fixture is unavailable to everyone else all week.

  **Owner decision, 2026-09-30: option (b)** — delete a departed or erased member's picks on rounds not yet locked; keep locked and settled picks.

  Decided 2026-09-30 on unlocked picks (README decision 2): delete them on leave
  and on erasure, keep locked and settled ones — the 2026-09-22 "keep history" decision was
  about history, and an unlocked pick is not history yet. Then call the completion hook from
  `delete_my_account` for each of the member's leagues.

  Verification: mirror Batch 130's leave test for self-deletion; a departed member's unlocked
  claim released and claimable by another member; locked and settled picks kept and still
  summing into standings.

  Scope boundary: roster exits. **API-carrying.**

- [x] **Batch 186 — The same week's accumulator shows two different prices** ✅ 2026-10-05
  — specified from `docs/review/2026-09-28/02-correctness.md`, CORR-21 (LOW, live, verified;
  void-leg decision partial). Batch 156 excluded void legs in `build_coupon` only; the Results
  list (`scoring.py:773`) and home's "Last result" (`me.py:469, :552`) still multiply them —
  54.91 there against 7.44 on the coupon for the same round, and home says "4-fold".

  Filter void legs through one shared helper at every call site and carry `void_leg_count` on
  `GameweekResult` and `LastResult`; the web's two readers adjust the fold count.

  Verification: one round with two void legs reads the same price and fold count on the
  coupon, results and home; the web reads the new field as optional so it is safe before the
  API ships.

  Scope boundary: the three combined-odds call sites. **API + web.**

- [x] **Batch 187 — A wrong result can only be fixed pick by pick, from curl, with a database read, and nobody is told** ✅ 2026-10-05
  — specified from `docs/review/2026-09-28/05-feature-gaps.md` FEAT-A13 (MED) and FEAT-A14
  (LOW), and `02-correctness.md` CORR-22 and CORR-23 (LOW), all live and verified. Batch 134's
  correction (`POST /admin/picks/{id}/correct`) scores correctly but has no screen, and no read
  available to a site admin returns another member's pick id (0 of 17), so using it needs a
  production database read. It corrects one pick: after fixing Bob's Draw to 1-1, Alice's
  Arsenal pick on the same fixture still read "won 19". The corrected member is never told;
  neither the correction nor a hand settlement appears in the league's audit log; and a round
  nobody picked never settles, so it is never announced.

  **Owner decision, 2026-09-30: per fixture, across every league**, from the admin Results screen.

  Decided 2026-09-30 on scope (README decision 4): per fixture across leagues.
  Then: a site-admin action on the admin Results screen — pick a settled fixture, enter the
  true score or void and a reason — re-scoring every settled pick on it in every league through
  `resolve_pick`; one audit row per league carrying `league_slug`; a `corrected` flag and
  reason on each pick; the member's settle line re-sent when their result changes; a locked
  round with no picks flips to settled after its window and is announced.

  Verification: a fixture correction consistent across two leagues' standings, coupons,
  results and career numbers; idempotent; audited per league and visible in each league's log;
  one notification per changed member; a no-pick round settles once.

  Scope boundary: correcting settled fixtures and settling empty rounds. **API + web.
  Rewrites awarded points.**

- [x] **Batch 188 — Running the season-calendar backfill could renumber every league by one week** ✅ 2026-10-04
  — specified from `docs/review/2026-09-28/02-correctness.md`, CORR-25 (LOW, verified on a
  scratch database). `backfill_season_calendar.plan` joins `leagues` with no `deleted_at`
  filter (`:61-65`), and the runtime re-anchor reads `gameweeks` the same way, so one early
  round in a deleted or test league moves week 1 and shifts every live round's label; the dry
  run never names the row that set the anchor. The owner has not run the backfill yet
  (STATUS, "Waiting on the owner").

  Filter deleted leagues in `plan`, `reanchor_from_earliest_round` and
  `ensure_calendar_for_new_season`, and print the round that set each anchor in the dry run.

  Verification: the lens's scratch reproduction (a deleted league with a 1 Aug round) leaves
  the anchor on the first live Saturday; the dry run names the anchoring round.

  **Oracle changes approved (owner, 2026-10-04):** this batch may replace only the one
  existing query-shape oracle line fingerprinted in trusted main, and only in
  `apps/api/tests/test_cross_league_summary_cost.py`. The replacement must assert the
  projected date count, the exact live-league join and the deleted-league filter; this is not
  a file-wide or reusable waiver.

  Scope boundary: those three reads and the dry-run output. **API-carrying — ship before the
  owner runs the backfill.**

  **Review 2026-12-23 (R5):** the backfill is moot, because no league remains on the single-pick format. It is closed without running.

- [x] **Batch 189 — The discovery budget prices the wrong number, and the match-day refresh has no budget** ✅ 2026-10-06
  — specified from `docs/review/2026-09-28/02-correctness.md` CORR-24 and
  `04-performance-operations.md` PERF-21 (MED, live, verified; CORR-15 partial). Batch 133
  charges each discovery walk `len(set(competition_ids))` (`gameweek.py:1065`), but the job
  passes the *raw* pool (`scheduler.py:508-522`; the helper's docstring says the caller
  intersects), while `fetch_slate` walks only the played intersection — 36 charged, 23 walked
  at the repo's own 27 Sep measurement. So at two windows the run stops at half its budget and
  never pre-discovers week two; at three the last window is not served. `run_refresh_slate`
  (`scheduler.py:578-586`) passes no budget at all: 23 requests per window per run, 118 in each
  of the 09:00 and 11:00 hours at five windows, and a 429 there holds the pick path for five
  minutes.

  Price each walk at the competitions that will actually be walked, and give the refresh the
  same budget (or a share of one hourly budget between the two).

  Verification: with a counting fake at production's pool shape (36 raw / 23 played), the
  daily run serves every window at one, two and three windows inside its budget; the refresh
  stays inside 100/hour at five windows; Batch 119's per-(window, date) commit rule unchanged.

  Scope boundary: the two jobs' costing. **API-carrying.**

- [x] **Batch 190 — One pick bucket for the whole deployment refuses picks the plan could afford** ✅ 2026-10-06
  — specified from `docs/review/2026-09-28/04-performance-operations.md`, PERF-23 (MED, live,
  verified hourly). Batch 161's installation bucket and the per-league one are both
  `50/hour;100/day` (`routers/picks.py:118, 138`) and count submissions, including a changed
  mind, not provider requests. However many leagues there are, 50 submissions an hour get
  through in total, and 100 a day — while a measured one-window Saturday spends 289 of 500.
  Two 25-member leagues sharing a 14:30 lock reach the hourly ceiling. Not reachable at
  today's 13 members.

  Charge the installation bucket only when the pick path actually goes upstream (the cache
  knows whether the 60-second price was a hit), and size its day from what the measured day
  leaves spare.

  Verification: two leagues × 30 members picking in one hour, most from a warm cache, all
  admitted; a cold-cache burst still bounded by the plan; `PICKS_BUSY` message unchanged.

  **Oracle changes approved (owner, 2026-10-06):** this batch may replace only the two
  existing installation-day and equality assertions fingerprinted in trusted main, and only
  in `apps/api/tests/test_request_budget.py`. The replacements must preserve the 50-request
  hourly bound, derive the 211-request day from the measured 289-request Saturday, and add
  warm-cache and cold-cache request-path coverage; this is not a file-wide or reusable waiver.

  Scope boundary: what the installation bucket counts. **API-carrying.**

- [x] **Batch 191 — A burst of picks in a big league exhausts the database pool and silently drops the alerts** ✅ 2026-10-06
  — specified from `docs/review/2026-09-28/04-performance-operations.md`, PERF-20 (MED, live,
  verified). Batch 162 moved the pick alert after the response into `_announce_after_response`
  (`routers/picks.py:492-553`), which holds one pooled connection across every send (~9 s at 50
  members). Batch 146 sized the pool at 5 + 5. Twelve members of a 50-member league submitting
  at once: 10 answered 201, 2 answered 500 after 10 s (`QueuePool limit … timed out`), and 6 of
  the 10 fan-outs died acquiring a connection outside the wrapper that swallows failures — 294
  alerts never sent, nothing retries them. Two batches, each green on its own, combine into it.

  Read recipients and subscriptions up front, release the connection, send without a session,
  record delivery in a short second transaction; bound concurrent fan-outs below the pool
  size; catch failures for the whole background task.

  Verification: the lens's burst (12 simultaneous in the 50-member league, sends stubbed at
  179 ms) — every pick 201, every eligible member alerted exactly once, the pool never
  exhausted; Batch 107's completion retry unchanged.

  Scope boundary: the pick fan-out's connection use. **API-carrying.**

- [x] **Batch 192 — The pick screen makes two queries per competition** ✅ 2026-10-07
  — specified from `docs/review/2026-09-28/04-performance-operations.md`, PERF-18 (MED, live,
  verified). `fixture_context` calls `resolve_names` once per competition
  (`football_data.py:945-952`), each reading aliases then teams: 10 + 2 × competitions
  statements — 56 at production's 23. Its docstring claims "three queries for a slate of any
  size". The 2026-09-13 review's "no N+1 anywhere" missed it because its round spanned one
  competition.

  Resolve every competition's names in two `IN` queries and make the docstring true.

  Verification: the round's statement count flat across 1, 23 and 41 competitions; resolved
  names identical.

  Scope boundary: name resolution on the slate. **API-carrying.**

- [x] **Batch 193 — A scheduled job that fires while the worker is busy is dropped** ✅ 2026-10-07
  — specified from `docs/review/2026-09-28/04-performance-operations.md`, OPS-17 (MED) and
  OPS-18 (LOW), carried from 2026-09-13 with no batch. All 13 registered jobs take APScheduler's
  one-second `misfire_grace_time` (only the switched-off backup sets 3,600); re-driven, a real
  job due during a 1.5 s busy loop was dropped. Every Saturday hour `lock_gameweeks` and
  `live_scores` share :00 with discovery, the warm pass, the refresh and settlement at several
  hours.

  Set `misfire_grace_time` and `coalesce=True` on every job, sized to its cadence, and stagger
  the ones that share the top of the hour where their order does not matter.

  Verification: a test that each registered job carries a grace time; the busy-loop reproduction
  runs the job late instead of dropping it; the lock sweep still runs before settlement.

  **Oracle changes approved (owner, 2026-10-07):** this batch may replace only the six
  existing scheduler expectations fingerprinted in trusted main, and only in
  `apps/api/tests/test_scheduler.py`: the live-score minute expression and the discovery,
  refresh, settlement, full-catalogue and warm-marker cron expectations. The replacements
  must retain the ten-minute live-score cadence, configured refresh hours, London time for
  domain jobs and lock-before-settlement order, while adding the explicit 13-job grace,
  coalescing and single-instance policy, a collision-free schedule and the 1.5-second
  busy-loop proof. This is not a file-wide or reusable waiver.

  Scope boundary: job registration. **API-carrying.**

- [x] **Batch 194 — Half the league never hears what the app announces** ✅ 2026-10-10
  — specified from `docs/review/2026-09-28/05-feature-gaps.md`, FEAT-B10 (MED; absence
  verified, reach plausible) and FEAT-B11 (LOW). Five member-facing push types exist (picks
  open, reminder, pick made, all picked, round settled), all fire-and-forget: no message table,
  no inbox, no screen. STATUS records 7 push subscriptions for 13 active accounts, and on iPhone
  push needs the installed app, so about half the league gets none of them. Mute is per league
  or nothing, not per kind.

  **Owner decision, 2026-09-30: build it** (a 30-day table, a bell on home, per-kind mute if cheap).

  Decided 2026-09-30 (README decision 9): build it. Record each league
  notification per member when sent (a small table, 30 days), show it behind a bell on home,
  mark read on view; per-kind mute if cheap alongside.

  Verification: a member with no subscription sees each event in the app; read state
  persists; muted kinds are neither pushed nor listed; retention prunes at 30 days.

  Scope boundary: notification history. **Migration + API + web — a migrating shipment needs
  its recovery note (Batch 128).**

- [x] **Batch 195 — With sign-ups closed nobody new can get in, and the screen says otherwise** ✅ 2026-10-09
  — specified from `docs/review/2026-09-28/05-feature-gaps.md`, FEAT-A12 (LOW, carried, sharper).
  The register screen does not know the kill switch; with it off a visitor fills the form and
  only then learns "Ask a league admin for an invite" — but claiming an invite needs an account
  and nothing creates one, so there is no way in at all. The switch's state is already public
  (registration checks it before validating the name, `auth.py:426`).

  **Owner decision, 2026-09-30: yes** — a separate unauthenticated `signup-status` route, and an invite may create an account while sign-ups are closed.

  Decided 2026-09-30 (README decision 10): a separate unauthenticated
  `GET /api/v1/auth/signup-status`, leaving `/config` authenticated. Show a closed notice in
  place of the form, and either let an invite create an account while sign-ups are closed or
  stop telling visitors to ask for one.

  **Safe before the API ships (owner, 2026-09-30):** close-out releases this web half before
  `/ship-prod` releases the route, and Group AF ships after 197, not after this batch. Against
  an API without this batch, the register screen and the invite path behave exactly as today —
  a missing or failed `signup-status` read shows the form, never the closed notice — and a test
  says so.

  Verification: sign-ups closed → the notice, no form; an invite path that works or no promise
  of one; sign-ups open → unchanged.

  **Oracle changes approved (owner, 2026-10-09):** this batch may replace only the three
  validation-test titles and three identical no-API-call assertions fingerprinted in
  trusted main in `apps/web/src/test/RegisterPage.test.tsx`. A public sign-up status GET
  is now expected on page load; the replacements must still prove invalid input makes no
  registration POST. Separate tests must prove the status GET, closed notice and old-API
  fallback. This is not a file-wide or reusable waiver.

  Scope boundary: the closed-sign-up journey. **API + web (safe before the API ships).**

- [x] **Batch 196 — The results history ignores the season, and members cannot share the join code they hold** ✅ 2026-10-09
  — specified from `docs/review/2026-09-28/05-feature-gaps.md`, FEAT-B09 (LOW, carried) and
  FEAT-B12 (LOW). `/results` lists rounds from both seasons and ignores `?season=` while
  standings split correctly. Every member receives the league's join code from the API but only
  admins have a screen to share it.

  Honour `?season=` on results and add the season selector the leaderboard has; a share action
  for the join code on the league screen for members of leagues that allow it.

  Verification: results across a season boundary filter correctly; a member can copy/share the
  code in a league whose privacy permits joining by code, and not in one that does not.

  Scope boundary: these two. **API + web.**

- [x] **Batch 197 — An invite link does not say who is inviting you to what** ✅ 2026-10-09
  — specified from `docs/review/2026-09-28/06-premium-design.md`, DES-23 (low). `/join/:token`
  lands on "Join the league" without naming the league or the inviter.

  **Owner decision, 2026-09-30: yes** — league name, inviter's display name and member count before sign-in.

  Decided 2026-09-30 (README decision 12): league name, inviter's display name and
  member count. A public read keyed by the invite token, and the landing page using it.

  **Safe before the API ships (owner, 2026-09-30):** close-out releases this landing page before
  `/ship-prod` releases the read. When the read is missing or fails, `/join/:token` shows
  today's landing and the invite still works; a test says so.

  Verification: a live invite shows the three facts; an expired, used or deleted-league invite
  shows the existing refusal; the read leaks nothing without a valid token.

  Scope boundary: the invite landing. **API + web (safe before the API ships).**

- [x] **Batch 198 — The gate is judged by the branch's own copy of the gate** ✅ 2026-09-30
  — specified from `docs/review/2026-09-28/07-agent-pipeline.md`, PIPE-10 and PIPE-11 (MED,
  live, verified; PIPE-04 partial). `ci-local.sh` runs the guardrail from the working tree, and
  the guardrail's protected list and approval table live inside it: prepending `exit 0` passes;
  a batch branch can add its own approval line; new `mypy.ini`, nested `.eslintrc`, `ruff.toml`,
  `vitest.config.ts` or three lines of `conftest.py` each switch a check off. A full gate over six
  simultaneous weakenings passed with the exact ratchet counts. On 22 Sep the protected smoke
  script changed three times on `fix/` branches the guardrail refuses, with no record of who
  approved it. No batch since 2ce6f42 abused any of this.

  **Gate maintenance approved (owner, 2026-09-30):** this batch may change these protected
  files and no others — `scripts/assert-quality-guardrails.sh`, `scripts/ci-local.sh`, `scripts/check-closeout-safety.sh`, `docs/agent-commands/phase-closeout.md`. Recorded in `scripts/assert-quality-guardrails.sh` by the
  2026-09-28 review branch.

  Run the guardrail and the count check from `main`'s copy (`git show main:…`); read the approval
  table from `main` and require the approving row to quote the file list; protect by pattern
  (`**/conftest.py`, `**/pytest.ini`, `**/mypy.ini`, `**/ruff.toml`, `**/setup.cfg`,
  `**/.eslintrc*`, `**/.eslintignore`, `**/vitest.config.*`, `**/tsconfig*.json`,
  `check-migration-recovery.sh`, `AGENTS.md`); make close-out refuse to push a tree without a
  matching gate-pass stamp.

  **Owner-approved gate maintenance is required** — this batch edits the guardrail and
  `ci-local.sh`, which the guardrail protects. Record the approval in the guardrail before
  starting (as for 153 and 127).

  Verification: rehearse each of the lens's 24 weakenings and the six-at-once gate — all
  refused; a legitimate batch passes; a push without a stamp is refused.

  Scope boundary: the guardrail, the count check, the push precondition. **Tooling-only.**

- [x] **Batch 199 — CI goes red, close-outs push on red, and nothing reads it** ✅ 2026-10-01
  — specified from `docs/review/2026-09-28/07-agent-pipeline.md`, PIPE-12 (MED, live, verified).
  8 of 72 runs on `main` since 20 Sep failed (confirmed by the lead with `gh run list`):
  Batches 120-122 closed out and pushed while CI was red; two backend flakes
  (`test_durable_rate_limit::test_an_unknown_name_is_charged_…`, a `uq_leagues_join_code`
  collision in `test_scheduler_jobs`) are recorded nowhere. CI runs fewer checks than the local
  gate (no guardrail, no ratchet, no zero-skip), `main` has no branch protection, and
  `phase-closeout.md` says "Do not poll CI".

  **Owner decision, 2026-09-30: yes** — close-out waits for CI on the pushed SHA, reversing "Do not poll CI".

  **Gate maintenance approved (owner, 2026-09-30):** this batch may change these protected
  files and no others — `docs/agent-commands/phase-closeout.md`, `.github/workflows/ci.yml`. Recorded in `scripts/assert-quality-guardrails.sh` by the
  2026-09-28 review branch.

  Decided 2026-09-30 (README decision 6): yes. After the push, close-out waits for
  the run on the pushed SHA and writes its conclusion into the session-log line; red stops a
  group and is treated as red `main`. Add the guardrail and the count check to CI; fix both
  flakes.

  Verification: a rehearsal where a red CI run stops the next batch; CI refuses a skipped test
  and a lowered ratchet; both flakes pass 50 consecutive runs.

  Scope boundary: close-out's CI step, CI's checks, two tests. **Tooling-only — owner-approved
  gate maintenance (edits `phase-closeout.md` and `.github/workflows/ci.yml`).**

- [x] **Batch 200 — The only end-to-end journey runs outside the gate** ✅ 2026-09-30
  — specified from `docs/review/2026-09-28/07-agent-pipeline.md`, PIPE-13 (MED, live, verified).
  `apps/web/e2e/coupon-flow.spec.ts` — unique claims, lock, settle, standings through the real
  bundle and API — runs in neither `ci-local.sh` nor CI. It broke on 23 Sep (Batches 139 and
  157) and stayed broken five days; Batch 149 pushed before running it, and the toast defect it
  then found was live for about 23 minutes.

  **Gate maintenance approved (owner, 2026-09-30):** this batch may change these protected
  files and no others — `scripts/ci-local.sh`, `.github/workflows/ci.yml`. Recorded in `scripts/assert-quality-guardrails.sh` by the
  2026-09-28 review branch.

  Run the journey in `ci-local.sh` and CI (58 s measured; it needs the seeded e2e server and
  `FRONTEND_ORIGIN`), on its own port with the strict-port pattern Batch 152 established.

  Verification: the gate fails when the journey fails; a rehearsal that breaks the pick flow
  is caught.

  Scope boundary: running the existing journey. **Tooling-only — owner-approved gate
  maintenance (`ci-local.sh`, `ci.yml`).**

- [x] **Batch 201 — The split-half refusal is cleared by a flag with no record, and a two-batch split passes it** ✅ 2026-10-01
  — specified from `docs/review/2026-09-28/07-agent-pipeline.md`, PIPE-14 (MED, live, verified;
  PIPE-05 partial). Replayed, the close-out guard refuses all seven API+web batches since
  2ce6f42, but only 136 and 148 have a record of the owner scheduling the shipment;
  `--shipment-scheduled` is a plain argument. And the guard only *reports* existing drift: a
  web-only batch whose route an earlier API-only batch added passes while `/ship-prod` is owed.

  **Gate maintenance approved (owner, 2026-09-30):** this batch may change these protected
  files and no others — `scripts/check-closeout-safety.sh`, `docs/agent-commands/phase-closeout.md`. Recorded in `scripts/assert-quality-guardrails.sh` by the
  2026-09-28 review branch.

  Write a "Close-out safety:" line into every session-log entry naming the guard's verdict
  and, for a split-half batch, who scheduled the shipment and when; refuse a web change while
  drift reports a shipment owed unless the same acknowledgement is given.

  Verification: rehearsals of both shapes refused without the acknowledgement and recorded
  with it.

  Scope boundary: the close-out guard and its record. **Tooling-only — owner-approved gate
  maintenance (`check-closeout-safety.sh`, `phase-closeout.md`).**

- [x] **Batch 202 — The toolchain behind the build is two to four majors behind, with 32 advisories** ✅ 2026-10-11
  — specified from `docs/review/2026-09-28/01-security.md` SEC-30 (LOW; SEC-22 not fixed) and
  `04-performance-operations.md` OPS-15 (LOW) and PERF-22 (LOW). SEC-22 was "folded into Batch
  127", which then left OPS-15 out, so nothing carried it: 32 npm advisories across 17 build and
  test packages (none in the shipped bundle). Vite 5 → 8, ESLint 8 → 10, Tailwind 3 → 4, Vitest
  2 → 5 are current. `framer-motion` is still a declared dependency though nothing imports it.

  **Owner decision, 2026-09-30: refresh**, one major at a time, dropping `framer-motion`.

  **Gate maintenance approved (owner, 2026-09-30):** this batch may change these protected
  files and no others — `apps/web/package.json`, `apps/web/vite.config.ts`, `apps/web/.eslintrc.cjs`, `apps/web/tsconfig.json`, `apps/web/tsconfig.node.json`, `apps/web/playwright.prod-bundle.config.ts`. Recorded in `scripts/assert-quality-guardrails.sh` by the
  2026-09-28 review branch.

  Decided 2026-09-30 (README decision 8): refresh, or record an explicit acceptance. If
  refreshed, one major at a time with the gate green after each, and drop `framer-motion`.

  Verification: OSV re-run clean of build-tool advisories; the full gate green; bundle bytes
  and Lighthouse unchanged or better.

  Scope boundary: the web toolchain. **Tooling — owner-approved (`apps/web/package.json` is
  protected).**

- [x] **Batch 203 — Pipeline and operations hygiene** ✅ 2026-10-11
  — specified from `docs/review/2026-09-28/07-agent-pipeline.md` PIPE-15, PIPE-16, PIPE-17,
  PIPE-19 and `04-performance-operations.md` OPS-19 (all LOW or INFO). Follow-ups agents write
  in the session log become nobody's work (the review has turned today's into rows). Batch 161
  added ten tests true by construction. The stop hook is silent on a dirty batch branch — the
  moment close-out is decided — and speaks on branches with no batch. `claude.yml` is template
  residue with `contents: write` in a public repository (inert: no secrets, every run skipped);
  `pyproject.toml` pins fastapi 0.111.0 and starlette 0.37.2 the gate does not use; the drift
  probe still names Batch 51. `ship-prod.md` runs the Railway and Vercel CLIs on Node 20 in nine
  places, including both rollback commands.

  **Gate maintenance approved (owner, 2026-09-30):** this batch may change these protected
  files and no others — `docs/agent-commands/phase-closeout.md`, `apps/api/pyproject.toml`, `scripts/check-deploy-drift.sh`. Recorded in `scripts/assert-quality-guardrails.sh` by the
  2026-09-28 review branch.

  Add a "Follow-ups" section to the session-log template that close-out copies into rows;
  rewrite 161's tautologies to assert behaviour; fire the hook on the batch branch; delete
  `claude.yml`; drop the stale pins; point the drift probe at a recent route; re-test both CLIs
  on Node 24 and update `ship-prod.md` and STATUS together.

  **Oracle changes approved (agent, under the owner's standing instruction of
  2026-10-11T08:24:15Z; not yet reviewed by the owner):** this batch may replace only the two
  Batch 161 test definitions and five assertion lines fingerprinted in trusted main, and only in
  `apps/api/tests/test_request_budget.py`. The row requires it to “rewrite 161's tautologies to
  assert behaviour”: the replacements must exercise multi-league cold and warm request paths,
  including the 211-day upstream boundary and its `PICKS_BUSY` refusal. Every other removal in
  this file remains blocked; this is not a file-wide or reusable waiver.

  Verification: each item checked; both operator CLIs run on Node 24. The owner waived the
  staging rollback rehearsal on 11 Oct 2026 because staging is decommissioned; production
  rollback commands remain procedure-only and must not be run for this batch.

  Scope boundary: these hygiene items. **Tooling-only (`phase-closeout.md` edits need
  owner-approved gate maintenance).**

- [x] **Batch 204 — A documentation-only close-out commit reruns the whole twelve-check gate ✅ 2026-10-05**
  — from the 2026-10-04 overnight run. Close-out runs the complete `scripts/ci-local.sh` twice
  per batch: on the feature branch, and again at `phase-closeout.md` step 11 after the close-out
  commit, although that commit may touch only `docs/BUILD_PLAN.md`, `session-log.md` and
  `STATUS.md`. The second run re-proves code the first already proved — about 13 minutes a
  batch, roughly 3.5 hours across the batches still open.

  **Owner decision, 2026-10-05:** when a tree differs from the stamped tree only in those three
  files, the stamp check accepts the existing stamp instead of a rerun.

  Then: `scripts/check-closeout-safety.sh`'s stamp check passes when the current tree equals the
  stamped tree, or when every path in `git diff --name-only <stamped tree> <current tree>` is
  exactly one of `docs/BUILD_PLAN.md`, `session-log.md` or `STATUS.md`, and it says which case
  applied. Any other difference, a missing or malformed stamp, a stamp whose tree object is gone,
  or one from a `SKIP_PROD_BUNDLE` run still refuses. Step 11 runs the gate only when that check
  refuses. Both exact-SHA CI waits are unchanged.

  Verification: tests that drive the guard against real trees — an identical tree passes; a
  three-document difference passes and names the documents; a difference in any other path
  (`docs/agent-commands/`, `apps/`, `scripts/`) refuses; a partial stamp and a skipped-browser
  stamp refuse.

  **Gate maintenance approved (owner, 2026-10-05):** this batch may change these protected
  files and no others — `scripts/check-closeout-safety.sh`, `docs/agent-commands/phase-closeout.md`.
  Main's guard must carry the matching `approved_gate_maintenance` entry before the batch branch
  is gated, recorded by the approval-then-attestation sequence Batch 182 used (`543cab4`,
  `4c2d84e`).

  Scope boundary: the stamp check and step 11's wording. No change to `ci-local.sh`, the stamp
  format, CI, or the first gate. Runs on its own, after Group AD's closing `/ship-prod` and before
  Group AE. **Tooling-only; nothing reaches the API image or the web app.**

Batches 205-209 come from ADR 0009 (pay to pick in 2-1 Hibs; owner decisions of 2026-10-12
and 2026-10-13). They run with `/batch-start`, in the order 205, 206, 209, 207, 208: Batch 209
comes from the ADR's 13 Oct amendment and runs ahead of 207 and 208 by owner decision
(2026-10-13T21:41Z). Batches 205 and 206 are complete (13 Oct), and 209 and 207 are complete
(14 Oct), and 208 is complete (16 Oct). Batch 210, the admin-screen half of 208 split off by
owner decision (2026-10-16), is complete (17 Oct).
Batches 211-213 follow launch: 211 (the payments service's own database login) after launch,
212 (members see the money) and 213 (notifications for the organiser and members) raised by the
owner on launch day, 2026-10-17.

- [x] **Batch 205 — A member can pick in a league that charges a fee without having paid ✅ 2026-10-13**
  — specified from ADR 0009, amended 2026-10-13 for weekly dues. 2-1 Hibs members pay £1 a
  week through the owner's Monzo payment link, outside the app, and nothing in the app knows
  who has paid.

  Migration 028, with `docs/runbooks/migration-028-recovery.md`. Every new table follows
  027's RLS pattern.
  - `leagues.entry_fee_pence` (nullable, > 0) and `leagues.payment_link_url` (nullable).
  - A ledger of signed pence entries: payment, round due, due reversal, cash-out, adjustment.
    The Monzo transaction id is unique. There is one round due per `(gameweek_id, player_id)`.
  - A payer map (Monzo user id or normalised name → member).
  - A one-time 18+ confirmation on the membership.

  Behaviour:
  - Only a site admin may set the two league fields. A league admin is refused. Both are
    audited as `league_updated`.
  - A league with a fee refuses public privacy, and a public league refuses a fee.
  - Dues:
    - When a round opens, every active member of a league with a fee owes one fee for it.
      The due is recorded idempotently inside the existing round-opening step, with no new
      scheduled job.
    - A member who joins while a round is open owes that round on joining. Earlier rounds are
      never owed.
    - Dues start with the first round that opens after the fee is set.
  - A member's balance is payments and adjustments, minus dues and cash-outs. Payments clear
    the oldest dues first, and anything beyond them is credit carried forward.
  - The gate sits in `submit_pick`, between the market check and the odds budget charge:
    - It refuses unless the member's balance, including this round's due, is zero or more.
    - The refusal has its own code (402 `PAYMENT_REQUIRED` suggested; never 401, which signs
      the member out).
    - A missed week therefore rolls over.
    - Picking, changing a pick and re-picking cost nothing extra.
  - A voided round reverses its dues for everyone (`void_non_scoring_round`). Leaving or being
    removed before a round locks reverses that round's due (`release_unlocked_picks`).
  - The round payload gains the member's fee status: the amount owed now (arrears plus this
    round), credit, the link, and whether they have confirmed they are an adult.
  - Admin routes:
    - record cash;
    - assign a queued payment, remembering the payer;
    - record a cash-out or an adjustment;
    - list balances and the season pot, which is the dues of rounds within `season_bounds`
      that have been paid.
  - The pick reminder tells a member who owes that they must pay to pick.

  Verification: picks-flow tests for:
  - refused while owing, allowed once paid up;
  - a missed week rolls over: no payment in week 3 means week 4 needs £2;
  - prepaying several weeks carries credit forward;
  - dues are charged once per member per round, however often the opening step runs;
  - a member joining while a round is open owes it, and nothing for earlier rounds;
  - picking, changing a pick and re-picking after a postponed fixture cost nothing extra;
  - a voided round, and leaving before the lock, reverse the due;
  - a league admin refused on both fields, and the privacy refusal;
  - the season pot across a season boundary.

  The existing picks-flow and scheduler suites pass unchanged: a league without a fee behaves
  exactly as before.

  Scope boundary: the migration, the ledger, dues, the gate and the admin routes. No Monzo
  code and no screens. **API-only — `/ship-prod` before Batch 206's web half.**

- [x] **Batch 206 — Members cannot see what they owe or how to pay ✅ 2026-10-13**
  — specified from ADR 0009. Once Batch 205 ships, a member in a league with a fee meets a
  refusal they cannot act on.
  - The round screen shows a pay panel when the member owes. It gives the amount owed, with
    any rolled-over weeks listed, and the league's payment link as a button. The link appears
    only after the one-time "I'm 18 or over" confirmation. A member in credit sees their
    credit.
  - The league page shows the season pot.
  - `usePickEditor` maps the new refusal code, with a row in its refusal table test.
  - `LeagueSettingsPage` shows the fee and link fields to site admins only.
  - A league "Payments" admin screen lists each member's balance (owed or in credit) and the
    queued payments (payer name and date) to assign. It records cash, cash-outs and
    adjustments.

  Verification: vitest for each pay-panel state and for the admin queue; screenshots at
  390 and 1280 px in both themes; a league without a fee renders exactly as before.

  Scope boundary: the screens above. **Web-only — after Batch 205 has shipped.**

- [x] **Batch 207 — There is nowhere to run a second service, so the bank token would have to live in the API** ✅ 2026-10-14
  — specified from ADR 0009, option B. `.railway/railway.ts` owns one service
  (`partial = "api"`), and the API's start command runs Alembic. A second process must not
  migrate, and must not start against a schema it does not expect.
  - Declare a `payments` service with one replica and its own sealed variables (Monzo
    client id and secret, the token encryption key, the webhook path secret, the database
    URL), all preserved.
  - Its start command runs no Alembic and refuses to start at an unexpected revision.
  - `scripts/assert-deployment-config.py` expects both services' variables.
  - `/ship-prod` and `scripts/check-deploy-drift.sh` ship and check both.
  - The Architecture section above gains the payments service.

  **Gate maintenance approved (owner, 2026-10-14):** this batch may change exactly four deploy
  files: `scripts/check-deploy-drift.sh` (checks both services), `.railway/railway.ts` (declares
  `payments`), `scripts/assert-deployment-config.py` (asserts both services' settings and
  variables) and `docs/agent-commands/ship-prod.md` (ships the API first, then payments). Only
  `scripts/check-deploy-drift.sh` is in the guard's protected set, so main's
  `approved_gate_maintenance` entry for 207 names that path alone; the other three are approved
  here as deploy files. No other protected file may change.

  Owner decisions of 2026-10-14:
  - The service is named `payments`. Its sealed variables are `MONZO_CLIENT_ID`,
    `MONZO_CLIENT_SECRET`, `MONZO_TOKEN_ENCRYPTION_KEY`, `MONZO_WEBHOOK_PATH_SECRET` and
    `DATABASE_URL`, plus `ENVIRONMENT`, `LOG_LEVEL` and `RAILWAY_GIT_COMMIT_SHA` as the API has.
  - It is declared switched off in both Railway projects, so no `/ship-prod` creates it. The
    owner creates it and seals its variables before Batch 208; a one-line commit then switches
    it on. `/ship-prod` refuses the payments half until its service id is recorded, and the
    drift check reports it as not yet created until its origin is recorded.
  - This batch edits `.railway/railway.ts` and adds the boot under `apps/api`, so close-out
    classifies it as API-reaching. That is the honest label: a `/ship-prod` is owed after the
    push, with no member-visible change, and it may wait for Batch 208.

  Verification:
  - deployment-config tests for both services;
  - the payments process refuses to boot at a wrong revision;
  - a dry run of `/ship-prod`'s checks names both services.

  Scope boundary: deploy configuration and the second process's boot. No Monzo logic.
  **Deploy configuration; reaches the API image paths, so `/ship-prod` is owed after push (no
  member-visible change); owner-approved gate maintenance.**

- [x] **Batch 208 — Payments through the league's Monzo link never reach the app** ✅ 2026-10-16
  — specified from ADR 0009. The payments service, running on Batch 207's service.

  Monzo connection:
  - Its own Monzo OAuth client, connected once by the owner (browser, then the Monzo app).
  - The token is encrypted at rest with a key only this service holds, and refreshed
    unattended with rotation.

  Reading payments:
  - A webhook at a secret path treats each event only as a nudge and re-reads the
    transaction from the API.
  - A catch-up read every five minutes covers missed webhooks.
  - Only transactions whose `universal_payment_link_id` is the league's configured link
    count.
  - Monzo-app payers (`user_…`) are matched by user id. Card payers (a fresh `anonuser_…`
    each time) are matched by normalised name. Unknown payers are queued.
  - It writes ledger rows deduplicated by Monzo transaction id, since `created` and
    `updated` events repeat.

  Limits:
  - It never calls a Monzo write endpoint.
  - It logs no transaction bodies.
  - It reports link health (last success, token expiry) to the admin screen.

  Verification: tests use synthetic payloads shaped like the spike's samples, never real
  data. They cover:
  - the link filter;
  - both payer kinds;
  - deduplication across events;
  - an unsigned webhook body never trusted without a re-read;
  - refresh with rotation;
  - a Monzo outage leaving manual entry working.

  Then the owner's launch steps in ADR 0009.

  **Oracle changes approved (owner, 2026-10-16):** this batch may replace only the two lines
  fingerprinted in trusted main, both in `apps/api/tests/test_payments_service.py`: Batch
  207's test title `test_the_payments_route_table_is_only_the_health_pair` and its assertion
  that the route table is exactly the health pair. The replacement must still assert the exact
  route table: the health pair plus the three Monzo routes this batch adds. Nothing else may be
  changed, removed, skipped or loosened. This is not a file-wide or reusable waiver.

  Owner decisions of 2026-10-16:
  - A league's payments are the ones carrying its Monzo link id (`unipaylink_…`), a new
    site-admin league field beside the fee and the link. Nothing is read until one is set.
  - Only payments made after the owner connects count; earlier ones are opening balances
    (ADR 0009's launch step 8).
  - The service registers its own webhook. Its Monzo calls are allow-listed — token,
    accounts, transactions, webhooks — and never touch pots, the feed or annotations.
  - API only. The admin-screen half (the link-id field and the link-health panel) is Batch
    210, after this batch's `/ship-prod`: close-out refuses an API+web batch while a
    `/ship-prod` is owed, and Batch 207's is.
  - The service keeps the API's database login for now (owner, 2026-10-15).

  Scope boundary: the payments service and its ledger writes, migration 029 (the connection
  row and the league's link id), and the API's link-id field and link health. No web change.
  **Ships on the payments service through `/ship-prod`, after Batch 207.**

- [x] **Batch 209 — A member must say they are 18 or over before they can pay, and the pick cards look open while they owe** ✅ 2026-10-14
  — specified from ADR 0009's amendment of 13 Oct 2026 (owner decision, 2026-10-13T21:41Z).
  Runs ahead of Batches 207 and 208, by owner decision. Members must still be adults, but
  that is now the owner's responsibility, so the app stops asking. And a member who owes sees
  pick cards that look open, and learns of the lock only from the 402 refusal after a tap.

  API:
  - `round_fee_status` sends `payment_link_url` to every member of a league with a fee,
    whether or not they ever confirmed.
  - `adult_confirmed` stays in the payload for compatibility; nothing reads it.
  - The `adult_confirmed_at` column and `POST /api/v1/leagues/{slug}/adult-confirmation`
    stay, unused. No migration.
  - `submit_pick`'s 402 `PAYMENT_REQUIRED` gate and the dues rules do not change.

  Web:
  - `PayPanel` drops the "I'm 18 or over" step and shows the Pay button whenever the
    payload carries a link. With no link, it still says to ask the organiser.
  - `CurrentRoundPage` greys out the pick cards — the same locked state a shut round uses —
    while `fee.owed_pence > 0` and the round is pickable. The pay panel stays above them.
    Paid up or in credit, the cards behave as before.
  - The site-admin hint under the payment-link field (`LeagueSettingsPage`) stops saying
    members see the link only after confirming they're 18 or over.
  - A league without a fee renders exactly as before.

  Verification:
  - API: a member who never confirmed gets the link in the round payload, with
    `adult_confirmed` still present; a league without a fee still sends no fee status; the
    existing picks-flow and pay-to-pick suites, including the 402 gate, pass unchanged.
  - Web vitest: the owed panel shows the Pay button with no confirmation step, whatever
    `adult_confirmed` says, and no state renders the confirmation; the cards are locked while
    the member owes in a pickable round, open once paid up or in credit, and unchanged in a
    league without a fee.
  - Screenshots at 390 and 1280 px in both themes: the owed pay panel with its link, and the
    greyed-out cards.

  **Oracle changes approved (owner, 2026-10-14):** this batch may replace only the seven
  lines fingerprinted in trusted main: one test title in `apps/api/tests/test_pay_to_pick.py`
  (Batch 205's link withheld until a member confirms), and three test titles and three
  assertions in `apps/web/src/test/PayPanel.test.tsx` (Batch 206's "I'm 18 or over" step and
  its confirmation POST). The replacements must prove the link reaches a member who never
  confirmed and that no panel state asks an age; separate tests must prove the pick-card lock.
  Nothing else may be changed, removed, skipped or loosened. This is not a file-wide or
  reusable waiver.

  Scope boundary: the payload's link, the pay panel, the pick-card lock and the one admin
  hint. No migration, no removal of the column or route, no change to the 402 gate or the
  dues rules, no Monzo code. **API + web; the owner has scheduled its `/ship-prod` for
  straight after close-out.** Before that shipment, the old API withholds the link from a
  member who never confirmed, so the new panel shows no button; no league has a fee, so
  nobody sees the gap.

- [x] **Batch 210 — The organiser cannot see whether Monzo is connected, or tell the app which link is the league's** ✅ 2026-10-17
  — the admin-screen half of Batch 208, split off by owner decision (2026-10-16) because
  close-out refuses an API+web batch while a `/ship-prod` is owed. Batch 208's API already
  takes a league's `monzo_link_id` (site admin only, `unipaylink_…`, unique across leagues)
  and reports `monzo_link` health on the payments overview. Runs only after Batch 208's
  `/ship-prod`, and before ADR 0009's launch step 7.

  Web:
  - `LeagueSettingsPage`: a site-admin "Monzo link id" field beside the fee and the payment
    link, with the API's refusals (`MONZO_LINK_IN_USE`, a malformed id) said plainly.
  - `LeaguePaymentsPage`: a link-health line — not connected, waiting for approval in the
    Monzo app, connected (last read, token expiry), or needs reconnecting — with the last
    error only when it is newer than the last success, and when payments start counting.
  - A league without a fee renders exactly as before.

  Verification: vitest for both, including an old API that sends neither field; screenshots
  at 390 and 1280 px in both themes.

  Scope boundary: the two screens. **Web only.**

- [x] **Batch 211 — The payments service signs in to the database with the API's login** ✅ 2026-12-31
  — raised by Batch 208. Owner decision (2026-10-16): deferred until after ADR 0009's
  launch. `payments`' `DATABASE_URL` is the Railway reference `${{api.DATABASE_URL}}`, so a
  compromised payments process could reach every table the API can. Give it its own role
  with only what it uses: read `alembic_version`, `leagues`, `league_memberships` and
  `payer_mappings`; read and insert `ledger_entries`; read and write `monzo_connections`;
  read and insert Batch 214's pot table.
  The owner creates the role's credential in Supabase and repoints the variable; the batch
  decides whether the grants live in a migration or a runbook, and proves the service
  still boots, reads and writes with nothing more.

  Scope boundary: the payments service's database access. **Runs after launch; needs an
  owner credential change.** Owner decision 7 (14 Dec 2026): late January 2027, midweek,
  after the owner re-approves Monzo (due about 14 Jan), so a missing grant cannot break that
  re-approval as the old one lapses.

  **Review 2026-12-23 (SP286-03, `docs/review/2026-12-23/08-follow-through.md`):** still accurate, and the case is stronger. Add a read-only operator login while here. Late Jan, beside Batch 301.

  Owner decision, 29 Dec 2026 (10:37 UTC): go, with migration 036 for the new login's own row rules. The owner
  creates the two logins and points one Railway setting at the new one, after the Monzo re-approval.

  Owner decision, 31 Dec 2026, 10:23 UTC: release all six (301, 306, 308, 309, 318, 211) together today, instead of from 18 Jan.

  One push carries all six batches and the guard judges it under this batch's number, so their approvals are
  recorded here. The exact lines are listed under 306, 308 and 309 above or below.

  **Gate maintenance approved (owner, 31 Dec 2026, 10:23 UTC):** it may change `apps/api/tests/conftest.py`, three lines, a rename only (309).

  **Oracle changes approved (owner, 29 Dec 2026 for 306 and 31 Dec 2026, 10:23 UTC for 308 and 309):** 44 different lines,
  52 copies, in these files and no other:
  - `apps/api/tests/test_config.py`
  - `apps/api/tests/test_fantasy_european_leagues.py`
  - `apps/api/tests/test_fotmob_health.py`
  - `apps/api/tests/test_odds_api_football.py`
  - `apps/api/tests/test_scheduler.py`
  - `apps/api/tests/test_slate_verification.py`
  - `apps/api/tests/test_two_game_payment_context.py`
  - `apps/web/e2e/coupon-flow.spec.ts`

  Outcome (31 Dec): live as `3d6efb0`, with migration `036`. Both services still sign in as before: the owner makes the two
  logins and changes the payments service's setting later, by `docs/runbooks/database-logins.md`.

- [x] **Batch 212 — Members cannot see the prize fund's targets, or who has paid** ✅ 2026-10-17
  — raised on launch day (owner, 2026-10-17). Members see the season pot on the standings
  page and their own position on the round's pay panel, nothing else. The organiser's
  Payments screen is site-admin only.

  Owner decisions of 2026-10-17:
  - Every member of a league with a fee sees every member's status: paid up, in credit £X,
    or owes £X. A friends' league, and the nudge is the point.
  - "Target" shows both: **to date** (the fee × this season's rounds that have opened) and
    **full season** (the fee × the season's rounds, labelled an estimate while the season's
    last round is not known).

  API:
  - `GET /api/v1/leagues/{slug}/money` for members (and site admins) of a league with a
    fee; a league without one answers `404`. It returns the season pot, the target per
    person and in total, both to date and full season, and each active member's public
    name and status. No payer names, notes, Monzo ids or ledger rows.
  - The full-season round count comes from the season calendar where it is known; where it
    is not, the batch picks a documented rule (for example, weekly rounds to 31 May) and
    flags the figure as an estimate. To-date figures are exact.
  - `round_fee_status` carries earlier charges that are not rounds (an organiser's
    adjustment, such as "owed before the app") as a single "earlier balance" amount, so the
    pay panel's lines add up to what it asks for. Never the organiser's note.

  Web:
  - A **Money** card on the league page: prize fund so far, target to date and full
    season (per person and total), and how far short of the to-date target the pot is.
  - Every member's status, sorted owes first, then paid up, then credit; a former member
    is not listed.
  - The pay panel lists "Earlier balance £X" beside the rounds it owes.
  - A league without a fee renders exactly as before.

  Verification:
  - API: a member reads; a non-member and a league without a fee are refused; the pot,
    both targets and every status against a seeded ledger (payments, dues, reversals,
    charges, credit); nothing private in the payload.
  - Web vitest: the Money card, the status list and its order, the earlier-balance line,
    and an API that sends neither.
  - Screenshots at 390 and 1280 px in both themes.

  Scope boundary: the money read and its two screens. No change to the dues rules, the pick
  gate or the ledger. **API + web: close-out needs the owner to schedule its `/ship-prod`.**

- [x] **Batch 213 — The organiser learns of a queued payment or a broken Monzo link only by looking** ✅ 2026-10-18
  — raised on launch day (owner, 2026-10-17). On the first morning the owner had to watch
  "Waiting to be matched" by hand, and a Monzo link needing reconnection shows only on the
  Payments screen. Members are not told when their payment arrives.

  - Site admins get a notification (push, and the in-app inbox) when a link payment lands in
    the queue, at most one per payment.
  - Site admins get one when the Monzo link needs connecting again, or has failed to read
    for an hour, and one when it recovers; never one per failed read.
  - A member gets one when a payment of theirs is recorded (matched automatically or
    assigned), saying the amount and whether they can now pick.
  - The API's scheduler sends all three, reading the ledger and the connection's health
    columns: the payments service holds no push keys (ADR 0009 option B) and keeps none.
    Each event is sent once, so the batch records what has been sent (likely a migration).
  - Each is a mutable notification category, like the ones migration 027 added.

  Verification: tests for each trigger, sent once across repeated runs, the admin-only
  audience for the first two, mute respected, and no payer name or Monzo id in a member's
  notification.

  Scope boundary: the three notifications and what records they were sent. No change to how
  payments are read or matched. **API (+ web if the categories need settings copy):
  `/ship-prod` owed after close-out.**

- [x] **Batch 214 — The owner's own top-ups into the pot are never counted, and Monzo's 90-day approval lapses unannounced** ✅ 2026-10-25
  — raised by the owner on 2026-10-24. The owner pays their £1 by moving it from their
  current account into the league's Monzo pot, and the app never sees it.
  `ingest.link_payment` keeps only money *in* that carries the league's `unipaylink_` id; a
  pot transfer is money *out* of the current account with no link id, so it is dropped
  before matching and never even queued. Production on 24 Oct: the owner's ledger held two
  dues and one £1 recorded by hand (17 Oct), and no payment read from Monzo, so the owner
  owed £1 on the morning of a lock; all 20 link payments from members had been read and matched.

  Owner decision (2026-10-24): the owner never puts other members' cash into the pot, so
  every top-up from the connected Monzo account into a league's pot is the owner's own
  payment, booked to them automatically.

  Top-ups (payments service):
  - A top-up is a transaction read from the connected account that moves money from a
    current account into a pot: a negative amount, not declined, in sterling, made after
    counting started. The owner's July samples (`~/monzo-spike/out/`) show a pot deposit
    as scheme `uk_retail_pot` with `pot_id`, `pot_account_id`, `pot_deposit_id`, `trigger`
    and `user_id` in its metadata. It is recorded as a payment of the amount moved, keyed
    by its transaction id like a link payment, so the webhook and the catch-up write it once.
  - It counts only into a league's own pot. The service learns a league's pot from the pot
    identifiers its link payments carry (`collectionpot_…` per ADR 0009's evidence, which
    never recorded the field: read the transaction and its metadata, as Batch 208 did for
    the link id; never the transaction's own `account_id`). Migration `031` stores them in a
    payments-owned table, one league per pot, with when each was learned. At first run the
    service learns them from the link payments still in Monzo's history, so the first
    top-up need not wait for a member's payment; it never re-reads history every five
    minutes.
  - A top-up counts only if it was made after its pot was learned, so no week the owner has
    already recorded by hand is counted again.
  - The payer is the Monzo user who moved the money (`metadata.user_id`), matched through the
    payer map like a Monzo-app payer. The first top-up waits in the queue, and Batch 213's
    notice asks the organiser to match it. Once it is assigned, every later top-up is booked
    automatically and sends Batch 213's "payment received". The queue and its notice name
    the account holder from `/accounts`' owners, not "a payer".
  - Ignored: money taken out of the pot (the payout happens outside the app; a top-up taken
    back out is corrected with an adjustment), and moves into any other pot.
  - Fail safe: a pot transfer the service cannot place is ignored, as today. Until the
    first top-up is recognised, each manual pot move it reads logs one structure-only line
    (scheme, sign, metadata keys, id prefixes, trigger, and whether its pot matches a
    learned one), and learning logs which field held the pot. Never an amount, name, note,
    description or full id. The capture stops once a top-up has been recognised.
  - No new Monzo call: `/pots` stays refused and the allow-list is unchanged.

  Monzo's 90-day approval:
  - Monzo makes the owner approve a developer app again every 90 days. After that the
    token still refreshes, but every read is refused (`forbidden.insufficient_permissions`).
    The old `~/monzo-spike` hit exactly this on 24 Oct, 90 days after its 26 Jul approval.
    The payments service was approved on 16 Oct, so its turn comes around 14 Jan 2027.
  - Record when approval was last given: `monzo_connections.approved_at`, set when the
    status turns `connected`. Migration `031` backfills the live row from
    `webhook_registered_at`, which the first connected read set.
  - The existing `payment_notices` job sends site admins one notice seven days before
    approval plus 90 days, with the date and how to connect again, once per approval. It
    mutes with the Monzo-link category; no new job or mute column.
  - The Monzo card shows the date approval lasts until. A `forbidden` read is described as
    the approval having lapsed or been withdrawn, with how to connect again, both on the
    card and in Batch 213's "stopped reading" notice.

  Webhook re-reads:
  - Every webhook re-read is refused: 26 `monzo link error: refused` lines between 07:17 and
    09:44 UTC on 24 Oct, four or five per payment, each payment then found by the
    five-minute read. Log Monzo's status and short error code for a refused call (never the
    body). Stop recording a refused re-read as the link's last problem, which makes the card
    show "Reading from Monzo failed (refused)" for a few minutes after every payment. Fixing
    the cause is a follow-up once the code is known; pots have their own transaction feed,
    which is a likely reason.

  Verification:
  - Unit: top-up parsing (deposit, withdrawal, declined, other currency, no user id); a pot
    learned from each field a link payment could carry it in; a pot claimed by a second
    league refused; capture lines carrying no amount, name, note or full id.
  - Database: the first top-up queued under the holder's name, assigned, then the next
    booked automatically; the webhook and the catch-up write one entry; a top-up made before
    its pot was learned, or into another pot, is not counted; the first-run history read
    learns the pot and is not repeated every run; `approved_at` set on approval and
    backfilled; the warning sent once, to site admins only, and muted by its category; a
    refused re-read logged and not recorded.
  - Migration `031` on clean PostgreSQL, with RLS forced on the new table and no public-role
    grants, and its forward-recovery runbook.
  - Web vitest: the approval line, the lapsed wording, and an API that sends neither.
    Screenshots of the card at 390 and 1280 px in both themes.

  Scope boundary: the payments service's reading (top-ups and webhook re-reads), the
  approval warning and its card line. No change to dues, the pick gate, or how link payments
  match. **API (migration `031`) + payments + web: close-out needs the owner to schedule its
  `/ship-prod`.** Once it ships, the owner stops recording their own £1 by hand and assigns
  the first top-up once.

- [x] **Batch 215 — Monzo refuses every webhook re-read, so webhooks never speed anything up** ✅ 2026-11-09
  — raised by Batch 214. On 24 Oct every webhook nudge's `GET /transactions/<id>` was refused
  (26 between 07:17 and 09:44 UTC, four or five per payment), and each payment then arrived
  through the five-minute read. Batch 214 logs the HTTP status and Monzo's error code for a
  refused re-read (`monzo webhook re-read refused: …`) and no longer records it as a link
  problem. Read those lines after Batch 214's shipment, find the cause (pots keep their own
  transaction feed, a likely one), and either make the re-read work for the transactions that
  matter or stop registering a webhook that never helps.

  Verification: tests for whichever fix, against a synthetic Monzo that refuses as production
  does.

  Scope boundary: the webhook path of the payments service. No change to the five-minute read
  or to matching. **API-only (payments service): `/ship-prod` owed after close-out.**

- [x] **Batch 216 — The owner's top-ups are still not counted: the pot has a different id on each side** ✅ 2026-10-25
  — raised by Batch 214's shipment (25 Oct). Batch 214 learns a league's pot from its link
  payments, which name it in `metadata.collection_pot_id` (`collectionpot_…`). Every pot deposit
  names the same pot by `pot_id` (`pot_…`) and `pot_account_id`, so nothing matched and no
  top-up was booked (the designed safe failure). The first read after the shipment logged the
  real shapes, structure only:
  - 23 **contribution legs**, one per link payment: `uk_retail_pot` debits with
    `trigger=collection_pot`, `external_id` `collection_…`, and either
    `collection_pot_contributor_user_id` and `contributor_user_id` (10, app payers) or
    `contributor_name` (13, card payers). This is Monzo filing each member's link payment into
    the pot, which ADR 0009's evidence missed.
  - 2 **owner moves**: `uk_retail_pot` debits with `trigger=user` and a `move_money_transfer_id`,
    no contributor field.

  The fix, in the payments service:
  - Learn the pot's `pot_…` id and `pot_account_id` from a contribution leg, tied to the league
    by the link payment it files: the same amount, its contributor the payer (user id for an app
    payer, name for a card payer), and close in time. If a link payment and its leg share an id
    such as `ledger_insertion_id`, prefer that. Never "the only league with a link".
  - **A contribution leg is never a top-up**: `trigger=collection_pot` or any contributor field
    excludes it. Without this, every member's payment would also be booked to the owner.
  - Top-ups count from when the `pot_…` id is learned, as Batch 214 rules.
  - The structure-only capture stays until the first top-up is recognised.

  Verification: fixtures copied from the logged shapes (keys only); a contribution leg never
  booked as a top-up; the pot learned from a leg only through its own link payment, and not
  from another league's; an owner move into it booked once and queued the first time.

  Scope boundary: how the payments service places pot moves. No change to link-payment matching,
  dues or the API. **API-only (payments service): `/ship-prod` owed after close-out.** Until it
  ships, the owner records their own £1 by hand.

- [x] **Batch 217 — Picks are refused for hours when the odds provider says no, and the log blames the key** ✅ 2026-10-31
  — raised by the 31 Oct incident. odds-api.io moved Bet365 onto paid plans at 19:00 UTC on
  26 Oct, and the free key then got `403 {"error":"Bet365 is only available on our paid plans.
  Upgrade at https://odds-api.io/dashboard"}` on every Bet365 odds request. `odds_api._get`
  turns every 401/403 into "odds-api.io rejected the API key (403)" and drops the body. The
  31 Oct round opened at 03:00 UTC and refused every pick with `ODDS_UNAVAILABLE` (16 by
  10:30) while the card showed cached prices, and nothing told anyone. A `403` never started a
  hold-off either, so every card load re-asked every stale chunk: between 06:27 and 10:36 UTC
  the old process spent about 135 requests on refused chunks and 34 on refused picks, close to
  emptying the 500-a-day plan. The owner switched production to Betfair Sportsbook at 10:36 UTC
  with no code change. At 11:05 a `429` started the 300-second hold-off and refused 14 more
  attempts, again silently.

  The provider's reason:
  - A 401/403 still raises `OddsProviderAuthError`, now carrying the provider's own words: the
    body's `error` text (or the raw body) with whitespace collapsed, the key masked if the body
    echoes it, cut to 200 characters. Never the request URL, which carries the key.
  - When those words name the pinned bookmaker (or say "bookmaker"), it raises a subclass,
    "bookmaker not on this plan", which also names the bookmaker. Every other 401/403 stays
    "key rejected", and its message still opens "odds-api.io rejected the API key".
  - The port names five reasons a pick could not be priced: bookmaker not on this plan, key
    rejected, rate limited (a `429` or the hold-off), fixture refused (a `400` on its id) and
    provider error (everything else).
  - `pick refused: odds unavailable` and `odds refresh failed, serving cached` log the reason
    and the provider's words as fields of their own, beside the existing `error`.

  The hold-off:
  - A refused key or a bookmaker not on the plan holds the odds cache off upstream for
    `ODDS_REFUSED_COOLDOWN_SECONDS` (900, a quarter of an hour), the way a `429` holds it off
    for five minutes. The refill stops at the first refused chunk rather than asking the rest.
  - Inside it the card serves its cached prices marked degraded, and a pick is refused with the
    same typed error and the provider's words without sending a request, so the notice below
    still names the reason.
  - It survives a cache invalidation, like the `429` cooldown. A restart clears it, so a fix
    made through a variable (as on 31 Oct) works at once; a fix made at the provider without a
    restart (buying the plan) is picked up within the quarter hour.
  - A refusal that lasts all day costs at most one request per hold-off, 4 an hour and 96 a
    day, instead of one per chunk on every card load.

  The admin notice:
  - The first pick refused for odds in an open round tells every site admin, by push and the
    in-app inbox, which league, why and what the provider said. Once per round per reason: the
    claim is Batch 213's `notification_sends` row (`odds_unavailable`, `<round id>:<reason>`),
    so concurrent refusals and redeploys still send it once.
  - Sent from the refused request itself, so it arrives within seconds. The claim and inbox rows
    commit first, then the pushes go, then the member gets the `503`, so that member waits for
    the admins' pushes once (each bounded by the existing 5-second timeout). A later refusal
    costs one insert that finds the claim taken. A notice that fails is logged, and the member
    still gets the `503`.
  - The inbox row hangs on the round's league and links to the admin dashboard. No mute toggle
    of its own, like the backup and discovery alarms, so no migration and no web change. Global
    mute, a muted league and quiet hours still apply, as for every notice.

  Verification:
  - Mock-transport tests, no live call: the recorded 31 Oct body raises the bookmaker error with
    the provider's words; a key-rejection body (401 and 403) raises the key error; a body that
    echoes the key is masked; an over-long or HTML body is cut; no message carries the URL or the
    key; still one request, never retried. Each error maps to its reason.
  - Both log lines carry the reason and the provider's words.
  - Cache tests: a refused chunk stops the refill and starts the hold-off; card loads and picks
    inside it send nothing; the pick gets the typed error with the provider's words; the first
    call after it asks once; it survives an invalidation; other failures still retry on the
    next load.
  - Budget tests (`test_request_budget.py`): the 31 Oct morning replayed against a refusing
    provider, a card load a minute for four hours and 34 picks, costs at most one request per
    hold-off; a whole day of it fits the daily limit beside discovery.
  - Database tests: a refused pick notifies the test's own admins once, with the reason in the
    copy; a second refusal for the same reason in the same round sends nothing; another reason,
    or the same reason in another round, sends again; members who are not admins get nothing;
    a notice that raises still answers `503`.

  Scope boundary: the odds error's reason, the refusal hold-off, the two log lines and the
  pick-path notice. No change to the `429` hold-off, the browse fallback or the budget limits;
  no recovery notice, no migration, no web change. **API-only: `/ship-prod` owed after
  close-out.** Paying for Bet365 stays the owner's decision.

- [x] **Batch 218 — "Take the new price" re-sends the old one, so a moved price can never be taken** ✅ 2026-11-07
  — raised by the owner on 7 Nov. Batch 114 refuses a pick whose price moved with
  `409 PRICE_MOVED:<new price>`, and the toast offers "Take <new price>". That button re-sends
  the original body, which still carries the price the card showed, so the API refuses it again
  with the same `409`, every time. The card is not re-read either, so tapping the selection
  again sends the old price too. Each try counts against the member's 10 submissions an hour,
  and the eleventh gets the rate limiter's `429`, which has no `detail`, so the app shows
  "API error 429". On 7 Nov two members were caught: one at 06:58 UTC (1.17 to 1.18, nine
  refusals, then the `429`) and one at 11:53 (2.50 to 2.63, ten refusals, then the `429`). Each
  then could not pick for up to an hour, and every futile try spent the league's 50-an-hour,
  100-a-day submission budget.

  - "Take <new price>" sends the price it names. A price the app cannot read offers no button,
    because a missing price skips the API's check and would freeze a number the member never
    saw.
  - A `PRICE_MOVED` refusal re-reads the round, so the card draws the price the API now has (the
    pick-time fetch refreshed that fixture's cached entry), and tapping the card works as well.
  - A `429` from the pick route that is not `PICKS_BUSY` is the member's own hourly limit, and
    says so: the pick was not saved, and they can try again later.

  Tests (`usePickEditor.test.tsx`): the retake sends the named price; the refusal re-reads the
  round; an unreadable price offers no button; the member's own `429` reads as its own refusal
  while `PICKS_BUSY` keeps its copy.

  Scope boundary: the web pick editor only. No API change, so the 10-an-hour limit and what
  counts against it stay as they are. **Web-only.**

- [x] **Batch 229 — CI's browser jobs cannot install Chromium on GitHub's new Ubuntu 26.04 runner** ✅ 2026-11-19
  — raised 18 Nov 2026. The Quality workflow's three jobs run on `ubuntu-latest`, which GitHub
  now resolves to Ubuntu 26.04 (image 20261111.196.1). The pinned Playwright 1.60.0 refuses that
  image ("Playwright does not support chromium on ubuntu26.04-x64"), so `prod-bundle` and
  `coupon-journey` fail at `playwright install --with-deps chromium` before any test runs, on
  every push, `main` included. First seen on run 44329972241 (18 Nov). The last green `main`
  run (9 Nov, `dfb39fe`) ran on Ubuntu 24.04. The `gate` job is unaffected.

  - All three Quality jobs run on `ubuntu-24.04`, the image the whole workflow last passed on.

  Tests: none change. The exact-SHA Quality run must pass all three jobs on Ubuntu 24.04.

  **Gate maintenance approved (owner, 2026-11-18):** this batch may change exactly one
  protected file, `.github/workflows/ci.yml`, and in it only the three `runs-on` labels and a
  comment saying why. No other protected file may change.

  Scope boundary: the runner label only. No Playwright, Node, Python or dependency change; a
  Playwright release that supports Ubuntu 26.04 is a separate toolchain decision.
  **Tooling-only.**

- [ ] **Batch 230 — CI stays pinned to Ubuntu 24.04 until Playwright supports the newer image**
  — follow-up from Batch 229 (19 Nov 2026). The pin holds only until GitHub retires
  `ubuntu-24.04`. Before then, move to a Playwright release that installs Chromium on GitHub's
  current Ubuntu image, and return the three Quality jobs to it.

  - Check first that the chosen Playwright still installs Chromium on this Mac (macOS 13), or
    the local gate's browser checks stop working.
  - Needs owner-approved gate maintenance: `apps/web/package.json` and `.github/workflows/ci.yml`
    are protected.

  Not urgent until GitHub announces the 24.04 retirement; the owner schedules it.
  **Tooling-only.** Checked 14 Dec 2026: Playwright has supported Ubuntu 26.04 since 1.61.0
  (15 Jun 2026; the repository is locked at 1.60.0, the latest is 1.66.0), and GitHub has
  announced no retirement of `ubuntu-24.04`, which its policy starts only when a newer image
  ships. Owner decision 7 (14 Dec 2026): stays deferred.

  **Review 2026-12-23:** keep deferred. The Playwright blocker may already be gone (unverified: it rests on third-party copies of the release notes). Trigger: GitHub announcing the retirement of `ubuntu-24.04`.

### Two games per football week — inactive build, then gated activation

Defined 12 Nov from `docs/two-games-per-week-plan.md`, the review and the three
feasibility reports. Saturday's 14 Nov noon provider observation runs alongside
the build; it gates accepted live opening coverage and activation, not local
implementation. The free account is the baseline. No price-coverage exception,
smaller membership limit, stale frozen price or subscription is adopted here.

Order: **219 → 220 → 221 → 222 → 223 → 224 → 225 → 226 → 227 → 228**.
Every implementation batch keeps its own branch and full gate. Batch 227 may
be developed/tested locally before production shipment, then pauses at its
close-out checkpoint. Batch 228 follows successful shipment and 227 close-out;
these rows do not introduce a stacked-branch workflow. Web close-outs and pushes
require the API checkpoint after 226: explicit `/ship-prod`, successful API and
payments shipment on the same image/migration head, with the new format disabled.
A shipment scheduling acknowledgement does not satisfy this stronger checkpoint.
No `/group-start` alias is assigned by these rows. Batch 211 remains deferred
and is not silently included in this sequence.

12 Nov owner scope: complete/test locally and leave production for review. When
invoked, `docs/two-games-per-week-overnight-prompt.md` permits a local branch stack
through 228 without the usual clean-main, automatic close-out or production
shipment prerequisites between local builds. It permits no merge/push/deploy or
checked batch rows; the normal shipment and formal close-out gates remain.

Build/test acceptance, production shipment and feature activation are distinct.
Until explicit exact-league/week activation, the new format must create no live
games, picks, weekly dues or notices and start no new provider workers. Existing
legacy leagues retain their behaviour. A flag does not waive migration recovery,
old-writer compatibility, full gates or failed component acceptance.

- [x] **Batch 219 — Define the two-game contracts and separate the release gates** ✅ 2026-11-22
  — prerequisites: approved rules and the revised plan. Record group/fantasy
  windows, locks, independence, partial entries, scoring, continuous season totals
  and unconditional £1 calendar-week billing. Specify explicit league/week/game/
  slot API identities, inactive/legacy responses, three-state Saturday home,
  price provenance, fee status and addressed notifications. Update the product
  contract and architecture map with the opt-in design, labelled inactive.
  Record unresolved coverage, quota, supported-load and latency criteria in an
  activation checklist; the 14 Nov observation is not a start prerequisite.
  Include all F1–F6, C1–C6 and Q1–Q9 examples from
  `docs/two-games-per-week-acceptance-examples.md`: exact billing-week boundary,
  legacy-to-new fee cutover and early/intervening dues; the first live legacy
  coupon alongside next-week fantasy; rolling hour/day boundaries, spent quote
  followed by rollback, counted retries, refused admission and process restart.
  Map each case to contract fields/responses and its downstream test batch.
  Use the owner-approved Monday 00:00–Monday 00:00 Europe/London interval, labelled
  by its Saturday. Define membership mapping/cutover before 220; do not infer a
  different monetary boundary or mark incomplete contract work accepted.
  Acceptance: every approved rule has a concrete API/state acceptance example;
  fake-provider/scratch-database work can begin while live activation stays
  blocked. Scope: contracts and documentation; no live billing or activation.

- [x] **Batch 220 — Add isolated two-game storage and a default-disabled rollout gate** ✅ 2026-11-22
  — prerequisite: 219. Add the parent/child format model, separate group/fantasy
  picks, explicit fixture memberships, future membership/billing provenance and
  durable provider-budget/snapshot/work-cursor storage. Enforce same-league/week
  ownership, immutable week format, group member/fixture uniqueness, fantasy
  slots 1–6 and per-member fixture uniqueness. Fence old writes/jobs from new
  weeks; do not copy or reinterpret historical picks. Introduce the disabled
  rollout gate before any new worker or billing caller can run.
  Acceptance: clean and representative populated current-head upgrades;
  historical identifiers/results/points/ledger/events preserved; forced RLS,
  indexed foreign keys and no public grants; concurrent constraints and atomic
  replacement failures; old-reader/writer compatibility and rehearsed forward
  recovery. Restart cannot reset spent provider quota or lose committed work.
  Trace the F/C/Q acceptance examples to the chosen week identity, constraints
  and budget representation; an existing fixed-window counter is not a rolling
  transport allowance.
  Scope: schema, persistence primitives and isolation; no new member entry flow.

- [x] **Batch 221 — Retrieve both game windows in paced chunks within one provider budget** ✅ 2026-11-22
  — prerequisite: 220. Share a paginated global weekend census, apply separate
  group/fantasy filters and store London-derived openings/locks. Charge actual
  HTTP attempts atomically across discovery, pricing, retries, manual and legacy
  callers; honour provider headers and preserve spend/cooldown on restart. Queue
  ten-fixture price chunks, coalesce work and serve stored browse prices with
  age. Prioritise fresh saves and bounded opening/new-market negative rechecks.
  Keep the proposed 90/hour, provisional 450/day and queue allocations configurable
  and explicitly unaccepted for activation until quota/latency gates are met.
  Acceptance: counting mock transport plus database-backed concurrent callers;
  warm/cold/restarted caches, exhausted budget, refused chunks, pending and late
  publication, complete/truncated census and no false empty-week classification;
  14/30/100-membership timelines and larger cards with refusals/age recorded;
  skips, bounded lookahead, both DST crossings, recovery and misfire fairness.
  Known overload stays visible. Disabled mode starts no new provider work.
  Include Q1–Q8 clock-boundary, rollback, retry, admission, restart and cache
  cases using transport/consumer fakes; repeat actual entry failures in 224 and
  settlement Q9 in 225. Preserve spend independently of business transactions.
  Scope: discovery, price scheduling and shared admission; no scoring or fee rule.

- [x] **Batch 222 — Charge one £1 calendar-week fee independently of participation** ✅ 2026-11-22
  — prerequisites: 220–221. For activated leagues only, record one idempotent due
  per member/Monday-to-Monday London week, labelled by Saturday, including
  no-entry, partial, all-void, cancelled, fixture-free,
  skipped and suspended weeks. Preserve owed fees on departure and retain FIFO
  league credit; future entry requires paid-through status including intervening
  weeks. Never earmark incoming bank payments to a chosen future week, rewrite
  old dues or bill past non-membership. Keep billing independent of discovery
  and both games' locks/outcomes; use the existing payment allocation service.
  Acceptance: join/leave/rejoin and between-lock cases; current group paid/next
  fantasy unpaid; arrears, early credit and delayed matching; concurrent calendar
  catch-up/payments create no missing or duplicate dues; inactive and legacy
  leagues are unchanged; F1–F6 cover the precise billing boundary, existing
  legacy due and early/intervening weeks. Tests use fake transactions, not Monzo.
  Scope: weekly
  entitlement/roster lifecycle; no bank-reader or OAuth change.

- [x] **Batch 223 — Add the unpriced Saturday group API** ✅ 2026-11-22
  — prerequisites: 220–222. Explicitly target league/week/group for submit,
  replace and read. One contribution per member and one member per whole fixture;
  Saturday 15:00 fixtures only, 14:30 lock, weekly entitlement required. Do not
  call/store/display odds or award points. A fantasy claim never reserves it.
  Acceptance: database/HTTP races for member and fixture claims; failed atomic
  replacement retains the prior pick; unpriced fixtures work; lock boundary,
  fee refusal, inactive/stale clients and cross-league/week/game isolation;
  incomplete participation and zero-entry state. Scope: group entry/read API.

- [x] **Batch 224 — Add six independent fantasy slots with fresh frozen prices** ✅ 2026-11-22
  — prerequisites: 220–223. Explicit league/week/fantasy/slot save and replace;
  six different matches per member, shared across members and independent of
  group claims. Preserve partial entries and each leg's positive quote freshness
  and price-moved confirmation. Replace one-pick-era admission limits for this
  format while retaining legacy limits and abuse protection. Current-week last
  saves and next-week first saves share the same rolling provider allowance.
  Acceptance: database/HTTP concurrent fills, slot seven and duplicate fixture
  refusal; atomic replacement; accepted-price retry, budget/refusal/cooldown and
  uncertain-write readback; early future-week fee; noon opening/lock and Sunday
  boundaries. Every upstream attempt is counted; no implicit bulk-save redesign.
  Scope: fantasy entry/read API and format-aware pick admission.

- [x] **Batch 225 — Settle both games, preserve season totals and handle corrections/events** ✅ 2026-11-22
  — prerequisites: 223–224. Use fair persisted chunks of distinct eligible
  picked fixtures, retaining completed results and delaying pending/error work.
  Group voids are neutral, all-void is void, zero picks is “No coupon”. Score each
  winning fantasy leg with rounded frozen odds × 10 and sum weekly points; final
  fantasy waits for the Sunday window and no pending leg, including empty weeks.
  Preserve legacy totals exactly once; add future fantasy points. Correct shared
  fixtures across games/leagues idempotently. Add game/week-specific events,
  zero-entry-only fantasy reminders, statistics and export/erasure coverage;
  suspension stops entries/openings but retains settlement and weekly billing.
  Acceptance: partial-result commits survive failure/restart; pending prefixes
  cannot starve later results; measured latency under concurrent picks; late
  Sunday and no-pending finalisation; mixed history/cutover totals; repeated and
  concurrent corrections; independent notification claims/deep links and mute
  policy; Q9 commits/charges survive later failure and restart without duplicate
  results or notices. Scope: results, corrections and game-aware lifecycle/events.

- [x] **Batch 226 — Expose all actionable games, legacy history and week-specific payment status** ✅ 2026-11-22
  — prerequisites: 222–225. Return current group entry, current fantasy results
  and next fantasy entry together with exact targets, deadlines, progress and
  fee entitlement. Support multiple leagues, partial entries, leg metrics versus
  weekly aggregates, legacy archives/links and addressed payment notices.
  Acceptance: HTTP contracts for all three Saturday states, no hidden next week,
  no cross-game/slot/week inference, old-client compatibility, stable legacy
  totals, bounded query growth and no price lookups on group/locked results.
  Scope: read APIs and addressed navigation/payment contracts.
  Include C1–C6's first mixed-format live Saturday, not only archived legacy
  history and the steady-state three-game home.
  **API checkpoint:** before web close-out/push, explicit `/ship-prod`; API then
  payments at the same SHA/head, readiness/drift/RLS and legacy smoke evidence,
  new format off. Test old running payments during migration; readiness is not a
  stop switch. Production migration requires a tested recovery point. Do not
  manufacture bank payments or notification receipt evidence.

- [x] **Batch 227 — Build the separate Saturday group screen and legacy archive flow** ✅ 2026-11-22
  — prerequisite: 226 contracts; local build can use the new backend before its
  production shipment. Show contribution, missing contributors, 14:30 deadline,
  neutral/all-void/no-coupon results and week-specific fee state without odds or
  points. Preserve history and exact game/week destinations.
  Acceptance: seeded real-database browser journey, mobile/accessibility checks,
  concurrent-claim refusal, offline/uncertain replacement, stale client/API
  compatibility and inactive-format invisibility. API checkpoint required before
  close-out/push because Vercel releases the pushed web app automatically.
  Scope: group and shared home/archive presentation, no activation.

- [x] **Batch 228 — Build six-slot fantasy, simultaneous home states and the continuing table** ✅ 2026-11-22
  — prerequisites: 226 contracts, successful API checkpoint and closed 227. Show six independent slots,
  Saturday/Sunday choices, noon deadline and seven-day next-week entry; per-leg
  results/weekly sum and continuing legacy-plus-fantasy standings. Explain valid
  partial entries, price age/unavailability and £1 every calendar week, including
  the future paid-through requirement. Reminders target zero-entry members.
  Acceptance: two offline fills survive; uncertain-write and replacement retry
  cannot cross slots/games/weeks; same selection can be held in both games;
  three-state Saturday home, early future fee, both locks, Sunday/late results,
  partial/all-void/no-entry, legacy links and mobile/accessibility journeys.
  API checkpoint required before close-out/push; the new format stays hidden.
  **Activation checkpoint:** accepted live opening coverage/quota and supported
  traffic/latency evidence, exact future untouched league/week/opening, recovery
  and suspension procedure, owner approval. Saturday's observation alone does
  not activate anything. Observe natural member use/results afterwards; tests
  do not prove provider availability, delivery receipt or owner acceptance.

- [x] **Batch 231 — Two-game activation and suspension tooling** ✅ 2026-11-22
  — prerequisites: 219–228 shipped with the format off (22 Nov 2026, `874d89c`). Add an
  audited site-admin action that writes one league's `two_game_rollouts` row for an
  untouched future Saturday, and a tested suspension that stops entries and openings while
  keeping billing, settlement and history. Make the mixed-Saturday browser story strict:
  its final check passes today only because the seeded legacy pick already matches.
  Built 22 Nov: activation refuses unless the league holds no two-game state and every
  legacy round from five days before the Saturday is still scheduled and unopened with no
  pick, ledger entry, completion or notice; untouched ones are retired in the same
  transaction only when requested. Owner decision 22 Nov: a first week whose rule
  opening has passed may open at activation (`open_at_activation`), provided members
  were never shown that two-game week. Resume reports a reconciliation and needs its
  confirmation. Runbook: `docs/runbooks/two-game-activation.md`.
  Acceptance: both actions audited and tested, shipped through `/ship-prod` from `main`;
  then `TWO_GAMES_ENABLED` on with no rollout row and legacy healthy; then Batch 228's
  activation checkpoint and a separate owner decision naming the league and first
  Saturday.

### One coupon screen for both games

Raised by the owner on 23 Nov 2026, the day 2-1 Hibs moved to two games a week. The
two-game screens list every fixture under a numbered slot, so a member opens a slot, picks,
and comes back for each of up to six picks; the owner preferred the old coupon screen.
Owner decisions 23 Nov ("Yes, start batch 1", accepting all three recommendations): one
Coupon screen per league with a Group | Fantasy switch, built on the old coupon's fixture
cards; each tapped price saves at once, with no slip to place at the end (a slip left unsent
at noon would mean no picks, and six saves at once would spend six fresh price checks
together from the shared 100-an-hour odds allowance); Batches 232–233 live before the first
two-game lock (Sat 28 Nov, fantasy 12:00 London); 234–235 the following week, away from lock
days. Order: **232 → 233 → 234 → 235**. Owner decision 24 Nov: 234 and 235 are amended and
built on Tue 24 Nov with Batches 237–239, below, all that day.

- [x] **Batch 232 — Fantasy picks on the old coupon layout, filled from a pick slip** ✅ 2026-11-23
  — the first of the four. The fantasy week moves onto the old coupon's layout, and its
  picks are made the way a betting app makes them: tap prices down the list.

  - Fixtures sit in folded competition sections, the first open, in the shared competition
    order. Each fixture is the old card: competition, kick-off, teams, and each price as a
    button giving the selection, the price in the member's odds format and its points.
  - A tapped price saves at once: to the slot already holding that fixture, otherwise to the
    first free slot. With all six taken, it asks which pick to swap. Every save is the
    existing single-slot write, with its revision check, uncertain-write reconciliation and
    named price confirmation, unchanged.
  - The slip lists the six slots: each pick's selection, fixture, frozen price, result,
    points and save state, and a moved price is taken there. It sits beside the fixtures at
    desktop width and below them on narrower screens, where a bar keeps the count and the
    points in view and opens the slip as a sheet.
  - "Fill slot N" and "Replace slot N" stay on each slot and point the fixture list at that
    slot until Done, so a member can still choose a slot deliberately.
  - A Group | Fantasy switch heads both game screens and links the league's current group
    game and its actionable fantasy week, from the home summary. The Games tab opens the
    game that needs the member first, instead of the archive.
  - Competition names are the readable form of the provider's slug, and cards show no club
    form, until Batch 234 sends both.

  Tests: every existing fantasy unit test passes unchanged. New tests cover tap-to-fill, the
  same-fixture swap, the full-slip swap, the slip's count and points, the switch and the Games
  destination. The two-game browser journeys (`scripts/verify-two-game-web.py`, desktop and
  phone) pass.

  **Owner approved (23 Nov):** in `apps/web/e2e/two-game-fantasy.spec.ts`, the five lines that
  find a price button, or "Already chosen in another slot.", inside slot N's card look in the
  fixture list while it is choosing for slot N instead. No check is removed or loosened.

  Scope boundary: the fantasy screen, the switch on both game screens and the Games tab. The
  group screen's body is Batch 233. No API change. **Web-only.**

- [x] **Batch 233 — The Saturday group on the old coupon layout** ✅ 2026-11-23
  — prerequisite: 232 closed.

  - The group game takes the same layout: the old status card (pick required, the 14:30
    clock, how many have picked, the member's pick), folded competitions, and the old cards
    with selection-only buttons, because group picks are never priced.
  - A claimed fixture reads "Picked by <name>" and greys out entirely; the member's own reads
    "Your game". A tap saves the member's one contribution and another switches it, through
    the existing group write.
  - The coupon section lists each member's leg and the fold count, with no price, and Copy
    text for the group chat.

  Tests: every existing group unit test passes unchanged; new tests cover the claimed and own
  fixture states, the switch-on-tap and the copy text. Any group browser-journey line that has
  to move is the owner's decision before the batch starts.

  Scope boundary: the group screen only. No API change. **Web-only.**

- [x] **Batch 234 — Two-game fixtures carry what the old cards show, and a pick can be removed in either game** ✅ 2026-11-24
  — prerequisite: 233 closed. Amended by the owner on 24 Nov: the group pick gets a delete too.

  - Both games' fixtures add the competition's display name and each club's table position
    and recent form, as the legacy slate does.
  - A member can empty one of their own fantasy slots before the lock: an addressed delete
    carrying the expected revision and an operation id, replayable like a save, leaving the
    slot's empty readback.
  - A member can withdraw their own group pick before the lock, on the same terms: the
    expected revision and an operation id, replayable, leaving the empty readback and freeing
    the fixture for the rest of the group.
  - Both deletes are refused after the lock, while the league is suspended, and for another
    member.
  - The group view adds the names of the members still to pick.

  Tests: database-backed tests for the new fields, both deletes' revision, replay, lock,
  suspension and ownership refusals, and the still-to-pick names.

  The deletes add two writes to the API contract: the fantasy one approved in principle by the
  owner on 23 Nov, the group one on 24 Nov. **API-only: `/ship-prod` owed after close-out.**

- [x] **Batch 235 — The coupon screens use Batch 234** ✅ 2026-11-24
  — prerequisite: 234 shipped. Amended by the owner on 24 Nov.

  - Both games' cards show club form, table position and the real competition names, like the
    legacy cards. The group stays unpriced: no "odds" or "points" text anywhere on the group
    screen, which the group journey asserts.
  - Tapping your own pick again removes it, in both games, through Batch 234's deletes.
  - The "Fill slot N" and "Replace slot N" buttons go: tapping prices fills the slots, and the
    slots list offers Remove on each pick. A full slip keeps the "Swap a pick" sheet.
  - The group status card names the members still to pick.

  Tests: new unit tests for each. The two-game browser stories
  (`scripts/verify-two-game-web.py`) pass.

  **Oracle changes approved (owner, 24 Nov 2026):** this batch may change only the lines in
  `.local/235-test-line-changes.md` (sent to the owner and approved in chat, "Approve 235's
  lines"). In `apps/web/src/test/FantasyWeekPage.test.tsx`, six tests stop using "Fill slot N":
  readiness waits read "Empty slot", the clicks on Fill slot go, and a busy slot is shown by a
  second price on its fixture staying disabled. In `apps/web/src/test/FantasyPickSlip.test.tsx`,
  the full-slip test's wait reads "Remove slot 6", and the test "points the fixture list at one
  slot from Fill slot until Done" is replaced by a test of Remove and the second tap. In
  `apps/web/src/test/GroupCouponLayout.test.tsx`, the Batch 233 switch test drops its "tapping
  your own pick again does nothing" step. In `apps/web/e2e/two-game-fantasy.spec.ts`, `chooser()`
  is the one "Fantasy fixtures" list and `select()` empties a filled slot with Remove; stories
  1–5 and 7 follow (same-fixture swaps keep stories 2 and 3's revisions and operation counts).
  No check is removed or loosened without an equal or stronger replacement.

  Scope boundary: presentation of Batch 234's fields and the deletes. **Web-only.**

- [x] **Batch 236 — The group screen keeps its last view through a dropped connection** ✅ 2026-11-23
  — found while building Batch 233 (23 Nov); prerequisite: 233 closed. Independent of 234–235,
  so it can run before the first two-game lock.

  - A background refresh of the group game that fails on the connection — the 30-second poll,
    or the refetch when the app comes back to the front — keeps the last view with a notice,
    as the fantasy week already does, instead of replacing the whole screen with "Group game
    unavailable". A first load that fails, or a server refusal, still shows that screen.
  - A save on its way is unaffected: the intent engine already keeps it.

  Tests: a failed background refresh keeps the fixtures, the status card and the coupon with
  the notice; a failed first load still shows the unavailable screen.

  Scope boundary: the group screen's refresh handling only. No API change. **Web-only.**

### The first two-game week

Raised by the owner on 24 Nov 2026 from 2-1 Hibs' first day on two games a week ("all of it
today"). Order: **237 → `/ship-prod` → 238 → 234 → `/ship-prod` → 235 → 239**; a web
close-out is refused while a shipment is owed, which fixes that order. Every web batch runs
`scripts/verify-two-game-web.py` (30 stories). Any change to an existing test or journey line
needs the owner's approval of the exact lines.

- [x] **Batch 237 — The two-game jobs stop holding up the server** ✅ 2026-11-24
  — raised 24 Nov 2026 from production logs of 23–24 Nov; urgent, before the first two-game
  lock (Sat 28 Nov, fantasy 12:00 London). `run_two_game_discovery` and
  `run_two_game_settlement` run on 1-minute intervals, one instance each, and each pass takes
  80–89 s while doing no work, so they run back to back. Discovery's setup
  (`DiscoveryWorker.prepare()`) is one transaction that takes 2-1 Hibs' league lock (advisory
  key 220) in its calendar step and holds it for about 80 s while it issues a query per
  fixture. Every game-screen read takes the same lock exclusively, and settlement's finalise
  and the lifecycle events wait for it too. Game reads take a median of 42 s (fantasy), 59 s
  (group) and 54 s (each slot); the 5+5 pool runs out ("QueuePool limit of size 5 overflow 5
  reached", a 500 after 10 s); `run_weekly_dues` times out at the pool's 10 s; and no PUT has
  reached the server in 17 h, because the app's pre-save read gives up after 10 s, so no
  fantasy pick has saved since the switch-on. `/me/games`, which reads a read-only snapshot
  without the lock, answers in about 0.7 s.

  - Discovery's setup holds no league lock and no long transaction. The calendar step takes
    the lock only to create a new parent week, in its own short transaction; linking, the
    legacy slates, price work and stale-work marking run in short transactions without it.
  - Empty passes of both jobs are cheap: setup reads and writes in batches instead of a query
    per fixture, and settlement's finalise and the lifecycle events skip a league with
    nothing to change instead of queueing for its lock.
  - Game reads never wait on background work: the fantasy week, a fantasy slot, the group game
    and the group pick read one read-only snapshot and take no league lock, as `/me/games`
    already does. Saves keep the lock.
  - Find why discovery completed no units from about 07:00 UTC on 24 Nov, after 9–10 an hour
    overnight, and confirm whether prices still refresh. Any change to the request allowances
    is the owner's decision, not this batch's.

  Tests: reproduce first with production-sized data (two leagues, four games, 443 fixture
  links and the 24 Nov census rows) on scratch PostgreSQL behind a latency proxy, recording
  setup's statement count, how long it holds the lock and a concurrent read's time, before and
  after. New database-backed tests: a game read (fantasy week, slot, group game, group pick)
  and a save complete while discovery's setup is paused mid-pass; empty settlement, lifecycle
  and delivery passes complete while another session holds the league lock; setup's
  statement count does not grow with the card's size. Every existing test passes unchanged.

  Acceptance in production, after `/ship-prod`: game reads in about 1 s, both jobs' passes
  well inside their interval, no QueuePool errors, and a real fantasy PUT succeeding.

  Scope boundary: the two-game background jobs' transactions and locks, and the four game
  reads. No change to what a pass decides, to the request budget, to the web app or to the API
  contract. **API-only: `/ship-prod` owed after close-out**, before Sat 28 Nov.

- [x] **Batch 238 — Both game screens: a pay strip, folded competitions and the group first on phones** ✅ 2026-11-24
  — owner, 24 Nov 2026; prerequisite: 237 shipped.

  - A "Pay £1" strip at the top of both game screens, saying that one weekly fee covers both
    games, with the details folded away beneath it.
  - On phones, the group screen puts the status card and the coupon above the fixtures.
  - Every competition starts folded on both screens. A week with a single competition still
    opens it.
  - The fantasy screen loses "Your recent weeks" and the "Refresh prices and results" button.
  - The payment card on the league's season table screen (`MoneyCard`) folds, closed by
    default.

  Tests: new unit tests for each. The two-game browser stories
  (`scripts/verify-two-game-web.py`) pass.

  **Oracle changes approved (owner, 24 Nov 2026):** this batch may change only these lines.
  In `apps/web/src/test/GroupCouponLayout.test.tsx`: the Batch 233 test titled "folds the
  competitions, the first open, counting the games already picked" becomes "starts every
  competition folded, counting the games already picked"; in it, the opening
  `ready("Choose Home 3 to win")` becomes a wait for the Scottish Premiership header, and
  that header's expected `aria-expanded` moves from `"true"` to `"false"`, with added checks
  that Scottish Championship is folded too and that no choice shows before opening; the
  file's `ready` helper opens the first competition before waiting for a choice; the
  harness gains a single-competition option. In `apps/web/src/test/FantasyPickSlip.test.tsx`:
  the vitest import adds `afterEach`, and the fixtures' competition comes from
  `competitionOf(i)`, whose default is unchanged. In `apps/web/src/test/MoneyCard.test.tsx`:
  the testing-library import adds `fireEvent`. In `apps/web/e2e/two-game-fantasy.spec.ts`:
  the `refresh` helper clicks "Check payment status" instead of the removed "Refresh prices
  and results"; both run the same refresh. No check is removed or loosened.

  Scope boundary: presentation only. No API change. **Web-only.**

- [x] **Batch 239 — The old home page comes back** ✅ 2026-11-24
  — owner, 24 Nov 2026; prerequisite: 235 closed.

  - The hero stats (points, picks won, win rate) and the per-league card (position, form,
    last result) return, taking their stats from the season table, which already merges
    fantasy legs with legacy points.
  - Each two-game league's entry actions (group pick needed, fantasy N of 6) sit inside its old
    card.
  - Check first what `/me/cross-league-summary` returns for 2-1 Hibs. If fantasy-specific
    stats are missing, propose the API addition to the owner before building.

  Tests: new unit tests for the restored page with legacy-only, two-game and mixed leagues;
  the two-game browser stories pass.

  Checked first (24 Nov): the summary returns the season table's points, picks won, win rate,
  position and form, fantasy weeks included, but reads legacy rounds only for the current
  round, the last result and the next opening. The card takes those three from `/me/games`,
  which already carries each week's results. No API addition.

  **Journey-line changes approved (owner, 24 Nov 2026, "Approve all four"):** the restored hero
  greets "Hi {name}" and a two-game card's footer is the old Standings line, so exactly four
  journey lines change (`.local/239-journey-line-changes.md`). In
  `apps/web/e2e/two-game-group.spec.ts`, `open()` waits for the heading `Hi ${name}` (was
  `Hello, ${name}`). In `apps/web/e2e/two-game-fantasy.spec.ts`, the two season-total checks on
  the card read "52 pts" and "30 pts" (were "Season total: 52 points" and "Season total: 30
  points"), and the settled-week story opens the table by the Standings link (`/^Standings/`,
  was "Season table"). No unit-test line changes; none of the four trips the quality guard.

  Scope boundary: the home page. **Web-only**, unless the owner approves an API addition,
  which then gets its own row and `/ship-prod` first.

- [x] **Batch 240 — The weekly dues pass stops holding the league lock every minute** ✅ 2026-11-24
  — found in Batch 237 (24 Nov 2026). `run_weekly_dues` runs every minute, and `bill_all` holds
  each two-game league's financial lock (advisory key 220) for its whole pass while it walks
  every member: 150–200 statements, 6–8 s through a 10 ms proxy at production size, about 4 s
  in production. Game reads no longer wait on it (Batch 237), but a save that coincides waits
  for the pass to finish.

  - An empty pass reads, without the lock, whether any member needs a membership interval or a
    due, and takes the lock only for a league that does, deciding again under it.
  - The money rules (`plan_dues`, `materialize_dues`) are unchanged.

  Tests: an empty dues pass completes while another session holds the league lock; a member
  who needs a due still gets it, after waiting for the lock; every existing weekly-fee test
  passes unchanged.

  Scope boundary: the dues job's locking. It touches the money path, so the owner decides
  before the build. **API-only: `/ship-prod` owed after close-out.**

- [x] **Batch 241 — Two backend tests pass only when they run before the two-game modules** ✅ 2026-12-15
  — found in Batch 237 (24 Nov 2026). Run after the two-game test modules, both of these fail,
  identically on `main`, and both pass in the gate's alphabetical order:
  `test_discovery_health.py::test_the_deployment_wide_read_is_the_newest_round_there_is` (its
  oracle takes the newest round of any format; the health read counts legacy rounds only) and
  `test_two_game_capacity.py::test_two_large_cards_persist_queue_and_report_six_hour_coverage_failure[sizes1]`.

  - Make each independent of other modules' committed rows without loosening either assertion.

  Tests: both pass in either order. Any changed test line needs the owner's approval of the
  exact lines first. **Tooling-only.** Owner decision 7 (14 Dec 2026): first, before any API
  feature batch, and in the same `/ship-prod` as Batches 268–270; it is under `apps/api`, so
  the drift check counts it as API-carrying.

### Home and Games redesign

Raised by the owner on 25 Nov 2026: "I don't like the layout at all", the games page "only
need[s] to see one game week at a time", and parts "[don't look] a professional grade app".
The review, with screenshots and mockups of Home, Fantasy and Group, is the owner's private
page `https://claude.ai/artifact/YAQxr5UXdXUprfPgYzFHzr`; its findings are named H1–H6, G1–G6
and X1–X5 there. Its local evidence and the realistic two-game scratch stack used for it
(12 fake members, real club names, a season of settled rounds) are in
`.local/design-review-2026-11-25/`.

Owner's answers, 25 Nov ("Yes to all"): (1) build the mockups' direction; (2) on Saturday
afternoon the screens keep this week until its results are final, with next week as one line;
(3) Batch 247 ships before Sat 28 Nov; (4) Batches 242–246 run from Mon 30 Nov, one at a
time, and stop after each deploy for the owner's phone check. The review's design calls stood
with that answer: cross-league season totals leave Home for the profile page; Fantasy prices
sit inline as three buttons a fixture; Group choices open in a sheet; Fantasy rows show club
position inline and form on tap, Group rows show both; points show on picks and the sticky
bar, not under every price; competitions start open with jump chips and unpriced fixtures
collapse to one row; the greeting stays, smaller; the light/dark switch moves to Settings.

Order: **247 now → 242 → 243 → 244 → 245 → 246**. Every batch is web-only and deploys on its
close-out push: no push between Saturday 03:00 and 15:00 London. Every batch runs
`scripts/verify-two-game-web.py` and checks the legacy league's screens too (Yer Leagues A Joke
stays legacy). Any change to an existing test or journey line needs the owner's approval of the
exact lines, asked once per batch before the gate.

- [x] **Batch 242 — One type voice, colours that render and a tidier top bar** ✅ 2026-11-25
  — review findings X1 and X5, and a colour fault found on the build (25 Nov). Words are set
  in spaced-out monospace capitals on about 60 labels, 21 colour classes render nothing, the
  bell floats inside Home's hero and nowhere else, and the Fantasy screen has two glitches.

  - One label style in the app font (semibold, 11–12px, uppercase, about 0.06em), used
    sparingly; monospace with tabular figures for numbers only (odds, countdowns, points). The
    wordmark keeps its treatment.
  - Colours that exist: 21 class names in the form `text-success-ink` (also error, primary,
    gold, bronze) are generated by nothing, because `text-*` already resolves those names to
    their ink tokens, so won and lost labels and your own table row render in the plain text
    colour. Each becomes `text-success`, `text-error` and so on.
  - Moved on the build, 25 Nov, so that this batch changes no existing test line: number
    formatting (2 dp odds in the Fantasy slots, separators on combined prices, no "0 points"
    on a pending pick) to Batches 243 and 246, and the underlined title and link rows to the
    screens that rebuild them (Home in 243; the archive and the `Home · Game archive · Season
    table` row in 244).
  - Top bar: the logo and wordmark on the left; the notification bell (today only on Home,
    floating inside the hero) joins the avatar on every signed-in screen; the light/dark
    switch moves to Settings (System, Light, Dark).
  - Glitches: a selected price's points line no longer truncates (`YOUR PICK · 15 P…`), and the
    sticky picks bar no longer draws over the top bar when the list scrolls away.

  Tests: no source uses an ink colour name or words in spaced-out monospace capitals; the label
  style is defined once; the price tiles' points line wraps; the picks bar sits under the top
  bar; the bell is in the top bar and not on Home; Settings keeps the light, dark and system
  choice; axe and theme-flip scans in both themes; every journey green. Scope boundary: shared
  styles, colour names, the top bar and the named glitches; no screen is rebuilt (243–246).
  **Web-only.**

- [x] **Batch 243 — Home shows this week: one week card and one season card per league** ✅ 2026-11-25
  — findings H1–H6. Home leads with a greeting and season totals, shows 21 Nov's games and 28
  Nov's Fantasy as equal boxes, nests a box per game inside the league box, and repeats the
  deadline three times and the fee once per game.

  - A week card per league: the fee once as a chip (a Pay button when owed), the soonest open
    deadline as a large countdown with the other game's lock beside it, both games as rows
    (Fantasy: n of 6 with a six-segment bar and "up to N pts"; Group: the member's pick or "Pick
    needed", and n of the league in), and one button for the most urgent action. An upcoming
    game reads "Opens Sat 03:00"; nothing reads "Opening announced", "Entry open",
    "Provisional" or "No coupon".
  - One week at a time (owner, 25 Nov): the card shows the football week named by this Saturday
    from Monday until its results are final, with results so far once it locks (Fantasy points,
    won, lost and to play; the coupon's legs). Next week's open Fantasy is one line, "Next
    week's Fantasy is open", until this week is final; then the card moves on.
  - A season card per league: position of members, season points, last week's points, the last
    five weeks as small tiles with their points, and last week in one line. It replaces the
    Standings row, the Last result panel and the Game archive row.
  - The hero becomes a date line and a smaller greeting; the cross-league totals (points, picks
    won, win rate) move to the profile page.
  - From 242: combined prices with thousands separators (`85,172.43`), and no underlined
    titles or links on Home. Since 242 the hero's "Picks won" tile label wraps to two lines at
    390px (the app font is wider than monospace at Batch 170's 0.12em); the tiles leave Home
    here, so check that their labels fit on the profile page.
  - A legacy league keeps the same frame with its round as the week; a member in several leagues
    gets one week card per league, the one that needs them first.

  Tests: each state (Wednesday: Fantasy open, Group upcoming; Saturday morning: both open;
  Saturday evening: results so far and the next-week line; Monday: moved on); a legacy-only
  member; a two-league member; the fee shown once per league. Scope boundary: Home and the
  profile page's totals. **Web-only.**

  **Oracle changes approved (owner, 25 Nov 2026):** this batch may change only these lines,
  sent to the owner in chat and approved ("Approve all 5"). In
  `apps/web/src/test/DashboardPage.test.tsx`, the hero test's
  `expect(hero.textContent).toContain('2 leagues, one clear view of every round');` goes with
  that filler sentence, and the test checks instead that the hero opens with today's date
  (`expect(hero.querySelector('p')?.textContent).toMatch(/^[A-Z][a-z]+day \d{1,2} [A-Z][a-z]{2}$/);`).
  In `apps/web/src/test/coupon.test.ts`, `expect(formatCombinedOdds(999_999.99)).toBe('999999.99');`
  becomes `toBe('999,999.99')`, because combined prices now carry thousands separators. In
  `apps/web/e2e/two-game-fantasy.spec.ts`, the Saturday-noon story's three-line
  `toContainText("Locked results")` check on Home becomes
  `await expect(page.getByTestId("two-game-home")).toContainText("0 pts so far");`, because a
  locked Fantasy row now shows its score. No check on money, picks, locks or results is removed
  or loosened.

  As built (agent's calls, listed for the owner at close-out): the season part is the
  standings row, the last result with its recent-form tiles and the archive row, restyled under
  the week on the same card rather than a separate season card; the cross-league totals stay on
  Home as one slim row, because the gate's single-game journey pins `home-season-summary` (the
  profile already shows them); a single-game league keeps its current card; league cards keep
  the summary's order, which Batch 239's tests pin, so ordering by need is left to the owner;
  the Fantasy row shows n of 6 and the bar, without "up to N pts".

- [x] **Batch 244 — The game screens show one week, with arrows** ✅ 2026-11-25
  — findings G1, G5 and G6. Fantasy shows "21 Nov · Open" and "28 Nov · Next" chips all week,
  the archive is a list of bare links, and the rules sit above the fold.

  - A week header, `‹ Sat 21 Nov ›`, above the Group | Fantasy switch. The arrows step back
    through earlier weeks' results and forward to next week once it exists (a dot marks next
    week's open Fantasy). It replaces the Fantasy week chips, and the archive becomes the list
    behind the week name.
  - The week a link without one lands on follows Home's rule (243): this week until its results
    are final.
  - One status line under the switch: the lock countdown and time, and the fee chip; the full
    payment strip only when money is owed (247).
  - The rules become one line and a "How it works" sheet holding the existing rule text.
  - A past week shows its results: each Fantasy pick won or lost with its points, and the
    coupon's legs.

  Tests: stepping across weeks; deep links to a week; Saturday's overlap of this week's results
  and next week's entry; a legacy round in the history. Scope boundary: the game screens'
  header, the archive and week defaulting. **Web-only.**

  **Oracle changes approved (owner, 25 Nov 2026):** this batch may change only these lines,
  sent to the owner in chat and approved ("Approve all 3"). In
  `apps/web/src/test/FantasyPickSlip.test.tsx`, the switch test's check of the week chips (the
  "Fantasy weeks" navigation, its links `["21 Nov · Results", "28 Nov · Open"]` and
  `expect(within(weeks).getByRole("link", { name: "28 Nov · Open" })).toHaveAttribute(` with
  `"aria-current"`) becomes a check of the week bar: "Next week", "Sat 28 Nov" and the
  earlier-week link to 21 Nov. In `apps/web/src/test/gameSwitch.test.ts`, the week-strip test
  `it("lists every current week of one game, oldest first, for the week strip", () => {` and its
  `expect(currentWeeks(games, "fantasy").map((value) => value.week_label)).toEqual([` go with
  the strip, and `currentWeeks` leaves the import; the Games-tab test
  `it("passes over a game the member has already played for one they have not", () => {`
  becomes "keeps this week's played game over next week's untouched Fantasy (Batch 244)", its
  expected destination moving from `/leagues/league-a/weeks/2026-12-05/fantasy` to
  `/leagues/league-a/weeks/2026-11-28/group` under Home's rule. Eight new week-bar tests replace
  the strip test. No check on money, picks, locks or results is removed or loosened.

  As built (agent's calls): the arrows reach the weeks the home summary lists (the live ones and
  the last five finished), and the archive holds the rest; the week name is not a link, with
  Home and the archive as icons at either end of the bar; the Group status card keeps its
  countdown, so the Group rules line carries only the lock time; the paid payment line stays
  Batch 247's one line under the status line rather than a chip on it, because the journeys read
  "Paid through this week" and use its "Check payment status" button; a past week shows the
  existing results views (each slot won or lost with its points, the coupon's legs), which
  Batch 246 compacts.

- [x] **Batch 245 — Compact fixture rows for both games** ✅ 2026-11-25
  — finding G3. A fixture card is about 400px tall (the competition repeated inside its own
  section, the date repeated, three prices in a two-column grid), so about 1.5 fit a phone
  screen and every competition starts folded.

  - Fantasy row: kick-off, both clubs with table position as a small number, and Home, Draw and
    Away prices side by side as three buttons; a chosen price fills and shows a tick; tapping
    the clubs shows their form and position. About eight rows a phone screen.
  - Group row: kick-off, both clubs with position and form dots, and a chip for the member's own
    pick or the holder's name. Tapping opens a sheet with the five options (result and both
    teams to score); a held fixture is greyed with its holder's name.
  - Competitions start open under sticky headers, with jump chips (and picked counts) at the
    top; unpriced fixtures collapse into one row at the end of their competition.

  Tests: a tapped price saves to the held fixture's slot or the first free one (the existing
  rule); chosen, disabled and unpriced states; jump chips; saving from the sheet; holder chips;
  320px reflow and axe. Scope boundary: both games' fixture rows and competition grouping.
  **Web-only.**

  **Owner decision (25 Nov 2026):** Group rows are shaped like Fantasy's ("Like Fantasy"):
  Home, Draw and Away as three buttons in the row, so one tap picks, with both teams to score
  behind a fourth button that opens a sheet, instead of a sheet holding all five options.

  **Oracle changes approved (owner, 25 Nov 2026):** this batch may change only these lines,
  sent to the owner in chat and approved ("Approve all 3"). In
  `apps/web/src/test/FantasyPickSlip.test.tsx`, the test
  `it("starts every competition folded when the week has more than one", async () => {` becomes
  "starts every competition open under its header, with a chip to jump to each": its
  `expect(first).toHaveAttribute("aria-expanded", "false");` and
  `expect(second).toHaveAttribute("aria-expanded", "false");` become `"true"`, and
  `expect(screen.queryByRole("button", { name: /^Choose Home 1 to win/ })).toBeNull();` and the
  click that opened the first section go, with jump-chip checks added. In
  `apps/web/src/test/GroupCouponLayout.test.tsx`, the test
  `it("starts every competition folded, counting the games already picked", async () => {`
  becomes "starts every competition open, counting the games already picked": its two expected
  `"false"` values become `"true"`;
  `expect(screen.queryByRole("button", { name: "Choose Home 3 to win" })).toBeNull();`,
  `expect(screen.queryByRole("button", { name: "Choose Home 4 to win" })).toBeNull();`, the click
  on Scottish Championship and `expect(choice("Choose Home 4 to win")).toBeEnabled();` give way to
  checks that both selections are enabled at once and that the chip carries the "2/3" count. In
  `apps/web/src/test/typeVoice.test.ts`, Batch 242's no-fade scan finds a price tile by
  `/flex min-h-(?:\[56px\]|11) flex-col/` instead of `'flex min-h-[56px]'`, because the compact
  rows' tiles are 44px tall; the rule it enforces is unchanged. No check on money, picks, locks
  or results is removed or loosened.

  As built (agent's calls): club position and form stay visible under each club rather than
  behind a tap, as the existing tests and Batch 235 expect; the buttons show the outcome and the
  price, without "win N pts"; a fixture the member already holds stays in view when its prices
  go; the 320px reflow and axe checks are the Group journey's existing ones, which pass.

- [x] **Batch 246 — Your picks and the coupon, compact** ✅ 2026-11-25
  — finding G4 and the review's Group coupon screenshot. Fantasy's picks take a summary card
  plus six full-height slot cards; Group says who is still to pick four ways and nests the
  coupon three deep.

  - Fantasy: one "Your picks" card of six compact tiles (club and price; an empty one dashed,
    "+ Pick"), "up to N pts", and tap a tile to remove it. The sticky bar becomes slim: n of 6,
    up to N pts and Review.
  - Group: the member's pick first (selection, fixture, Change); then the coupon as one card
    with a dot per member, "Waiting on …", the legs as one list (initials, selection, fixture)
    and "Copy for chat" in its header. The group chat is iMessage, so the copy is the share
    path.
  - Plain words throughout: "Picked", "Pick needed", "Locks in …"; no "contributed", "missing
    contributors", "Frozen odds" or "Pending results · 0 points".
  - From 242: every price at 2 dp through `formatOdds` (the slots print `1.5300` today).

  Tests: removing a pick, slip totals, the copied text, the waiting list, the lock and the
  results states. Scope boundary: the Fantasy picks, the Group status card and the coupon.
  **Web-only.**

  As built (agent's calls, 25 Nov 2026): the layout shipped with no test line changed. The
  plain-words swaps and 2 dp prices in the picks are pinned in 18 test lines (6 in journeys),
  so they wait for the owner's approval as Batch 249 (asked in chat at 23:10 on 25 Nov; no
  reply before the gate): "contributed · missing contributors", "Still to pick", "Your saved
  contribution", "Frozen odds 2.1500", "Pending results · 0 points" and "Copy text" still read
  as before, and the badges keep "Pick submitted" and "Pick required", as Home's do. The dots
  and the waiting list sit in the status card, where the tests read them, rather than in the
  coupon card. The member's own initials are ringed in green with the letters in the body
  colour, because green letters on the green tint missed contrast in light (the journeys'
  axe scan caught it).

- [x] **Batch 249 — Plain words on the game screens, with prices at 2 dp** ✅ 2026-11-26
  — the part of Batch 246 that changes pinned test lines.

  - Group: "2 of 4 contributed · 2 missing contributors" becomes "2 of 4 picked"; "Still to
    pick: …" becomes "Waiting on …"; "Your saved contribution: X" becomes "Your pick: X"; the
    "Copy text" button becomes "Copy for chat".
  - Fantasy: a pick reads "Home 1 · 2.15" (its price through `formatOdds`, 2 dp, in the
    member's odds format) instead of "Home 1 · Frozen odds 2.1500"; "Pending results" becomes
    "Waiting for results", and a pick still to play shows no "· 0 points".

  Tests: the swapped lines in `GroupCouponLayout.test.tsx`, `GroupRefreshFailure.test.tsx`,
  `FantasyPickSlip.test.tsx`, `FantasyWeekPage.test.tsx` and both two-game journeys. Any changed
  test line needs the owner's approval of the exact lines first. **Web-only.**

  **Oracle changes approved (owner, 26 Nov 2026):** the owner approved this batch in chat
  ("Approve 249", 08:43 UTC), answering the morning report's request to approve the six swaps'
  test lines. This batch may change only these 17 lines, each by its swap alone. In
  `apps/web/src/test/GroupCouponLayout.test.tsx`:
  `expect(status()).toHaveTextContent("2 of 4 contributed · 2 missing contributors.");` and
  `expect(status()).toHaveTextContent("1 of 4 contributed · 3 missing contributors.");` expect
  "2 of 4 picked" and "1 of 4 picked";
  `expect(status()).toHaveTextContent("Your saved contribution: Home 2");`,
  `expect(status()).toHaveTextContent("Your saved contribution: Home 3");` and
  `expect(status()).toHaveTextContent("Your saved contribution: Draw"),` expect "Your pick: …";
  `"Still to pick: Alice, Carol",` becomes `"Waiting on Alice, Carol",`; and
  `expect(screen.queryByRole("button", { name: "Copy text" })).toBeNull();` and
  `fireEvent.click(within(coupon).getByRole("button", { name: "Copy text" }));` name the button
  "Copy for chat". In `apps/web/src/test/GroupRefreshFailure.test.tsx`,
  `).toHaveTextContent("Your saved contribution: Home 2");` expects "Your pick: Home 2". In
  `apps/web/src/test/FantasyPickSlip.test.tsx`,
  `).toHaveTextContent("Home 1 · Frozen odds 2.1500"),` expects "Home 1 · 2.15". In
  `apps/web/src/test/FantasyWeekPage.test.tsx`,
  `expect(first).toHaveTextContent("Pending results · 0 points");` expects "Waiting for results".
  In `apps/web/e2e/two-game-group.spec.ts`, `"1 of 3 contributed · 2 missing contributors",` and
  `"2 of 3 contributed · 1 missing contributors",` become `"1 of 3 picked",` and
  `"2 of 3 picked",`, and ``).toContainText(`Your saved contribution: ${previous}`);`` expects
  "Your pick: …". In `apps/web/e2e/two-game-fantasy.spec.ts`,
  `await expect(slot(page, 1)).toContainText("Frozen odds 2.1500");` and
  `await expect(slot(page, 1)).toContainText("Home 1 · Frozen odds 4.2500");` expect
  "Home 1 · 2.15" and "Home 1 · 4.25", and `"Pending results",` becomes
  `"Waiting for results",`. New checks pin the old words' absence: no "Frozen odds" or "2.1500"
  in the tile, no "0 points" on a pick still to play, and no "contributed", "missing
  contributors" or "Still to pick" in the status card. No check on money, picks, locks or
  results is removed or loosened.

  Left as they are, because their lines were not in the approved set: the badges keep "Pick
  submitted" and "Pick required", as Home's and the old round's do (3 pinned lines on the game
  screens, more on Home); the moved-price confirmation keeps "The price changed to 3.2500" and
  its "Confirm odds 3.2500 for slot 1" button (5 pinned lines); and a price button's
  screen-reader name keeps 4 dp ("Choose Home 1 to win at 2.1500", pinned throughout), while
  its visible price was already 2 dp.

  As built (agent's calls, 26 Nov 2026): Group's "Pending results" reads "Waiting for results"
  too, and the Games archive's Group line reads "N of M picked · Won", its result through the
  same labels instead of the raw status, so both games and the archive use the same words;
  neither line is pinned by a test. The Fantasy locked-history tiles drop "Frozen odds" and a
  pending pick's points the same way as the live tiles. A tile's price follows the member's
  odds format, as the fixture rows' prices already did. Below 360px the coupon header's "N of
  M" count is hidden on screen (screen readers still hear it), because the longer "Copy for
  chat" squeezed the title to "THE C…" at 320px; the status card above says "N of M picked".

- [x] **Batch 252 — A test pins that nobody sees another member's Fantasy picks before lock** ✅ 2026-11-26
  — the owner asked on 26 Nov whether anyone can see others' Fantasy picks before the week
  locks. The server already refuses: before lock every Fantasy read carries only the member's
  own slots and summary (`addressed_entry` and the `members` filter in `two_game_reads.py`),
  and from lock the cards name each member's totals and counts but never a selection. No test
  pinned either half, so a later change could break it silently.

  - One backend test in `test_two_game_reads.py`: two members save Fantasy picks; before lock,
    Bob's addressed game, six slots, Home card and week results carry no trace of Alice (id or
    name) and only his own pick, and the members list is Bob alone; from lock, both are named
    with exactly the summary fields (entered, slots filled, result, points and counts) and
    Alice's fixture appears nowhere in the summaries.

  Test-only; no behaviour changes. Because the drift check counts every commit under
  `apps/api` as reaching the API image, this owes a `/ship-prod`, which the owner chose to run
  straight after ("Merge now and release", 26 Nov) so web fixes are not blocked before
  Saturday. **API (tests only).**

- [x] **Batch 251 — Confirm a moved Fantasy price on the fixture you tapped** ✅ 2026-11-26
  — found by the owner's first real picks (26 Nov, 10:39 UTC): slot 2's save was refused
  because its price had moved, and the confirmation appeared only inside the picks card, which
  on a phone is the Review sheet or the foot of the page, so it had to be found (45 seconds
  between the refusal and the confirmation). The owner called it clunky and chose "Confirm on
  the row".

  - When a save is refused with `PRICE_MOVED`, the fixture row that was tapped shows "Price
    moved: Home is now 2.38" with "Pick at 2.38" and Cancel, under its price buttons, and
    scrolls no further than needed to keep it in view. Pick sends the API's new price into the
    same slot, as the picks card's "Confirm odds" does; Cancel dismisses the refusal, so the
    slot keeps what it held. Every pick is still at a price the member saw.
  - The picks card keeps its own confirmation, word for word.

  Tests: confirming on the row sends the new price ("3.2500") with the slot's revision and the
  strip goes; Cancel saves nothing and leaves the slot empty; the Fantasy journey sees the strip
  in view after each move, on desktop and phone, and gone after the save. No existing test line
  changes. **Web-only.**

- [x] **Batch 250 — The moved-price confirmation at 2 dp** ✅ 2026-11-26
  — the last price a member could still see at 4 dp after Batch 249. When a price moves during
  a save, the slot says "The price changed to 3.2500" and offers "Confirm odds 3.2500 for
  slot 1".

  - Both read the moved price through `formatOdds`, in the member's odds format: "The price
    changed to 3.25" and "Confirm odds 3.25 for slot 1". The confirmation still sends the price
    exactly as the API quoted it ("3.2500").

  Tests: the confirmation's lines in `FantasyWeekPage.test.tsx` and the Fantasy journey, a check
  that the confirmation reads "3.25." in full, and a check that "3.2500" no longer shows.
  **Web-only.**

  **Oracle changes approved (owner, 26 Nov 2026):** approved in chat ("Yes, do it"), answering
  the Batch 249 report, which listed these five lines, each changed only by losing its two
  trailing zeros. In `apps/web/e2e/two-game-fantasy.spec.ts`:
  `await expect(slot(page, 1)).toContainText("The price changed to 3.2500");`,
  `await expect(slot(page, 1)).toContainText("The price changed to 4.2500");`,
  `name: "Confirm odds 3.2500 for slot 1",` and `name: "Confirm odds 4.2500 for slot 1",`; in
  `apps/web/src/test/FantasyWeekPage.test.tsx`, `name: "Confirm odds 3.2500 for slot 1",`. The
  check that the confirming write sends `odds: "3.2500"` stays as it is. None of the five is a
  line the guard fingerprints, so the guard is unchanged.

- [x] **Batch 247 — A paid week's payment strip squeezes to one word a line on phones** ✅ 2026-11-25
  — finding G2, live since Batch 238 (24 Nov). In `WeekFeePanel` the text column is
  `flex-1 min-w-0` in a wrapping row, so its basis is zero and the row never wraps. Once the Pay
  button has gone, at 390px the column is about 40px wide and prints "Payment / for / 28 /
  Nov / Paid / through …" a word a line beside "Check payment status" and "Details". Every paid
  member sees it at the top of both game screens.

  - Paid: one line — a tick, "Paid through this week", a refresh icon button named "Check
    payment status" (the screens' manual refresh since Batch 238) and a Details icon button. The
    "Payment for …" heading names the region throughout and shows, with "One £1 a week covers
    both games.", when Details opens or a `#payment` link lands.
  - Owed: the same content; on a phone the text stacks above the Pay, status and Details
    buttons, so it can never squeeze.

  Tests: the paid strip keeps its status check and details; a `#payment` landing on a paid week
  opens it and shows the heading; at phone width the group journey's paid status and its owed
  heading each take one line. Every existing strip assertion stays unchanged. Scope boundary:
  `WeekFeePanel` only; what counts as paid and every money rule are untouched. **Web-only —
  ship before Sat 28 Nov 03:00 London.**

- [x] **Batch 248 — The light-theme scan catches chips mid-fade, so a Group story fails one
  run in five** ✅ 2026-11-25 — found 25 Nov 2026 while verifying Batch 247; it runs first, because 247's
  verification needs the two-game stories green. `scripts/verify-two-game-web.py`'s group story
  ("exact cold-login/payment link, unpriced contribution, mobile layout and accessibility")
  flips `html` from dark to light and runs axe without waiting. Every `Badge` carries
  `transition-colors`, and a muted badge fades its text and its background together, so
  mid-fade the two colours cross and contrast falls to 2.2–4.1:1. Since Batch 235 every group
  fixture card carries a muted competition chip, so the scan fails 1 run in 5 on `main` (3 in 5
  on Batch 247's branch). A scratch axe run with node targets named the six chips; nothing else
  failed.

  - Badges stop transitioning colour: the base class swaps `transition-colors` for
    `transition-none`. A badge is a static label, so no member loses a fade they can use, and
    the two per-instance `transition-none` overrides (Batches 233 and 239) become redundant.

  Tests: no badge variant transitions; the group story passes 10 repeats in a row; every
  two-game story green. No existing test line changes. Scope boundary: the `Badge` base class.
  **Web-only.**

### European top flights in Fantasy

Raised by the owner on 26 Nov 2026: "would it be feasible to include games from european
leagues in the fantasy mode?" The plan offered a per-league switch
(`.local/european-fantasy-plan-2026-11-26.md`, Git-ignored); the owner chose instead: "lets go
with one rule and not have the switch and also implement and enable this overnight from now"
(26 Nov, evening). Order: **255 → `/ship-prod` → 256**; a web close-out is refused while a
shipment is owed, which fixes that order. Batches 253 and 254 belong to another session
(stuck two-game results) and stay off `main` until after the first two-game weekend.

- [x] **Batch 255 — Fantasy also plays the Spanish, Italian, German and French top flights** ✅ 2026-11-27
  — one rule for every two-game league, with no switch and no migration. Group and legacy
  rounds stay British. Shipping enables it: the next weekend census links the games.

  Pre-flight, live on 26 Nov at 23:20 UTC (2 odds-api.io requests): the 28 Nov census is one
  page of 2,442 events; 31 games of the four leagues fall in the Fantasy window (LaLiga 8,
  Serie A 7, Bundesliga 8, Ligue 1 8), none incomplete; Betfair Sportsbook priced 10 of 10
  sampled, Match Odds and BTTS both; FotMob lists all four (ESP 87, ITA 55, GER 54, FRA 53)
  under their exact names, beside same-named leagues in Ecuador, Austria and Algeria.

  - One rule in `services/competitions.py`: the four slugs as the live catalogue spells them
    (`spain-laliga`, `italy-serie-a`, `germany-bundesliga`, `france-ligue-1`) belong to Fantasy
    alone and ignore a league's own competition list, which is chosen from a British catalogue;
    every other competition follows that list exactly as before. The census, Fantasy and Group
    discovery, both game reads, the save, and legacy linking (`sync_slate`, so census, pooled
    and fetched slates alike) all apply it.
  - The census keeps the four besides the played British competitions: still one page a
    weekend and no extra request. A European event missing its teams or kick-off is logged and
    left off the page instead of failing it, so the addition can never stop the British card.
  - The legacy walk's pool (`pooled_competition_ids`) leaves the four out, so no British walk
    counts or asks about them.
  - FotMob resolves Spain, Italy, Germany and France, so club position and form appear once
    the football sync ingests the four tables (it follows the fixture pool). Of 28 Nov's 62
    clubs, all but 1. FC Cologne, FSV Mainz and Stade Rennais match FotMob's names under the
    existing rules; those three show no form, as an unmatched British club does. The void
    cross-check now covers the four too, and voids only a confident match FotMob shows moved
    or called off.
  - Prices, settlement and scoring are unchanged. Price work follows whatever a Fantasy card
    links, inside the same background budget (120 requests a day), so a browsed price is
    refreshed less often; a save still takes a fresh quote.

  Tests: the census keeps the four and drops their second tiers, Ukraine and Austria's
  Bundesliga, in one request; an incomplete European event is skipped while a British one
  still fails the page; the rule for each kind of game, with and without a league list;
  FotMob's country scope against the three namesakes; one census linking Fantasy, Group and a
  default legacy round with LaLiga at exactly 15:00, and the legacy pool without the four; the
  Fantasy read and save accepting LaLiga under a British-only list while refusing a British
  fixture outside it, and Group's read and save refusing LaLiga. 10 new tests (2107 → 2117);
  no existing test line changes. **API-only. `/ship-prod` scheduled by the owner** ("implement
  and enable this overnight from now", 26 Nov), straight after close-out.

- [x] **Batch 256 — The four European leagues sit after the eight named British divisions** ✅ 2026-11-27
  — prerequisite: 255 shipped. Without it they sort last, after every lower British tier, on
  the Fantasy card and on Football Stats. Their headings already read like the British ones
  ("Spain - LaLiga" beside "England - Premier League"), because both are the API's own names.

  - The shared order names them straight after Scottish League Two: LaLiga, Serie A,
    Bundesliga, then Ligue 1. Every other competition keeps its rank.

  Tests: the four rank after the eight and before the lower British tiers, in that order; a
  Fantasy card groups them there. No existing test line changes. **Web-only.**

### The odds lane: censuses first, no dark hours

Raised 27 Nov 2026, the morning after Batch 255 shipped: the 28–29 Nov census came due at
05:17 UTC and lost every background slot until the daily ceiling closed the lane at 07:40, so
the European games could not reach a card before about 17:11. The owner asked for a fix ("Yes,
plan it"; plan in `.local/odds-lane-plan-2026-11-27.md`, Git-ignored), then chose to build and
release it the same day ("Yes, today", about 09:30 UTC): released by 18:00 UTC, and rolled back
to the previous image if a read-only check after the release fails. Before the release, the
weekend-check session removes `TWO_GAME_NEGATIVE_RECHECK_SECONDS=21600`, the stopgap the owner
set on production at 09:29 UTC: it also sets the quote's negative floor, so it would hold off a
save for 6 h on a fixture last seen unpriced, and the Railway plan would delete it.

- [x] **Batch 257 — A due census goes first, and the background lane spends evenly through the day** ✅ 2026-11-27
  — measured in production on 27 Nov (read-only). The background lane made 118–120 calls on
  each of 24–26 Nov, all between about 17:10 and 07:00 UTC, then none for about 10 h 12 min.
  152 of its 280 live price jobs were fixtures Betfair had not priced, each due again 5 minutes
  after every unpriced answer (`two_game_negative_recheck_seconds`). Every refused claim
  restamped its job with the next slot's time and wrote a `provider_refusals` row (about 2,000
  a day; 7,830 since 23 Nov). Because `claim` orders by `(next_at, key)`, a due census is
  refused first and served last: 4 of 6 censuses were waiting at 09:00.

  - Look before claiming: `ProviderBudget.check` returns the refusal `admit` would give a
    category now and writes nothing (no refusal, attempt or control clock; a passed provider
    reset is cleared on a detached copy). `DiscoveryWorker.run` asks it (background, or opening
    in the Saturday noon hour) before each unit and ends the pass when the lane would refuse, so
    nothing is claimed, restamped or recorded. `admit` stays the authority at dispatch; a race
    defers exactly as before. The scheduler's worker factory passes
    `ProviderBudget.from_settings()`, the provider's own meter and policy.
  - A due census goes first: the worker claims a due census before any price work.
    `WorkQueue.claim` keeps its generic order, so settlement's queue is unchanged.
  - Unpriced re-checks follow kick-off (`unpriced_recheck`): after an unpriced answer the job is
    next due in 3 h when kick-off is under 2 days away, 6 h at 2–4 days and 24 h beyond; a
    priced answer keeps the 6 h sweep. The quote's own 5-minute negative floor and the
    Saturday-noon opening re-check are unchanged, so a save and the next card's noon check
    behave as before. A job with no fixture keeps `negative_seconds`.
  - Spread the day: `two_game_background_spacing_seconds` defaults to 720 (one call every 12
    minutes, 120 a day) instead of 360. `BudgetPolicy`'s own default stays 360, so the budget
    tests keep their policy. Production sets no override (checked 27 Nov), so the default ships
    with the image.
  - A completed unit clears `attempts` on its census or price jobs, so the defer back-off (6
    minutes per attempt, at most 60) counts consecutive failures again. Every job carried
    130–350 attempts from refused claims, so one real error waited 60 minutes.

  Tests: `check` agrees with `admit` on spacing, both background ceilings, the Saturday pause,
  the opening window, a cooldown and an exhausted then reset provider allowance, and writes
  nothing; 26 hours of minute passes under the settings policy admit exactly one call every 12
  minutes and meet no ceiling; a closed lane leaves the queue, the refusal ledger and the calls
  untouched; 27 Nov replayed (a census due behind 60 older unpriced jobs takes the first open
  slot, which a price chunk took before); re-check times at about 30 h, 54 h and 8 days to
  kick-off, priced still 6 h, the quote floor still 5 minutes; the noon opening still re-checks
  the next card's fixture backed off for a day, once; a landed page clears 300 attempts, so the
  next failure waits 6 minutes; the scheduler's worker checks the installation meter with the
  settings policy. 8 new tests (2117 → 2125); no existing check changes (two test imports each
  gain a name). Scope boundary:
  `two_game_discovery.py`, one read-only method in `provider_budget.py`, one default in
  `config.py`, the scheduler's worker factory, and tests. **API-only. `/ship-prod` scheduled by
  the owner** ("Yes, today", 27 Nov), straight after close-out and before 18:00 UTC.

### The odds lane: the provider's remaining-calls figure follows its replies

Raised Sat 28 Nov 2026 at 04:34 UTC by the weekend watcher session, under the owner's standing
instruction for the 03:00–14:30 watch ("I am happy for the session to fix anything it finds rather
than waiting for me", 27 Nov, 22:59:48 UTC). Batch 257's even spacing left the provider's
remaining-calls figure (`provider_controls.header_remaining`) falling by one a call: it was 17 at
04:39 while the provider's next reply said 95. At 0 every provider call, Fantasy saves included, is
refused for an hour, which the figure would have reached at about 08:00. The watcher cleared it by
a guarded one-row write at 04:39:16 UTC (row saved first, Git-ignored `.local/`).

- [x] **Batch 258 — A newer reply sets the provider's remaining-calls figure** ✅ 2026-11-28 — measured in
  production on 28 Nov (read-only, then the one-row reset). `observe` kept the minimum of the
  stored figure and every reply, and `admit` lowers it by one a call, so it could only fall. It is
  cleared only when `header_reset_at` passes, and with no reset header that is the newest call
  + 1 h, so while calls come less than an hour apart it never passes. Under the old lane the daily
  idle gap (about 07:00–17:10) cleared it, and the nightly "provider pause" at about 02:00–04:00
  was this figure reaching 0 about 100 calls later, not odds-api.io's own limit.

  - A reply whose reset is later than the stored reset answers a newer request: its figure (less
    the requests still in flight) replaces the stored one. A reply with an equal or earlier reset
    (a late reply to an earlier request, or the same fixed window) can still only lower it.
  - Nothing else changes: the in-flight deduction, reset handling, cooldowns and every ceiling.

  Tests: 28 Nov replayed (110 calls 13 minutes apart, each answered "95" with no reset header,
  end at 95 and still admit; on the old code the run is refused after 96 calls); a late reply to
  the earlier of two overlapping requests cannot raise what the later one set. 2 new tests
  (2125 → 2127); no existing test line changes. Scope boundary: `observe` in
  `provider_budget.py` and its tests. **API-only. `/ship-prod` scheduled by the owner's 27 Nov
  instruction above**; never during 11:30–12:05 or 14:15–14:35 UTC on Saturday.

### The game screens: every competition starts folded again

Raised by the owner on the morning of Sat 28 Nov 2026, 2-1 Hibs' first two-game Saturday: "can we
have each league collapsed by default when making picks, currently they are all expanded". Batch
245 (25 Nov) made every competition start open on both game screens; Batch 238 had them folded
unless the week had only one. The owner chose to release it after that day's 14:30 Group lock
("After the 14:30 lock (Recommended)"), not during the run-up to the 12:00 Fantasy lock.

- [x] **Batch 259 — Every competition starts folded on both game screens** ✅ 2026-11-28
  — Fantasy and Group start every competition folded again, as Batch 238 had them, unless the
  week has only one. Batch 245's sticky headers, counts and jump chips stay. A header or its chip
  opens a competition; what the member opens or folds survives the 30-second refresh, not a new
  visit. Group's Change still opens the competition holding the member's pick. The legacy slate
  is unchanged: it already opens only its first competition. No API change.

  Tests: both "starts every competition open" tests become "starts every competition folded",
  with their old checks kept after a tap; a new test pins that Change opens the folded
  competition holding the member's pick and leaves the others folded (1634 → 1635). Scope
  boundary: the fold default in `FantasyWeekPage.tsx` and `GroupGamePage.tsx`, and their tests.
  **Web-only.**

  **Oracle changes approved (owner, 28 Nov 2026):** this batch may change only these lines, sent
  to the owner in chat and approved ("Approve all 4 (Recommended)"). In
  `apps/web/src/test/FantasyPickSlip.test.tsx`, the test
  `it("starts every competition open under its header, with a chip to jump to each", async () => {`
  becomes "starts every competition folded when the week has more than one, with a chip that
  opens each": its `aria-expanded` "true" checks and its Home 5 check stay, now after a tap on the
  first header and on the second competition's chip, with new checks that both start folded and
  hide their prices. In `apps/web/src/test/GroupCouponLayout.test.tsx`, the test
  `it("starts every competition open, counting the games already picked", async () => {` becomes
  "starts every competition folded, counting the games already picked": its two expected `"true"`
  values become `"false"`, and its two enabled-selection checks stay, now after the chip and the
  header open each competition. No check on money, picks, locks or results is removed or
  loosened.

### Results that cannot get stuck (from the first two-game weekend check)

The weekend check of 26 Nov 2026 (`.local/weekend-check-2026-11-28/weekend-check-report.md`)
proposed these as A1 and A2. **Owner approval (26 Nov 2026):** "Approve A1 and A2", relayed by
the weekend-verification session in answer to "Approve batches A1 and A2 for before 5 Dec?",
covering both rows as the report's batch table describes them, including A2's quoted test-line
changes. Close-out waits until after the first two-game weekend (no pushes to `main` between
Sat 28 Nov 03:00 and 15:00 London), and each `/ship-prod` runs only on the owner's go.

That weekend the second fault happened: settlement made its 200th request of the day between
19:00 and 20:00 UTC on Sat 28 Nov and was refused until 12:30 on Sunday, so the Group result
reached members at 12:31 on Sunday (read-only, 1 Dec). **Owner go (1 Dec 2026, 19:16:27 UTC):**
"Yes, all three", in answer to "Shall I build the notices and release all three by Thu 3 Dec, or
only the notices?": close out 253 and 254, build and close out 260 (the game notices), then one
`/ship-prod` for the three by Thu 3 Dec, 18:00 UTC; after that it waits until Mon 7 Dec.

- [x] **Batch 253 — A stuck two-game result can be settled from Admin → Results** ✅ 2026-12-02 — if the
  odds provider never resolves a picked match (a postponement it keeps listing as "pending", as
  on 22 Aug, or the abandoned tie of 24 Oct), its Fantasy or Group week never goes final, Home
  stays on that week and nobody gets the result. Admin → Results listed only legacy rounds,
  its by-hand settle refused two-game weeks, and the fixture correction re-scores settled
  picks only, so nothing in the app could fix it. Settlement also kept asking about such a
  fixture every 6 minutes for ever: 10 of its 30 requests an hour.

  - Admin → Results lists a two-game week, after the legacy rounds and in the same shape, once
    a leg on a fixture that has kicked off is still pending.
  - Its Settle action resolves that week's pending Group and Fantasy legs on the fixtures
    entered (a score, or void), scoped like the legacy by-hand settle: it fences a provider
    read in flight and publishes no result for another league. It refuses a fixture outside
    the week or without a pending leg, one that has not kicked off, and a two-game week while
    the format is off.
  - Once the provider says "no result yet" more than 4 h after kick-off, settlement asks
    hourly instead of every 6 minutes.
  - Site admins get one push per such fixture: "A result is missing — No result yet for Home
    v Away, which kicked off Sat 15:00. Enter the score or void it in Admin → Results."

  Tests: three new cases in `test_two_game_settlement.py` (listed and voided by hand; the
  refusals; hourly reads and one alert). No existing test line changes. **API-only** — owes a
  `/ship-prod`.

- [x] **Batch 254 — Settlement waits for full time before its first result read** ✅ 2026-12-02 —
  settlement asked the odds provider about each picked fixture from kick-off, every 6
  minutes, so about four in five of its requests went on matches still in play. Modelled on
  the 28 Nov card, with 30 or more picked fixtures and a provider that reports 20 minutes
  after full time, Saturday's 200 settlement requests ran out and late results waited until
  Sun 12:30.

  - A fixture's first read is at kick-off + 105 minutes, then every 6 minutes as before
    (hourly after Batch 253's four-hour mark). A void or result already known, from FotMob's
    cross-check or a manual entry, still settles at once.
  - Modelled Saturday cost falls to 93–124 requests, with nothing waiting overnight.

  Tests: one new case in `test_two_game_settlement.py`. The approved changed lines are setup
  times only, with no assertion changed: `apps/api/tests/test_two_game_settlement.py:195` and
  `:1012` (clock `0, 1` becomes `1, 45`); `apps/web/e2e/two-game-group.spec.ts:375, 406, 415,
  548` (`T15:01` becomes `T16:45`); `apps/web/e2e/two-game-fantasy.spec.ts:532–533, 539–540`
  (23:59 and 00:05 become 01:44 and 01:50). `two-game-fantasy.spec.ts:488` and `:638` were
  checked and need no change. **API-only** (the journey files are tests) — owes a
  `/ship-prod`.

- [x] **Batch 261 — The first result read waits 125 minutes, not 105** ✅ 2026-12-04 — **approved by the owner**
  ("Yes, before Saturday", 4 Dec 2026, 18:39:09 UTC: build it and release it before Sat 5 Dec).
  Found while closing out 254 (1 Dec 2026). Replayed on 28 Nov's real matches (43 picked, 28 of them
  at Sat 15:00; the replay is Git-ignored, `.local/push-amounts/replay_sim3.py`), 254 ends the
  overnight wait but holds the 3pm results back: their results were ready 112 to 129 minutes after
  kick-off, so every first read at 16:45 comes back unfinished and spends 28 of that hour's 30, and
  the next reads come at 17:46. On 28 Nov half of those results were read by 17:15.

  | First read | 3pm results read | Reads on the Saturday |
  | --- | --- | --- |
  | Kick-off (before 254) | half by 17:12, the rest by 18:12, or Sunday | 200 of 200 |
  | + 105 minutes (254) | all at 17:46–17:47 | 90–113 |
  | + 125 minutes | all at 17:06–17:11 | 41–69 |

  - `FIRST_RESULT_READ` goes from 105 to 125 minutes, and nothing else changes.

  Tests: no new test; 254's own test now pins no read at 17:04 and the first read at 17:05, and
  the settlement, lifecycle, notices, background-lock and rollout modules (107 tests) pass on it.

  **Test lines approved (owner, 4 Dec 2026, "Approve all 14 (Recommended)"):** setup times and one
  description, with no assertion changed. In `apps/api/tests/test_two_game_settlement.py` the Monday
  clock `1, 45` becomes `2, 5` in
  `test_shared_fixture_costs_one_result_and_late_sunday_finalises_independently` and
  `test_late_sunday_june_result_stays_in_saturdays_season`, the latter's second check `2, 6` becomes
  `2, 26`, and in `test_first_result_read_waits_for_full_time_but_known_void_settles_at_once` the
  clocks `16, 44` and `16, 45` become `17, 4` and `17, 5` and its description names 125 minutes. In
  `apps/web/e2e/two-game-group.spec.ts` the four `T16:45` settle times become `T17:05`. In
  `apps/web/e2e/two-game-fantasy.spec.ts`, in "a late save receipt cannot overwrite Sunday results",
  the clock pairs at `01:44` and `01:50` become `02:04` and `02:10`. 14 lines in all. **API-only.**
  `/ship-prod` scheduled by the owner ("Yes, before Saturday"); never during 11:30–12:05 or
  14:15–14:35 UTC on Saturday.

### The game notices: what each member really has to pay

Raised 1 Dec 2026, after a member was charged £1 for 28 Nov and owed £2 for the 5 Dec week. The
two-game "entries open", "no entry yet" and "entries locked" notices ended with a fixed "£1 is owed
for this calendar week regardless of participation." Measured read-only on 1 Dec: 31 of the 58
sent on 28 Nov went to a member who owed something else (30 nothing, 1 £2). The owner asked for a
plan ("Yes, plan it", 1 Dec; plan in `.local/push-amounts-plan-2026-12-01.md`, Git-ignored), then
chose to build it and release it with 253 and 254 ("Yes, all three", 1 Dec, 19:16:27 UTC). It takes
in the wording half of the 26 Nov weekend check's A5 (the raw deadline, "saturday group", "1
picks"); A5's 09:00 Fantasy result is not in it.

- [x] **Batch 260 — The game notices show what each member has to pay** ✅ 2026-12-02 — `prepare_events` wrote
  the same money sentence for every recipient. The figure the pick gate uses was already worked
  out by `project_loaded_fees`, and nothing in the notices asked for it.

  - `owed_through_week(db, league, week, player_ids, now)` in `weekly_fees.py`: each member's
    `amount_owed_pence` for the week, over `project_loaded_fees(...).for_week(week)`, loaded for the
    whole audience in a fixed number of reads. Read-only: it bills and allocates nothing.
    `project_fees`, `materialize_entry_fees` and the gate are unchanged.
  - For `game_opened`, `game_reminder` and `game_locked`, `prepare_events` loads the amounts once
    per event for its audience, inside a savepoint. If that fails, it logs the error and the notice
    goes without a money sentence; every other notice and result is unaffected.
  - Opened and reminder end "Pay £2 to play." for a member who owes and "You're paid up." for one
    who does not; locked ends "£2 is still owed, whether or not you played." for a member who owes
    and has no money sentence for one who does not. Amounts use `format_pence`.
  - The reminder's deadline is `_lock_label` in the member's own time zone ("Sat 12:00"), the
    Group's name keeps its capital ("Saturday group"), and a Fantasy result from one pick says
    "1 pick".
  - Titles, audience, claims, tags, links, timing, the inbox and legacy notices are unchanged.

  Tests (a new module, `test_two_game_notices.py`): the six notices of a Saturday, whole, for
  members in credit, paid, owing £1 and owing £2, with no ledger row written; the phone push equal
  to the bell list; the amount a save is refused for (402) equal to the one the notice asked for,
  and the save accepted once it is paid; the amounts equal to `project_fees` for a charge, a
  credit, a late join, earlier unpaid weeks and a member who left and came back; next week's
  Fantasy opening before Monday's bill asks for it and bills nothing; a payment between two notices
  changes the second and not the first; amounts that cannot be read (in code and in the database)
  cost only the money sentence, with the results beside them sent; the deadline in London, the
  Canaries and Dubai, in winter and in summer time; as many reads for 12 members as for 1; one
  amounts read a notice and none for a result; "1 pick" and "6 picks"; the sentence for each kind
  and amount. 21 new tests (2131 → 2152). No existing test line changes: none asserts this wording.
  Scope boundary: `two_game_events.py`, one read-only function in `weekly_fees.py`, the new test
  module and the test count. No migration. **API-only. `/ship-prod` scheduled by the owner** ("Yes,
  all three"), with 253 and 254, by Thu 3 Dec, 18:00 UTC; after that it waits until Mon 7 Dec.

### The owner's list of 11 Dec 2026: Wave 1

The owner sent seven items on 11 Dec 2026, reconciled against the code that evening
(`.local/owner-list-2026-12-11/reconcile.md`). **Owner go (11 Dec 2026, 18:14:36 UTC):** "Yes,
start Wave 1", in answer to "Start Wave 1 now?", where Wave 1 was the home rows, the top bar and
tables starting folded instead of opening on the Premier League. Three web-only batches, each
with its own branch, gate and close-out. No web push between 08:00 and 15:00 London on a
Saturday (Fantasy locks at 12:00, Group at 14:30). Every web batch also runs
`scripts/verify-two-game-web.py` (30 stories).

- [x] **Batch 262 — Home's game rows and Last result lines open their game** ✅ 2026-12-11 — on a two-game
  league's Home card, only the words "Fantasy" and "Saturday Group" were a link: a tap on the
  row's chip, slot bar, "Your pick" or › arrow did nothing, and the Last result lines
  ("Fantasy: 22 pts · 1 of 6 won", "Group coupon won · Your pick: …") were plain text.

  - The game's name link stretches over its whole row (an `::after` layer on the row's one
    link), so a tap anywhere on the row opens that week's game. The link and its accessible
    name ("Saturday Group · 28 Nov") are unchanged, and the rest of the row is still read as
    text. The row tints on hover and the focus ring draws round the row.
  - Each Last result line is a link to that week's game, with the rows' › arrow and a 44px tap
    height like the card's other inline link. "No group game that week" stays text.
  - Nothing fades (`transition-none`), as the rest of the card.

  Tests: two new cases in `HomeTwoGames.test.tsx` (each row's link fills its row and keeps its
  name; the Last result lines open last week's Fantasy and Group), 1635 → 1637; the group
  journey's first story taps a Home row's arrow in a real browser and lands on the Group screen.
  No existing test line changes. Scope boundary: `DashboardPage.tsx`'s two-game week rows and
  Last result, their tests, the group journey and the test count. **Web-only.**

- [x] **Batch 263 — The top bar clears iOS's blur in the installed iPhone app** ✅ 2026-12-11 — in the app
  installed on an iPhone, the top bar's contents looked soft. iOS blurs about 32px below the
  status bar of a Home Screen app, and the bar's contents sat inside it. The MCU app had the
  same symptom; there the owner measured 32px on their iPhone and confirmed the fix sharp
  (30 Oct 2026).

  - `lib/appleStandalone.ts` marks the document (`data-apple-standalone`) before React mounts
    when `navigator.standalone` is true: a Home Screen app on iOS or iPadOS, and nothing else.
  - `index.css` adds 32px to `--safe-top` for a marked document under 1024px. The top bar's
    `pt-safe`, the sticky rows and offline banner under it and the scroll padding all read
    `--safe-top`, so they move down together. A browser tab, an Android install, and widths of
    1024px and more get nothing.
  - Unlike the MCU fix, it does not also wait for a non-zero top inset: since Batch 178 the
    Coupon asks for the opaque status bar, which may report none while the blur stays. The
    cost is 32px less content on an installed iPhone, landscape included.

  Tests: two new cases in `appleStandalone.test.ts` (a Home Screen app on an iPhone or iPad is
  marked; a tab and an Android install are not, and a stale mark clears), 1637 → 1639; the
  seeded journey measures the top bar in Chromium at 53px unmarked and 85px marked at 390px,
  and 57px marked at 1280px. No existing test line changes. Only the owner's iPhone can confirm
  the blur is gone: no simulator reproduces it. The owner confirmed it gone on 13 Dec (15:02
  UTC). Scope boundary: `index.css`'s safe-area
  variables, the new helper, `main.tsx`, the tests and the test count. **Web-only.**

- [x] **Batch 264 — Football's tables start folded** ✅ 2026-12-11 — Football → Tables opened the Premier
  League on every visit. The tables sort in the coupon's order, Premier League first, and a
  bare `/football` opened the first one. The owner asked for no table to open by itself.

  - Every table starts folded, and a tap opens that one only, as both game screens'
    competitions have done since Batch 259. A `?competition=` link, such as the way back from
    a club's season, still opens the division it names. The order is unchanged.

  Tests: the existing case becomes "starts every competition collapsed, and a tap opens only
  that one"; the seeded journey checks that every table starts folded before its tap. No new
  case. Scope boundary: `FootballPage.tsx`'s open-table default and those two tests.
  **Web-only.**

  **Oracle changes approved (owner, 11 Dec 2026, 18:29:24 UTC):** this batch may change only
  these lines, sent to the owner in chat and approved ("Approve both (Recommended)"). In
  `apps/web/src/test/FootballPage.test.tsx`, the test
  `it('opens the first competition and leaves every other one collapsed', async () => {`
  becomes "starts every competition collapsed, and a tap opens only that one": its title is the
  only removed line, and 5 lines are added before its `aria-expanded` "true" check on the first
  header (every header starts "false" and no Premier League rows show, then a tap on the
  first). In `apps/web/e2e/coupon-flow.spec.ts` no line is removed: 6 lines are added before
  its "true" check on the first table header (a comment, every header starts "false", then a
  tap on the first). Both old "true" checks now run after that tap. No check on money, picks,
  locks or results is removed or loosened.

- [x] **Batch 265 — The seeded journey waits for the top bar before measuring it** ✅ 2026-12-13 — the
  journey's Batch 178 check reads the top bar's and tab bar's heights straight after a theme
  reload. `setTheme` waits only for the theme class, which `index.html` sets before the lazily
  loaded layout mounts, so under load the header can still be missing. It failed so three
  times: on this Mac on 28 Nov and 2 Dec, and in CI run 48873786078 on 11 Dec (`Cannot read
  properties of null (reading 'getBoundingClientRect')`). Each rerun passed.

  - The check now waits for the header and the tab bar to be visible before it reads them.
    The heights it expects, 112px and 95px, are unchanged.

  Tests: test-only. `coupon-flow.spec.ts` gains 4 lines (a two-line comment and two waits);
  no line is removed and no expected value changes, so no oracle approval is needed. The test
  count stays 1639. Every other `setTheme` caller already waits on a locator before it reads
  the page. Scope boundary: that one check. **Web-only**; the app's code is unchanged.

- [x] **Batch 266 — The "last result" tests delete what they commit, so `main` stays green over
  Christmas** ✅ 2026-12-13 — found by the 23 Nov date-trap sweep; the owner chose this fix that day
  (decision 4) and said go on 13 Dec. `test_home_last_result` must commit, because the API
  reads through a session of its own, but its docstring said each test rolls back and nothing
  deleted its rows. Its settled rounds, dated 1 and 8 days before today, fall from 24 Dec to
  6 Jan inside the Christmas football week (Wed 23 Dec – Tue 29 Dec). `_week_has_settled_round`
  reads every league's rounds, so two `test_season_calendar` tests that declare 23 Dec and
  29 Dec as extra dates are refused `EXTRA_WEEK_LOCKED`. Reproduced on `4435778` at a pretend
  24 Dec: 2 failed, 33 passed.

  - The module records every profile, league and fixture it makes, and an autouse fixture
    deletes them after each test, taking their rounds, round links and picks with them, as
    `test_pay_to_pick`'s committed worlds already do.

  Tests: test-only. No test, assertion or expectation line changes; the docstring's "each test
  rolls back" is corrected. The backend count stays 2,152. Proof: the date-trap sweep
  (`.local/date-sweep/`) runs the whole backend suite at 24 Dec, 1 Jan and 6 Jan. Scope
  boundary: `test_home_last_result.py`. The July 2027 season-rollover trap stays a separate
  batch before next summer. **API-carrying** by path, though nothing the API runs changes: a
  behaviour-neutral `/ship-prod` is owed after the push, for the owner to schedule.

### The owner's list of 11 Dec 2026: the rest, decided 14 Dec

The list's open items were re-checked against the code on 14 Dec
(`.local/owner-list-2026-12-14/decisions.md`). **Owner decisions (14 Dec 2026, 17:43:45
UTC):** "Yes, all eight", in answer to "Do you want to take all eight as recommended?":

1. Draft mode is a shortlist kept on the phone, web-only (Batch 267).
2. Fantasy picks become visible to every member once the week locks; before the lock they
   stay hidden. A member page shows every week (Batches 270–272).
3. Football results by week for the whole season, after a new football source and in its
   release (Batches 274–275).
4. The prize fund: the owner sends the Monzo pot balance, then a read-only breakdown of 2-1
   Hibs' production ledger explains the gap; the owner then chooses a fix. No row until then.
5. A desk comparison of replacement football sources (public pages and keyless test
   endpoints, no sign-ups), and the provider alert fixed to push once per outage before any
   source is switched back on (Batches 269 and 273).
6. The leftover 5 and 9 Dec docs committed (`7d5948b`).
7. Batch 241 first; Batch 211 in late January after the Monzo re-approval; Batch 230 stays
   deferred.
8. The July 2027 season-rollover trap straight after 241, in the same release (Batch 268).

**Owner go (14 Dec 2026, 21:47:54 UTC):** "Go", in answer to "Go on this plan?".

Order: **267 → 241 → 268 → 269 → 270 → `/ship-prod` → 271 → 272**; then, once the owner has
chosen and subscribed to a football source, **273 → 274 → `/ship-prod` → switch-on → 275**.
Web goes first because close-out refuses web work while an API shipment is owed. Every batch
keeps its own worktree, branch, gate and close-out. No web push between 08:00 and 15:00
London on a Saturday, and no release near a lock. Every web batch runs
`scripts/verify-two-game-web.py`. Any changed existing test line needs the owner's approval
of the exact lines, asked once per batch before its gate.

- [x] **Batch 267 — A shortlist on the phone for both games** ✅ 2026-12-15 — owner decision 1 (14 Dec).
  Nothing like a draft exists: every tap saves at once, a Group save takes the whole fixture
  for the league, and a Fantasy save checks the price there and then.

  - A star on every fixture row of the Fantasy and Group screens adds it to the member's
    shortlist for that game and week, and a second tap takes it off (a toggle button). On a
    Group fixture another member has picked, the star shows only while it is starred, so it
    can be taken off.
  - Once the shortlist holds a fixture, a switch above the fixtures offers "All fixtures" or
    "Shortlist · N". The shortlist view lists only the starred fixtures, as the same rows,
    with their live prices (Fantasy) or "Picked by X" (Group), and a tap there picks exactly
    as anywhere else. "Clear shortlist" empties it; picks are unaffected.
  - The list lives in this browser's local storage, per member, league, week and game, with
    the week's lock time. Nothing is sent to the API. It is not shared between devices;
    Safari and the installed app keep separate lists.
  - It is cleared on sign-out (`clearTokens`) and once its week locks; lists past their lock
    are pruned whenever any list is read. No star or shortlist on a locked week or on
    retained history.

  Tests: a new helper test (adding, removing, isolation per member, week and game, pruning
  after the lock, sign-out, damaged storage) and new page cases for both games (star a
  fixture, the shortlist view with live prices and a pick from it, clear, a claimed Group
  fixture, a locked week). The test count rises by the new tests and new `.tsx` files. No
  existing test line changes. Scope boundary: the two game screens, their fixture rows, the
  new helper, `clearTokens`, their tests and the test count. **Web-only.**

- [x] **Batch 268 — The July 2027 season-rollover trap** ✅ 2026-12-15 — found by the 23 Nov
  date-trap sweep
  (`.local/date-sweep/README.md`); owner decision 8 (14 Dec): straight after 241, in the same
  release. From 1 Jul 2027, 10 backend tests fail (`test_picks_flow`,
  `test_two_game_member_history`): their fixed 2026/27 rounds fall out of the current season.

  - First re-run the sweep on the current suite at 1 Jul 2027 and dates either side: 65
    backend tests were added after the 23 Nov sweep and have never run at a July date.
  - Make each failing test independent of the real date without loosening any assertion.

  Tests: the sweep passes at every date tried. Any changed test line needs the owner's
  approval of the exact lines first. Scope boundary: the tests that fail. **API-carrying by
  path, behaviour-neutral:** it rides the next `/ship-prod`.

- [x] **Batch 269 — The football data alert pushes once per outage** ✅ 2026-12-15 — owner
  decision 5 (14 Dec) and ADR 0007's 9 Dec amendment: fixed before any source is switched back
  on. Batch 101's alert repeats about hourly for as long as a source is refused (113 pushes
  from 2 to 9 Dec): a one-hour cooldown per audit row, no outage state and no "recovered"
  message. Its failure count lives in memory, so a redeploy resets it, and only FotMob feeds it.

  - The first "blocked" or "fixtures unchecked before lock" alert opens an outage: one push to
    the site admins, recorded in the database so a restart does not push again.
  - Nothing more is pushed while it lasts.
  - The first successful read afterwards closes it with one "recovered" push.
  - Any provider feeds the same state, so the next adapter needs no alert of its own.
    "Unreachable" still never pushes.

  Tests: new cases for one push per outage, none while it lasts, one on recovery, and a
  restart mid-outage. `test_a_ten_minute_job_does_not_alert_every_ten_minutes` pins the
  hourly repeat; its changed lines need the owner's approval of the exact lines first. Scope
  boundary: the provider-health alert. **API-only: `/ship-prod` owed.**

  **Oracle changes approved (owner, 15 Dec 2026, 18:17:09 UTC):** this batch may change only
  these lines, sent to the owner in chat and approved ("Approve all"). In
  `apps/api/tests/test_fotmob_health.py`,
  `test_a_ten_minute_job_does_not_alert_every_ten_minutes` pinned Batch 101's hourly repeat:
  after its row is backdated by an hour and a minute,
  `assert await notify_football_provider_trouble(session, second) is True` becomes `is False`
  and `assert len(await _degraded_rows(session)) == 2` becomes `== 1`: an outage pushes once,
  not hourly. Its docstring's "the cooldown" becomes "an outage", its comment says why, the
  five-line backdate becomes one line with `timedelta(hours=1, minutes=1)` in place of the
  removed `FOOTBALL_PROVIDER_ALERT_COOLDOWN`, and that constant's import gives way to the new
  tests' names. Everything else in the file is added: 16 new tests and their imports. No check
  on money, picks, locks or results is removed or loosened.

- [x] **Batch 270 — Fantasy picks open to the league once the week locks, and one member's
  every week** ✅ 2026-12-16 — owner decision 2 (14 Dec). After the lock, the week's read carries
  each member's points, result and counts but never their fixtures, which Batch 252's test
  pins; profiles show settled Fantasy legs one at a time.

  - Once Fantasy locks, the week's member list carries each member's picks: fixture,
    selection, frozen price, result and points. Before the lock nothing about other members
    changes.
  - A new read returns one member's picks in both games for every week of a league, legacy
    rounds included, newest first, under the same lock rule; for members of that league and
    site admins only.
  - Group picks are already public to the league and stay so.

  Tests: new cases for the reveal at the lock and the member read (a non-member is refused,
  an unlocked week shows no Fantasy picks). The after-lock lines of
  `test_fantasy_picks_and_totals_of_others_stay_hidden_until_lock` change and need the
  owner's approval of the exact lines first; its before-lock half stays. Scope boundary: the
  two reads. **API-only: `/ship-prod` owed.**

  The first `/ship-prod` carries 241, 268, 269 and 270, when the owner schedules it.

  **Oracle changes approved (owner, 16 Dec 2026, 09:00:33 UTC):** this batch may change only
  these lines, sent to the owner in chat and approved ("Approve all"). In
  `apps/api/tests/test_two_game_reads.py`,
  `test_fantasy_picks_and_totals_of_others_stay_hidden_until_lock` keeps its before-lock
  half. After the lock, its loop names which read reveals the picks
  (`for card, revealed in ((week_card, {"picks"}), (home_card, set())):`), and
  `assert all(set(member) == summary for member in card["members"])` becomes
  `... == summary | revealed ...`: the week's results read adds `picks`, Home does not.
  `assert alices_fixture not in json.dumps(card["members"])` becomes
  `assert (alices_fixture in json.dumps(card["members"])) is bool(revealed)`: Alice's
  fixture appears on the results read and still never on Home. Its docstring's last line
  says so. Everything else in the file is added: 4 new tests, their helpers and 5 import
  lines. No check on money, picks before the lock, settlement or results is removed or
  loosened.

- [x] **Batch 271 — After the lock, the Fantasy week lists every member's picks** ✅ 2026-12-17 — owner
  decision 2; needs Batch 270 live. "Member weekly totals" becomes a list of members with
  their weekly points and result; a tap opens their six picks with price and result. Before
  the lock nothing changes. The owner tells the group before it goes live. Scope boundary:
  the Fantasy week's member list. **Web-only.**

- [x] **Batch 272 — A member page with every week** ✅ 2026-12-17 — owner decision 2; needs Batch 270 live.
  This week first, then every week's Group pick and Fantasy picks, newest first, with 2-1
  Hibs' legacy weeks from August. Every member's name links to it (the standings, the Group
  coupon, the Fantasy member list, Home's Last result), and the profile's "How each week
  went" opens it instead of the legacy Season list. Scope boundary: the new page and the
  links to it. **Web-only.**

  **Oracle changes approved (owner, 17 Dec 2026):** “Approve all nine exact test lines and
  the approval-only main commit.” In `apps/web/src/test/PlayerProfilePage.test.tsx`, the
  “How each week went” test title and href change from the league's results to
  `/leagues/the-coupon/players/p2/weeks`. In `apps/web/src/test/FantasyMemberPicks.test.tsx`,
  four lines select the separate disclosure by “Toggle picks for Bob” or “Toggle picks
  for Alice”. The no-array case checks that Bob has no disclosure. In
  `apps/web/src/test/HomeTwoGames.test.tsx`, the Last result link count rises from two
  to three and the two game href assertions stay. In `apps/web/e2e/two-game-fantasy.spec.ts`,
  two lines check that the standings name opens weekly history and follow “Member profile”
  before all existing profile assertions. Only the four removed oracle lines are
  fingerprinted in the guard.

- [x] **Batch 276 — A card shows a club's league position and form only while they are
  fresh** ✅ 2026-12-19 — **owner decision (18 Dec 2026, 17:16:34 UTC):** "Yes, ship tonight", in answer to
  "Shall I build the card fix and ship it to production tonight, before tomorrow's 12:00
  lock?". Found the same day by a read-only production check: since football data went off on
  9 Dec, the Group and Fantasy cards still show each club's table position as stored on 2 Dec
  and a last-5 line from results that stop on 29 Nov, with no date, so both read as current.
  On the 19 Dec cards 155 of 156 Group form lines and 256 of 261 Fantasy ones missed 1–4
  games. Separately, `fixture_context` keys tables by club alone, so a club with two tables in
  a season shows either one: Forfar Athletic, Kelty Hearts and Spartans showed their 26 Oct
  Challenge Cup positions (26th, 22nd, 21st) in a 10-club League Two.

  - A club's position comes from its division's table: the fixture's own competition when
    that is a division, otherwise the club's division. A cup's table (`cup`, `trophy` or
    `shield` in the slug) never supplies one.
  - When that table was last read more than 7 days ago, the club shows no position and no
    form. Age is counted from the last successful read (`standings.updated_at`), not the last
    game, so a winter break hides nothing. Both return by themselves once a source reads the
    table again.
  - The legacy slate reads the same function and changes with it.

  Tests: new cases for a division's row beating a cup's, a cup tie taking the club's division,
  a table over 7 days old hiding position and form, and one inside 7 days showing them. No
  existing test line changes. Scope boundary: `fixture_context`. **API-only: `/ship-prod`
  owed, scheduled by the owner for tonight;** it goes before 273–275, whose order is
  unchanged.

- [x] **Batch 273 — A club's last five on every card, from odds-api.io** ✅ 2026-12-19 — **owner decision
  (19 Dec 2026, 11:33:01 UTC):** "yes, lets do it now", in answer to "Shall I run those 4 test
  requests this evening and, if they work, build last 5 from the odds source and then league
  tables from Wikipedia, instead of using TheSportsDB?". This drops TheSportsDB at $9 a month
  (owner decision 5, 15 Dec): on 18 Dec the owner declined to pay for football data. The 4
  requests went out at 14:42 UTC on 19 Dec and all worked. Past results from odds-api.io, on the
  free key production already uses, gave 77 finished matches in 3 competitions, each with a score
  and both clubs' ids, and League One's 40 with our 180 stored are exactly Wikipedia's 220.
  Decision and evidence: ADR 0010. £0.

  - `FOOTBALL_DATA_PROVIDER=oddsapi`. The daily 06:30 sync asks for each card competition's last
    30 days: one request each, about 30 a day, which also picks up late and corrected results.
    After a gap it goes back to the last read; a competition never read goes back to its newest
    stored result, or 92 days when it has none (at most 3 requests).
  - The requests count against the shared allowance in a `results` category with its own caps (60
    an hour, 120 a day), paused on Saturdays from 10:00 to 15:00 London. The first refusal ends
    that run and raises Batch 269's alert. A `403` on them never starts the hold-off that stops
    members saving picks.
  - Results join what FotMob stored instead of sitting beside it. A club is found by the source's
    own club id, then by name in its competition, then by a stored match at the same time with the
    other club known; only then is it added. A match updates the stored row for the same two
    clubs, so one that moved to another date stays one match.
  - A card shows form while the club's division results were read in the last 7 days, and position
    while its table was: Batch 276's rule, now judged for each. Until 277 there is form without a
    position.
  - The fixture check before lock stays off. This source is the odds source itself, so it cannot
    give a second opinion, and `verify_slate` skips it as it does no source at all, with no false
    "unchecked" push.
  - Stored scores are final scores, extra time included and shoot-outs not, as FotMob's were.

  Not covered: live scores and the fixture check, both lost with FotMob. Tests: the adapter
  against the recorded replies (extra time, penalties, no club id, replaced events, long windows),
  the `results` category, club and match joining, the first-read window, form with and without a
  table, and the skipped fixture check. No existing test line changes. Scope boundary: the new
  adapter, the odds port's past-results read, `provider_budget.py`, `football_data.py`,
  `verify_slate`'s early return and the settings. No migration. **API-only: `/ship-prod` owed**,
  in one release with 277; the switch-on is the owner's go after it.

- [x] **Batch 277 — League tables from Wikipedia** ✅ 2026-12-20 — the second half of the same owner
  decision (19 Dec 2026, 11:33:01 UTC); needs 273. Wikipedia keeps a table for all 17 leagues FotMob had
  and for the Lowland League: 432 of the 462 fixtures on the four cards loaded on 19 Dec. Read
  from the production container at 14:43 UTC that day: all 18 pages in one request, 2 seconds.

  - `FOOTBALL_TABLES_PROVIDER=wikipedia`, default `none`. Once the daily results are in, one
    request reads the pages' source through Wikipedia's API, naming the app's web address as the
    contact. The table is stored as published, deductions included (ADR 0007's rule, unchanged).
  - A table is accepted only when it agrees with the results we hold. Somebody keeps changing
    Juventus 4-0 Venezia to 0-10, and refusing that page would have hidden Serie A for weeks, so
    up to 3 scores that differ from ours are put right and the table worked out again. Anything
    worse is refused: the last good table stays, under its own date, and the log says why.
  - The admins get one push when a table on the cards has gone 3 days without being renewed, 4
    days before its positions leave the cards.
  - Each table carries Wikipedia's credit line and licence (CC BY-SA 4.0), which the Tables screen
    shows under it. The Lowland League is shown as the East and West it is played in.
  - Admin → Sync says what a press of "Sync football data" costs from 273 on: about 30 of the
    hour's shared requests, charged like the other provider jobs. It still said it was free.
    The run no longer waits 12 seconds between competitions, a rule for API-Football that made a
    press last six minutes.
  - Not covered: Cymru North, Cymru South and the women's leagues, which have no table there.

  Replayed on every morning from 1 Aug to 4 Dec with only the results held that morning: of 2,079
  pages, 1,926 were taken (20 of them corrected), 131 came before a first match and 22 were
  refused. Tests: both page layouts against recorded source, the ordering rules against
  Wikipedia's own rendering, the agreement check (a changed score, a page behind our results, a
  missing club, a match not played yet), deductions, the credit line, the sections, the alert and
  the job's order and verdict, and the Sync button's cost and wait. No existing test line changes. Scope boundary:
  the table reader, the acceptance check, their setting, the alert, the Sync button, and the credit
  and sections on the Tables screen. No migration. **API and web: one `/ship-prod` with 273, scheduled by the owner before
  the close-out push.**

- [x] **Batch 278 — A cup tie settles on its score after 90 minutes** ✅ 2026-12-20 — found on 19 Dec
  2026 in 273's test replies. **Owner decision, 20 Dec 2026, 15:07:46 UTC: yes, from now on; the pick
  already paid stays paid.** Settlement reads the odds source's
  headline score, which includes extra time, while the price a member takes is for 90 minutes. The
  same reply carries the 90-minute score. Of the 26 picks ever made on cup ties, one was settled
  wrongly: Rochdale v Newport County on 5 Dec was 2-2 after 90 minutes and 2-3 after extra time,
  and a Fantasy pick on Newport at 2.70 was paid 27 points. Taking them back makes that member's
  week 27 instead of 54; the week's winner and the season's top six do not change. The next ties
  at risk are the FA Cup third round and the Scottish Cup fourth round, in January.

  - Both markets settle on the 90-minute score when the source gives one, otherwise on the
    headline as today.
  - Nothing already settled changes. The 5 Dec pick keeps its 27 points.

  Scope boundary: the odds adapter's settlement verdict. **API-only: `/ship-prod` owed.**

- [x] **Batch 279 — A match the odds source lists twice counts once** ✅ 2026-12-20 — found on 20 Dec 2026 by
  comparing every stored match before and after the first read in production. Cove Rangers v East
  Kilbride was abandoned, then played on 15 Dec, and the source lists it under two ids. The second
  listing found its row taken, fell to the clubs' next meeting still to be played and was written over
  their fixture of 1 May. It was the only one of 1,339 matches. It counts twice in both clubs' last
  five, and from 24 Dec it makes the League One table look out of date, so the table would be
  refused for days at a time.

  - Of two results for the same clubs, the same way round, within 36 hours, one is used: the one
    already stored, otherwise the first listed. The log names the other.
  - The 1 May fixture goes back in production from the copy taken on 19 Dec, after this has shipped:
    the daily read covers 30 days and would write over it again before then. **Waits for the owner's
    go.**

  Scope boundary: joining results to stored matches. **API-only: `/ship-prod` owed**, in one release
  with 278.

- [x] **Batch 280 — The rules screen describes the two games and the 90-minute rule** ✅ 2026-12-22 — found on
  20 Dec 2026 while building 278. **Waits for the owner's go: the wording is for members.**
  Settings → About & scoring rules still describes the one-pick game: one selection a week, first
  come first served, the 14:30 lock. The sign-in screen says the same: "One pick. One coupon. Every
  Saturday." 2-1 Hibs has played two games a week since 28 Nov. Nothing in the app tells a member
  that extra time and penalties never count (Batch 278).

  - A member of a two-game league reads how the Group pick and the Fantasy picks work, when each
    locks, how Fantasy scores, and that a cup tie counts its score after 90 minutes. A member only
    in leagues on the old format keeps today's text, with the 90-minute line.
  - Admin → Results asks for the score after 90 minutes where it asks for the final score today: a
    result typed in settles as typed.
  - The sign-in screen describes the game 2-1 Hibs plays.

  Scope boundary: words on three screens. **Web-only.**

  **Oracle changes approved (owner, 22 Dec 2026, 09:22:45 UTC):** “1) yes 2) yes, hold until
  release”, to “Approve the 3 test-line changes and the approval-only main commit, made at release
  time?” The wording itself was approved at 09:04:02 UTC (“Yes, build it”). In
  `apps/web/src/test/LoginPage.test.tsx`, the sign-in check for “One pick. One coupon. Every
  Saturday.” looks for “Two games. One coupon. Every Saturday.” instead. In
  `apps/web/src/test/AdminOperations.test.tsx`, the two lines that type a corrected score into
  “Forfar final goals” and “Brechin final goals” type into “Forfar goals after 90 minutes” and
  “Brechin goals after 90 minutes”. Only the removed sign-in line is fingerprinted in the guard.

- [x] **Batch 281 — A Lowland League club is one club in its league and in the cups** ✅ 2026-12-22 — found on
  20 Dec 2026 by looking for clubs stored twice after the first read in production. The odds source
  gives a Lowland club one id in the league and another in the Scottish Cup (Brechin City:
  `10004039451067` and `2378`), and FotMob had filed these clubs under the cup. So 30 of the 33 have
  two records. Today the last five of 13 of them leaves out a Scottish Cup match, mostly the 28 Nov
  round. On a Scottish Cup card a Lowland club would show no position and no last five, although it
  has both in its league: Brechin City, Cumbernauld Colts and Johnstone Burgh play in the fourth
  round on 16 Jan.

  - A club whose id is new is also looked for by its exact name in the country's other competitions,
    never between a men's and a women's one (Falkirk and Montrose have both), and only when exactly
    one club has that name.
  - The two records become one: results, table line, names and ids move to the older record. Rehearsed
    on a copy of production first, with the affected rows saved beforehand.
  - Two Cymru North clubs look doubled too, under different names: CPD Y Rhyl 1879 and Rhyl 1879, CPD
    Dinas Bangor City 1876 and Bangor 1876. No last five is wrong for it today. Join them by hand, once
    each pair is confirmed as one club.

  Scope boundary: recognising clubs, and joining two records of one club. No migration. **API-only:
  `/ship-prod` owed. It changes stored data, so it waits for the owner's go.**

- [x] **Batch 274 — Football results by week, in the API** ✅ 2026-12-22 — owner decision 3: after the new
  source (273 and 277). `GET /api/v1/football/results` returns the 3 newest days with
  finished matches, at most 14 days and 400 rows, which cannot reach a season. A new read
  returns one football week (Monday to Sunday, labelled by its Saturday) and the season's
  weeks that have results. Scope boundary: the new read. **API-only: `/ship-prod` owed.**

- [x] **Batch 275 — Football → Results steps through the season by week** ✅ 2026-12-23 — owner decision
  3; needs Batch 274 live. The Results tab opens on the latest week with results, with ‹ ›
  through every week of the season. Scope boundary: the Results tab. **Web-only.**

  **Owner decision (23 Dec 2026), replacing “opens on the latest week with results”:** Monday to
  Friday (London time) the tab opens on last weekend’s week, the one whose Saturday has just gone;
  on Saturday and Sunday, on this weekend’s week. If the chosen week has no results (the summer
  break or a gap), it opens on the newest week with results. Results only: no fixtures, no API
  change.

  Verification (proposed before the build, 23 Dec 2026):
  - The opening week is worked out on the London clock from an instant the tests can name: last
    weekend’s on Monday 00:00, Wednesday and Friday 23:59 London; this weekend’s on Saturday 00:30
    London (still Friday in UTC) and Sunday 23:30; right across both clock changes (25 Oct 2026,
    28 Mar 2027) and from a browser set to another zone.
  - ‹ and › go only to weeks with results in the season on screen: disabled at its first and last
    such week, an empty week between two stepped over, a newer week in another season out of reach.
  - An empty chosen week, or an empty week a link names, opens on the newest week with results; a
    season with no results anywhere says “No results yet”.
  - Wednesday 1 July opens on Saturday 27 June in the season before, with › stopped at that
    season’s end; mid-July in the summer break opens on last season’s newest week.
  - The week is in the address as `?week=<Saturday>`, pushed so the back button walks out; a Batch
    109 `?date=` link opens the week that day is in; an unusable value opens by the clock.
  - Captures at 390 and 1280, light and dark: the Wednesday opening, the Saturday opening, one week
    back and the season’s first week; axe clean in the browser and in jsdom.
  - Planted faults are caught: a wrong weekday cut-over (Saturday, Sunday, Friday, Monday), UTC or
    the browser’s zone instead of London, either arrow not stopping, no empty-week fallback.
  - `.local/date-sweep` runs the web suite at pretend dates either side of the cut-overs.

  **Oracle changes approved (owner, 23 Dec 2026, 12:03:10 UTC):** “1) yes 2) yes”, to “Test
  lines: approve the changed test lines and the approval-only main commit?” In
  `apps/web/src/test/FootballPage.test.tsx`, the strip, its arrows and its chips step by week, so
  tests that pressed `result-day-…` press `result-week-…` and six titles say “week” for “day”; a
  chip's name gains “the week of”; the scroll test builds 45 weeks and expects 45 chips; the page
  asks `/football/results/week?week=…`. In `apps/web/src/test/footballResults.test.ts`, the
  unused day picker `resolveResultDay` and its 4 tests go. 95 removed lines in 3 files, 29
  distinct lines fingerprinted in the guard; every other existing assertion stays word for word.

- [x] **Batch 282 — Last season's cup matches are stored as this season** ✅ 2026-12-23 — found by Batch 274's
  production read (22 Dec, read-only): 262 FA Cup, FA Trophy and Welsh Cup matches played from
  24 Oct 2025 to 17 May 2026 carry season 2026. FotMob wrote them (5 and 19 Sep 2026, before it was
  blocked); the odds-api.io reader names a season by the match date and writes none like this. A
  club's FA Cup, FA Trophy or Welsh Cup season page for 2026/27 can therefore show last season's ties
  too. Batch 274's weekly read goes by date and is unaffected. Correct the stored season of those
  rows to 2025, with the rows saved first. Scope boundary: those stored rows. **Changes production
  data, so it waits for the owner's go.**

  Verification (proposed 23 Dec 2026, with the read-only checks and the rehearsal done that day):
  - Production, read-only, again: every row whose stored season is not the season of its kick-off
    date (July starts a season) is counted. 23 Dec 14:31 UTC: 262 (FA Trophy 136, FA Cup 123, Welsh
    Cup 3), all season 2026, all kicked off from 24 Oct 2025 to 17 May 2026, none elsewhere.
  - No second copy: no other row holds the same two clubs within 36 hours in any competition, the
    three cups hold no season-2025 row, nothing references a match row, and the only unique key is
    the provider's match id, so changing the season cannot collide.
  - What keys on the stored season stays right: a club's season page changes as intended; the last
    five and Batch 274's week read go by date; the Wikipedia check reads league tables only (these
    cups have no table rows). The 06:30 read matches a result to a stored row within the season of
    its date: replayed on the copy, a 2025/26 tie read again adds no row after the fix, and adds a
    second copy without it.
  - Rehearsal on a copy of production (23 Dec 14:32 UTC): the dry run writes nothing; the apply
    changes only the season of the 262 rows and leaves no wrong-season row; a rerun picks none and
    stops; the undo from the saved rows returns all 42 tables to exactly their state before.
  - In production: one transaction that stops unless it picks exactly 262 rows and they are every
    wrong-season row, printing every row as it was first (saved in `.local/release-282/`); never
    from 06:20 to 07:00 London or near a lock.
  - Before and after, through the app's own season read: every club's 2026/27 page in the three cups
    shows no tie dated before 1 Jul 2026 (524 such ties before: 262 matches on two pages each);
    Port Vale's FA Cup 2026/27 page goes from 8 ties to 2 (7 Nov and 5 Dec 2026).

- [x] **Batch 283 — A Fantasy reserve pick, in the API** ✅ 2026-12-23 — owner request 23 Dec 2026 (rules 2–5
  confirmed; rules 1 and 6–9, this design, both rows and "ship asap" approved 23 Dec: "1) yes
  2) yes 3) yes 4) ship asap"). Each week a member may save a 7th Fantasy pick as their
  reserve; if a starter's match settles void, the reserve's result counts in its place.

  - **Storage (migration 033, additive).** Slot 7 is the reserve: `fantasy_picks` and
    `two_game_operations` allow slots 1–7. New nullable `fantasy_picks.covers_slot` (1–6, only on
    slot 7) records which starter the reserve came in for. Existing rows and constraints otherwise
    unchanged; unique `(week, member, fixture)` already refuses the reserve on a starter's match.
  - **Switch.** `FANTASY_RESERVE_FROM` names the first Saturday whose week takes a reserve; unset
    means off. A save to slot 7 in an earlier week is refused exactly as today, so the current web
    and every existing six-pick week behave as now. The week read says `reserve_available`.
    Planned value: Sat 9 Jan 2027 (that week opens Sat 2 Jan 12:00); never a week already open.
    The variable is on the API's preserved list in `.railway/railway.ts` (IaC deletes any
    unlisted one), so switching off sets it to `none` (blank or `none` reads as off).
  - **Save, replace, delete.** Slot 7 uses the existing save, replace and delete paths: Fantasy
    fixture only, not a starter's match, price fixed when saved (the moved-price confirm applies),
    paid up, refused after the lock. New swap: one call exchanges the reserve with a named starter
    atomically, before the lock only, keeping both saved prices (no odds call, no new price);
    replayable by operation id; a conflict leaves both picks as they were.
  - **Settlement.** The reserve's own match settles as any pick (status won/lost/void). Its points
    are then set at member-week level, by one function run after every result, hand-entered result
    and correction for that member's week, under the league lock: if at least one starter is void
    and the reserve is not void, the reserve scores its own result (won = round(price × 10), lost =
    0) and `covers_slot` = the lowest-numbered void starter; otherwise it scores 0 and `covers_slot`
    is empty. A later correction can bring it in or take it out. Because the effective points live
    on the row, every existing season and weekly sum stays correct unchanged.
  - **Week outcome.** Won/lost/void counts and the "scored / all void" result ignore an unused
    reserve; a reserve that came in counts as one leg. The week stays open until the reserve's own
    match resolves, as it does for starters.
  - **Reveal.** Every read that shows picks (the week's results read, one member's weeks, the
    week's own read) marks the reserve (`is_reserve`, `covers_slot`, `reserve_state`:
    pending / came_in / not_needed) and reveals it to others only from the lock, like starters.
  - **Stats.** Win rate, points per pick, best return and form leave out an unused reserve.

  The nine rules (owner, 23 Dec 2026):

  1. "Called off" = whatever settlement already treats as void (postponed, cancelled, abandoned,
     or a void entered by hand in Admin → Results). No new detection.
  2. The reserve covers one void starter only; a second void starter still scores 0.
  3. The reserve scores only when a starter is void and its own match is not void. With all 6
     starters played, the reserve scores 0 even if it won.
  4. The reserve never fills an empty starter slot.
  5. The reserve is optional; fewer than 7 picks stays valid.
  6. The reserve follows every pick rule (a Fantasy fixture, not a starter's match, price fixed when
     saved, member paid up). Before the lock: change, remove, or swap with a starter. After: nothing.
  7. Others see the reserve from the lock, marked as the reserve, like starters. Copy for chat
     includes it.
  8. An unused reserve is left out of stats (win rate, points per pick, best return, won/lost
     counts). A reserve that came in counts as a normal pick.
  9. Finished weeks show the reserve as "came in for X" or "not needed".

  Tests: reserve replaces a void starter; two void starters, only one covered; the reserve's own
  match void; all 6 played with a winning reserve scoring 0; an empty slot not covered; a week with
  no reserve; the reserve on a starter's match refused; a reserve price that moved; swap before the
  lock and refused after it; others see the reserve only from the lock; stats leave out an unused
  reserve; a correction that brings the reserve in and takes it out; slot 7 refused before
  `FANTASY_RESERVE_FROM`; existing six-pick weeks and season totals unchanged; migration up and
  down on a populated copy. Three existing test lines change, owner-approved 23 Dec 2026 ("Approve
  all three"): `test_two_game_storage.py` `@pytest.mark.parametrize("slot", [0, 7])` becomes
  `[0, 8]` (7 is now the reserve); in `test_migration_032.py` the two undo tests' `await
  migrate()` become `await migrate("032")` (head is now 033). No assert or test is removed.
  Scope boundary: the API and the migration. **API-only: `/ship-prod` owed, then the switch.**

- [x] **Batch 284 — The Fantasy reserve on the web** ✅ 2026-12-23 — needs Batch 283 live in production.
  Shows nothing new until the week read says `reserve_available`.

  - A 7th tile after the six, marked **Reserve**, with one line: "Comes in if a starter's match is
    called off". The bar reads "n of 6 + reserve" (or "n of 6" with no reserve).
  - The pick slip saves to the reserve like any slot, with the moved-price confirm.
  - Before the lock a starter and the reserve swap from either tile ("Make reserve" / "Make
    starter"); after the lock no tile can change.
  - After the lock and in finished weeks, the reserve shows under the six, marked Reserve, with
    "Came in for <fixture>" or "Not needed" (or "Waiting" while pending), in the Fantasy week,
    the member list and weekly history.
  - Copy for chat lists the reserve last, marked "(reserve)".
  - Settings → About & scoring rules adds the reserve's four rules in plain words.

  Tests: vitest for each state above, a seeded journey that saves a reserve, swaps it before the
  lock and sees it marked after; 390 and 1280, both themes, axe clean. Raise FRONTEND_TEST_COUNT by
  the new tests plus one per new .tsx file. Scope boundary: the Fantasy screens, history, Copy for
  chat and the rules screen. **Web-only; its close-out push goes to members.**

Batches 292-307 come from the 2026-12-23 review (`docs/review/2026-12-23/`). The work
packages are in its `07-roadmap.md` section d, and the decisions are in its `README.md`.

On 2026-12-24 the owner answered every decision ("Go with all three"). That accepts all
seven recommendations, and all sixteen rows are built one after another from 24 Dec, one
batch at a time.

Run each row as `/batch-start N`, in the order below, one stage per fresh session. Releases go
midweek, never in a Saturday 10:00-19:00 window.

- Release A: 292, by Wed 30 Dec.
- Release B: 293-295, Tue 5 Jan.
- Release C: 296, Wed 6 Jan, with migration 034 shipped on its own.
- 297: released on its own on Mon 28 Dec, `02bea40`, because it changes a library the services run on.
- 312: released on its own on Mon 28 Dec, `169cc9f`.
- 303: released on its own on Wed 30 Dec, `63fb0fc`; the owner brought it forward ("Release it today", 10:23:07 UTC).
- 300, 307 and 321: released together on Wed 30 Dec, `e5e7c64`; the owner brought them forward ("Release today",
  14:30:09 UTC).
- 322: released on its own on Thu 31 Dec, `031642d`, on the owner's yes (00:06:31 UTC).
- 301, 306, 308, 309, 318 and 211: released together on Thu 31 Dec, `3d6efb0`, with migrations 035 and 036; the owner
  brought them forward ("release all six today", 10:23:27 UTC).
- No `/ship-prod`: 298 and 299 (web-only).
- 302, 304 and 305: released together on Mon 28 Dec, `3bbc4b2`.
  The owner brought them forward from after Sat 9 Jan ("yes lets do them", 27 Dec, 23:41:50 UTC).
- From Mon 4 Jan, with no `/ship-prod`: 316, then 317.
- The owner approved all of these on 29 Dec 2026 (10:37 UTC): "yes approve all".

The repo is public, so committed text uses roles and counts only.

- [x] **Batch 292 — Bump the flagged dependencies and watch advisories in CI** ✅ 2026-12-24 — specified
  from `docs/review/2026-12-23/02-security-privacy.md`: SP286-01 (High, re-verified 24 Dec)
  and SEC-30.

  Owner decisions (2026-12-24):
  - Build now, from 24 Dec.
  - Public sign-up stays open. If this batch has not shipped by Thu 31 Dec, sign-up goes off
    until it has.

  Work:
  - Bump the nine pinned Python packages that carry advisories. At least one is a
    major-version step, so read each changelog.
  - Refuse the affected route early. The route and the advisory ids are in the review's
    gitignored scratch (`.local/review-2026-12-23/R2/WITHHELD.md` in the review worktree).
    Read it, but commit none of its detail before this ships.
  - Add a new advisory workflow that runs OSV over `apps/api/requirements.txt` and the pnpm
    lockfile on every push and weekly, and fails on any critical.
  - Leave `ci.yml` untouched. The web's two npm advisories ride with 297, because the web's
    package file is protected.

  Verification:
  - OSV over the new pins finds no critical, and no high on a reachable path.
  - The workflow fails on a critical pin planted on a scratch branch, and passes on `main`.
  - A test shows the affected route refuses before decoding.
  - The full gate is green.

  Scope boundary: the pins, the early refusal and the new workflow. **Opus 5.5 · high.
  API-carrying: Release A, `/ship-prod` by Wed 30 Dec on the owner's word.**

  Outcome (24 Dec): 8 of the 9 pins bumped. cryptography stays at 48.0.1, because its ceiling
  test records the owner's macOS-wheel decision (owner, 24 Dec: "Ship 8 of 9 today"); it moves
  in Batch 297. The workflow failed on a planted critical on a scratch branch and passed on the
  batch's pins, with two dev-tooling npm criticals excused until 31 Jan 2027.

- [x] **Batch 293 — Monzo: guard the reconnect, and say the lapse in words** ✅ 2026-12-24 — specified from
  `04-money-ledger.md` and `02-security-privacy.md`: MN288-01 (b, c), SP286-04, UX290-02 and
  CR285-02 (Med-High). Monzo's approval lapses Thu 14 Jan at 21:32 UTC, and the owner
  re-approves between Sun 10 and Wed 13 Jan.

  Work:
  - Refuse any Monzo user but the owner's, in every link state.
  - Start a connect only from a one-time token minted on a site-admin route.
  - The owner's Payments card says to record cash only for money nobody paid through the link.
  - The pay strip shows members a line while the link is failing, driven by a flag on the API.
  - Add a runbook line on reversing a double credit after a gap.
  - Add one test per game for the paid-up re-check under the league lock.

  Verification:
  - Tests show another Monzo user refused in each state.
  - A start without a token is refused.
  - Each game answers 402 from the re-check under the lock, and the test fails when the
    re-check is removed.
  - The member line shows while the flag is set, at 390 and 1280 in both themes.

  Scope boundary: the connect flow, the two copy lines and the re-check tests. No migration is
  expected (check at batch-start). A changed pinned copy line needs exact-line approval.
  **Opus 5.5 · high. Carries both services: Release B, `/ship-prod` for both, live by Thu 7 Jan.**

  Outcome (24 Dec): live on both services the same evening, on the owner's "Tonight". The owner
  pin uses the Monzo user id already stored, so no new variable. Admin → Payments shows a
  "Connect Monzo" button only while the API reports it can mint a link; the owner re-approves
  with it between 10 and 13 Jan. No migration.

- [x] **Batch 294 — Called-off matches: a written void rule the app applies** ✅ 2026-12-24 — specified from
  `05-settlement-data.md` and `06-ux-scorecard.md`: SX289-01, UX290-01 and SX289-06 (Med).

  Owner rule (decision 3, 2026-12-24): "A match not played by the Monday 00:00 that ends its
  football week counts as void, and a reserve can come in for it. A late result for a match
  played in time still counts."

  Work:
  - Put the rule on About, on the reserve tile and in the runbook.
  - At Monday 00:00, void any leg still pending on an unplayed match, and push the admins.
  - Take a later result for a match played on the day as a correction.
  - Once a locked pick has waited 4 h past kick-off, show "A result is late. The organiser has
    been told." on Home and both games.
  - An unused reserve stops holding the week open once every starter is settled and none is
    void.

  Verification:
  - Tests show Monday voids an unplayed leg, a late result corrects, and the reserve settles out.
  - The late line appears at 4 h, at 390 and 1280 in both themes, with axe clean.

  Scope boundary: the rule, its copy and the late line. No migration. The pinned Home and About
  phrases need exact-line approval. If this slips past Sat 9 Jan, the owner voids by hand from
  Admin → Results. **Opus 5.5 · high. API-carrying: Release B, live by Thu 7 Jan.**

- [x] **Batch 295 — Results that disagree, or include extra time, wait for a person** ✅ 2026-12-27 —
  specified from `05-settlement-data.md`: SX289-02 and SX289-03 (Med).

  Work:
  - A finished tie with extra time but no 90-minute score stays pending and pushes the admins.
  - A daily read-only job after the 06:30 sync re-settles last week's legs against the stored
    past results, and pushes the admins on any disagreement. It makes no provider call.

  Verification:
  - An extra-time tie without a 90-minute score stays pending and alerts.
  - A planted disagreement alerts once, and agreement stays silent.
  - The job makes no provider call.

  Scope boundary: the hold and the cross-check job. No migration and no protected file.
  **Opus 5.5 · high. API-carrying: Release B, live by Thu 7 Jan, before the first January cup
  weekend.**

  **Oracle changes approved (owner, 27 Dec 2026, recorded 14:41:13 UTC):** this batch may change
  only these two expected lines, sent to the owner in chat and approved ("Approve both lines
  (Recommended)"). The go for this approval-only commit on `main` was recorded at 14:55:56 UTC
  ("Yes, and record 295's approval (Recommended)"). Both are in
  `apps/api/tests/test_odds_api.py`, in `test_a_tie_with_no_90_minute_score_says_so`: that tie no
  longer settles on its score after extra time, but is held for a person.
  - `assert {o.outcome for o in settlement.outcomes if o.won} == {Outcome.AWAY, Outcome.YES}`
    becomes `assert settlement.settled is False and settlement.held == HELD_EXTRA_TIME`.
  - The warning it checks, "odds-api tie settled on its score after extra time", becomes
    "odds-api tie held for its score after 90 minutes".

  Only the first is a removed oracle, so only that line is fingerprinted in the guard. The same
  line also stands in `test_without_a_90_minute_score_the_headline_settles_it`, where it is not
  approved to change and must stay. The two other test lines the batch replaces are imports that
  gain a name. Everything else is added.

- [x] **Batch 296 — Job records, a scheduler heartbeat, alarms that cannot go missing** ✅ 2026-12-27 —
  specified from `03-operations.md`: OP287-01 (the code half), OP287-02 and OP287-03
  (Med-High), plus OP287-05's drift check.

  Owner decision (2026-12-24): migration 034 is additive and ships as its own midweek release
  on Wed 6 Jan.

  Work:
  - A wrapper writes one row per job run: start, finish, result, error class and counts.
  - The scheduler honours each pass's success flag.
  - A scheduler-freshness health route, for the owner's uptime monitor.
  - Alarms when a job is silent for twice its interval, when the backup is silent for 8 days,
    or when no weekly dues exist by Monday 00:30.
  - Inbox copies of the backup, discovery and table alarms.
  - The deploy-drift check runs on a schedule, as a new workflow.

  Verification:
  - A test for each overdue alarm.
  - The health route reports a stale scheduler.
  - A failed pass is recorded as failed.
  - Migration 034 upgrades and downgrades on scratch Postgres.

  Scope boundary: the job table, the wrapper, the alarms and the new workflow. **Migration 034:
  the image cannot roll back past it, so recovery is a forward fix.** It depends on the owner
  setting up the uptime monitor. **Opus 5.5 · high. API-carrying: Release C, Wed 6 Jan.**

- [x] **Batch 297 — The gate and the instructions stay true (protected files)** ✅ 2026-12-28 — specified
  from `01-code-architecture.md` and `03-operations.md`: CR285-03, CR285-04, OP287-05 (the doc
  lines), OP287-06, OP287-08 and SP286-07; P3, P7 and PIPE-06 (regressed); and 292's npm half.

  Owner decision (2026-12-24): protected-file approval for this one gate-maintenance batch.

  Work:
  - Move the approval table out of the guard script into a data file read from `main`, so
    approval commits stop turning `main` red.
  - Drop the test counts from the instructions and point to the count file.
  - Name the odds provider once.
  - Refresh STATUS's live table, the BUILD_PLAN heading, and the scheduler and rollback
    runbooks.
  - Add the upload timeout and "record failed uploads" to `ship-prod.md`.
  - Point AGENTS.md at `docs/agent-commands/review-wave.md`.
  - From 310: `AGENTS.md` and `scripts/agent/batch-verify.sh` still name Node v24.21.0, which the
    new Mac does not have; they name the installed v24.24.0, as the release docs now do.
  - Add a note on reading ids before a rollback.
  - Redact the two members' names and three profile ids from the tree, and add a gate step that
    checks staged text against a gitignored name list.
  - Bump the two npm advisories, and the two dev-tooling npm criticals the Advisories workflow
    excuses until 31 Jan 2027 (vite and cross-spawn); then drop their entries from
    `.github/osv-critical-exceptions.json`.
  - From 292: move cryptography to 50.0.2 everywhere (owner, 28 Dec 2026: the new Mac installs
    it, so the 48.0.1 kept on macOS for the Intel gate is dropped). Replacing the ceiling test in
    `tests/test_dependency_floors.py` has the owner's exact-line approval, below.

  Verification:
  - An approval commit's own CI run is green.
  - The new gate step fails on a planted name from the list.
  - AGENTS.md carries no stale count and no stale provider.
  - OSV is clean for the web lockfile.

  Scope boundary: gate maintenance and the instructions. **Protected files:** AGENTS.md, the
  guard script, `ci-local.sh`, `phase-closeout.md` and `apps/web/package.json`, in one approval
  commit with the exact lines in the ask. **Opus 5.5 · high. API-carrying: cryptography is a
  library the API and payments services run on, and it seals the Monzo token. One `/ship-prod` on
  its own once closed out (owner, 28 Dec 2026, 11:05:34 UTC).**

  **Gate maintenance approved (owner, 28 Dec 2026, 11:05:34 UTC):** this batch may change these
  five protected files: `AGENTS.md`, `apps/web/package.json`,
  `docs/agent-commands/phase-closeout.md`, `scripts/assert-quality-guardrails.sh` and
  `scripts/ci-local.sh`.

  **Oracle changes approved (owner, 28 Dec 2026, 11:05:34 UTC):** it may remove exactly these
  seven test lines, and no other. Two in `apps/api/tests/test_dependency_floors.py`, the ceiling
  test above, replaced by one that asserts 50.0.2 or later:
  - `def test_the_cryptography_ceiling_is_a_wheel_decision_not_a_security_one() -> None:`
  - `assert _pin("cryptography") <= (48, 0, 1)`

  Five in `apps/api/tests/test_osv_critical_gate.py`: with no critical left to excuse, the
  exceptions file and the workflow's argument both go, and one test asserts that they are gone:
  - `assert "--exceptions .github/osv-critical-exceptions.json" in text`
  - `def test_the_committed_exceptions_file_reads_and_every_entry_expires() -> None:`
  - `assert data["exceptions"], "an empty list belongs in a deleted file, not a kept one"`
  - `assert entry["id"] and entry["package"] and entry["reason"]`
  - `assert len(entry["until"]) == 10 and entry["until"][4] == "-"`

  Outcome (28 Dec): merged and live, on its own `/ship-prod` (`02bea40`). The gate is
  13 checks with the new private-names step. The three profile ids stay in the rename notice's
  code. `scripts/verify-two-game-web.py` did not pass as committed, here or on `main` without
  this batch: axe scans while the page is still fading in. The owner approved the push knowing
  that; Batch 313 fixes the scan's timing. Still to prove on GitHub: the next approval commit's
  own run staying green.

- [x] **Batch 298 — Copy: About, the Group screen, money words, the iPhone hint, saved-pick
  notices** ✅ 2026-12-29 — specified from `06-ux-scorecard.md` and `04-money-ledger.md`: MN288-06 with
  UX290-05; UX290-04, -06, -07 and -08; and DES-11's guard.

  Work:
  - About says "Pay what you owe, including any earlier weeks, before you pick in either", and
    gains a Prize paragraph taken from the money card.
  - After the lock, the Group screen says "Didn't pick:", with a plain footer.
  - One money format throughout: "credit", "Round", and accessible names to 2 dp.
  - The hint gives the installed app's notification path, worded from the owner's iPhone check
    (an owner job).
  - Saved-pick notices clear after about 3 s.
  - Replace DES-11's guard test with one that fails when the fix is reverted.

  Verification:
  - Vitest pins the new phrases.
  - The DES-11 replacement fails on revert.
  - 390 and 1280 in both themes, axe clean.
  - Raise FRONTEND_TEST_COUNT by the new tests plus one per new .tsx file.

  Scope boundary: the copy and the one test. Pinned phrases need exact-line approval.
  **Sonnet 5.5 · high. Web-only; its close-out push goes to members.**

  Owner decisions (28 Dec 2026, 11:05:34 UTC):
  - The wording is approved, exactly as follows.
    - About, rules: "Each week has two games: a Group pick for the coupon, and up to six Fantasy picks
      for points. Pay what you owe, including any earlier weeks, before you pick in either."
    - About, new Prize section: "Every weekly fee goes into the season’s prize fund. It all goes to the
      season’s winner, and a tie splits it. You pay the organiser through the league’s payment link; the
      app records what has been paid and never holds or moves money."
    - Group card after the lock: "Didn't pick: {names}"
    - Group footer: "A void pick doesn't count against the coupon. With no picks there is no coupon."
    - Pay strip: "£1 is owed for each Monday-to-Monday London week, whether or not you play, even in a
      week with no games. Payments clear the oldest fees first." and "Credit after your fees: {£0.00}."
    - Old rounds: "Round · {14 Nov}" and "Round"
    - Price buttons, for screen readers: "Choose {Home 1 to win} at {2.15}"
  - Saved-pick notices keep clearing after 3 seconds. The batch finds what re-renders the Fantasy screen
    and fixes that.
  - The iPhone hint's new wording waits for the owner's check on the phone. If that has not come when the
    batch is ready, today's hint stays and the rest ships.
  - `scripts/verify-two-game-web.py` passes 38 of 38 before the gate.

  **Oracle changes approved (owner, 28 Dec 2026, 11:05:34 UTC):** it may remove exactly these 12 test
  lines, and no other. Each holds an old phrase, replaced by the new one in the same place:
  - `apps/web/src/test/AboutPage.test.tsx`, once: `expect(screen.getByText(/pay your £1 for the week before you pick in either/i)).toBeTruthy();`
  - `apps/web/src/test/FantasyPickSlip.test.tsx`, three times: `expect(price("Choose Home 1 to win at 2.1500")).toHaveAttribute(`
  - `apps/web/src/test/FantasyReserve.test.tsx`, once: `expect(screen.getByRole("button", { name: "Choose Home 7 to win at 2.1500" })).toBeEnabled(),`
  - `apps/web/src/test/MemberWeeksPage.test.tsx`, once: `expect(within(round).getByRole("link", { name: "Legacy round" })).toHaveAttribute("href", august.destination);`
  - `apps/web/src/test/OwnerCorrections.test.tsx`, once: `expect(within(history).getByRole('link', { name: 'Legacy round · 14 Nov 2026' })).toHaveAttribute('href', legacy.destination);`
  - `apps/web/src/test/WeekFeePanel.test.tsx`, once: `expect(screen.getByText(/Pooled credit after recorded fees/)).not.toBeVisible();`
  - `apps/web/src/test/WeekFeePanel.test.tsx`, four times: `expect(screen.getByText(/Pooled credit after recorded fees/)).toBeVisible();`

  Outcome (29 Dec): merged and live on the web on 28 Dec (`606bf53`, web-only, no `/ship-prod` owed).
  All of it shipped except the iPhone hint's new wording: the owner's check on the phone had not come,
  so the old hint stays and that piece waits (first line below). A saved-pick notice leaving now redraws
  no Fantasy match card and no slot tile (7 of 7 and 6 of 6 before). Gate 13 of 13 (2,638 backend,
  1,816 frontend, 1 journey); the two-game browser stories 38 of 38, three runs in a row.
  Two of the browser-story checks it updated were not among the owner's 12 approved lines; the owner
  accepted them on 29 Dec 2026 (10:37 UTC).

- [x] **Decide: the installed iPhone app's blocked-notifications hint** ✅ 2026-12-29 — held back from 298 for the
  owner's check on the phone. The approved line is "Go to iPhone Settings → Notifications → The Coupon
  and turn on Allow Notifications."; to check: the app is listed as "The Coupon" under Settings →
  Notifications, and the switch is called "Allow Notifications". Until then the app says "Go to iOS
  Settings → Safari → Notifications and allow this site." The built piece, with its 3 web tests, is a
  patch on the owner's Mac (`.local/batch-298/iphone-hint.patch`). **The owner approved
  the line on 29 Dec 2026 (10:37 UTC), if both names are right on the phone. Part of Batch 316 once they say so.**
  Batch 316 shipped on 29 Dec without it: the owner had not checked the phone. They checked it later that day:
  the app is listed as "Coupon", and the switch is called "Allow Notifications". **They approved the line with
  "Coupon" on 29 Dec 2026 (16:00 UTC): Batch 320 closes this line.** Shipped by Batch 320 on 29 Dec (`c689c0b`).

- [x] **Decide: three places still say "legacy" to members** — found in 298; none is in its approved
  wording. An old-format round's card, on Home and in the game archive, reads "£1.00 per legacy round ·
  Paid through this round" (or "… owed through this round"), or "No legacy entry fee required."; Home shows
  the card while an old-format round is unsettled, the archive's current games also while it is this
  week's. The Group screen's error for an old-format week's address reads "This week uses the legacy
  coupon", with the link "Open this legacy week". All members, not only admins. **The owner decided it on
  29 Dec 2026 (10:37 UTC): Batch 316 closes this line.** The fee
  line is pinned by tests, and "This week uses the legacy coupon" is the API's, so changing it needs a
  `/ship-prod`.
  After 316 (29 Dec): the card's fee line and the link are done. Still open, both the API's: that sentence,
  which row 316 sends to 306's release as "This week was one round, not two games"; and, found in 316 and read
  in the code, the "Payment received" notification, which can say "Legacy round for {date}: …" while an old
  round is still open in a two-game league. The owner approved "Round for {date}: …" on 29 Dec, for 306's
  release, with the one test line that pins the old words. Both live with 306 on 31 Dec (`3d6efb0`).

- [x] **Decide: the "Swap a pick" sheet shows a saved price to 4 dp** — found in 298, older than it, read
  in the code and not seen on a screen: with six picks in, each row of the sheet reads
  "{runner} · 2.1500" rather than the price as every other screen shows it. Web-only, XS. **The owner decided it on
  29 Dec 2026 (10:37 UTC): Batch 316 closes this line.** Done 29 Dec (`01efc7c`).

- [x] **Batch 299 — Home and the week bar agree on what is due** ✅ 2026-12-28 — specified from
  `06-ux-scorecard.md`: UX290-03. It revisits Batches 239 and 243.

  Work:
  - Show "Fantasy open" rather than "Pick required" when only Fantasy is short.
  - Count down to the unfinished game.
  - Show "Opens Sat 03:00" for a Group game not yet open.

  Verification:
  - A vitest for each state.
  - Home and the week bar agree in every state.
  - 390 and 1280 in both themes.
  - Raise FRONTEND_TEST_COUNT as usual.

  Scope boundary: Home and the week bar. Home's test phrases need exact-line approval.
  **Sonnet 5.5 · high. Web-only; not on Sat 2 Jan.**

  Owner decisions (28 Dec 2026, 11:05:34 UTC):
  - The wording is approved, exactly as follows. Card chip: "Fantasy open". Home headline: "Fantasy
    open", with the link "{2-1 Hibs} Fantasy locks in {countdown}". Week bar, for a game announced but
    not open: "Opens {Sat 03:00}".
  - A week whose open games are all done shows no lock countdown on its card.
  - `scripts/verify-two-game-web.py` passes 38 of 38 before the gate.

  **Oracle changes approved (owner, 28 Dec 2026, 11:05:34 UTC):** it may remove exactly these two test
  lines, and no other:
  - `apps/web/src/test/home.test.ts`: `it('names all four states', () => {`
  - `apps/web/src/test/homeGames.test.ts`: `it('waits on a missing group pick and on any empty fantasy slot, soonest lock first', () => {`

  Two expected values that the guard does not read may change too. In `apps/web/src/test/homeGames.test.ts`
  the Fantasy destination moves from the needed list to the new optional list. In
  `apps/web/src/test/HomeTwoGames.test.tsx` the headline's link opens the Group game, which the member
  needs, and not the optional Fantasy game that locks first.

- [x] **Decide: next week's Group screen still reads "Pick needed" in the week bar** ✅ 2026-12-29 — found in 299,
  after its push. On a Saturday afternoon that screen says "Not open yet. Picks open in …" while the bar above reads
  "Group · Pick needed". The segment is this week's Group, and links to it, because `/api/v1/me/games` does not
  list next week's Group until Monday. It is the fourth bullet of UX290-03. 299's "Opens Sat 03:00" rule reads
  a listed card, so it does not reach this screen. On a local stack at Sat 12:05, Home, the archive, this
  week's Group screen and next week's Fantasy screen held no link to it; its address opens it. **The owner
  decided it on 28 Dec 2026 (23:37 UTC), and Batch 314 did it (29 Dec).**

- [x] **Batch 314 — Home and the week bar before the lock** ✅ 2026-12-29 — found in 299 and in the checks after it; the
  owner gave it a go and a number on 28 Dec 2026 (23:37 UTC). Two screens say the wrong thing. With every
  open pick in, Home's card says "Results so far · 0 pts" before a match has kicked off. And next week's
  screens show this week's Group in the week bar (the line above).

  Work:
  - Home's card, once every open game has all the member's picks and no game that week has locked, says
    "All open picks are in. You can change them until the lock." Under it: "Fantasy locks {Sat 12:00} ·
    Saturday Group locks at {14:30}", naming only the games that are open. Everything else on the card
    stays as it is, including "Results so far" once a game has locked.
  - Week bar: when a screen shows a week whose Group game the app does not list yet, and the bar would
    fall back to an earlier week's Group, the Group button says "Not open yet" and leads nowhere. The
    same goes for Fantasy. The arrow back to this week stays. Past weeks, and weeks with both games
    listed, stay as they are.

  Verification:
  - A vitest for each state.
  - Next week's screens on a Saturday afternoon no longer show this week's Group.
  - `scripts/verify-two-game-web.py` passes 38 of 38 before the gate; 390 and 1280 in both themes.
  - No existing test line is removed or loosened.

  Scope boundary: Home's card and the week bar. The wording is the owner's, exactly as above. **Sonnet ·
  high. Web-only: its close-out push goes to members, and no `/ship-prod`.**

  Outcome (29 Dec): merged and live on the web on 29 Dec (`f6879a1`, web-only, no `/ship-prod` owed), with the
  wording above to the letter. The sentence also replaces "Saturday Group opens in …" for a member whose six
  Fantasy picks are in before the Group opens, and it then names Fantasy alone. Gate 13 of 13 (2,638 backend,
  1,831 frontend, 1 journey); the two-game browser stories 38 of 38; no existing test line removed.

- [x] **Batch 300 — Payments through an old link; refunds and reversals** ✅ 2026-12-30 — specified from
  `04-money-ledger.md`: MN288-02 and MN288-03.

  Work:
  - A payment through a league's earlier link is queued for the owner rather than dropped.
  - When a recorded payment turns declined or reversed, write a reversing adjustment.

  Verification:
  - Tests show an earlier-link payment queued and notified.
  - A declined update writes exactly one reversing entry, idempotently.

  Scope boundary: the payments matcher. A migration only if earlier link ids need a column,
  decided at batch-start with the owner's go. **Opus 5.5 · high. Payments-carrying: released
  only after Sat 16 Jan, so the reader stays still across the re-approval.**

  Owner decision, 29 Dec 2026 (10:37 UTC): go, with its wording. Admins get a push when a recorded payment is
  reversed, and a declined payment still waiting to be matched leaves the queue. No migration: a
  read-only look at production on 29 Dec found the earlier link in the audit log.

  Brought forward by the owner on 30 Dec (14:30:09 UTC): "Release today".

  Outcome (30 Dec): live as `e5e7c64`, no migration. Whether Monzo ever marks a link payment as declined is
  not known; only the test double has shown it.

- [x] **Batch 301 — An audit row for every money and admin action; no deleting a league that
  holds money** ✅ 2026-12-31 — specified from `02-security-privacy.md`: SP286-06 and SP286-08.

  Work:
  - Every money and admin action writes an audit row.
  - Deleting a league that holds money is refused.

  Verification:
  - A walk of the routes fails when any money or admin route writes no audit row.
  - Deleting a league with ledger entries is refused.

  Scope boundary: the audit writes and the delete guard. **Migration 035 (new action types)
  needs the owner's go at batch-start. Opus 5.5 · high. API-carrying: late Jan, beside
  Batch 211.**

  Owner decision, 29 Dec 2026 (10:37 UTC): go, with migration 035. Nobody can override the refusal, the site
  admin included. It says "This league has a weekly fee or payments on record, so it can't be deleted."
  New titles on the Activity screen: "Cash payment recorded", "Cash paid out", "Balance adjusted",
  "Payment matched to a member" and "Fixtures refreshed".

  Owner decision, 31 Dec 2026, 10:23 UTC: release all six (301, 306, 308, 309, 318, 211) together today, instead of from 18 Jan.

  Outcome (31 Dec): live as `3d6efb0`, with migration `035`.

- [x] **Batch 302 — Errors that say "failed" after the work saved** ✅ 2026-12-28 — specified from
  `01-code-architecture.md`: CR285-01 (proved).

  Work:
  - Read the ids before the `try` at the three sites: league creation, invite registration and
    the single-pick save.
  - Add one test for each site.

  Verification: with its follow-up step patched to fail after the write, each site returns the
  right answer, not a 500.

  Scope boundary: the three sites. **Sonnet 5.5 · high. API-carrying: one `/ship-prod` with 304 and
  305 on Mon 28 Dec after 10:00 UK (the owner, 27 Dec).**

- [x] **Batch 303 — A stronger sign-in for the site admin only** ✅ 2026-12-30 — specified from
  `02-security-privacy.md`: SP286-05.

  Owner decision (2026-12-24): the site-admin role gets a PIN of 6 or more digits. Members keep
  4 digits, and invites keep working.

  Verification: tests for the length rule per role, the change flow, and existing sessions.

  Scope boundary: the site-admin PIN rule. **Opus 5.5 · high. API-carrying: released only after
  Sat 16 Jan.**

  Owner decision, 29 Dec 2026 (10:37 UTC): go. Brought forward by the owner on 30 Dec (10:23:07 UTC):
  "Release it today".

  Outcome (30 Dec): live on both services and the web as `63fb0fc`, no migration. 6 to 12 digits for the site
  admin; the account's admin and league-admin routes answer 403 until it is chosen. Members, league admins and
  registration keep exactly four.

  - [ ] Decide: `AGENTS.md` still says every PIN has four digits. It is a protected file, so the change needs the
    owner's approval. Found in 303.

- [x] **Batch 304 — Corrections stop reporting a reserve change that never happens** ✅ 2026-12-28 —
  specified from `05-settlement-data.md`: SX289-04.

  Verification:
  - A correction that leaves the reserve unchanged reports no reserve change.
  - An idempotency test.

  Scope boundary: correction reporting. **Sonnet 5.5 · high. API-carrying: one `/ship-prod` with 302
  and 305 on Mon 28 Dec after 10:00 UK (the owner, 27 Dec).**

- [x] **Batch 312 — A correction also reports the reserve it brings in** ✅ 2026-12-28 — found in 304, outside its
  row; the owner gave it a go and a number on 28 Dec 2026 (11:05:34 UTC). A correction that voids a
  starter brings that member's reserve in when the week is added up again, and the points come out
  right. The admin's answer and the league's audit row list only the picks on the corrected match, so
  the reserve's new points are in neither.

  Work:
  - A correction that changes whether a reserve counts lists that reserve, with its old and new
    points, in the admin's answer and in the league's audit row. That covers a reserve it brings in
    and one it sends back out.

  Verification:
  - A correction that voids a starter lists the reserve it brings in, in both places. The correction
    that undoes it lists the reserve going back out.
  - Entering the same correction twice reports nothing the second time.
  - Members' points come out the same as today.

  Scope boundary: correction reporting. No migration, no new wording. **Opus · high. API-carrying: one
  `/ship-prod` on its own once closed out (owner, 28 Dec 2026, 11:05:34 UTC).**

- [x] **Decide: should the web show what a two-game correction changed?** ✅ 2026-12-29 — found in 312, outside its row.
  After a correction in a two-game league, Admin → Results says "Nothing changed — every settled pick already
  had that result", even when Fantasy or Group picks moved, because it counts only the old single-pick list. The
  league's audit log page prints each listed pick as "[object Object]". Both came before 312. The API's answer
  and the audit row are right. **The owner decided it on 28 Dec 2026 (23:37 UTC), and Batch 315 did it
  (29 Dec).**

- [x] **Batch 315 — What a result correction says** ✅ 2026-12-29 — found in 312, outside its row; the owner gave it a go
  and a number on 28 Dec 2026 (23:37 UTC).

  Work:
  - Admin → Results, after a correction in a two-game league, says "{3} picks re-scored: {1} Group, {2}
    Fantasy. Members are told if the result was already final." An old round's pick counts as "{1} Round".
    A kind with none is left out, and one pick reads "1 pick". When none of the three lists changed,
    today's "Nothing changed" sentence stays. An answer without the newer lists keeps today's message.
  - The league log has the title "Result corrected", then "{Home} v {Away}: {2–1} · {3} picks re-scored ·
    Reason: {reason}". For a match that was not played, "not played" replaces the score. A correction to a
    single pick does not record the match, so the teams are left out.

  Verification:
  - A vitest for each case, and no correction prints "[object Object]".
  - `scripts/verify-two-game-web.py` passes 38 of 38 before the gate; 390 and 1280 in both themes.
  - No existing test line is removed or loosened.

  Scope boundary: the Results message and the league log. The wording is the owner's, exactly as above.
  **Sonnet · high. Web-only: only admins see it, and no `/ship-prod`.**

  Outcome (29 Dec): merged and live on the web on 29 Dec (`a3214f0`, web-only, no `/ship-prod` owed), with the
  wording above to the letter. A detail an old row does not hold is left out of its line. The league log
  is not sent single-pick corrections today, so their line is built and tested but not yet seen. Gate 13 of
  13 (2,638 backend, 1,845 frontend, 1 journey); the two-game browser stories 38 of 38; no existing test line
  removed.

- [x] **Decide: the league log prints "[object Object]" for settings changes** — found in 315, older than it,
  outside its row. A settings change is stored as a from and a to, and the Activity screen prints it as
  "description: [object Object]" (seen on a local stack, 29 Dec). Read in the code, not seen: the two-game
  suspend and resume entries hold lists of the same kind. No correction prints it. **The owner decided it on
  29 Dec 2026 (10:37 UTC): Batch 316 closes this line.** Done 29 Dec (`01efc7c`).

- [x] **Decide: the sentence above "Correct a settled result"** — found in 315, outside its wording. It says
  "each member whose result changes is told". In a two-game league a member is told only if the result was
  already final, as the new message under it says. **The owner decided it on
  29 Dec 2026 (10:37 UTC): Batch 316 closes this line.** Done 29 Dec (`01efc7c`).

- [ ] **Decide: a screen left open for more than a day can stop redrawing at a lock** — found in 316, older
  than it, read in the code. The shared one-shot timer waits at most a day and is not set again after that
  hop, so a lock or opening more than a day ahead passes unnoticed until something else redraws the screen.
  Two-game Home cards no longer use it (316). Web-only, XS.

- [ ] **Decide: Home between the Fantasy lock and the Group lock** — seen in 316's pictures, older than it.
  From Saturday 12:00 to 14:30 a member with a Group pick reads "Results so far · 0 pts", and the card does not
  say when the Group locks. Today's words and Batch 314's order; changing it needs wording.

- [ ] **Decide: the "Group game unavailable" screen's links touch its button** — seen in 316's pictures, older
  than it: "Open this round", "Try again" and "Home" sit with no space between them. Web-only, XS.

- [x] **Decided: a single-pick correction never reaches the league's log** — found in 315, read in the code on
  29 Dec. Its audit row names no league slug and targets the pick, so `GET …/audit-log` does not return it.
  No screen in the app makes one. **The owner decided on 29 Dec 2026 (10:37 UTC) to leave it.**

- [x] **Batch 305 — Stop serving eight stale competitions as current** ✅ 2026-12-28 — specified from
  `05-settlement-data.md`: SX289-05.

  Verification: a test shows a competition past the end of its season is not served as current.

  Scope boundary: the competition list. **Sonnet 5.5 · high. API-carrying: one `/ship-prod` with 302
  and 304 on Mon 28 Dec after 10:00 UK (the owner, 27 Dec).**

- [ ] **Decide before June 2027: does the off-season show the final tables, labelled with their date?** —
  from 305. A league leaves the Tables screen 30 days after its last match on a card, so the list empties
  during June and the screen says "No tables yet". From 1 July it is empty with or without 305: the app moves
  to the new season that day, which has no tables until its first results. The owner accepted the gap for now
  (27 Dec). Showing the final tables with their date is a small follow-up batch. **Owner decision, before
  June.**
  **The owner decided it on 29 Dec 2026 (10:37 UTC): yes. Batch 319 closes this line.**

- [x] **Batch 306 — Freeze the old single-pick game** ✅ 2026-12-31 — specified from
  `01-code-architecture.md` and `04-money-ledger.md`: CR285-05, MN288-05, and UX290-08's legacy
  panel.

  Owner decision (2026-12-24): freeze it as a read-only archive.

  Work:
  - Stop its five scheduled jobs.
  - Keep its history readable.
  - Split on 29 Dec: how a new league starts is Batch 308, and the two old football adapters are Batch 309.

  Verification:
  - The five jobs are gone from the scheduler.
  - Legacy history still renders.
  - Each removed path's tests are removed or rewritten with the guard's approval.

  Scope boundary: the legacy game. **Opus 5.5 · high. API-carrying: released only after Sat 16
  Jan.**

  Owner decision, 29 Dec 2026 (10:37 UTC): go, and the split. 306 and 308 share one release, because once the
  five jobs stop, a league started in the old format would never lock or settle. Approved to go from
  `apps/api/tests/test_scheduler.py`: 13 different lines, 15 removals. Built on a local branch.

  Owner decision, 31 Dec 2026, 10:23 UTC: release all six (301, 306, 308, 309, 318, 211) together today, instead of from 18 Jan.

  The 14 different lines approved on 29 Dec 2026, recorded under Batch 211, whose number the push carries:
  - `apps/api/tests/test_scheduler.py`
    - `assert (`
    - `assert all(`
    - `assert job is not None`
    - `assert len(fired) == 8, f"fired {len(fired)} times in eight hours: {hours}"`
    - `assert len(hours) == len(set(hours)), f"it fired twice in one hour: {hours}"`
    - `assert next_fires == {`
    - `assert reminders is not None`
    - `assert settings.odds_refresh_slate_hours in str(job.trigger)`
    - `assert str(reminders.trigger.timezone) != "Europe/London"`
    - `def test_a_round_locking_in_the_repeated_hour_is_reminded_exactly_once() -> None:`
    - `def test_the_late_slate_pass_schedule_is_a_setting_rather_than_a_literal() -> None:`
    - `def test_the_lock_sweep_stays_before_opening_and_settlement() -> None:`
    - `def test_the_reminder_fires_in_every_utc_hour_across_the_fall_back() -> None:`
  - `apps/api/tests/test_two_game_payment_context.py`
    - `assert "Legacy round for 14 Nov: paid." in context.standing`

  Outcome (31 Dec): live as `3d6efb0`, with 308.

- [x] **Batch 307 — Reassign an owner top-up in one step** ✅ 2026-12-30 — specified from
  `04-money-ledger.md`: MN288-04. Today, money the owner tops up for a member books as the
  owner's own, and it has needed three hand repairs so far.

  Work: give the owner one step that moves a top-up to the member as a paired entry.

  Verification:
  - A paired-entry test.
  - Total balances are unchanged.

  Scope boundary: the owner's top-up reassignment. **Opus 5.5 · high, low priority.
  API-carrying: released only after Sat 16 Jan.**

  Owner decision, 29 Dec 2026 (10:37 UTC): go, with its wording and no migration. A moved payment is known by
  its id in the ledger note, and a lock stops a double press.

  Brought forward by the owner on 30 Dec (14:30:09 UTC): "Release today".

  Outcome (30 Dec): live as `e5e7c64`, no migration. A moved payment that is later declined comes off
  the member who holds it now, once. The member gets no notice of a move, and the screen has no undo.

- [x] **Batch 308 — A new league starts with two games** ✅ 2026-12-31 — split from 306; the owner gave it a go on
  29 Dec 2026 (10:37 UTC).

  Work:
  - Every new league gets the two-game format when it is created, switched off until the site admin sets
    its first week. Nothing can start the old format any more.
  - Until then, Home and the league tell its members: "This league hasn't started yet. Its first week
    shows here once the organiser sets it."

  Verification:
  - Creating a league writes the two-game row, and the old format is refused.
  - A league that has not started owes no weekly fee.
  - The test lines that pin the old start go to the owner as an exact list before close-out.

  Scope boundary: league creation and that message. The wording is the owner's. **Opus · high.
  API-carrying: the same `/ship-prod` as 306.**

  The owner approved (31 Dec 2026, 10:23 UTC) replacing exactly these three lines, recorded under Batch 211:
  - `apps/web/e2e/coupon-flow.spec.ts`
    - `await expect(alice.getByText('No coupon this week yet')).toBeVisible();`
    - `await expect(newCard).toContainText('No coupon published yet');`
    - `await expect(newCard.getByText('Between rounds')).toBeVisible();`

  Outcome (31 Dec): live as `3d6efb0`, with 306.

- [x] **Batch 309 — Retire the two old football adapters** ✅ 2026-12-31 — split from 306; the owner approved the work on
  29 Dec 2026 (10:37 UTC), but not yet its removed test lines.

  Work:
  - Remove the FotMob and API-Football adapters. The alerts that football data is in trouble stay, on a
    renamed tracker.
  - The API refuses to start if its provider setting names either one.
  - The setting behind the old slate refresh, which drives nothing after 306, goes too.

  Verification:
  - The alerts still fire, and a start with either name fails with a clear message.
  - The removed test lines, and any change to `apps/api/tests/conftest.py` (protected), go to the owner as
    an exact list before close-out.

  Scope boundary: the two adapters and what only they use. **Opus · high. API-carrying: after 306, and the
  owner confirms the provider setting on Railway first.**

  The owner approved (31 Dec 2026, 10:23 UTC), recorded under Batch 211: `apps/api/tests/conftest.py` follows the tracker's new name; two whole
  test files go with the adapters, `apps/api/tests/test_fotmob.py` (23 tests) and
  `apps/api/tests/test_api_football.py` (26 tests); and these 27 different lines (33 copies), and no other:
  - `apps/api/tests/test_config.py`
    - `assert "football-api-key-long-enough" in values`
  - `apps/api/tests/test_fantasy_european_leagues.py`
    - `assert await provider.league_id_for(CompetitionKey(slug=slug, name=name)) == league_id`
    - `async def test_fotmob_finds_each_top_flight_in_its_own_country() -> None:`
  - `apps/api/tests/test_fotmob_health.py`
    - `assert alert is not None and alert.endpoint == LEAGUES`
    - `assert alert is not None and alert.trouble is FotMobTrouble.blind_cross_check`
    - `assert alert is not None and alert.trouble is FotMobTrouble.blocked`
    - `assert alert is not None and alert.trouble is FotMobTrouble.unreachable`
    - `assert alert.trouble is FotMobTrouble.blind_cross_check`
    - `assert alert.trouble is FotMobTrouble.blocked`
    - `assert alert.trouble is FotMobTrouble.unreachable`
    - `assert checked.ends(FotMobTrouble.blind_cross_check, source=None, endpoint=None) is True`
    - `assert fotmob_health.take_alert() is None`
    - `assert fotmob_health.take_recovery() == _answered(("FotMob", LEAGUES))`
    - `assert fotmob_health.take_recovery() == _answered(checked=True)`
    - `assert fotmob_health.take_recovery() is None`
    - `assert notify.await_args.args[1].trouble is FotMobTrouble.blind_cross_check`
    - `assert notify.await_args.args[1].trouble is FotMobTrouble.blocked`
    - `assert read.ends(FotMobTrouble.blind_cross_check, source=None, endpoint=None) is False`
  - `apps/api/tests/test_odds_api_football.py`
    - `assert (alert.trouble, alert.source) == (FotMobTrouble.blocked, "odds-api.io")`
    - `assert fotmob_health.consecutive_failures == 0`
    - `assert fotmob_health.consecutive_failures == 1`
    - `assert fotmob_health.take_alert() is None`
    - `assert recovery.ends(FotMobTrouble.blocked, source="FotMob", endpoint="/api/data/leagues")`
  - `apps/api/tests/test_scheduler.py`
    - `assert max(hours) < DEFAULT_LOCK_HOUR, "a pass after the lock cannot firm up a card"`
    - `assert not (DEFAULT_LOCK_HOUR - 1 <= hour <= DEFAULT_LOCK_HOUR), (`
    - `def test_the_late_slate_pass_is_clear_of_the_lock_hour() -> None:`
  - `apps/api/tests/test_slate_verification.py`
    - `assert fotmob_health.take_alert() is None`

  Outcome (31 Dec): live as `3d6efb0`. Production's provider setting already read `oddsapi`.
  `FOOTBALL_API_KEY` is still set there and does nothing.

Batches 310 and 311 were added on 2026-12-27, when the project moved to a new Mac. That day the
owner also moved Releases B and C up: 295 and then 296 are each released as soon as they are ready
("I want it as soon as the code is done"), one at a time and never in the Saturday window. The
order is 311, 310, 295, 296.

- [x] **Batch 310 — The release docs work on the new Mac** ✅ 2026-12-27 — found 2026-12-27; the owner said "Yes,
  as its own batch" that day. Without it a release from the new Mac stops at its first Railway
  step, and the documented rollback fails too.

  Work, in `ship-prod.md` and `ship-staging.md` unless named:
  - The Railway commands (7 and 5) call a copy of the tool under Node v20.20.2 that is not there.
    They call the installed one, `/opt/homebrew/bin/railway`.
  - The Vercel deploy and rollback commands put Node v20.20.2 first, and the installed Vercel tool
    asks for Node 22 or later. They put the installed Node v24.24.0 first.
  - `ship-staging.md` switches to Node 22, which is not installed. It uses 24, as `ship-prod.md`
    does.
  - Every other mention of Node v24.21.0 in those two, `batch-verify.md` and `README.md` names
    v24.24.0.

  Verification:
  - The diff changes tool and Node paths only: no flag, id, step or order.
  - Under each edited command's own PATH, `railway whoami`, `vercel whoami` and both `--version`
    checks exit 0. Nothing is deployed and no variable is set.

  Scope boundary: those four docs. `AGENTS.md` names the old Node path too, but it is protected,
  so that line goes to 297. **Docs-only: no `/ship-prod`. Lands before 295's release.**

- [x] **Batch 311 — The pick-correction tests delete what they commit, so `main` is green over
  Christmas** ✅ 2026-12-27 — found by 295's gate on 25 Dec; on 27 Dec the owner said "Yes, and record 295's
  approval". `test_pick_correction.py` must commit, because the API reads through a session of its
  own, and nothing deleted its rows. One helper settles a round dated 2 days before today. From 25
  to 31 Dec that falls in the Christmas football week (Wed 23 Dec – Tue 29 Dec), so the two
  `test_season_calendar` tests that declare 23 Dec and 29 Dec as extra dates are refused
  `EXTRA_WEEK_LOCKED` and every full gate fails. Batch 266 fixed the same fault in the Home tests;
  its sweep ran at 24 Dec, 1 Jan and 6 Jan, and all three miss this one.

  - The module records every profile, league and fixture it makes, and an autouse fixture deletes
    them after each test, taking their rounds, round links and picks with them.

  Tests: test-only. No test, assertion or expectation line changes, and the backend count stays
  2,570. Proof: on 27 Dec the two files run together fail 2 tests before the change and none after.
  Every backend test file was also run on a database of its own: none leaves a settled round dated
  within three weeks of today, so no other file springs this trap later in the window. Scope
  boundary: `test_pick_correction.py`. **API-carrying** by path, though nothing the API runs
  changes: a `/ship-prod` is owed after the push, and 295's release carries it.

- [x] **Batch 313 — The two-game browser stories scan a page that has finished fading in** ✅ 2026-12-28 — found by
  297 on 28 Dec 2026; the owner said "do 313 before 299" that day. `scripts/verify-two-game-web.py`
  cannot pass on the new Mac. The accessibility scan starts about 60 ms after a page change, inside the
  220 ms page fade, and reads half-faded text as low contrast. The script stops at its first story;
  without that stop, 35 of 38 pass.

  Work:
  - In the two specs the script runs, `two-game-fantasy.spec.ts` and `two-game-group.spec.ts`, every
    scan waits for the page's own fade (`page-enter`) to end before it reads a colour.
  - It waits for that fade and nothing else. The gate's journey waits for every animation (`4eb57a4`,
    3 Oct); here a chip or button that fails contrast while its own colour changes, the fault Batch 248
    fixed, must still be caught.

  Verification:
  - The script as committed passes 38 of 38, three runs in a row.
  - With the wait taken out, it fails on contrast again.
  - A planted low-contrast colour still fails, both on a settled page and in a chip's own fade.
  - No test, assertion or expectation is removed, and no test count changes.

  Scope boundary: the scans in those two specs. **Sonnet · high. Test-only: members see no change, and
  no `/ship-prod`. Lands before 299 and 298, which need the 38.**

Batches 316 to 319 were added on 29 Dec 2026, when the owner approved every open decision.

- [x] **Batch 316 — Five wrong lines** ✅ 2026-12-29 — found in 298, 299 and 315; the owner approved the wording and five
  changed test lines on 29 Dec 2026 (10:37 UTC).

  Work:
  - "Legacy" goes from the web. A round's card reads "£1.00 per round · Paid through this round" (the same
    for "… owed through this round") or "No entry fee for this round.", and the link reads "Open this
    round". The sentence above that link is the API's: "This week uses the legacy coupon" becomes "This week
    was one round, not two games" in 306's release, not here.
  - The "Swap a pick" sheet shows a price to 2 decimals, like every other screen.
  - The chip on Home's "This week" card speaks only of that week: "Pick submitted" until the Group locks,
    then "Round in progress". Today it says "Fantasy open" from Saturday noon, meaning next week's.
  - On the Activity screen a settings change reads "{Setting}: {old} → {new}", with "none" for an empty
    value. The payment link, the Monzo link id, competitions and markets read "{Setting} changed", without
    their contents. The two-game switches are titled "Two games switched on", "Two games suspended" and
    "Two games resumed", and a suspension keeps "Reason: {reason}".
  - Above "Correct a settled result": "Every settled pick on the match is re-scored, in every league.
    Members are told if the result was already final."
  - The installed iPhone app's hint, only once the owner says both names are right on the phone.

  Verification:
  - A vitest for each, and no settings change prints "[object Object]".
  - The five approved test lines change to the new words: three in `OwnerCorrections.test.tsx` and one in
    each two-game story. No other test line goes.
  - `scripts/verify-two-game-web.py` passes 38 of 38 before the gate; 390 and 1280 in both themes.

  Scope boundary: those lines. The wording is the owner's, exactly as above. **Sonnet · high. Web-only: its
  close-out push goes to members, and no `/ship-prod`.**

  **Oracle changes approved (owner, 29 Dec 2026, 10:37:44 UTC):** it may replace exactly these five test
  lines, one copy each, and no other. Each holds an old phrase, replaced by the new one in the same place:
  - `apps/web/src/test/OwnerCorrections.test.tsx`: `expect(old.getByText('£1.00 per legacy round · Paid through this round')).toBeVisible();`
  - `apps/web/src/test/OwnerCorrections.test.tsx`: `expect(screen.getByText('£1.00 per legacy round · £2.50 owed through this round')).toBeVisible();`
  - `apps/web/src/test/OwnerCorrections.test.tsx`: `expect(screen.getByText('No legacy entry fee required.')).toBeVisible();`
  - `apps/web/e2e/two-game-fantasy.spec.ts`: `await expect(legacyCard).toContainText("£1.00 per legacy round · Paid through this round");`
  - `apps/web/e2e/two-game-group.spec.ts`: `.getByRole("link", { name: "Open this legacy week", exact: true })`

  Outcome (29 Dec): merged and live on the web on 29 Dec (`01efc7c`, web-only, no `/ship-prod` owed), with the
  wording above to the letter. **The iPhone hint was left out: the owner has not checked the phone** (its line
  stays open above). The card on Home now redraws at every lock and opening on it. A privacy value reads as the
  screen's whole option, because cut at the dash both public ones would read "Public". Gate 13 of 13 (2,638
  backend, 1,883 frontend, 1 journey); the two-game browser stories 38 of 38; exactly the five approved test
  lines replaced.

- [x] **Batch 317 — Three gaps in the gate** ✅ 2026-12-29 — found while checking 298; the owner approved it on
  29 Dec 2026 (10:37 UTC).

  Work:
  - The guard counts a browser story's `await expect(` as a check, so removing one needs the owner's
    approval by exact line, like any other test line.
  - The gate type-checks and lints `apps/web/e2e`. A trial type check found 2 errors.
  - `apps/web/eslint.config.js` joins the protected files.

  Verification, in a throwaway copy:
  - Removing one story check fails the guard, and so does changing a web lint rule.
  - A planted type error and a planted lint fault in a story each fail the gate.

  Scope boundary: the guard and the web's own checks. Protected files approved by name:
  `scripts/assert-quality-guardrails.sh`, `apps/web/package.json` and, only if the build needs them,
  `scripts/ci-local.sh` and `.github/workflows/ci.yml`. **Sonnet · high. After 316. Members see no change,
  and no `/ship-prod`.**

  **Gate maintenance approved (owner, 29 Dec 2026, 10:37:44 UTC):** it may change
  `scripts/assert-quality-guardrails.sh` and `apps/web/package.json`. A trial on 29 Dec showed the build does
  not need the other two, so they are not opened: the gate already runs the web's own lint and type-check
  commands. The same trial found no lint fault in the stories and the 2 type errors above.

  Outcome (29 Dec): merged on 29 Dec (`c0bf988`, no `/ship-prod` owed; members see no change). The guard now
  counts `await expect(`, `await expect.poll(` and an `await expect` alone on its line, so removing or
  changing that line in a browser story or a web unit test needs the owner's approval by exact line; every
  story line that names `expect`, bar the imports, is counted. It protects `apps/web/eslint.config.js` and any
  other `eslint.config.*`. The web's lint and type-check commands read `apps/web/e2e`; the 2 type errors are
  fixed without changing what either story does. **The gate and GitHub run the guard from trusted `main`, so
  it judges batches from the next one on**; 317 was judged by the old one. What it still does not see is in
  the three lines below. Gate 13 of 13 (2,638 backend, 1,883 frontend, 1 journey); the two-game browser
  stories 38 of 38; no test added or removed and no check line changed.

- [ ] **Decide: a test file, or a protected file, can be renamed away unseen** — found in 317, older than it,
  each tried in a throwaway copy. Deleting a whole story file passes the guard, and so does renaming one with a
  check cut from it: nothing in the gate counts the two-game stories (their count is pinned in a script outside
  it). A renamed protected file (tried: `vite.config.ts`) passes too, because the guard is given only the new
  name. A deleted unit test file still fails the gate on its count. Gate maintenance: needs the owner's go.

- [ ] **Decide: checks the guard's one-line reading misses** — found in 317. Changing only a later line of a
  check that runs over several (the expected value, say) passes; 118 story checks do. Removing a check made
  through a helper passes (48 in the stories, among them the accessibility scans, such as
  `await expectNoAxeViolations(…)`), and so does removing a unit check that does not start its line, such as
  `await waitFor(() => expect(…))` (225). Gate maintenance: needs the owner's go.

- [ ] **Decide: one approved line covers every identical copy of it** — found in 317, older than it. An
  approval is matched on file and line, so it lets all copies of that line in that file go. Story checks often
  repeat, so count the copies when asking for an approval. Gate maintenance: needs the owner's go.

- [x] **Batch 318 — Remove the August sign-in name notice** ✅ 2026-12-31 — the owner approved the work on
  29 Dec 2026 (10:37 UTC), but not yet its removed test lines. Everyone it was for has been told.

  Work: remove the one-off notice: its screen, its two API routes and its fixed list.

  Verification: nothing refers to it, and signing in is unchanged. The removed test lines go to the owner as
  an exact list before close-out.

  Scope boundary: the notice. **Sonnet · high. API-carrying: rides with 306's or 309's `/ship-prod`.**

  The owner approved (31 Dec 2026, 10:23 UTC) removing two whole test files: `apps/api/tests/test_rename_notice.py` (18 tests)
  and `apps/web/src/test/RenameNotice.test.tsx` (6 tests).

  Outcome (31 Dec): live as `3d6efb0`.

- [ ] **Batch 319 — Final tables over the summer** — the owner approved it on 29 Dec 2026 (10:37 UTC). The label's
  wording goes to them in May.

  Work: from about mid-June to the new season's first fixtures, Football → Tables shows each league's final
  table, labelled with its date. Without it the screen is nearly empty.

  Verification: tests for a finished season and a running one, and an old table never reads as current (the
  fault Batch 305 fixed).

  Scope boundary: the Tables screen. **Before June. Whether it needs the API is settled at batch-start.**

- [x] **Batch 320 — The installed iPhone app's notification hint** ✅ 2026-12-29 — held back from 298 and 316 for the owner's
  check on the phone; they approved the wording below on 29 Dec 2026 (16:00 UTC).

  Work:
  - In the installed iPhone app, a member who has blocked notifications reads, in Settings: "Go to iPhone
    Settings → Notifications → Coupon and turn on Allow Notifications."
  - An iPhone browser tab, Chrome and other browsers keep today's hints. The app's name does not change.

  Verification:
  - A vitest for each case, and one that the Settings screen shows the installed app's line.
  - No existing test line is removed or changed.
  - `scripts/verify-two-game-web.py` passes 38 of 38 before the gate; 390 and 1280 in both themes.

  Scope boundary: that hint. **Sonnet · high. Web-only: its close-out push goes to members, and no
  `/ship-prod`.**

  Outcome (29 Dec): merged and live on the web on 29 Dec (`c689c0b`, web-only, no `/ship-prod` owed), with the
  wording above to the letter. The installed app is told apart by the app's existing install check. In an
  iPhone browser tab the install screen covers Settings, so a member there does not see the Safari hint at
  all, as before. Gate 13 of 13 (2,638 backend, 1,890 frontend, 1 journey); the two-game browser stories 38
  of 38; no existing test line removed or changed.

- [x] **Batch 321 — A site admin's PIN is not reset from the player list** ✅ 2026-12-30 — the owner, 30 Dec 2026.

  Work:
  - Admin → Players offers no "Reset PIN" on a site admin's row. Members' rows keep it.
  - The API refuses one with "A site admin's PIN can't be reset here." A PIN that is known is changed in
    Settings; a forgotten one is set by `docs/runbooks/site-admin-pin.md`.

  Verification:
  - An API test for each refusal, with nothing changed, and a vitest for the rows.
  - `scripts/verify-two-game-web.py` passes 38 of 38; 390 and 1280 in both themes.

  **Oracle changes approved (owner, 30 Dec 2026, 13:24 UTC):** it may replace exactly these three test lines,
  one copy each, and no other. All are in `apps/api/tests/test_admin_console.py`, in one test, and hold the old rule:
  - `assert reset.status_code == 200, reset.text`
  - `assert (await _reload(target.id)).pin_hash is None`
  - `assert await _live_session_count(target.id) == 0`

  Scope boundary: that button and that refusal. **Opus · high. API and web: released with 300 and 307.**

  Brought forward by the owner on 30 Dec (14:30:09 UTC): "Release today".

  Outcome (30 Dec): live as `e5e7c64`, no migration.

- [x] **Batch 322 — Old payments put right by hand are not offered for a move** ✅ 2026-12-31 — found while releasing 307; the
  owner approved the fix on 30 Dec 2026.

  Work:
  - Payments up to 25 Nov 2026, the day of the last hand correction to a site admin, are neither listed under
    "Top-ups booked to an admin" nor movable. Moving one already put right would count its money twice.
  - Balances, the ledger and every screen's wording stay as they are. No migration.

  Verification:
  - An API test for the list and one for the refusal, at the last second of 25 Nov and the first of 26 Nov.
  - No existing test line is removed or changed.

  Scope boundary: that date. A real top-up from before it is moved by hand, with two adjustments. **API-carrying.**

  Owner decision, 31 Dec 2026 (00:06:31 UTC): "Release it now".

  Outcome (31 Dec): live as `031642d`, no migration. On production's data the list went from 15 payments to 5.

- [ ] **An iPad's installed app may read the browser's line** — found in 320. iPadOS asks for desktop pages by
  default, under a Mac's user agent, so the hint's iPhone and iPad check would miss it and the member would
  read "Open your browser settings and allow notifications for this site.", as before 320. Not checked on an
  iPad. A fix needs the owner's wording, because the approved line says "iPhone Settings".

## Verification

- **Backend:** pytest covers both pick-uniqueness directions, odds scoring,
  combined-odds multiplication, the canned Betfair adapter, locking, and
  settlement. Ruff check/format and strict mypy pass.
- **Database:** `alembic upgrade head` succeeds on clean `pgserver` PostgreSQL;
  the baseline tables exist and no legacy tables exist.
- **Frontend:** Node 24 production build, `tsc --noEmit`, and Vitest pass.
- **Browser end-to-end:** against a production preview, real scratch PostgreSQL,
  and `FakeBetfair`, seed a leaderboard and members; show the Saturday slate;
  submit two members' picks; show a third member blocked from a taken
  selection; lock; settle canned results; verify updated standings and the
  combined coupon; save screenshots.
- **Live Betfair:** the owner alone uses their session to confirm a real Saturday
  slate and prices. This is not an agent action.

## Launch gates

Fresh Supabase, Railway, Vercel, domain naming, real league membership, and any
non-interactive Betfair certificate are separate launch work. The audited,
ordered launch checklist is in `docs/LAUNCH_PLAN.md`.

## Closed batches

- [x] **Batch 1 — Application spine** ✅ 2026-07-25 — PIN auth, profiles,
  notifications, leagues, memberships, join requests, invites, scheduler
  framework, and baseline migration.

- [x] **Batch 2 — Betfair adapter** ✅ 2026-07-25 — live client, shared domain
  mapping, canned implementation, retries, prices, and settlement.

- [x] **Batch 3 — Pick and scoring engine** ✅ 2026-07-26 — gameweeks, fixtures,
  picks, both uniqueness constraints, odds scoring, standings, and combined
  coupon.

- [x] **Batch 4 — Scheduler** ✅ 2026-07-26 — slate refresh, reminders, locking,
  settlement, and shared live-session lifecycle.

- [x] **Batch 5 — Frontend reshape** ✅ 2026-07-26 — weekly pick UI, combined
  coupon, home, standings, and current API binding.

- [x] **Batch 6 — Verify + rebrand pass** ✅ 2026-07-26 — run every verification gate below,
  remove inherited product naming and unused surfaces, replace inherited
  documentation and assets, and delete the temporary handoff document.

- [x] **Batch 7 — Odds provider replacement** ✅ 2026-08-04 — replace the Betfair Exchange
  with `odds-api.io` priced by Bet365, for full UK coverage including the
  Scottish lower divisions the Exchange does not price. Extract a
  provider-neutral port, derive settlement from scores rather than Exchange
  runner status, cache odds against the request-path rate limit, and migrate
  the provider-named columns. Scope and evidence:
  `docs/adr/0002-replace-betfair-exchange-with-odds-api-io.md`.

Batches 8 onward come from the owner's 2026-08-05 feedback pass. Three of those
points are already satisfied and need no batch: joining by invite code, changing
a pick until lock, and showing combined plus per-leg odds on the coupon.

The bracketed model on each row is a recommendation sized to that batch's blast
radius, not a rule — `/next-batch-prompt` still leaves the choice to the user.

- [x] **Batch 8 — League-aware coupon** ✅ 2026-08-05 *(Sonnet)* — bind the coupon,
  combined-acca, and home pages to the active league rather than the hardcoded
  `DEFAULT_LEAGUE_SLUG` in `apps/web/src/lib/api.ts`. Small, but every
  per-league feature below is wrong without it, so it goes first.

- [x] **Batch 9 — Coupon presentation** ✅ 2026-08-06 *(Sonnet)* — group the slate by
  competition then kick-off with each competition collapsible; a per-user
  decimal/fractional odds preference; the full member roster for a gameweek
  showing each member's pick and who has yet to pick; and a fixture-level
  "already picked" marker alongside the existing per-selection one. Backend is
  one endpoint exposing `members_missing_picks` and a profile preference column;
  the rest is `CouponPickPage`, `PickCard`, and `formatOdds`. Fractional odds
  are display only — prices stay `Numeric(6, 2)` and scoring stays
  `round(odds × 10)`.

- [x] **Batch 10 — One pick per fixture** ✅ 2026-08-06 *(Opus)* — replace
  `uq_picks_league_gameweek_selection` with a `(league, gameweek, fixture)` key
  so claiming any market on a game takes the whole game, behind a per-league
  setting that keeps the selection-level rule available. Supersedes the "a
  selection can be held by only one member" bullet in the product contract.
  Migration plus the pre-check in `routers/picks.py`. Note this shrinks the pick
  pool roughly fivefold, which matters against a 15-member roster.

- [x] **Batch 11 — Daily slate pre-fetch** ✅ 2026-08-06 *(Opus)* — split fixture discovery
  from pricing. A daily job walks the coming week's fixtures into `fixtures`;
  odds stay on demand behind a cache that tightens as lock approaches, because a
  price is frozen the moment a member picks and someone picking on Tuesday still
  needs a live one. Foundation for Batches 15 and 16, which cannot afford their
  request budget without it. Must stay inside 100 requests/hour and 500/day.

- [x] **Batch 12 — Gameweek history** ✅ 2026-08-06 *(Sonnet)* — a gameweek list endpoint and
  a `gameweek_id` parameter on the slate and coupon reads, replacing the
  hardcoded `latest_gameweek` in `routers/coupon.py` and `routers/gameweek.py`,
  plus navigation so past scores and every member's picks are browsable the way
  a fantasy-football season is. The rows are all retained; nothing needs
  backfilling.

- [x] **Batch 13 — Profile** ✅ 2026-08-06 *(Sonnet)* — port `PlayerProfilePage` from
  `~/wc_2026_predictor/apps/web/src/pages/`, add a settled-pick history
  endpoint, and surface win rate from the `picks_played` / `picks_won` figures
  `standings()` already computes. Decide career-wide versus per-league framing:
  picks are league-scoped, so a member in three leagues has three records.

- [x] **Batch 14 — Per-league gameweeks** ✅ 2026-08-06 *(Opus)* — the architectural change
  the configuration work depends on. `gameweeks` is global and unique on
  `saturday_date`, so two leagues cannot play different fixtures. Split it into
  a shared fixture pool and a per-league gameweek selecting from that pool, and
  lift the hardcoded window — `KICKOFF_HOUR`, `is_saturday_kickoff`,
  `_SATURDAY`, `_LOCK_HOUR` / `_LOCK_MINUTE`, `upcoming_saturday` — into
  per-league configuration. Supersedes the "one global gameweek" bullet in the
  product contract.

- [x] **Batch 15 — League admin configuration** ✅ 2026-08-06 *(Opus)* — admin surfaces on
  Batch 14: fixture window (the 15:00 Saturday slate, or an arbitrary range such
  as Friday 19:00 to Monday 22:00), competition selection both individually and
  by group ("all UK leagues"), the offered market set, and ad-hoc gameweeks for
  rounds like Boxing Day — all settable at league creation and editable
  afterwards, gated by `LeagueAdminDep`. Competition scope is bounded by the
  provider's rate limit rather than by preference: the slate costs one `/events`
  request per competition, so "every league the API carries" is 728 requests
  against a 100/hour budget and is not affordable on the free plan. Markets are
  a PostgreSQL enum, so widening the set is a migration, not configuration
  alone.

- [x] **Batch 16 — Football data** ✅ 2026-08-06 *(Opus)* — real league tables, previous
  results, and recent form, both as their own section and inline on the pick
  screen. Needs a second provider, because odds-api.io publishes no standings;
  `teams` / `matches` / `standings` tables; ingestion on the Batch 11 schedule;
  a season backfill; and a name-reconciliation layer between the two providers'
  team spellings, since `fixtures.home` / `away` are free text and there is no
  `Team` table. Our own fixtures cannot supply a table: the slate has only ever
  stored Saturday 15:00 UK kick-offs, so Sunday, Monday, and midweek games were
  never fetched. Scores are not persisted at all today — `settle_gameweek`
  consumes the result and writes only pick status and points. The largest batch
  on this list.

- [x] **Batch 17 — Betslip export spike** ✅ 2026-08-06 *(Opus)* — timeboxed investigation
  into pushing a completed coupon to a bookmaker account, Bet365 first, ending
  in an ADR rather than a feature. Bet365 publishes no betslip API; the likely
  finding is a shareable betslip link for books that support one. Independent of
  every batch above, and to be weighed against the "never places a wager"
  contract bullet.

Batches 18 onward come from the owner's 2026-08-06 feedback pass, reconciled
against the code before being written up. Two of the five reported points were
not what they looked like: the competition picker is built and reachable but
starved of data (Batch 21), and the missing league label is the *mini-league*
name, not the football competition — the owner confirmed the reading, and the
competition is already on every leg's fixture row. Batch 18 is not from the
feedback pass; it is a live production defect found while reconciling it.

- [x] **Batch 18 — Production static assets** ✅ 2026-08-06 *(Sonnet)* — the `vercel.json` rewrite
  sends everything that is not `assets/`, `icons/`, `favicon`, `robots.txt`,
  `manifest.webmanifest`, `workbox-` or `sw.js` to `index.html`, but the app's
  static files do not match that list. The four self-hosted `fonts/*.woff2`, all
  five `icon-*.png`, `apple-touch-icon.png` and `coupon-icon.svg` live at the
  document root, so production serves HTML for every font and every PWA icon —
  the app falls back to system fonts and the installed-app icon is broken.
  `icons/` is excluded and no such directory exists. All eleven are in the built
  precache manifest (verified in `dist/sw.js` after `vite build`), so the service
  worker stores the HTML too and the fault survives into the installed app rather
  than being a first-load miss. Broken in production now, which is why it goes
  ahead of the feedback items; the fix is the rewrite's negative lookahead, and
  the gate is that each of the eleven returns its own content type.

- [x] **Batch 19 — Coupon page crash** ✅ 2026-08-06 *(Opus)* — the owner reports the coupon page
  rendering `ErrorBoundary`'s "Something went wrong". Diagnosis is the batch:
  reconciliation cleared the whole render path — `CouponPickPage`,
  `CouponCombinedPage`, `CouponSubNav`, `GameweekNav`, `MemberRoster`,
  `PickCard`, `FormLine`, `CombinedAccaView`, `lib/coupon.ts`,
  `useGameweekHistory` — and the API models behind it, where the fields the
  frontend dereferences without a guard are all non-nullable (`CouponLeg.odds`,
  `Coupon.combined_odds`, `Standing.form`). Typecheck, 217 Vitest and a
  production build all pass, so the throw is not in the source and this cannot be
  specified as a code change yet. Start by capturing the console — the boundary
  already logs `render failed` with the component stack — plus the failing URL
  (`/predictions` or `/predictions/coupon`) and whether a hard reload clears it.
  Leading hypothesis is a stale lazy chunk after a redeploy: every route is
  `lazy()`, the service worker calls `skipWaiting()`, `clientsClaim()` and
  `cleanupOutdatedCaches()`, so a tab held open across a deploy requests a
  deleted chunk and the rejected `import()` surfaces at exactly that boundary. If
  that is confirmed the fix is chunk-error recovery, not coupon code, and it
  protects every route rather than this one. If the console says otherwise, the
  console wins. Timeboxed like Batch 17: if it cannot be reproduced, the
  deliverable is an ADR and a reload path, not a speculative patch.

- [x] **Batch 20 — League identity, profile and invite wayfinding** ✅ 2026-08-06 *(Sonnet)* — three
  reported gaps, all of them surfaces that exist but cannot be reached or read.
  The home page never names the league it is showing: `DashboardPage` binds every
  query to `LeagueContext`'s `activeSlug` — last-viewed, else the member's first —
  so a member in several leagues cannot tell whose coupon, pick and standings
  they are looking at, and `LeagueSwitchStrip` only ever renders on
  `LeaderboardPage`. The name is already in context beside the slug; decide
  whether it labels the combined-coupon card alone or the page header, which
  covers all three cards. There is no route to one's own profile: `PlayerProfilePage`
  is league-scoped at `/leagues/:slug/players/:playerId` and reachable only by
  tapping someone else on the leaderboard, the `TopBar` avatar menu holds only
  Settings and Log out, and the mobile More sheet holds the same two — a
  self-profile entry needs a slug, and `activeSlug` is the one to use. And
  `LeagueAdminInvitesPage` and `LeagueJoinRequestsPage` are both fully built,
  routed, and linked from nowhere in the app; both want buttons in
  `LeagueActionsMenu` behind its existing `isAdmin` guard. Frontend only, no API
  change. While here: `SettingsPage` links to `/about`, which has no route and no
  page, so the catch-all bounces it to home.

- [x] **Batch 21 — Competition catalogue from the provider** ✅ 2026-08-06 *(Opus)* — Batch 15 shipped
  per-competition selection and it works, but the picker is empty for most
  leagues, so "all UK leagues" is the only usable choice. The cause is the
  catalogue, not the UI: `GET /{slug}/competitions` builds `available` from
  `SELECT DISTINCT competition_id, competition FROM fixtures`, which is only what
  discovery has already pooled, so a league whose slate has never run has nothing
  to tick and gets the "appears once the first slate has been fetched" message.
  Source it from the provider instead. This does not run into Batch 15's rate
  limit, which is about the *slate* costing one `/events` per competition: the
  catalogue is `_all_leagues()`, a single `/leagues?sport=football` call already
  cached per client, and `_is_uk()` already narrows it to the four home nations —
  roughly thirty competitions. The cost is the port. `OddsProvider` exposes no
  competition listing, and adding one as an `@abstractmethod` touches every
  implementation — `OddsApiProvider`, `BetfairAdapter`, the `CachingOddsProvider`
  decorator, which must delegate, and the stubs in `test_odds_session.py` and
  `test_odds_cache.py`. A non-abstract default returning `[]` confines the change
  to `OddsApiProvider` at the cost of a silently empty picker on any other
  provider; pick one deliberately. Keep unioning the stored selection in, so a
  competition that has dropped out of the provider's list still shows as ticked,
  and keep the endpoint free of an upstream request on the common path.

Batches 22 onward come from the owner's 2026-08-15 feedback pass, reconciled
against the code before being written up. One of those points needs no batch:
the pick screen and the combined coupon stay separate surfaces, because they
answer different questions at different moments and merging them would put a
hundred-fixture slate above the thing you read after lock.

A second point was written up as needing none, and that was wrong. Each club's
position and form beside a fixture is already built and shipped by Batch 16, and
both surfaces render blank only for want of ingested data — which read as an
owner action rather than work. Sealing `FOOTBALL_API_KEY` on 2026-08-15
disproved it: the key is valid and the ingestion still writes nothing, because
it cannot complete against a per-minute ceiling nobody had recorded. That is
Batch 28, and the congestion question this paragraph used to defer cannot be
answered until it lands, because until then there is no data to look at.

- [x] **Batch 22 — Wayfinding and layout** ✅ 2026-08-15 *(Sonnet)* — four reported gaps, all
  frontend-only with no API change. `FootballPage` is reachable only from
  `CouponSubNav`, so a member who never opens the coupon never learns it exists;
  `TabBar` has room for it in `PRIMARY` or in the More sheet. `PageHeader` wraps
  its `action` slot in `shrink-0`, so `LeagueActionsMenu`'s own `flex-wrap` never
  engages and six buttons run off the side of a phone — the wrapper is the fix,
  not the menu. The Members button is shown to every member but points at
  `/leagues/{slug}/admin/members`, whose only non-list content is promote, demote
  and remove, all admin-gated: put it behind `isAdmin` and let the leaderboard be
  the member list, since it already is one. And `CouponLeg` and `SettledPick`
  both already carry `competition`, which neither `CombinedAccaView` nor
  `PlayerProfilePage`'s `HistoryRow` renders.

- [x] **Batch 23 — Slate ordering and collapse** ✅ 2026-08-15 *(Sonnet)* — the slate opens
  every competition expanded and orders them by earliest kick-off
  (`groupByCompetition` in `CouponPickPage`), so a hundred-fixture card means
  scrolling past whatever happens to lock first to reach the Premier League.
  Collapse every group by default and order by the league pyramid: England's top
  four tiers, then Scotland's top four, then each nation's remaining league
  tiers highest to lowest, then everything else. Order on
  `fixtures.competition_id` — the provider's slug — and not on the display name,
  which carries sponsors and has already changed under this codebase once; the
  slug is on the model and needs adding to `FixtureSlate`.

  Cups have no tier, so the pyramid cannot place them, and neither can it place
  a competition the table does not name. Both fall to a second sort: **most
  fixtures on this slate first**. A thirty-two-tie cup round outranks a
  four-tie one, which is the order a member scanning the card wants, and it
  needs no catalogue — the count is already in hand from the grouping. It also
  means an unrecognised competition degrades into a sensible position rather
  than blocking, so the provider's roughly thirty UK competitions never have to
  be enumerated up front.
  While in `routers/gameweek.py`: `GameweekMember` is the one pick-bearing
  response with no `competition` field, which is why `MemberRoster` can show
  another member's selection without saying which league it came from.

- [x] **Batch 24 — Share the coupon as text** ✅ 2026-08-16 *(Sonnet)* — the one thing ADR 0004
  left standing when it rejected betslip export. Render the combined coupon's
  legs, selections, prices and combined odds as plain text a member can copy into
  a group chat and type into whatever book they use, then share that book's own
  link back themselves. No bookmaker integration and no outbound bet link, so
  none of the gambling-advertising and age-gating obligations that decided the
  ADR are incurred. Frontend only: `CombinedAccaView` already holds every field
  and `GET /leagues/{slug}/coupon` needs no export-shaped addition. The ADR's
  second wall still applies to the text itself — `odds_at_pick` is frozen, so the
  combined figure is historical and the copy must say so rather than implying the
  acca prices at that number today.

- [x] **Batch 25 — Gameweek results** ✅ 2026-08-16 *(Sonnet)* — a settled week is reachable
  today only by stepping back through `GameweekNav` one round at a time, and only
  once two rounds exist, which is not how anyone looks up what happened last
  week. Add a results view to the coupon tab listing every settled gameweek with
  its winner, points and combined-coupon outcome, each row opening that week's
  coupon; the reads are already parameterised by `gameweek_id` from Batch 12, so
  this is mostly presentation over endpoints that exist. Reach it from the
  profile as well — `PlayerProfilePage` lists a member's settled picks but never
  says how the week went around them. Previous *football* results are explicitly
  not this: they stay in the Football tab where Batch 16 put them.

- [x] **Batch 26 — Multi-league home and profile** ✅ 2026-08-16 *(Opus)* — the home page and
  the profile each answer for one league at a time, which is wrong for a member
  in several: `DashboardPage` renders one pick, one coupon peek and one standings
  card for `activeSlug`, and `TabBar`'s My profile silently binds to the same
  slug. Port the shape from `~/wc_2026_predictor`'s
  `GET /api/v1/me/cross-league-summary` in `routers/me.py` — `avg_rank`,
  `total_points`, and a `per_league` breakdown of slug, name, rank and member
  count, in fixed queries rather than one per league. One adaptation: wc2026
  reads rank from a `LeaderboardSnapshot` table this codebase does not have, so
  rank comes from `scoring.standings()` per league instead. Home becomes a card
  per league carrying that league's pick and standing, one tap to that week's
  coupon.

  For the profile, split the question by figure rather than answering it once.
  Batch 13 rejected career-wide framing wholesale, and that was too broad:
  **points and win rate aggregate cleanly** — every league scores
  `round(odds × 10)` off the same scale, so a season total across three leagues
  is a real number — while **rank does not**, because first of three and first
  of fifteen are not the same achievement. wc2026 already solved exactly this
  and the guard is worth porting with the endpoint: `_MIN_MEMBERS_FOR_AVG = 3`
  excludes leagues too small to rank against from the average, so a two-person
  league cannot flatter it.

  So: `TabBar`'s My profile stops binding to `activeSlug` and goes to a new
  career-scoped route carrying the aggregate header and a per-league breakdown
  that links into each league's own profile. The existing
  `/leagues/:slug/players/:playerId` stays exactly as it is and stays reachable
  from that league's leaderboard, because clicking a name in a table should show
  that member's record *in that table*. Settled-pick history stays league-scoped
  too — a pick's meaning is partly who else could have taken it, which is a
  league-local fact.

- [x] **Batch 27 — Configurable pick-open time** ✅ 2026-08-16 *(Opus)* — let a league admin
  choose when picks open for a round. No such concept exists: a gameweek is
  created `open` and only `locks_at_utc` is stored, so picks become claimable
  whenever `run_refresh_slate` next runs (09:00 and 13:00 daily), which is
  neither announced nor the same each week. Beware the naming collision —
  `SlateWindow.opens_at` in `services/odds_provider.py` is when the *fixture
  window* opens (Saturday 15:00, the thing locking is measured back from), not
  when picks open; this is a third instant and needs its own name. Add it to
  `gameweeks` derived from a per-league offset stored beside
  `lock_offset_minutes`, gate `POST /leagues/{slug}/picks` on it, and put the
  control in `LeagueSettingsPage` behind `LeagueAdminDep` with the rest of the
  Batch 15 window settings. `GameweekStatus` needs a state for a round that
  exists but has not opened — `open` currently means both. Discovery and pricing
  must stay on their existing schedule: this gates when members may *claim*, not
  when fixtures are fetched, and coupling the two would put Batch 11's request
  budget under a configuration knob.

- [x] **Batch 28 — Football ingestion rate limiting** ✅ 2026-08-15 *(Sonnet)* — **run this
  first, ahead of Batch 22.** The football provider is configured and its key is
  valid, and the ingestion still writes nothing: `sync-football` run against
  production on 2026-08-15 returned
  `carried=0 competitions=0 matches=0 table_rows=0`. API-Football's free plan
  enforces **10 requests per minute** as well as the 100 per day that ADR 0003
  is built around, and `sync_football_data` fires its two-requests-per-competition
  loop with no pacing, so the minute allowance is gone in seconds. The failure is
  hard rather than transient because of how the limit arrives: api-football
  reports it as **HTTP 200 carrying an `errors` object**, so the 429-and-5xx
  backoff in `_request` never engages, and `_raise_for_errors` sorts `rateLimit`
  into the unretried `FootballDataAPIError` branch beside genuine faults — the
  same function already special-cases the daily-quota key, so the shape of the
  fix is established. Add `rateLimit` to the transient set so it backs off, and
  pace the sweep below ten a minute: at two requests per competition that is
  roughly a twelve-second gap, putting a thirty-competition sweep near six
  minutes, which is fine for a 06:30 job and is precisely why the sweep belongs
  on the scheduler rather than in an interactive run. Correct ADR 0003 while
  here — it records only the daily ceiling, and recording one of two limits is
  what produced this. Until this lands, the Football tab and the pick card's
  position-and-form strip are both dark, so Batch 22's football wayfinding and
  the deferred congestion judgement have nothing to act on.

- [x] **Batch 29 — League identity on the coupon tab** ✅ 2026-08-17 *(Sonnet)* — the Coupon tab
  answers for one league and never says which. All four surfaces —
  `CouponPickPage`, `CouponCombinedPage`, `ResultsPage`, `FootballPage` — route
  without a slug (`/predictions/*` in `App.tsx`) and bind to `LeagueContext`'s
  `activeSlug`, while their `PageHeader`s read "This week's coupon", "Combined
  coupon", "Results" and "Football", and `TopBar` carries only the brand and the
  member's name. A member in three leagues cannot tell whose slate they are
  picking from, and a mis-bound tab is indistinguishable from a correct one — the
  lock countdown, the member roster and the taken-selection markers all describe
  a league the page never names. This is the Batch 20 complaint again: that batch
  fixed it for home and left the coupon alone, and Batch 26 then rebuilt home
  around a card per league without touching these four.

  Two further faults let the binding drift. `LeagueSwitchStrip` renders only on
  `LeaderboardPage`, so the tab has no switcher; and `selectLeague` is called from
  exactly one place — `DashboardPage`'s `openCoupon` — so tapping the Coupon tab
  directly lands on whatever was bound last. Worse, the strip writes the recency
  store but never calls `selectLeague`, and `activeSlug` prefers the in-memory
  `selectedSlug` over that store, so opening league B's coupon from home, browsing
  league A's leaderboard, then tapping Coupon returns to B without saying so. The
  store is only consulted again on a cold start.

  Name the league in the header of all four surfaces (the name is already in
  `LeagueContext` beside the slug), render `LeagueSwitchStrip` above
  `CouponSubNav`, and have the strip bind through `selectLeague` rather than
  writing recency alone — which fixes the leaderboard case as well. Frontend only,
  no API change and no route change: explicit slug routes are Batch 30 and this
  batch should not pre-empt them.

  While here, close the fallback that hides behind all of this. `activeSlug`
  returns the hardcoded `DEFAULT_LEAGUE_SLUG` (`'the-coupon'`) whenever `leagues`
  is loading or empty, and none of the four queries carries an `enabled` guard, so
  every cold load fires at that slug before the member's leagues arrive — Batch 8
  took the constant out of the pages and it survived in the context. For a member
  of that league it self-heals invisibly; for anyone else it is a wasted request
  and a refused one. A member in *no* league gets it permanently, and reads the
  403 as "No coupon this week yet" — home answers the same case correctly with
  "You're not in a league yet". Gate the queries on a resolved slug and give the
  no-league case its own empty state.

- [x] **Batch 30 — Slug-addressed coupon routes** ✅ 2026-08-17 *(Opus)* — making the bound league
  visible (Batch 29) does not make it addressable. `/predictions`,
  `/predictions/coupon`, `/predictions/results` and `/predictions/football` carry
  no slug, so which league they show is a fact about the client's memory rather
  than the URL: none of the four can be linked to, shared, bookmarked or reopened
  at a known league, and two browser tabs cannot hold two leagues at once.

  The cost is already being paid in push. `send_pick_reminders` names the league
  in the body — "You haven't made your pick in {league_name} yet" — and carries
  `league_id` in `data`, but sends no `url`, so `sw.ts`'s `notificationclick`
  falls back to `/`. There is no URL it could send instead, because no address in
  the app names a league's coupon. A reminder about league B therefore drops the
  member on home, which since Batch 26 is a list of every league they play, and
  they have to find B and tap in.

  It also quietly breaks a promise Batch 12 made. `useGameweekHistory` puts the
  selected round in the query string precisely "so a past week can be linked,
  reloaded, and reached with the browser's back button" — but a gameweek id is
  league-scoped and the URL holding it is not, so `/predictions/coupon?gw=<uuid>`
  resolves correctly only for a reader whose bound league is the one the link came
  from. For anyone else `GameweekNav` finds no matching row and falls back to the
  newest, so the link silently lands on a different league's different week rather
  than failing. Nothing shipped emits such a link today — Batch 24's share is
  clipboard text, not a URL, and `ResultsPage`'s row tap is internal — so this is
  latent rather than live, and it stays latent only while the coupon has no
  shareable address. Adding the slug is what makes the hook's own docstring true.

  Move the four surfaces under `/leagues/:slug/predictions/*`, redirecting the old
  paths through `activeSlug` so existing links keep working — `ResultsPage`'s row
  tap to `/predictions/coupon?gw=`, `PlayerProfilePage`'s link to
  `/predictions/results`, and the Playwright specs that `goto('/predictions')`.
  `CouponSubNav`'s items become slug-relative, and `TabBar` / `TopBar` — whose
  Coupon and Football entries are flat strings matched by prefix — need the active
  slug to build both their targets and their active-state prefixes. `activeSlug`
  survives as the default for a slug-less entry rather than as the source of
  truth, and `selectLeague` follows the route rather than the reverse. Then give
  the reminder a `url` pointing at that league's pick screen, and while there stop
  its body hardcoding "picks lock 14:30": lock time has been per-league since
  Batch 14 and admin-configurable since Batch 15, so a league playing Friday to
  Monday is currently told the wrong deadline.

  Explicitly not this: one screen stacking every league's open round. It reads as
  the natural multi-league answer and is not — rounds differ by slate window,
  deadline, offered markets and pick scope, so the countdown, roster and
  competition groups below the header would have no single league to belong to.
  Home's card-per-league already answers "what do I owe this week, everywhere";
  the coupon tab answers "play this league's round", and that question is singular
  by construction.

- [x] **Batch 31 — Settlement cost per league** ✅ 2026-08-17 *(Opus)* — settlement is the one path
  whose provider bill still multiplies by league count. `OddsAPI.settle` walks
  `for event_id in dict.fromkeys(event_ids)` issuing one `/events/{id}` per
  fixture, and `run_settle_gameweeks` calls it once per settleable round, so the
  de-duplication is *within* a league and never *across* them. Two leagues playing
  the default Saturday and holding any of the same fixtures each pay for those
  fixtures separately, against a plan allowing **100 requests/hour and 500/day**.
  At the 15-member roster the launch is sized for that is up to 15 distinct
  fixtures a league, so five leagues on one window approach 75 requests in a single
  run — most of them duplicates — and roughly seven exhaust the hourly budget
  outright. The Sunday and Monday retries then meet the same wall, and the visible
  symptom is not an error but picks staying `pending`: the week never finishes.

  `discover_fixtures` already solved this exact shape — leagues grouped by window
  so "the cost is the number of *distinct* windows, not the number of leagues" —
  and settlement never got the treatment because there was one league when it was
  written. Do the same here, in two steps of increasing ambition. First, dedupe
  event ids across every settleable round in a run and settle each fixture once,
  fanning the results back out per league; this is a pure win, needs no provider
  question answered, and alone removes the overlap. Second, and only if the
  provider supports it, replace the per-id walk with a windowed read: `OAEvent`
  carries `scores`, and `_league_events` already validates the `/events` list into
  that model, so a whole Saturday could cost one request per window rather than one
  per fixture — the way `_event_odds` already batches pricing through
  `/odds/multi`. That second step is a **hypothesis, not a finding**: the settle
  docstring's "`/events/{id}`, not the odds endpoints" was established against
  `/odds` and `/odds/multi`, and whether the *list* response carries scores for
  finished fixtures is unverified. Confirming it needs a live call, and live
  odds-api probes are owner-run — there is no key in the working tree — so treat a
  negative answer as fine and ship the first step regardless.

  This is gated on league count rather than the calendar: it is latent while
  production runs the leagues it has today, and it is invisible right up to the
  point the quota goes. Land it before the roster of leagues grows, not after.
  Independent of Batches 29 and 30 — no shared files, any order. Explicitly not in
  scope: the request path and discovery, both already shared across leagues
  (`odds_cache` is keyed per event, discovery groups by window), and pick
  semantics, which are per-league and correct.

- [x] **Batch 32 — Per-league notification preferences** ✅ 2026-08-18 *(Sonnet)* — a member's only
  control over reminders is all-or-nothing, and the volume it governs grows with
  every league they join. `NotificationPreferences` is keyed on `user_id` alone —
  `global_mute` plus quiet hours — and `send_notification` gates on
  `prefs.global_mute or _is_quiet(...)` with no league dimension anywhere in the
  path. `send_pick_reminders` nudges once per league by design, so a member in
  five leagues takes five pushes every Saturday morning and the one switch that
  reduces that also silences the league they care about. The more leagues someone
  joins, the more likely they turn off the reminder that was working.

  Put the flag on `league_memberships` rather than in a new table: that row is
  already exactly the `(player, league)` tuple, already carries per-membership
  state in `role` and `display_name_override`, and dies with the membership, so a
  member who leaves and rejoins does not inherit a stale mute. Migration `013`.
  Then filter in `members_missing_picks`, which already joins memberships and
  already carries `league_id` and `league_name` per row — a muted league is never
  targeted, rather than targeted and suppressed, which also keeps
  `send_pick_reminders`' return count honest about who was actually nudged.
  `global_mute` and quiet hours stay exactly as they are, layered on top: the
  per-league flag decides whether a reminder is *wanted*, the user-level gate
  decides whether *now* is a good time to deliver it.

  Surface it in `SettingsPage`'s existing notifications card as a per-league list
  under the global toggle — it is a notification preference and that is where a
  member goes to manage those. `LeagueSettingsPage` is the wrong home: it sits
  behind `LeagueAdminDep`, and this is a preference every member needs, not an
  admin one. Extend `GET`/`PATCH /api/v1/notifications/preferences` rather than
  adding a per-league endpoint, so the settings screen keeps making one read.

- [x] **Batch 33 — Football ingestion shape tolerance** ✅ 2026-08-17 *(Opus)* — Batch 28 shipped
  and the Football tab is still dark. The 06:30 sweep on 2026-08-17 failed 21
  times, once per competition, every one of them identically:
  `1 validation error for AFCatalogueEntry / country.code / Input should be a
  valid string [input_value=None]`. No `/standings` or `/fixtures` request was
  ever issued, so nothing downstream of the catalogue has yet run against the
  live API even once.

  API-Football returns `"code": null` for the countryless competitions — World,
  Europe — and `AFCountry.code` is `str = ""`. A default covers a key the
  provider *omits*; a key present as `null` is a different shape and pydantic
  rejects it however good the default is. That distinction is the whole defect,
  and ADR 0003 named the risk without being able to test for it: the adapter was
  written against documented shapes and the live probe is the owner's.

  Two details turned one bad row into total failure rather than one missing
  division. `_all_leagues` parsed the catalogue in a single list comprehension,
  so one entry's exception discarded every entry — including all thirty British
  divisions, none of which has a null country code. And the raise happened
  *before* `self._catalogue` was assigned, so the memo never filled and each
  competition re-fetched `/leagues`: 21 of the day's 100 requests spent, no rows
  written, and the per-run pacing Batch 28 added never reached the point where
  it mattered. Batch 28's diagnosis was correct and its fix is sound; it simply
  was not the only thing wrong, and its closing claim that the tab is dark
  "until this lands" outlived the landing.

  Fix the shape at the model boundary rather than the field: a base model whose
  before-validator drops nulls, so a key present as `null` reads as absent for
  every raw payload model. Per-field patching would leave the same trap on every
  other `str = ""` this provider fills, and one of those is already load-bearing
  — standings carry `"form": null` until a team has played, so an unpatched
  August would have emptied every table and then quietly filled itself in
  September, which is the hardest kind of gap to attribute. Make the catalogue
  parse drop an unreadable entry and memoise the survivors; per-competition
  parses need no such tolerance, because `sync_football_data` already isolates a
  failure to its own competition.

  What this cannot settle is coverage. Whether the free plan carries the lower
  British divisions for season 2026 has never been observed — only the catalogue
  request has ever succeeded — and the corrected run answers it in the log:
  `api-football catalogue loaded leagues=N dropped=M`, then one
  `api-football competition unmatched` line per division that fails to resolve.
  Read those before treating the tab as fixed. Ingestion is also invisible in
  the scheduler runbook, whose one-off list predates both football jobs;
  `sync-football` and `football-backfill` belong there with the cost of running
  them, since a run is how the tab fills the same day rather than at 06:30.

  Per the multi-league contract, the ingestion path was audited and is already
  correct: `league_competitions` scopes the read path per league, and
  `pooled_competitions` pools the *union* of competitions across leagues, so
  provider cost scales with distinct competitions rather than league count —
  the shape Batch 31 wants for settlement. Nothing here is Saturday-bound
  either; the sweep is a daily lookback window. One ceiling is worth recording
  rather than fixing: at one catalogue request plus two per competition, the
  100/day allowance caps a day at about 49 distinct competitions, and
  `FOOTBALL_COMPETITIONS_PER_RUN` defaults to 30. Once the pooled union outgrows
  the cap the rotation keeps every competition fed but no table is fresher than
  ⌈union ÷ cap⌉ days, so the symptom of too many leagues is staleness, not
  absence — and staleness reads as correctness.

  Implemented and gated locally (`scripts/ci-local.sh` PASS, 11 checks) but
  unshipped; the tab stays dark until `/ship-prod` carries it and a
  `sync-football` run follows.

- [x] **Batch 34 — Switching league without leaving the coupon** ✅ 2026-08-19 *(Opus)* — a member in two
  leagues cannot change which league's coupon they are looking at.
  `LeagueSwitchStrip` hardcodes every entry to that league's
  `/leagues/{slug}/leaderboard`, and all four coupon surfaces mount it, so tapping
  the other league on the pick screen lands on that league's standings instead. Rendering `CouponCombinedPage` with two leagues and reading
  the href back returns `/leagues/friends-league/leaderboard` from
  `/leagues/the-coupon/predictions/coupon`. The way back is the Coupon tab, which
  has by then silently re-aimed — so the recovery is two taps through a screen the
  member did not ask for, and the switcher is indistinguishable from a broken one.

  Batches 29 and 30 were both aimed here and neither could have caught it. Batch
  29 mounted the strip on the coupon surfaces to give the tab a switcher, but the
  component was written for `LeaderboardPage` and its destination came with it —
  its own copy still reads "Jump between tables". Batch 30 then made the coupon
  addressable, which is the thing that makes the correct destination expressible
  at all, and did not revisit the strip. The tests are why it survived twice:
  `CouponPickPage.test.tsx` and `CouponCombinedPage.test.tsx` both assert only
  `findByTestId('league-switch-strip')`, presence and never destination.

  One rule, in the strip rather than at the call sites: a league switch keeps you
  on the surface you are on. Export `predictionsSection` from `lib/leagues.ts`,
  have the strip derive each href from `useLocation()` — a coupon surface yields
  `predictionsPath(slug, section)`, anything else keeps the leaderboard as the
  league's front door — and fix the copy. Deriving it once means every surface
  added under `/leagues/:slug/*` later is right without touching this file again.

  **Drop the query string on the switch.** A gameweek id is league-scoped and
  `resolve_gameweek` 404s on a foreign one, so carrying `?gw=` across a switch
  lands on "No coupon this week yet" — a worse failure than the bug being fixed,
  and the one an implementer reaching for `useLocation().search` will ship.
  `GameweekNav` already falls back to the newest round for the *label*; nothing
  guards the query, because until now nothing could cross a league with it.

  Fold in the same drift on the admin side. `LeagueSettingsPage`,
  `LeagueMembersPage`, `LeagueAdminInvitesPage` and `LeagueJoinRequestsPage` read
  `useParams` with a `DEFAULT_LEAGUE_SLUG` fallback instead of calling
  `useRouteLeague`, against the rule Batch 30 set for every page under
  `/leagues/:slug/*`. Reached through the league's leaderboard the binding is
  already correct and the fault is invisible; deep-linked from a notification or a
  bookmark it is not, and the Coupon tab afterwards reopens the previous league.

  Explicitly not this: rewriting the slug segment of an arbitrary pathname, which
  reads as the general form of the same rule and is not — it carries a foreign
  player id into `/leagues/:slug/players/:playerId` and assumes admin of the
  target on `/admin/*`. Nor one screen stacking every league's round, for the
  reasons Batch 30 already recorded. Moving the switcher into `PageHeader` to
  reduce three stacked nav rows to two is a real question and a design one; it
  needs its own row, not this one.

  Frontend only, no API change and no route change. Tests assert where the
  switcher points, from a coupon surface and from the leaderboard, and that no
  `gw` survives the switch.

- [x] **Batch 35 — A one-off round in a multi-league game** ✅ 2026-08-19 — an admin adding a round
  outside their league's cadence (`POST /leagues/{slug}/gameweeks`, "Boxing Day, say")
  is the one admin action never checked against the multi-league contract. Three parts
  already hold: fixtures pool on `provider_event_id` so two leagues adding the same date
  share rows; `open_due_gameweeks` / `lock_due_gameweeks` / settlement select on status
  and instants with no date filter, so a one-off is adopted by the scheduler like any
  round; and Batch 31's dedupe settles two leagues' Boxing Day rounds in one provider
  read. Four parts do not.

  **A future one-off hijacks "this week", for one league only.** `latest_gameweek` and
  `_latest_rounds` both order `starts_on DESC LIMIT 1` — `me.py`'s docstring says so
  explicitly, that they are one rule spelled twice. Add Boxing Day in August and that
  league's coupon, pick screen *and* home card jump to a round whose picks open in
  December, while the member's other leagues still show Saturday; home renders those
  cards side by side, which is where it reads as broken rather than as a setting. The
  only way back is `GameweekNav`'s older arrow, which hides itself below two rounds.
  Replace the ordering with the question a member is actually asking: among rounds
  accepting picks now, the one locking soonest; failing that the most recent
  `starts_on` at or before today; failing that the earliest ahead. The "locking soonest"
  tiebreak is load-bearing rather than decorative — once a Boxing Day round and the
  20 December Saturday are both open, the one a member must act on first is the one that
  shuts first. Both call sites move together or the tab and the home card disagree.

  **The endpoint's rate limit is set above the provider's quota.** `fetch_slate` costs
  one request per UK competition — ~30 at the last live count — and the limiter allows
  `6/hour` per user, so one admin may spend ~180 requests an hour against odds-api.io's
  100/hour. The daily arithmetic is tighter still: `config.py` budgets a saturated day at
  ~420 requests of browsing plus ~60 of discovery against 500, leaving roughly 20, and a
  single ad-hoc call is ~30. It does not fit, and exhaustion is **silent** — Batch 31
  recorded the failure mode, picks simply stay `pending` and the week never finishes.
  Bring the limit under what the budget can absorb and record the arithmetic in the
  comment style `odds_cache_ttl_seconds` already uses, so the next person to raise it
  sees the ceiling rather than rediscovering it.

  **The ad-hoc fetch buys ~30 competitions to keep as few as one.**
  `selected_competition_slugs` filters at link time, and its docstring says that is
  deliberate: narrowing "changes what a league *plays*, not what discovery *costs*",
  because the per-window fetch is shared between every league on that window. Correct for
  discovery — and it inverts here. `refresh_slate` has exactly one production caller, the
  ad-hoc endpoint: one league, one date, a fetch nobody else shares, so there is no
  sharing to protect and the filter is simply being applied after the money is spent.
  Pass the league's selection into `fetch_slate` on that path and a league playing two
  divisions pays two requests instead of thirty. Take the port change as an optional
  argument defaulting to "all UK" so `discover_fixtures`' shared call site is untouched;
  it lands on the abstract, `OddsApiProvider`, `Betfair`, the `CachingOddsProvider`
  passthrough and two test doubles. Note in passing that a narrowed ad-hoc fetch no
  longer warms the pool for a wider league on the same date — that is the correct
  trade and not a regression, because nothing shared that fetch to begin with.

  **A one-off is never refreshed.** `upcoming_slate_dates` returns
  `first + timedelta(weeks=offset)`, so the refresh job only ever revisits dates on the
  league's weekly cadence. An ad-hoc card is frozen at whatever the provider held at
  creation: a postponement, a late addition or a corrected kick-off never lands, and
  because `sync_slate` only ever adds links the round cannot self-correct either. Widen
  the job's date set to the cadence dates **union** the dates of existing rounds not yet
  locked within the same horizon, then group by window exactly as `discover_fixtures`
  already does, so two leagues that both added Boxing Day are refreshed on one fetch.

  Explicitly not this: **queueing the fetch onto the discovery run.** It is the right
  architecture — it would move the last provider call out of the request path, where the
  odds cache's own docstring still claims `fetch_slate` never runs, and make the sharing
  structural rather than dependent on an in-process TTL two admins would have to collide
  inside. It is deferred because the two fixes above remove the way this actually bites,
  and because half of it is worse than none: the endpoint answers `422 NO_FIXTURES`
  synchronously today, and an admin who queues a dead date and hears nothing discovers on
  Boxing Day that they scheduled nothing. Revisit when an all-UK league's one-off is
  observed colliding with a live browsing peak, and only together with a requested-date
  status the settings screen can show. A short-TTL slate cache is *not* the smaller
  version of this and should not be reached for instead: it leaves the first call — the
  one that actually happens — at full price.

  Backend-led; the frontend changes only in what the coupon and home default to, which
  is covered by the existing surfaces. Tests: the ordering rule against a league holding
  a far-future one-off beside a live Saturday, both open rounds tie-broken by lock time,
  the narrowed fetch asserted on requests issued rather than on rows written, and a
  refresh that reaches an ad-hoc date. `tests/test_request_budget.py` asserts the quota
  arithmetic against a real cache rather than trusting a comment — the new limit belongs
  there too.

- [x] **Batch 36 — The odds key in the production logs** ✅ 2026-08-19 *(Opus)* — every odds request writes the
  live odds-api.io key into Railway's logs in plaintext. `odds_api.py:640` builds
  `query = {**params, "apiKey": self._api_key}`, httpx logs the full request URL at INFO,
  and nothing sets that logger's level anywhere in the app — so
  `GET https://api.odds-api.io/v3/leagues?sport=football&apiKey=<the key>` is emitted
  verbatim, once per call. Observed 2026-08-19 in the running production deployment, with
  a complete and valid key readable in the retained window.

  Two remedies, and only one of them is code. The key is already exposed for the whole
  retention period, so it must be **rotated**; that is the owner's action and no code
  change substitutes for it. `docs/runbooks/incident.md` is the right home for the
  sequence. The code change stops the next occurrence: silence httpx's request logging
  (`logging.getLogger("httpx").setLevel(WARNING)` where logging is configured) and keep
  the adapter's own log lines free of the query string. Whether odds-api.io also accepts
  the key as a header is unverified — api-football does, and is called correctly that way
  via `x-apisports-key` — and is worth one probe, because a header is the fix that
  survives someone re-enabling httpx logging later.

  The regression test is the point of the batch and should assert the property rather
  than the setting: drive an odds call against a captured log stream and assert no emitted
  record contains the key. A test that only asserts a log level passes the day someone
  adds a second HTTP client.

- [x] **Batch 37 — A division that resolves to the Premier League** ✅ 2026-08-20 *(Opus)* — the Football tab is
  empty and every club's position/form strip is blank, and neither is a data-availability
  problem. Production is configured correctly: `FOOTBALL_DATA_PROVIDER=apifootball`, the
  exact literal `config.py:58` accepts, with `FOOTBALL_API_KEY` set. Coverage — the
  question Batch 33 left explicitly open, never once observed — is now observed and is
  adequate. A catalogue probe on 2026-08-19 returned 1240 leagues, 46 English, 24 carrying
  season 2026, including `National League - North` (50), `National League - South` (51)
  and all four `Non League Premier` divisions (58/59/931/60). Batch 33's pessimistic
  reading can be closed: the free plan carries the British divisions.

  What fails is competition resolution. `similarity` (`team_matching.py:114`) returns a
  flat `SUBSET_SCORE = 0.95` when one name's token set is wholly contained in the other's,
  and `{premier, league}` is a subset of `{southern, league, premier, division, south}`.
  So "Southern League Premier Division South" scores 0.950 against **Premier League** and
  0.800 against `Non League Premier - Southern South`: the correct entry falls below
  `MATCH_THRESHOLD = 0.86` while the wrong one clears it. `league_id_for`
  (`api_football.py:399`) therefore resolves the division to league id 39 confidently and
  uniquely — this is not an ambiguous tie that a margin alone would catch. Isthmian League
  Premier Division and Northern Premier League Premier Division fail identically. National
  League North and South are unaffected; they normalise to an exact match.

  The subset rule is sound where it was written. It exists for team names, where the
  shorter string is a genuine abbreviation ("Inverness Caledonian" for "Inverness
  Caledonian Thistle"), and `similarity`'s own docstring says the score "leans on
  `best_match`'s ambiguity guard". `league_id_for` reuses the function but hand-rolls its
  own loop, applying `MATCH_THRESHOLD` and never `MATCH_MARGIN` — the guard the score is
  calibrated to depend on is missing at the one call site whose candidate list contains a
  generic short name. Competition names are not team names: "Premier League" is a whole
  competition, not an abbreviation of a longer one.

  Fix on the competition path, not by moving the constant — `SUBSET_SCORE` is load-bearing
  for teams and lowering it there would unmatch clubs. Withhold the subset bonus when
  scoring competitions, apply `MATCH_MARGIN` at that call site, and back both with an
  explicit slug→provider-league-id override for the British divisions. The override is not
  a workaround: "Southern League Premier Division South" and "Non League Premier -
  Southern South" share four tokens of five and still only reach 0.800, so no threshold
  choice resolves two providers' naming conventions by ratio alone. A miss must stay a
  miss — `api-football competition unmatched` already logs it — because a wrong id is far
  worse than none.

  Cleaning up is part of the batch. `upsert_teams` (`football_data.py:225`) moves a club's
  `competition_id` to the competition it was last seen in, so a mis-resolved division has
  been writing Premier League clubs and tables against a non-League competition and may
  have dragged genuine clubs out of correctly-resolved ones. Fixing the matcher alone
  leaves the wrong rows in place and the tab wrong in a new way; the corrective run needs
  the affected competitions' teams and standings cleared first. The downstream symptom to
  watch disappear is `team name unresolved` with `candidates=0` — 424 of them in a
  three-hour window on 2026-08-19.

  This is also the whole of the "form and position never appear" report. `PickCard.tsx:48`
  has rendered position ordinal and W/D/L pips since Batch 16 and `worthShowing`
  (`PickCard.tsx:37`) hides the strip when a club has neither; both light up from ingested
  rows with no frontend work. Tests: the matcher against the real catalogue's English
  entries, asserting every configured division resolves to its own id and that league 39 is
  never returned for a name carrying extra discriminative tokens; the margin guard; and a
  fixture-backed sync asserting rows land against the competition requested. End-to-end
  confirmation costs a `sync-football` run — about 61 of the day's 100 requests, per the
  scheduler runbook — so budget it deliberately rather than re-running it to watch.

- [x] **Batch 38 — When a pick was taken** ✅ 2026-08-20 *(Opus)* — the coupon says who took a selection and never
  when. "Who" already ships, per-selection as `taken by {firstName}` (`PickCard.tsx:258`)
  and per-fixture as `Picked by …` (`PickCard.tsx:154`). "When" is absent end to end even
  though the data has always been there: `Pick` extends `UpdatedAtMixin` → `TimestampMixin`
  (`pick.py:51`, `base.py:21`), so every row carries `created_at`.

  The smallest item on the list and the only one needing no migration. `_selection_options`
  (`gameweek.py:403`) builds its taken-map from a `(player_id, name)` tuple; widen it to
  carry the timestamp, add the field to `SelectionOption` (`gameweek.py:58`) and its mirror
  in `types.ts:26`, and render it beside the two existing strings.

  The only real decision is presentational and belongs to the product: an absolute time is
  unambiguous but noisy on a card already carrying a name, a relative one reads better and
  goes stale in a cached view. Match whatever the coupon already does for the lock
  countdown rather than introducing a second time idiom, and render in `Europe/London` per
  the project's scheduling rule.

- [x] **Batch 39 — Six admin buttons beside a title** ✅ 2026-08-19 *(Opus)* — `LeagueActionsMenu`
  (`LeagueActionsMenu.tsx:90`) is not a menu. It is a flat row of six controls for an admin
  — Leave, Members, Requests, Invites, Settings, Delete — dropped into `PageHeader`'s
  action slot (`LeaderboardPage.tsx:42`) beside a `flex-1 min-w-0` title. Batch 22 went at
  this once and stopped one step short: the slot was `shrink-0`, so the row's own
  `flex-wrap` never engaged and the buttons ran off the side; the wrapper became
  `min-w-0 max-w-full` (`PageHeader.tsx:74`) and it wraps now. Wrapping is not fitting. Six
  chips folding into a narrow column next to a title is the same complaint in a new shape,
  and the option Batch 22 explicitly declined — "the wrapper is the fix, not the menu" — is
  the one left standing.

  Make it the overflow menu its name already claims. Promote at most the one or two actions
  an admin uses on most visits and collapse the rest behind a single trigger. The
  destructive pair belongs inside, visually separated, and Delete keeps whatever
  confirmation it has today. The substance of the work is accessibility rather than layout:
  a real menu needs focus management, Escape to close, and outside-click dismissal, none of
  which a row of buttons ever needed.

  Frontend-only, no API change. Tests: the collapsed state exposes the trigger and none of
  the six controls; opening reveals them; Escape closes and returns focus to the trigger; a
  non-admin's reduced set still renders correctly.

- [x] **Batch 40 — A round the pick window never reached** ✅ 2026-08-20 *(Opus)* — an admin who sets
  `pick_open_offset_minutes` and finds picks open anyway is seeing the documented rule
  rather than a bug, but the rule is invisible exactly when it bites. The config path is
  correct end to end: `league.py:166` → `picks_open_at` (`gameweek.py:109`) → window open
  minus offset, so a 12-hour offset on a 15:00 Saturday opens claims at 03:00 that morning.
  The catch is that `picks_open_at_utc` is stamped onto the row **at discovery**
  (`gameweek.py:335`) and the settings PATCH deliberately does not recompute existing
  rounds — `leagues.py:873` states why, and the reason is good: an edit must never move a
  deadline members were already told.

  The consequence is sharper than "it applies from next time". A round discovered before
  the offset existed has `picks_open_at_utc = NULL`, and `pick_refusal` (`gameweek.py:81`)
  gates only when the column `is not None`; `picks_open_at` documents `None` as "the
  pre-Batch-27 rule: claimable from the moment discovery writes it". So such a round is not
  on an older offset, it has **no gate at all**. With a two-week discovery horizon, every
  round already on the board when the setting changed behaves this way, which is why the
  symptom looks like the setting being ignored rather than deferred.

  **The rows were read on 2026-08-20 and settle the scope.** `the-coupon` holds
  `pick_open_offset_minutes = 720` exactly as configured, and all three of its rounds —
  08-08 settled, 08-15 locked, 08-22 open — carry `picks_open_at_utc = NULL`. The 08-29
  round does not exist yet, so it will be discovered with a correct gate. **Only the
  08-22 round is affected, and it holds zero picks.** This is a one-round transitional
  problem that resolves itself, not an ongoing defect.

  That makes the permanent admin restamp the wrong shape: it is standing machinery, an
  awkward asymmetry (why may an admin move the opening but not the lock?), and a
  standing invitation to the exact edit `leagues.py:873` forbids — all to shorten a
  window that closes on its own. Take the forward-only rule.

  What is worth building is the reason the rule was mistaken for a bug: **it is invisible
  at the moment it bites**. An admin sets 12 hours, saves, sees picks open, and nothing
  explains why or shows the round's actual state. So: say at the point of change that the
  setting applies to rounds discovered from now on and that scheduled rounds keep the
  window they were created with; and **surface the current round's real
  `picks_open_at_utc`** — the instant, or "opens immediately" when it is `NULL`. The
  second half is the substantive one, and it turns an invisible rule into something an
  admin can look at. Both instants already ride on `GameweekListEntry` and
  `GameweekSlateResponse`, so this is a frontend batch.

  The 08-22 round itself, if it should be correct this Saturday, is a one-off owner
  `UPDATE` setting `picks_open_at_utc` to `2026-08-22 02:00:00` (window opens 14:00 UTC,
  less the 720-minute offset) — not a feature. Note it would leave `status = 'open'` while
  `pick_refusal` returns `PICKS_NOT_OPEN`; that disagreement is by design, since
  `gameweek.py:81` makes time the authority and status merely the label the scheduler
  keeps up with.

  Reading production needs `railway ssh` and `psql`, not `railway run`: the database host
  is IPv6-only and resolves nowhere a local process can reach it.

- [x] **Batch 41 — Naming the round** ✅ 2026-08-20 *(Opus)* — the coupon shows a date where members expect
  "Gameweek N", in two places that must move together: the header eyebrow
  (`CouponPickPage.tsx:178`) and the back/forward control (`GameweekNav.tsx:49`, also
  mounted by `CouponCombinedPage`). Why only one league appears to show it is not per-league
  configuration — `GameweekNav.tsx:27` returns `null` below two gameweeks, so the league
  with history is simply the only one rendering the control at all. Consistency here means
  deciding whether the label always renders, not finding a setting.

  The blocker is that no number exists anywhere. `Gameweek` (`gameweek.py:55-73`) carries
  `starts_on`, `status`, `locks_at_utc`, `picks_open_at_utc` and `settled_at`, and
  `GameweekSummary` (`types.ts:157`) carries none either. Two routes, and the cheap one is
  now the wrong one. Deriving an ordinal by `starts_on` within a league-season was
  reasonable until Batch 35: the round a league is on is no longer the newest `starts_on`, a
  one-off sits mid-sequence, and an ordinal recomputed on every read renumbers every past
  round the moment an admin inserts a Boxing Day fixture — a member's "Gameweek 12" silently
  becomes a different week's.

  So store it: a nullable integer stamped at discovery, monotonic per league-season, never
  reused, with a migration backfilling existing rounds in `starts_on` order. A one-off round
  then simply takes the next number, which is honest — it is the next round played — and
  history stays stable. The number is a display concern only; nothing in locking, settlement
  or scoring may key on it. Two questions to settle first: what a one-off is called if
  anything distinguishes it, and whether the sequence resets at a season boundary
  (`current_season`, `football_provider.py:173`, already defines that boundary).

- [x] **Batch 42 — Profile pictures** ✅ 2026-08-20 *(Opus)* — the largest of these and the only one that is new
  capability rather than a defect. The Coupon has never had avatars: `Profile`
  (`profile.py:34`) has no column, both API surfaces hardcode `avatar_url=None` with the
  comment "avatars not modelled in The Coupon spine" (`league_memberships.py:181`,
  `leagues.py:809`), and `avatar.tsx` is display-only with an initials fallback. That is a
  recorded decision rather than a regression — `LAUNCH_PLAN.md:113` documents that the
  frontend called `/api/v1/auth/me/avatar` against an API with no such route or field, and
  the MVP action was to strip the upload controls and keep initials; it shipped that way in
  Launch L1 (`STATUS.md:344`).

  Restoring it is four pieces, and the storage decision governs the rest. Supabase is
  already the database provider (`docs/launch/L0_PROJECT_IDENTITY.md:156`), so Supabase
  Storage is the obvious bucket — and it needs its own access rules written deliberately,
  because migrations `003` and `004` locked the public schema and the Data API down on
  purpose and a storage bucket must not quietly reopen what those closed. Then: a nullable
  column on `Profile` with a migration; an upload endpoint with a size cap, a content-type
  allowlist, and server-side re-encoding rather than trusting the uploaded bytes; the two
  hardcoded `avatar_url=None` sites reading the column; and an upload control that keeps
  `avatar.tsx`'s initials fallback for members who never set one.

  Scope it deliberately rather than by analogy to another project. An avatar is a
  user-supplied image shown to every member of a league, which brings moderation and
  deletion into the MVP: at minimum an admin path to remove one and a member path to clear
  their own. Nothing above it in this list depends on it.

- [x] **Batch 43 — Every time this app shows is an hour wrong** ✅ 2026-08-20 *(Opus)* — the API serialises every
  instant as naive UTC with no offset (`"2026-08-22T13:30:00"`), and JavaScript parses a
  date-time string without an offset as **local** time. The value is then handed to
  `formatInTimeZone`, so the wall-clock number displayed equals the stored UTC number
  regardless of zone: a 13:30 UTC lock — 14:30 in London during BST — renders as 13:30.
  Confirmed against the real wire format on 2026-08-20, and against production's stored
  `locks_at_utc = 2026-08-22 13:30:00`.

  Reading the wrong time is the smaller half. `useCountdown` computes
  `new Date(targetIso).getTime() - Date.now()` on the same mis-parsed instant, so it
  reaches zero an hour early; `CouponPickPage` derives `locked` from `countdown.expired`,
  and **the pick screen therefore shuts an hour before the API stops accepting picks**.
  Members lose the last hour of a round while the backend — which compares naive UTC to
  naive UTC and is correct throughout — would still have taken the pick. The same skew
  applies to `picks_open_at_utc`, so a round also appears to open an hour early.

  The offset is zero under GMT and one hour under BST, so this is invisible from late
  October to late March and returns without a deploy. A bug that fixes and re-breaks
  itself twice a year is the kind that gets misattributed to something else entirely.

  Fix at the API boundary, not the client: a pydantic serialiser that stamps `+00:00` on
  the `*_utc` fields (or timezone-aware columns) corrects every consumer at once, where
  patching each `new Date(...)` corrects only the call sites someone remembers. Audit
  them anyway — `PickCard`'s kickoff line, `GameweekNav`, `useCountdown`, and the
  settlement-facing screens.

  **The frontend fixtures are why 319 green tests never caught this**: `PickCard.test.tsx`
  and its neighbours use `Z`-suffixed ISO strings, which parse correctly, so the suite
  exercises a wire format the API has never sent. Correcting the fixtures to the real
  shape is not tidying — it is the regression test, and without it the fix can silently
  come undone. A test that asserts a *rendered* time for a known instant in a known zone
  is what pins this; asserting the parse alone would pass on both behaviours.

- [x] **Batch 44 — Turning avatars on** ✅ 2026-08-20 *(Opus)* — Batch 42 landed the column, the port, the
  endpoints and the control, and deliberately enabled none of it: `UnconfiguredAvatarStorage`
  refuses every write, so `POST /auth/me/avatar` answers 503 everywhere and
  `AvatarUpload.tsx` is not mounted. Three things have to be true before that changes, and
  they are in `src/services/avatar_storage.py` because the port is where they bind.

  **Bytes must be re-encoded, not passed through.** This is the item that actually blocks
  the feature. `sniff_image_type` checks a magic-byte prefix, which proves a header and
  nothing else — a valid PNG signature can precede a payload that is not one. Re-encoding
  through an imaging library is what neutralises a hostile file, and no imaging library is
  a dependency of this project; adding one is a deliberate change to the API's build, not
  an incidental import. Until it lands the endpoint must keep failing closed.

  **The bucket's access rules must be written explicitly.** Migrations `003` and `004`
  locked the Supabase public schema and Data API down on purpose. A storage bucket is a
  separate surface with separate policies, and provisioning one must not quietly reopen
  what those closed. Decide read access deliberately: a public-read bucket makes every
  member's picture world-readable by URL, and signed URLs mean the stored `avatar_url` has
  an expiry, which changes what the column means.

  **Then, and only then, mount the control.** `AvatarUpload` goes into `SettingsPage` as a
  `SectionCard` beside Timezone; its own docstring says so. Removal already exists on both
  sides — a member clears their own, a site admin takes another's down — so moderation is
  not outstanding.

  A note for whoever picks this up: the 500-character `avatar_url` was sized against
  signed URLs, which carry a token and an expiry in the query string. If the bucket serves
  bare public paths the column is oversized rather than wrong, and nothing needs changing.

- [x] **Batch 45 — A sweep that fails completely and reports success** ✅ 2026-08-20 *(Opus)* —
  `run_sync_football_data` (`scheduler.py:259`) returns `True` unconditionally on any run
  that reached the provider. `sync_football_data` (`football_data.py:426`) catches each
  competition's exception, logs `football data sync failed`, and continues — deliberate,
  documented, and right: one division the provider has dropped must not cost the other
  twenty-nine their tables. What no one checks is the case where *every* competition
  failed, which is indistinguishable at the job boundary from a card with no football in
  it.

  This is not hypothetical. On 2026-08-20 the production sweep failed all 21 competitions
  — 18 rejected at `/standings` with `Free plans do not have access to this season, try
  from 2022 to 2024`, 3 unresolved cups — logged `football data synced` with
  `competitions=3 carried=0 table_rows=0 matches=0`, and exited `0`. The 06:30 cron had
  been reporting a healthy run every morning while ingesting nothing, and the empty
  `teams` table was misread as a team-matching defect for long enough to cost a batch's
  worth of investigation. The summary line carried the truth the whole time; nothing was
  reading it.

  Fix the job's verdict, not the sweep's tolerance. A run is a failure when it attempted
  a non-empty card and carried none of it — `carried == 0 and len(reports) > 0`, plus the
  case where every competition raised and `reports` is empty while `targets` was not.
  Distinguish that from the two legitimate zero-work runs: no provider configured (an
  early `return True` that never reaches the sweep) and a genuinely empty fixture pool.
  Both must stay green, or a deployment that has not opted in fails every morning — the
  exact regression Batch 16's docstring warns against.

  **`carried` already means the right thing** and needs no new plumbing:
  `sync_competition` sets `carried = table is not None or bool(results)`, so a competition
  the provider does not carry is honestly false rather than an error. The signal exists;
  only the verdict is missing.

  Worth pairing with a partial-failure threshold — a run where 18 of 21 competitions
  raised is not healthy even if the other three carried — but the total-failure case is
  what makes the cron trustworthy again and should not wait for agreement on a ratio.

  Test it against a provider stub that raises for every competition and asserts the job
  returns `False`; the existing counting provider in `tests/test_football_data.py` is the
  shape to borrow. `tests/test_run_scheduled.py` already covers the exit-code mapping, so
  a failing verdict becomes a non-zero exit for free.

- [x] **Batch 46 — Reading the whole card from a source that has it** ✅ 2026-08-20 *(Opus)* — the football
  feature is built, tested, shipped and switched off. `FOOTBALL_DATA_PROVIDER=none` since
  2026-08-20 because api-football's Free plan carries no part of the current season.
  Re-verified live on 2026-08-20 with the sealed production key: `/standings`, `/fixtures`
  *and* `/teams` all refuse season 2026 with *"Free plans do not have access to this
  season, try from 2022 to 2024"*, season **2025 is refused too**, and `/fixtures` without
  a season is rejected outright (`The Season field is required`) so there is no
  date-window way round it. The most recent data that plan can reach ended 2025-05-25.
  This is an entitlement wall, not a defect: the key is valid, the plan is active to
  2027-07-24, and season 2024 returns a complete table.

  **Add a FotMob adapter as a third implementation of the existing port** — owner
  decision, 2026-08-20, taken with the terms position below already on the record.
  Nothing about ADR 0003's architecture changes — the port, the
  ingestion-never-in-the-request-path rule, standings stored as published, and the alias
  layer all stand. Only the source behind them moves. The paid alternatives were
  considered and not taken; TheSportsDB, at roughly $9/month, was the cheapest carrying
  comparable coverage and remains the fallback if the terms or the fragility below turn
  out to bite.

  Coverage was measured against the live card rather than assumed. The card is 21
  competitions and 416 fixtures, of which **18 are leagues** — the other three are cups
  and have no table under any provider. FotMob carries **17 of those 18 leagues, 368 of
  the 389 league fixtures**, missing only `northern-ireland-championship-1`. Decisively,
  it is the one free source found that
  reaches the six English step 6–7 divisions — National League North and South, Southern
  Premier Central and South, Northern Premier, Isthmian Premier — which are **203
  fixtures, 49% of the card**. Every alternative checked stops at the National League or
  above: football-data.org's free tier is 12 competitions (verified unauthenticated
  against `/v4/competitions`, British ones being the Premier League and Championship
  only), openfootball carries two, TheSportsDB has the coverage but truncates every table
  to five rows and every results feed to one event, and football-data.co.uk reaches nine
  of the 21 and publishes no tables at all.

  **The genuinely new shape: one FotMob league id carries several of our competitions.**
  `8944` is National League North *and* South; `8947` is Southern Central, Southern South,
  Northern Premier *and* Isthmian Premier; `9545` is the Highland League with both Lowland
  divisions. api-football is 1:1, and the port calls `fetch_table` once per
  `CompetitionKey`, so the naive adapter fetches `8947` four times over. Memoise the
  league-id response for the life of the run — the same trick `ApiFootballProvider`
  already uses for its catalogue — so those four competitions cost one upstream request
  between them. Get this wrong and the batch quietly quadruples its own request count
  against an unmetered endpoint that will notice.

  The corollary is a correctness trap, not just an efficiency one: the adapter must
  attribute each returned group to the right `CompetitionKey` before any club is stored.
  A Southern Central side filed under Isthmian produces a wrong club inside a table that
  looks perfectly well-formed. `team_matching`'s fuzzy stage is scoped to one division
  precisely so it cannot make that mistake — a mis-attributed group hands it bad scope and
  defeats the guard.

  **No key, and no daily cliff.** `FOOTBALL_API_KEY` is meaningless here, and the
  validator at `config.py:287` must not demand one for the new provider — it currently
  requires a key whenever the provider is `apifootball`, and the `fotmob` branch must not
  inherit that. FotMob publishes no quota, so the 100/day ceiling that shaped Batch 16 is
  gone. Do **not** delete `football_competitions_per_run` or
  `football_competition_spacing_seconds`: they are still exactly right for `apifootball`,
  which stays selectable. Make the pacing the provider's to own rather than the sweep's,
  or a 12-second gap keeps costing six minutes a run for a limit that no longer applies.

  **The empty tables are a gift — spend it now.** `teams`, `team_aliases`, `matches` and
  `standings` have never held a row in any environment. A provider swap is normally an
  id-namespace migration, since `provider_team_id` is globally unique and two sources'
  ids would collide. Here there is nothing to migrate and nothing to purge. Done after
  those tables are populated, this is a materially larger and riskier batch.

  Two smaller seams: the port names a season by its starting year (`2026`) and FotMob
  answers `selectedSeason: '2026/2027'`, so convert at the boundary; and `team_matching`
  now reconciles three vocabularies rather than two, with FotMob's spellings landing as
  `source='provider'` rows beside the odds spellings.

  **Two things this batch must be honest about.** The interface is undocumented and it
  moves: during the 2026-08-20 investigation `/api/leagues?id=47` — the path every public
  wrapper uses — returned 404, and the working path is `/api/data/allLeagues`. No version,
  no deprecation, no changelog. Read every field defensively exactly as ADR 0003 required,
  and treat a 404 on a known path as an error rather than as "this competition has no
  table". Separately, **FotMob's terms prohibit automated access.** The owner took that
  decision knowingly on 2026-08-20, against a card whose usage is one sweep a day over 21
  competitions. Recording it as a decision is the point: it stays revisitable, rather than
  being rediscovered later as a surprise by whoever reads the adapter.

  Write **ADR 0007** first, before the adapter, recording the coverage measurement, the
  terms position and the fragility, and superseding ADR 0003's choice of provider while
  keeping its architecture. It goes first because it is the artefact that makes the terms
  decision explicit and dated; without it the next person rediscovers the free-plan wall
  from scratch, which is what this one cost.

  Batch 45 is what makes this dependency tolerable, and it has already shipped: a sweep
  that attempts a non-empty card and carries none of it now fails and exits non-zero, so a
  FotMob path change surfaces as a red cron rather than as a table that quietly stops
  moving. Do not weaken that verdict to accommodate a flaky source.

  Verification: a recorded-payload test per shape — the combined-id group split for
  `8944`/`8947`/`9545`, a single-division id (`117`), the season-string conversion, and a
  moved path raising rather than reading as an absent table. Assert the memoisation
  against a counting client, mirroring the counting provider already in
  `tests/test_football_data.py`. Probe live from Railway before shipping, not from a
  laptop: this machine cannot reach several of these hosts, and every probe behind this
  batch ran via `railway ssh`. Then sweep the real card in staging and read `attempted`
  against `carried` — expect **17 carried**, `northern-ireland-championship-1` the only
  league miss, and the three cups carrying nothing because they have no table.

  Scope boundary: **no screen changes.** The Football tab and the inline form already
  render whatever is stored, and this batch only changes where those rows come from.
  Turning it on in production stays one variable (`FOOTBALL_DATA_PROVIDER=fotmob`) and a
  separate owner-run step.

- [x] **Batch 47 — A league with no rounds until tomorrow morning** ✅ 2026-08-21 *(Opus)* — an admin creates a
  league in the app and there is nothing in it. Fixture discovery runs once a day at
  06:00 (`scheduler.py`, `run_discover_fixtures`), so a league created at any other hour
  has no round, no card and no coupon until the following morning, and **no in-app way
  to change that**. The remedy today is `python -m src.run_scheduled discover-fixtures`
  inside the production container, which needs a Railway shell and is therefore an owner
  action for a problem every admin will hit.

  The symptom is worse than an empty screen. The one-off round endpoint
  (`POST /leagues/{slug}/gameweeks`, Batch 15, hardened in Batch 35) is the only control
  that populates a round on demand, so it gets reached for as a workaround — creating a
  round *on the cadence date the league was going to get anyway*. That is not what it is
  for. It exists for Boxing Day, it is rate-limited `2/hour;3/day` against a measured
  provider budget, and using it to paper over a scheduling gap spends that budget and
  leaves a round the cadence will then also try to write.

  **The fix is nearly free, and the reason is already in `discover_fixtures`' docstring.**
  Leagues are grouped by window and each `(window, date)` is fetched exactly once, so
  "a second league on the default Saturday is free". The corollary has never been
  exploited: when the pool *already holds* that window's fixtures for the dates a new
  league wants, its rounds can be created and linked with **zero** provider calls. It is
  `sync_slate` against rows already in `fixtures`, not a fetch. On this product that is
  the common case, because the default Saturday window is what almost every league will
  play.

  So: **populate a new league's cadence rounds at creation, from the pool.** Fall back to
  a real fetch only when the pool is empty for those dates, and rate-limit *that* path
  the way Batch 35 rate-limited the one-off endpoint — for exactly the same reason, and
  ideally sharing the limit so the two cannot be combined to exceed it. A league created
  on an existing window should cost nothing and appear instantly; a league inventing a
  new window pays, visibly and boundedly.

  Add the same path as an admin action — **"refresh rounds"** — because creation is not
  the only moment it is needed. An admin who changes the fixture window has unlocked
  rounds built against the old one and, today, waits for 06:00 again.

  **Four rules this must not break**, all of them already load-bearing:

  * An off-cadence date belongs to the league that asked for it. `discover_fixtures`
    syncs one only to leagues already holding a round on it, precisely so a neighbour's
    Boxing Day is not invented for everyone sharing the window. A creation-time populate
    walks the *cadence* only.
  * `sync_slate` returns `None` when the league's competition selection excludes the
    whole window. That is a league with no round, not an error.
  * `picks_open_at_utc` is stamped once, at discovery, and never restamped — Batch 27
    set the rule and Batch 40 declined to add an admin override. "Refresh rounds" must
    respect it: it may create rounds and link fixtures, and it must not move the opening
    or the lock of a round that already exists.
  * A locked or settled round is not refreshable. Only unlocked rounds may be rebuilt,
    which is the same boundary `unlocked_round_dates` already draws.

  Verification: a counting provider (the shape in `tests/test_football_data.py`) proving
  a league created on an already-pooled window issues **zero** upstream requests and
  still gets its rounds with fixtures linked; a second test that an empty pool falls back
  to a fetch and is refused past the shared limit; a test that a neighbour's one-off date
  produces no round for the new league; and a test that "refresh rounds" leaves an
  existing round's `picks_open_at_utc` and `locks_at_utc` untouched.

  Scope boundary: **no migration and no change to the scheduled job.** `discover_fixtures`
  keeps its cadence-union-off-cadence behaviour exactly as Batch 35 left it; this batch
  adds a second, cheaper entry point to the same machinery and an endpoint in front of it.

- [x] **Batch 48 — The pick screen dies when the odds provider says no** ✅ 2026-08-21 *(Opus)* — `_live_odds`
  (`gameweek.py:403`) calls `fetch_odds` with no fallback, so any provider failure
  propagates and `GET /leagues/{slug}/gameweek/current` returns **500**. The core screen
  of the product — the one every member opens to make their pick — has its availability
  wired directly to a third party's rate limit.

  Observed in production on 2026-08-21, the day before launch: `/odds/multi` answered
  `429`, the slate 500ed, and the Football tab beside it kept working perfectly because
  it reads only the database. The cause that day was self-inflicted (diagnostic traffic
  exhausting the 100/hour window), which is the good version of this. The bad version is
  the provider having a bad afternoon at 14:00 on a Saturday.

  **The cache already holds everything needed to survive it.** `OddsCache._entries` keeps
  an `_Entry(odds, stored_at)` per event and only *refreshes* what has gone stale. When
  the upstream call raises, the exception escapes `fetch_odds` and the caller gets
  nothing — but the entries are still sitting there, merely past their TTL. Catching the
  inner failure and falling through to the existing results comprehension serves the last
  known prices instead of a 500. That is the substantive fix and it is a handful of lines.

  **Browsing degrades. Picking must not.** There are exactly two `fetch_odds` callers in
  the request path and they need opposite treatment:

  * `gameweek.py:403` — browsing the card. A slightly stale price is a far better
    outcome than a broken screen, and a card with *no* prices at all still shows the
    fixtures, which beats an error page.
  * `picks.py:258` — freezing `odds_at_pick` onto a pick. This must keep failing loudly.
    The price is frozen at that instant and a winner scores `round(odds × 10)` from it, so
    a stale or missing price is not a degraded pick, it is a wrong score. Refusing the
    submission is correct.

  **Stop retrying a 429.** `_get` treats `429` as transient alongside `5xx` and retries it
  up to `_MAX_RETRIES = 3` with doubling backoff, so one rate-limited request becomes
  four. Under a quota breach that is precisely backwards: the response to "you are over
  budget" is the one thing guaranteed to keep you over it. On 2026-08-21 two diagnostic
  slate loads cost roughly 40-80 upstream requests through this amplification and slowed
  their own recovery. Separate the cases — retry `5xx` and network errors, fail fast on
  `429`, and let the cache cover the gap.

  **Say that it is degraded.** The slate response should carry a flag when prices came
  from a failed refresh, so the client can say "prices may be out of date" rather than
  presenting stale numbers as current. Additive and optional on the client, for the
  reason Batches 38 and 41 already record: Vercel deploys `main` on merge while the API
  waits for `/ship-prod`, so a required field breaks the coupon in that gap.

  Verification: a provider stub that raises `OddsProviderAPIError` on `fetch_odds` and a
  warm cache, asserting the slate returns `200` with the cached prices and the degraded
  flag set; the same stub with a **cold** cache, asserting `200` with fixtures and no
  selections rather than `500`; a pick submission against the same stub, asserting it
  still refuses; and a counting client asserting a `429` produces exactly **one** upstream
  attempt while a `503` still retries.

  Scope boundary: **no schema change, and do not touch the TTL tiers.** The budget
  arithmetic in `config.py` and `tests/test_request_budget.py` is unchanged by this — it
  governs how often a healthy provider is called, which is a different question from what
  happens when an unhealthy one refuses.

- [x] **Batch 49 — A postponed fixture nobody can take off the card** ✅ 2026-08-21 *(Opus)* — `sync_slate`
  (`gameweek.py:352`) says it outright: "Links are added, never removed." A fixture
  postponed after discovery stays on every round that linked it, stays pickable, and stays
  pickable right through the deadline, because nothing between discovery and the evening
  settle sweep is looking. On 2026-08-21 the Scottish Premiership card carried Hibernian v
  Kilmarnock for the following day — a match that had already been called off.

  Nothing upstream of settlement even reads the status. `fetch_slate` (`odds_api.py:380`)
  builds each `SlateFixture` from the event's teams and kick-off and drops the rest on the
  floor, while `_VOID_STATUSES` (`odds_api.py:132`) — which already lists `postponed`,
  `cancelled` and `abandoned` — is consulted only by `_settlement_for`
  (`odds_api.py:746`), hours after the round has been played.

  **Carry the status, then act on it while the round is still open.** `SlateFixture`
  (`odds_provider.py:137`) gains the provider's status; `sync_slate` removes the
  `GameweekFixture` link for any fixture reported void-status, and deletes any pick held on
  it. That puts the member in the one state the game already understands — no pick — so
  they can pick again, the 11:00 reminder job nudges them if they don't, and the selection
  returns to the land-grab.

  **Two deletes, not one.** `Pick.fixture_id` and `Pick.gameweek_id` cascade from
  `fixtures` and `gameweeks`, but `GameweekFixture` (`models/gameweek.py:87`) is a
  composite-key join with no cascade to picks. Deleting the link alone leaves the pick
  alive and pointing at a fixture no longer on its round: gone from the screen, still found
  by settlement. Both rows go, in that order.

  **Stop at the lock.** A member who picked before the deadline did everything right and
  has no way to respond once it passes, and deleting their pick then would make them
  indistinguishable in the standings from someone who never picked at all. `void` already
  means "scores nothing rather than counting as a loss" (`models/pick.py`, `scoring.py:77`)
  and settlement already writes it for exactly this status — so **the locked case needs no
  code**. Removal must simply refuse any round whose `locks_at_utc` has passed. Refresh
  runs 09:00 and 13:00 against a 14:30 lock (`scheduler.py`), so a Saturday-morning
  postponement is caught and a 14:00 one is not; the late one becomes a `void` at
  settlement, which is the right answer rather than a gap.

  **Never infer a postponement from absence.** `discover_fixtures` skips any date the
  provider returns nothing for (`gameweek.py:554`), and a partial or failed fetch is
  indistinguishable from a quiet one. Removal keyed on "the fixture vanished from this
  refresh" would let a single provider hiccup strip a whole round of live picks. Only an
  explicit status removes anything. The price is that a postponement the provider signals
  by *dropping* the event goes uncaught before lock — settlement voids it, exactly as
  today.

  **Tell the member.** A pick that silently disappears is worse than the postponement.
  `send_notification` takes a free-form `data.type` (`notification_triggers.py:84`), so
  `"fixture_postponed"` needs no enum value and no migration; deliberately *not* an
  `ActionType`, which is a Postgres enum and would.

  Confirm before implementing: whether odds-api.io returned that Hibernian fixture with
  `status: "postponed"` or simply stopped returning it. Only the first shape is fixable
  here, and it decides whether this batch closes the observed case or merely the general
  one.

  Verification: a provider stub returning one fixture as `postponed` against an **open**
  round holding a pick on it, asserting the link and the pick are both gone and the member
  is notified; the same stub against a **locked** round, asserting link and pick are
  untouched and settlement still voids it; a stub returning an empty slate for a date whose
  round holds live picks, asserting **nothing** is removed; and a fixture linked to two
  rounds — one open, one locked — asserting only the open one loses it.

  Scope boundary: **no migration.** The status is carried on the pydantic `SlateFixture`,
  not stored on `fixtures` — the row stays in the pool because other leagues may still link
  it and settlement still needs it. Do not touch the settle path, and do not change
  `discover_fixtures`' cadence-union behaviour.

- [x] **Batch 50 — What the pick card leaves out** ✅ 2026-08-21 *(Sonnet)* — three small omissions on the one
  screen every member uses, grouped because they are the same file and the same fix
  session, not because they share a cause.

  **The context strip cannot line up with the names above it.** `PickCard.tsx:152` renders
  the clubs as a single inline sentence — `Home` `v` `Away` — while the position-and-form
  strip beneath it (`:159`) is a `grid grid-cols-2` with the away side pushed
  `justify-end`. The names flow by text length; the pips sit at fixed column edges. They
  align only by coincidence, and for most fixtures they visibly don't. Put both rows on the
  same two-column grid so a club's form sits under that club's name by construction.

  **"Your pick" doesn't say which competition.** The summary card
  (`CouponPickPage.tsx:262`) prints the selection, the odds and `home v away`, and stops.
  `CombinedAccaView` already prints `leg.competition` on every leg, so this is one surface
  out of step with its neighbour rather than a missing feature.

  **The points vanish the moment a selection is claimed.** `PickCard.tsx:278` picks exactly
  one of three branches — "taken by X", "your pick", or "win N pts" — so both claimed
  states drop the number. `potentialPoints()` (`lib/coupon.ts:87`) is a pure
  `round(odds × 10)` of the displayed price, so it costs nothing to keep alongside the
  claim state, and it is the figure that tells a member what the game is worth to whoever
  holds it.

  Verification: Vitest on `PickCard` asserting a fixture whose two clubs have differing
  name lengths puts each club's form in its own grid column; that a selection taken by
  another member renders both the taker and the points; that the member's own pick does the
  same; and on `CouponPickPage` that the summary names the competition.

  Scope boundary: **frontend only, no API change.** Everything needed is already on
  `FixtureSlate`. Do not touch the grab mutation or `usePickEditor`.

- [x] **Batch 51 — Football Stats is not a coupon surface** ✅ 2026-08-21 *(Opus)* — the tab reads
  `/leagues/{slug}/football/…` and narrows to the competitions that league plays
  (`league_competitions()`, `football_data.py:247`), which was never what the screen is
  for. A member opens it to look at football, not at the subset of football their coupon
  happens to cover.

  **The data was never league-scoped in the first place.** `pooled_competitions()`
  (`football_data.py:214`) walks every competition in the shared fixture pool,
  least-recently-synced first, and writes `teams` / `matches` / `standings` with no league
  anywhere in them. Only the *read* narrows. So untying is a read-path change with **zero
  extra provider cost** — the 100-requests-a-day API-Football budget is untouched, because
  nothing about what gets ingested changes.

  Serve `/api/v1/football/tables` and `/api/v1/football/results` with no slug, gated on an
  authenticated player rather than `LeagueMemberDep`. The router docstring
  (`routers/football.py`) already concedes the current gate is consistency rather than
  privacy — "a league table is public information".

  **The tab then has to leave the sub-nav.** `CouponSubNav` is explicitly league-bound
  ("Every item stays inside `slug`", `CouponSubNav.tsx:9`), so an untied screen is a
  top-level route: `TabBar.tsx:48` and `TopBar.tsx:35` stop resolving it through
  `predictionsPath(slug, '/football')`, and `LeagueSwitchStrip` comes off the page, where it
  would otherwise be a control that changes nothing.

  **Rename it to Football Stats** while the nav is being edited, rather than twice. Roughly
  79 test assertions mention the string, though most are hrefs rather than labels. Watch the
  mobile tab bar: "Football Stats" beside Home / Coupon / Leagues is the longest label there
  by some margin.

  One honest limit to record in the empty state: the pool holds only competitions some
  league's card has actually covered, so "untied" means every competition we have ever
  ingested, not every competition in Britain.

  Verification: the new endpoints return competitions drawn from the whole pool for a member
  whose league plays one division; they still require authentication; the old league-scoped
  routes are gone rather than left as dead code; and nav tests assert the tab reaches the
  screen without a slug in the path.

  Scope boundary: **no ingestion change and no migration.** `pooled_competitions`,
  `sync_football_data` and the per-run cap stay exactly as Batch 45 left them.

- [x] **Batch 52 — A table that hides the column it exists to show** ✅ 2026-08-21 *(Sonnet)* — the Form column is
  already built and already populated (`LeagueTableCard.tsx:74` and `:103`), and then
  `hidden sm:table-cell` takes it away on every phone. The card's docstring defends that
  trade for played/won/drawn/lost — points must stay visible without sideways scrolling —
  and it is the right call for those four counts and the wrong one for form, which is a
  glanceable five-glyph run and one of the two things a member opens the screen to read.
  Find it room at narrow widths; drop goal difference to `sm` before dropping form.

  **Results are grouped by day alone.** `groupByDay()` (`FootballPage.tsx:154`) buckets on
  the formatted date, so a Saturday reads as one undifferentiated column of eighty matches
  across four competitions — the exact failure its own docstring describes, one level up.
  `ResultEntry` already carries `competition` and `competition_id`, so group by competition
  within each day. Day stays the outer key: it is what a member scans for first.

  Precondition, and worth checking before this batch starts: `run_sync_football_data`'s
  docstring records that on 2026-08-20 the sweep failed all 21 competitions — 18 rejected at
  `/standings` because the free API-Football plan carries no part of the current season, 3
  cups resolving no id. Batch 45 made that failure loud but did not make it stop. If nothing
  is being ingested, this batch improves the presentation of an empty screen.

  Verification: Vitest asserting the form pips are present at mobile width; that results
  render a competition heading within a day and that two competitions on one day produce two
  groups; and that a day with a single competition does not grow a redundant second heading.

  Scope boundary: **frontend only.** No API change — both fields are already served.

- [x] **Batch 53 — Form you cannot open** ✅ 2026-08-21 *(Opus)* — the pick screen draws five W/D/L pips and
  discards the matches behind them, despite already holding them. `TeamContext.recent`
  (`football_data.py:757`) is served on every fixture with each match's opponent, home or
  away, goals for and against, result and kick-off, and it is already typed on the client at
  `types.ts:80`. `FormLine` takes `form: string` and nothing else, so the payload arrives and
  is thrown away on render.

  Make a club's form open to the results it is made of — opponent, score, home or away, date.
  On the pick screen that is **frontend only**: the data is already in the response.

  In the league table it is not. `TableEntry.form` is a bare string with no `recent`, so
  `league_tables()` has to load it the way `fixture_context` already does — `team_form()`
  (`football_data.py:655`) takes a set of team ids and answers in one query, over-fetching
  `limit × teams × 2` rows and trimming in Python, so a whole division costs one statement
  rather than twenty. Add it there and both surfaces share one shape.

  Optional field on `TableEntry`, for the reason Batches 38, 41 and 48 all record: Vercel
  deploys `main` on merge while the API waits for `/ship-prod`, so a required field breaks
  the screen in that gap.

  Verification: a club with five stored matches opens to five rows with the right
  opponent and orientation for both home and away fixtures; a club with none stays inert
  rather than opening an empty panel; the table endpoint returns `recent` for every row in
  one query (assert the count, as `tests/test_football_data.py` already does for the sweep);
  and the disclosure is reachable and labelled for keyboard and screen-reader use, which
  `FormLine`'s existing `role="img"` + `aria-label` will have to change shape to allow.

  Scope boundary: **no new provider call and no migration.** Everything here is already in
  `matches`; this batch only stops discarding it.

- [x] **Batch 54 — A palette that was only ever checked against two of its four surfaces** ✅ 2026-08-22 *(Opus)* —
  `index.css:87` records the contrast work that was done: on-primary and on-accent were
  measured and are ≥ 4.9:1 in both themes. `--text-muted` was not held to the same
  standard, and it fails.

  Measured against each tier the palette itself defines — dark `#7B859B`: `--bg` 5.22 pass,
  `--surface` 4.84 pass, `--surface-elevated` **4.38 fail**, `--surface-overlay` **3.91
  fail**. It was verified on the two lower tiers and shipped, so it breaks precisely where
  a card sits on a card, which is where the pick screen puts every `WIN n PTS` line, the
  competition chip and the inactive tab-bar labels. axe on the live page at 390px finds
  seven failing nodes in dark mode from that one pair.

  **Light mode is worse and is the reason this is one batch rather than a tweak.**
  `--text-muted #8A93A1` fails against *every* light surface — 2.78 on
  `--surface-elevated`, 3.10 on `--surface`, 2.91 on `--bg`. Twenty-one failing nodes on
  the pick screen alone, across five pairs: the muted grey, `#F59E0B` on white at **2.14**,
  `--primary #059669` used as text at 3.54–3.76, and `#28A47E` at 2.81. The amber pair
  carries the most important status line the product has — "You haven't grabbed a
  selection yet" — at 2.14:1.

  Fix the tokens, not the call sites; one pair is wrong in dozens of places and the
  call sites are all correct. Smallest values that clear 4.5:1 on every tier the palette
  defines: dark `--text-muted:#8690A6` (5.06 / 4.52, still distinct from
  `--text-secondary #94A3B8`), light `--text-muted:#666F7D` (4.57 / 4.78 / 5.08). The
  amber and the green-as-text need their own darker light-mode values; `--primary` is
  already `#059669` in light mode *as a fill*, and that is a separate token from primary
  used as text on a light ground.

  Verification: a unit test that computes WCAG contrast from the tokens themselves and
  asserts every text token against every surface token in both palettes — the check that
  would have caught this, and that jsdom cannot do through axe. Keep
  `test/accessibility.test.tsx` as it is; it is not the wrong test, it just cannot see
  colour.

  Scope boundary: **tokens only, both palettes, no component changes and no API change.**

- [x] **Batch 55 — The app takes zoom away from the people who need it** ✅ 2026-08-22 *(Opus)* —
  `index.html:30` ships `maximum-scale=1.0, user-scalable=no`. It is the single axe
  violation present on every screen audited, axe rates it **critical**, and it is a plain
  WCAG 2.1 AA failure (1.4.4 Resize Text).

  It lands on the audience least able to absorb it. This is a phone-first PWA whose
  central screen is a grid of two-decimal odds set at 10px, and a member with low vision
  cannot enlarge any of it — not the price they are about to freeze, not the countdown,
  not the table. The attribute is almost always there to stop iOS Safari zooming when an
  input takes focus; the fix for *that* is a ≥16px font-size on the inputs, so check the
  inputs before removing it and raise any that are under 16px.

  **The same batch owes the form disclosure a target.** Batch 53 made the five form pips
  open onto the matches behind them, which was right, but measured live the control is
  **70 x 22 CSS px** — under the 24x24 that WCAG 2.2 SC 2.5.8 requires at AA. It is the
  only outright target-size failure in the app. The sub-nav chips (30px) and the account
  avatar (32px) clear 2.5.8 and sit under Apple's 44px guidance; raising them is optional
  and is a judgement call, not a conformance one.

  Verification: assert the viewport meta permits scaling; assert no input renders below
  16px; a Vitest check that the form disclosure's rendered box is at least 24x24. Re-run
  axe against the built app and show the critical violation gone.

  Scope boundary: **frontend only, no API change.** Do not restyle the pick card.

- [x] **Batch 56 — Two halves of account recovery, neither of which works** ✅ 2026-08-22 *(Opus)* —
  Changing a PIN is the thing a member does when they think someone else knows it, and
  `routers/auth.py:344-358` writes the new hash and commits. It does not revoke that
  member's `refresh_tokens`, does not clear `failed_login_count` or `locked_until`, and
  cannot reach the 24-hour access tokens already issued. So the session the member was
  trying to shut out survives, and keeps renewing itself on a 30-day rotating token.
  Rotation that does not end sessions is not rotation.

  The other half never worked at all. `pin_reset_request` (`auth.py:361-380`) looks the
  member up, writes one `log.info`, returns "an admin will be notified to reset your PIN",
  and notifies nobody. There is no notification row, no email, no queue — the only trace
  is a Railway log line, and `railway logs` caps at 500. `LAUNCH_PLAN.md` calls for "an
  admin-operated, one-time PIN reset flow"; what shipped is the message without the flow,
  and the message is untrue.

  These are one batch because they are one journey, and because SEC-04 makes them
  compound: `auth.py:181-199` resets `failed_login_count` only on a *successful* login, so
  once it reaches five, each expiry of `locked_until` buys exactly one attempt and a wrong
  answer re-locks for another fifteen minutes — permanently, at one guess per quarter
  hour. A member who mistypes five times has no way back in and no working way to ask.
  Reset the counter when the lockout expires; keep the window, drop the ratchet.

  Give the reset request somewhere to land that an admin actually sees. The app already
  has `notifications` and a push service; a row addressed to the league's admins reuses
  what exists rather than inventing a channel.

  Verification: changing a PIN revokes every other refresh token for that member and
  leaves the current session working; a revoked token is refused at `/auth/refresh`;
  a reset request creates something an admin can read, and still answers the same generic
  message to an unknown display name; a lockout that has expired admits five fresh
  attempts rather than one.

  Scope boundary: **no new external channel** — no email provider, no SMS. If a
  notification row needs a column, it is additive and forward-only, and it needs a written
  recovery plan under `ship-prod.md` because production has no restore point.

- [x] **Batch 57 — Three things wrong in the file that takes the pick** ✅ 2026-08-22 *(Opus)* —
  All three are in `routers/picks.py` and all three are cheap.

  **A malformed id is a 500.** `fixture_id` on the submit body (`picks.py:58`) and
  `gameweek_id` on the path (`picks.py:174`) are typed `str` and handed to SQLAlchemy
  against `UUID(as_uuid=True)` columns. Verified over HTTP: both answer **500**, while a
  well-formed id that does not exist correctly answers 404. The house already has the
  pattern — `routers/players.py:83-87` wraps `uuid.UUID(...)` in `try/except ValueError`
  and raises 404 — and every other router types its ids `uuid.UUID` and lets FastAPI
  answer 422. This one file is the exception.

  **The deadline is checked before the network call, not after.** `pick_refusal` runs at
  `picks.py:115`, `fetch_odds` goes out at `:127`, the commit lands at `:150`, and nothing
  looks at the clock again in between. The window is however long a third party takes to
  answer, on the one deadline the entire product is built around. `pick_refusal` is
  time-authoritative by design, so re-evaluating it against the same `now` after the
  snapshot costs one call.

  **A pick can outspend the provider.** `config.py:92-119` prices the browse path
  carefully and lands on 28 requests in the tightest hour against a 100/hour allowance.
  The pick path is priced at "one request per fixture" — but `submit_pick` is limited to
  `60/hour` per member (`picks.py:101`), and the 60-second cache only helps a member who
  re-picks the *same* fixture. Sixty changes of mind across sixty fixtures is sixty
  requests; two such members exceed the whole hourly allowance between them, before
  browsing or discovery has spent anything. Deciding between fixtures is what the hour
  before lock is *for*. Derive the per-user limit from the budget the way Batch 35 derived
  the one-off round's, rather than setting it independently.

  Verification: a malformed `fixture_id` and a malformed `gameweek_id` each answer 4xx,
  not 500, and a well-formed absent one still answers 404; a pick whose odds fetch returns
  after the deadline is refused with `PICKS_LOCKED` rather than written; a test that
  asserts the per-user submit limit against the measured provider budget, as
  `tests/test_request_budget.py` already does for the browse path.

  Scope boundary: **no migration, no schema change, no frontend change.**

- [x] **Batch 58 — The rate limits that are decorative, and the ones that are not** ✅ 2026-08-22 *(Opus)* —
  `rate_limit.py:18-23` takes the **first** entry of `X-Forwarded-For` as the client
  address. That value is entirely caller-supplied and Railway appends rather than
  replaces, so rotating the header gives a fresh bucket every request and every IP-keyed
  limit in the app — login at `5/15 minutes`, `pin/reset-request` at `3/hour`, the
  shared-scope provider budgets — is bypassable by anyone who thinks to try. The durable
  per-profile lockout still bounds PIN guessing, which is why this is not higher, but it
  is the only thing standing. Take the rightmost untrusted hop, or a fixed trusted-proxy
  depth counted from the right.

  Four smaller items belong with it, because they are all one file or one header:

  * **No refresh-token reuse detection** (`auth.py:218-258`). Rotation is implemented and
    the old row is revoked, but replaying a revoked token returns a plain 401. Reuse of a
    rotated refresh token is the signature of theft; the standard response is to revoke
    the family. Today the thief and the victim simply race.
  * **The correlation ID is attacker-controlled, unbounded and reflected**
    (`middleware.py:16-20`). Accept it only if it parses as a UUID, else mint one.
    Confirmed reflected in production response headers.
  * **`refresh_tokens` is append-only.** Every login and every refresh inserts a row and
    nothing ever deletes expired or revoked ones, on a Supabase Free project. The
    scheduler already runs periodic work; this is one more job.
  * **No weak-PIN policy** and **no `Cache-Control: no-store`** on authenticated JSON.
    Roughly a quarter of human-chosen four-digit PINs fall in about twenty values, so the
    effective keyspace is far under 10,000; a blocklist costs nothing.

  Verification: a spoofed `X-Forwarded-For` no longer earns a fresh login bucket; a
  replayed refresh token revokes the family and the test asserts the family is gone; a
  non-UUID correlation ID is replaced rather than echoed; the prune job removes expired
  rows and leaves live ones; a blocklisted PIN is refused at set time.

  Scope boundary: **no change to the lockout window itself** — that is Batch 56's, and the
  two must not both edit it.

- [x] **Batch 59 — Twenty-nine advisories, three packages, one real upgrade** ✅ 2026-08-22 *(Opus)* *(part: cryptography + python-dotenv landed; the FastAPI/starlette upgrade split out to Batch 61)* —
  An OSV query over the 130 pinned packages in `requirements.txt` hits three, all runtime:
  **starlette 0.37.2** (13 advisories, 3 HIGH), **cryptography 46.0.3** (4 HIGH), and
  **python-dotenv 1.0.1** (1, not reachable — the app only reads .env). The full report is
  `docs/review/2026-08-22/osv-python-advisories.txt`.

  The one that matters on its merits is CVE-2026-48710: missing Host-header validation
  poisons `request.url.path` and bypasses path-based checks. The multipart DoS pair
  (CVE-2024-47874, CVE-2025-54121) is not reachable — no route parses a form — and
  CVE-2026-48818 is Windows-only.

  `starlette` is pinned *by* `fastapi==0.111.0`, so this is a FastAPI upgrade rather than
  a line edit, and it has a known trap already documented in the code:
  `routers/auth.py:401-405` explains that `HTTP_413_REQUEST_ENTITY_TOO_LARGE` exists only
  on the pinned starlette and that following the newer deprecation warning turns a local
  warning into an `AttributeError` on the pins. Expect more of that shape.

  On the frontend, `pnpm audit` reports 34, of which almost all are build-time (vite,
  esbuild, @babel/core, brace-expansion, js-yaml) and never reach a browser. The exception
  is **react-router / react-router-dom**: open redirect via backslash in `<Link>` and
  `useNavigate`, rated as leading to XSS. Check whether any redirect target is
  attacker-influenced — the invite and join-by-code paths are where to look — before
  deciding how far to carry the upgrade.

  Verification: the full gate on the pinned toolchain, with the 151 Postgres-backed tests
  actually running; a fresh OSV query showing the runtime advisories cleared; the avatar
  size-cap path exercised, since it is the one that names a starlette symbol directly.

  Scope boundary: **dependencies and whatever their APIs force. No behaviour change.**
  If an upgrade demands a product decision, stop and record it rather than deciding it here.

- [x] **Batch 60 — Make the gate run what it claims to run** ✅ 2026-08-22 *(Opus)* —
  Three decisions compose into a hole. `conftest.py:38-41` skips Postgres-backed tests
  when `DATABASE_URL` is unset; `batch-verify.md` treats the database run as conditional;
  `phase-closeout.md` merges, ticks and **pushes `main`** while saying "Do not poll CI".
  So the routine gate is **509 passed, 151 skipped**, and the skipped set is the HTTP pick
  flow, settlement, the scheduler jobs, slate persistence, seeds and all four migration
  tests. A batch can go green, merge and auto-deploy the web app to production without the
  core game logic having executed once.

  With a `pgserver` instance and `alembic upgrade head` the same suite is **660 passed, 0
  skipped in 88 seconds**. That is the entire cost.

  **The documented toolchain cannot run the suite at all.** `AGENTS.md` and
  `batch-verify.md` point at app-starter's venv, which has no Pillow — Batch 44's
  dependency — so ten modules fail collection with `ModuleNotFoundError: No module named
  'PIL'`. A dedicated venv built from `requirements-dev.txt` fixes that *and* pins ruff
  0.5.4 and mypy 1.11.0 exactly, retiring the four paragraphs `batch-verify.md` spends
  apologising for the divergence. Both pass clean on the pinned versions.

  Make the database run the default rather than the exception, give the repo a venv of its
  own, and say in `phase-closeout.md` what the push actually does.

  Verification: a documented one-command local gate that starts the database, migrates,
  and runs everything with zero skips; `batch-verify.md` and `AGENTS.md` updated to match;
  a clean checkout can follow the docs and get a green suite.

  Scope boundary: **tooling and documentation only. No src/ change.**

- [x] **Batch 61 — The framework upgrade, and the two decisions inside it** ✅ 2026-08-25 *(Opus)* — split out of
  Batch 59, which raised `cryptography` and `python-dotenv` and stopped there. The remaining
  advisories are all `starlette 0.37.2`, pinned by `fastapi==0.111.0`, and every one of them
  is either unreachable or low-reachability here: the multipart DoS pair (CVE-2024-47874,
  CVE-2025-54121) needs a route that parses a form and there is none, CVE-2026-48818 is
  Windows-only, and CVE-2026-48710's Host-header path poisoning matters most to apps doing
  path-based authorisation in middleware, which this one does not — auth is a per-route
  dependency.

  So this is hygiene rather than an emergency, and it is a batch of its own because **it was
  built and it does not merely work**. On `fastapi 0.141.1 / starlette 1.6.0 / pydantic
  2.13.4` (the resolution is forced: FastAPI 0.141 requires pydantic ≥ 2.9) the suite runs
  **684 of 687**, and the three failures are decisions:

  * **`HTTPBearer` now answers 401 where it answered 403** for a caller with no credentials.
    That is correct — RFC 7235 reserves 403 for an authenticated caller who is forbidden —
    and it is a **client-visible contract change**: `lib/api.ts:72` treats 401 specially,
    attempting a silent refresh and then redirecting to `/login`. Decide what an anonymous
    caller should now experience before changing it, and remember the web app deploys on
    merge while the API waits for `/ship-prod`, so the two halves see different codes in
    between. `test_avatar.py:508` and `test_football_router.py` assert the old value.
  * **`test_wire_datetimes.py`'s model walk finds nothing under pydantic 2.13** — the
    assertion is `{...} <= names` against an empty set. That test is the guard on Batch 43's
    fix, the one that stopped a 14:30 London lock rendering as 13:30. Its introspection has
    to be rewritten against the new API, and it must be *seen to fail* on the old bug
    afterwards, or the guard is retired without anyone noticing.
  * `HTTP_422_UNPROCESSABLE_ENTITY` and `HTTP_413_REQUEST_ENTITY_TOO_LARGE` are deprecated in
    favour of `..._CONTENT`. `routers/auth.py:401` documents the reverse trap — following the
    newer name on the *old* pins is an `AttributeError` — so the rename can only land
    together with the upgrade, never before it.

  Verification: the full gate on the new pins with zero skips; the datetime-wire guard
  rewritten and demonstrated to fail on a naive-UTC regression; a decision recorded for the
  401/403 change with the web client updated in the same batch if it needs to be.

  Scope boundary: **dependencies and whatever their APIs force. No behaviour change beyond
  the 401/403 decision, and that one is deliberate and recorded.**

- [x] **Batch 62 — The half of the palette Batch 54 could not fix** ✅ 2026-08-22 *(Opus)* — Batch 54
  corrected `--text-muted` and left six light-mode failures standing, recorded as needing a
  design decision because one value provably cannot be both a legible ink and a legible
  fill: on white, text needs relative luminance ≤ 0.183 and a fill under the near-black
  `--on-primary` needs ≥ 0.208.

  The decision turned out to be mechanical. Tailwind scales colours per *utility*, so
  `theme.extend.textColor` sends every `text-*` to a new `-ink` token while `bg-*`,
  `border-*`, `ring-*`, `fill-*` and `stroke-*` keep reading `colors` untouched — no fill,
  chip, badge or medal moves. Done in the config rather than across 179 `text-primary` call
  sites, because that diff would say nothing and this one says the thing that is true.

  Dark mode barely diverges (only `--error` was failing, on the two upper tiers). Light mode
  is where the work was: primary, success, warning, accent, error, gold and bronze all failed
  as text, `--warning` worst at 2.86 while carrying "You haven't grabbed a selection yet".

  Verification: axe on the live pick screen at 390px reports **zero violations of any rule in
  both themes** (light was 6). `contrast.test.ts` asserts the inks clear AA on every surface,
  the fills still carry legible `--on-primary` / `--on-accent`, and no ink is orphaned.

  Scope boundary: **tokens and the Tailwind colour scales only. No component changed.**

- [x] **Batch 63 — The product had no way to make an account** ✅ 2026-08-22 *(Opus)* — sharing the app's
  URL sent the recipient to a sign-in form asking for a display name and PIN they could
  never obtain. There was no account-creation path anywhere: `routers/auth.py` exposed
  login, refresh, logout, profile update, PIN change and PIN reset request and nothing
  else, and `Profile` rows were built in exactly two places, both in `seeds.py`. The
  `/join/:token` invite link was worse than the front door, not better — it recognised the
  token and then told the recipient to ask their admin for credentials no flow could issue.

  ADR 0001 proposed a fix on 2026-08-01 and was never implemented. This batch does not
  build it. The owner's 2026-08-22 decision is **open self-serve registration**:
  `POST /api/v1/auth/register`, unauthenticated, no invite, no join code, returning the
  same `TokenResponse` login returns so the caller lands signed in. ADR 0001's join-code
  gate is rejected because the join code gates league *membership* and that gate already
  exists at `POST /leagues/join-by-code`; binding account creation to one league's code
  makes the second league a special case in a product that is now per-league, and asks an
  invite recipient for two secrets to walk through one door. Registration therefore creates
  an **account only** and joins no league. Recorded as ADR 0008, which supersedes ADR 0001.

  What the decision costs is load-bearing and is stated in the code: `display_name` is
  globally unique *and* is the login identifier, and there is no email or phone anywhere on
  `Profile`. The first person to claim a name owns it across every league, permanently, and
  the only recovery is `pin/reset-request` paging a site admin (Batch 56). The guards that
  stand in for the verification this model does not have are the feature, not refinements
  to it: a named `REGISTER_LIMIT` of `5/hour` keyed on Batch 58's proxy-aware
  `client_address`; `PUBLIC_SIGNUP_ENABLED`, which closes registration without a deploy;
  case-insensitive uniqueness that **includes soft-deleted rows**, because `deleted_at` must
  not release a name to a stranger; the `IntegrityError` caught behind that pre-check so the
  loser of a concurrent race is told to pick another name rather than shown a 500; a charset
  and 2-32 length bound, since the name is typed back in at every sign-in and anything
  unreproducible from a keyboard is a lockout waiting to happen; and `is_weak_pin`.

  No migration and no new column. No audit row either: `profiles.created_at` already records
  that an account was made and when, and a new `ActionType` means `ALTER TYPE ... ADD VALUE`,
  which cannot be undone against a production database with no restore point (owner's
  2026-07-30 deferral).

  The client half is every surface that said the opposite. `/register` is routed and ships
  eagerly beside `/login`, because it is now half of what a shared link leads to. `login`
  and `register` were collapsed onto one `establishSession`, so a new account cannot inherit
  the previous member's cached screens. `next` is threaded through both doors so an invite
  survives the trip. `JoinPage` leads with **Create account**; `WelcomePage` and
  `BrowserOnboarding` no longer promise that an admin will provide your details.

  Two defects were found while closing this out rather than after. The post-registration
  redirect's open-redirect guard had no test — `next` is read straight off a URL anyone can
  send, and a protocol-relative `//host` is a path to the router but an absolute origin to
  the browser, so without it a shared link could hand a member who has just authenticated to
  another host; proved load-bearing by mutation before the test was kept. And a 429 read as
  a validation failure: the limiter answers `{ error: ... }` where the client read
  `{ detail: ... }`, so an honest household behind one NAT was told "could not create your
  account" and invited to retry against a limit it had already spent.

  Verification: `scripts/ci-local.sh` PASS (11 checks) — 33 backend test cases and 17
  frontend tests over this endpoint, plus a browser end-to-end account creation on the
  desktop and mobile paths.

  Scope boundary: **account creation only. League joining, `max_members`, the roster
  bootstrap and the invite token are untouched.** Consequence recorded and left for the
  owner: a league whose `privacy` is `public_request` or `public_open` is discoverable and
  joinable, and the population that can reach it changed from "members the operator
  provisioned" to "anyone with an account". `the-coupon` is `private` and unaffected; the
  `test` league is `public_open`, and the 2026-08-20 decision to leave it in place was taken
  while account creation was closed.

- [x] **Batch 64 — The card offered five games that were not being played** ✅ 2026-08-22 *(Opus)* — on the
  first live Saturday, odds-api.io served the entire Scottish Premiership round as
  `pending` while the matches were postponed or already moved to 15 September, and Bet365
  was still quoting prices on every one of them. Rangers v St Mirren, St Johnstone v
  Celtic, Hibernian v Kilmarnock, Motherwell v Aberdeen and Falkirk v Hearts all reached
  members' cards, and a member's Motherwell pick had to be returned by hand.

  Batch 49's `_drop_voided_fixtures` never fired, and was never going to. It waits for the
  odds provider to report a void status, and the odds provider did not know — its `/events`
  status lagged the real world by the whole weekend. The existing filter was honest about
  what it knew; what was missing was a **second opinion**. FotMob already ships in
  production for tables and results, needs no key, and did know.

  `verify_slate` (`src/services/slate_verification.py`) runs once per shared fetch in
  `discover_fixtures`, before the per-league loop, so two leagues on one window share the
  cross-check exactly as they share the fetch. It writes `"postponed"` — a word already in
  `VOID_STATUSES` — onto fixtures it confirms are off, and then does nothing else: the
  existing link filter never adds them, and `_drop_voided_fixtures` takes them off an open
  round and returns the picks with the notification it already sends. No new removal path,
  no migration, no new column.

  **Two conditions, not one, and this is the whole batch.** A fixture is off when
  `status.cancelled` is true **or** it is not listed on the slate's date. A date-only check
  is what let Rangers v St Mirren and St Johnstone v Celtic through a first attempt at this
  fix: FotMob keeps a postponed match's **original** `utcTime`, so on date alone a
  postponement is indistinguishable from a healthy fixture. Checking `cancelled` alone
  would miss a quiet reschedule. Recorded here because the failure was silent and looked
  exactly like success.

  **Bookmaker prices are not evidence**, and reasoning from them delayed the diagnosis by a
  pass. A price says a match is *upcoming*; it says nothing about whether it is upcoming
  *today*.

  **Failing open is the safety property, not a caveat.** A false positive deletes a real
  fixture off a live card and returns a pick from a member who did nothing wrong and may
  not re-pick before the lock — strictly worse than the phantom it would prevent. So an
  unresolvable competition, an unmatched pair of names, or a failed request all leave the
  card exactly as the odds provider gave it. Name matching goes through `team_matching`'s
  alias layer rather than a bare token score, which is load-bearing: it rates "RC Warwick"
  against "Racing Club Warwick" at 0.83 where the naive scorer written first gave 0.33 and
  would have deleted a real game. Both ends of a fixture must clear `PAIR_THRESHOLD`
  (0.80), which is what makes the subset trap safe — "Rangers" scores 0.95 against "Queens
  Park Rangers", and only the away side tells them apart. Where several listings match, the
  **date** chooses rather than the name score, or a home-and-away pair in one season would
  make every home game read as moved.

  Verification: `scripts/ci-local.sh` PASS, 16 new backend test cases, and — the check that
  mattered — a run against the live production card: of **137 real fixtures it marked 8
  off, all 8 of them ones already removed by hand, and condemned nothing that was on**.

  Scope boundary and a known gap the batch does not close: **FotMob carries neither NI
  Championship 1 nor the English non-league tiers** (National League North/South feeders,
  Northern Premier, Southern League). Those fail open every week, not just this one — four
  of the twelve fixtures removed by hand on the day were in exactly that position and the
  cross-check cannot see them. A hand-removal there is still undone by the next
  `refresh-slate`, because `sync_slate` only ever *adds* links and nothing persists the
  judgement: there is no status column on `fixtures`. Verified by running the real job
  against production and rolling back — 10 of 12 hand-removed fixtures re-linked to both
  leagues, 90 minutes before the lock.

- [x] **Batch 65 — The week ends at the lock, and it should end at the results** ✅ 2026-08-23 — the first
  member-reported problem of the post-launch batches (owner, 2026-08-23): "the leagues seem
  to jump straight to the next week as soon as the picks are locked". They do, and there are
  **two independent causes**. Fixing either one alone leaves the complaint half-standing, so
  they belong in one batch.

  **The ordering.** `current_round_order` (`src/services/gameweek.py:226`) ranks a round top
  when it is accepting picks *right now*, tie-broken by whichever locks soonest.
  `accepting_picks` calls a round claimable when its status is pickable, its
  `picks_open_at_utc` is null **or** past, and its lock is ahead. Discovery runs daily at
  06:00 over `slate_horizon_weeks`, and for a league with no `pick_open_offset_minutes` it
  writes next week's round `open` with `picks_open_at_utc = NULL` — which satisfies
  `accepting_picks` the instant the row exists. So from Sunday onwards *both* rounds are in
  the top tier and only the soonest-lock tiebreak keeps this week in front. At 14:30 on
  Saturday that tiebreak stops applying and the league jumps a week, mid-afternoon, with its
  own games still being played.

  **The settings.** `models/gameweek.py:53` states it plainly: "Neither instant is re-derived
  once a round exists: a window change applies to rounds discovered from then on." That is
  the owner's second sentence — an announced opening "applies to each round not just one".
  An admin who sets the offset today changes nothing about the rounds already discovered
  ahead of them, which for a `slate_horizon_weeks` horizon is every round they can currently
  see. The setting appears to do nothing for weeks.

  The fix is a tier above the accepting tier for a round that has **locked and not yet
  settled** — the one being played — and re-derivation of `picks_open_at_utc` and
  `locks_at_utc` for every future round of a league whose window settings change, bounded to
  rounds that have not locked. A locked round already open to nobody is not competing with
  anything for the member's attention; a round in play is what they want to look at.

  **A round that never settles must not pin the league forever**, and that is the load-bearing
  constraint rather than a caveat. Settlement sweeps at 18:00, 20:00 and 22:00 daily and a
  fixture the provider never resolves leaves picks pending indefinitely — Batch 64's phantom
  Scottish Premiership round is exactly that shape. So the in-play tier needs an expiry
  measured from the window's end, after which the round stops outranking a claimable one.
  Pick the bound from the settlement cadence, not from taste, and state it in a test.

  **Both call sites move together or Home and the Coupon tab disagree.** `current_round_order`
  is deliberately returned as ORDER BY clauses rather than applied, because it has two
  callers — `latest_gameweek` per league and a window function over many leagues in
  `routers/me.py` — and its own docstring records that they have to move in step. A change
  here that misses `me.py` puts the home card and the coupon on different rounds, side by
  side, in one glance.

  Verification: `scripts/ci-local.sh` PASS; a test that walks one league across a full cycle
  — scheduled, open, locked, in play, settled, next round opening — and asserts which round
  is current at each step; a test that a settings change re-derives unlocked rounds and
  leaves locked ones alone; a test that an unsettled round stops outranking a claimable one
  past the bound; and the `me.py` window function asserted against `latest_gameweek` on the
  same fixture data.

  Scope boundary: **ordering and re-derivation only.** What the screen renders in each state
  is Batch 67, and live scores are Batch 72.

- [x] **Batch 66 — A member who forgets their PIN has no way back in** ✅ 2026-08-23 — not on the owner's
  list, found while scoping Batch 69 (2026-08-23), and moved ahead of everything else on it
  because it is live and it strands people.

  Batch 56 made `pin/reset-request` truthful. It had promised "an admin will be notified" and
  notified nobody; it now writes an audit row and pushes every active site admin. **The
  notification is real and the action behind it does not exist.** The push sends the admin to
  `data={"url": "/settings"}` — their own settings page — because there is nowhere else to
  send them. `routers/auth.py:672` is the whole recovery path a member has, and exactly one
  endpoint in the API uses the `AdminUser` dependency: avatar removal at `auth.py:867`. There
  is no admin PIN reset, no unlock, and no screen. The audit row is durable and unread, which
  is the same silence Batch 56 set out to end, one table further along.

  The reference implementation is `wc_2026_predictor/apps/api/src/routers/admin.py` and
  `apps/web/src/pages/admin/`, which carry `POST /players/{id}/reset-pin`,
  `POST /players/{id}/unlock`, `GET /players`, `DELETE /players/{id}`, invite list/revoke, and
  a league list with join-code rotation, surfaced as a role-gated group in the More menu. This
  batch ports the people half: **Players, Invites, All Leagues**, plus the `/admin` route group
  and the `role === 'admin'` gate on `TabBar`.

  **An admin PIN reset must revoke every refresh token for that member.** Batch 56 established
  this for a member changing their own PIN — the old behaviour wrote the new hash and left
  every existing session renewing itself for thirty days, so a stolen session outlived the
  credential it was opened with. An admin-issued reset is the same act performed by someone
  else and inherits the same rule; writing it as a new endpoint is exactly how that gets
  forgotten.

  Two decisions, taken by the owner on 2026-08-23 and recorded here rather than left to the
  implementation. **An admin reset clears the credential and forces set-on-next-login**; it
  does not mint a temporary PIN. No secret passes through the admin, there is no interim value
  to be shared or reused, and the member chooses their own — which also means the reset path
  writes no hash at all and the existing charset rules keep applying at the point the member
  sets one. **`DELETE /players/{id}` soft-deletes**, setting `deleted_at` and keeping the
  member's settled picks so past leaderboards stay as they were played. Their display name
  stays reserved as a consequence, not an oversight: `display_name` is globally unique, is the
  login identifier, and Batch 63's case-insensitive uniqueness check **includes soft-deleted
  rows** specifically so a departed member's name cannot be re-registered by someone else.
  Freeing the name would mean reversing that, which is a different decision from deleting a
  player and is not in this batch.

  Verification: `scripts/ci-local.sh` PASS; a test that an admin reset revokes the target's
  refresh tokens; a test that every new endpoint refuses a non-admin caller; a test that the
  reset-request push now points at a screen that exists; and the journey walked end to end —
  member requests, admin is paged, admin acts, member signs in.

  Scope boundary: **people and access only.** Dashboard, sync and results are Batch 69.

- [x] **Batch 67 — What a round looks like once it has been played** ✅ 2026-08-23 — the owner's second and
  seventh points (2026-08-23): between one round ending and the next opening, show "the
  completed state of this week's overall coupon and how you did individually", and a completed
  gameweek should "show the result from the coupon when scrolling back through them".

  Batch 65 makes the right round current; this decides what it renders. Today
  `CombinedAccaView` shows a won/lost badge per leg and an "All legs won" line, and
  `Coupon.all_won` is null until settlement — which is the outcome but not the **result**. The
  member wants the scoreline.

  **The scoreline is not on `fixtures`, and that is the whole cost of this batch.** The fixture
  table carries `provider_event_id`, `home`, `away`, `kickoff_utc`, `competition` and
  `competition_id`, and no goals of any kind; the odds provider settles in market/outcome terms
  (`EventSettlement` carries `settled_markets` and `outcomes`, no scores). Scores live on
  `matches`, on the football-data side, keyed by `teams` rows rather than by the fixture's name
  strings. So a coupon leg reaches its scoreline only through a name-based join, which is the
  same problem Batch 64 solved for the FotMob cross-check and should reuse the same tool:
  `team_matching`'s alias layer, both ends over `PAIR_THRESHOLD`, date choosing between
  candidates. **A wrong join here prints a false scoreline against a real member's pick**, so
  it fails to *no score shown* rather than to a guess, exactly as Batch 64 fails open.

  Whether to persist the resolved link or resolve it per read is the batch's one real design
  decision. Resolving per read costs a join on a screen that is not hot; persisting adds a
  column and a backfill but makes the answer stable. Record the choice.

  The individual half — "how you did" — needs no new data: `Pick.status` and
  `points_awarded` are already written by settlement, `standings` already ranks, and
  `GameweekMember` already exists on the slate response. It needs a place to appear.

  Verification: `scripts/ci-local.sh` PASS; a settled round rendering each leg's scoreline with
  its won/lost outcome; a leg whose match cannot be resolved rendering the outcome with no
  score and no error; the member's own row distinguished; and the completed view reachable by
  scrolling back to any settled round, not only the most recent.

  Scope boundary: **settled rounds only.** In-play scores are Batch 72.

- [x] **Batch 68 — Two rounds that were played before the app was watching** ✅ 2026-08-24 — the owner's
  first and eighth points (2026-08-23): backfill the last two weeks' results into a league,
  and correct a member's pick for the round of 22 August.

  Mostly data, but it carries one finding worth recording because it closes off an approach
  that looks obvious. **odds-api.io cannot supply retrospective prices.** `odds_api.py:494`
  already documents it, verified 2026-08-04: once a fixture settles, `/odds` returns it with
  `status: "settled"` but no `scores` key and no bookmakers, and `/odds/multi` drops it
  entirely. Both endpoints carry only what is still priced. No amount of the provider's hourly
  budget produces a historic price, so there is nothing to probe and nothing to spend.

  That makes the odds an **input to this batch, not an output of it**. The owner holds a
  screenshot covering one of the two rounds. The other has no automated source, and since a
  winning pick scores `round(odds × 10)` (`services/scoring.py:48`), an invented price is an
  invented leaderboard position. **The batch does not proceed on a guessed odd.** The
  alternatives are a price the owner can evidence, or that round landing settled but unscored,
  and which one is an owner decision to be recorded here before any row is written.

  What has to be written, in order: the `gameweeks` rows with their real `starts_on` and
  `locks_at_utc`, the `fixtures`, the `gameweek_fixtures` links, then one `pick` per member
  carrying `odds_at_pick`, `status` and `points_awarded`, then the gameweek flipped to
  `settled` with `settled_at`. **Standings need no repair** — `standings_by_league` aggregates
  live from `picks` on every read, so there is no derived table to rebuild and no risk of one
  disagreeing with its inputs.

  Verification: every backfilled pick's `points_awarded` recomputed independently against
  `points_for(odds)` rather than trusted from the insert; the league's leaderboard compared
  against a hand-tally of the two rounds; the coupon for each backfilled round rendering the
  same legs the screenshot shows; and a written note of which odds are evidenced and which,
  if any, are not.

  Scope boundary: **one league, two rounds, one corrected pick.** Not a general import path —
  that is Batch 69's manual-results screen.

  **Deliberately out of the 65→72 sequential run** (owner, 2026-08-23). It is the only batch
  on the list that cannot start without an input the owner has to supply, and nothing else
  depends on it, so an unattended run skips it and continues rather than halting on it. It is
  worked interactively once the odds exist.

- [x] **Batch 69 — The operational half of the admin console** ✅ 2026-08-23 — the rest of the owner's sixth
  point (2026-08-23), after Batch 66 takes the part that strands members.

  Ports **Dashboard**, **Sync** and **Results** from `wc_2026_predictor`: active members,
  upcoming locks per league, rounds sitting locked and unsettled, recent audit, scheduler
  status; per-job status and manual trigger for discovery, slate refresh, settlement and the
  football sync; and pending results with manual entry and override.

  The value is measurable in work already done by hand. Batch 64 opened with a Motherwell pick
  returned manually and twelve fixtures removed manually; Batch 68 is a backfill performed
  directly against the database. Every one of those is this screen.

  **A manual sync trigger spends a shared, rate-limited budget**, and the button must say so.
  odds-api.io allows roughly 100 requests an hour across the whole deployment and the
  scheduler's own jobs are sized against it; an admin refreshing a slate by hand at 14:00 on a
  Saturday can 429 the refresh that matters. Batch 57 sized `PICK_SUBMIT_LIMIT` against the
  measured spare budget for exactly this reason. The trigger needs its own limit, and the
  screen needs to show what a run will cost before it is pressed.

  There is one gap this batch can close that Batch 64 explicitly could not. FotMob carries
  neither NI Championship 1 nor the English non-league tiers, so a phantom fixture there fails
  open every week, and a hand-removal **is undone by the next `refresh-slate`** because
  `sync_slate` only ever adds links and no status column on `fixtures` persists the judgement.
  An admin removal that writes a durable status is the missing half. Whether that belongs here
  or in its own batch depends on whether it needs a migration — decide before starting, and if
  it does, split it out.

  Verification: `scripts/ci-local.sh` PASS; every endpoint refused to a non-admin; a manual
  settlement producing byte-identical `picks` rows to the scheduled path on the same input; the
  sync trigger's rate limit asserted against the measured provider budget the way Batch 57
  asserts the submit limit; and the dashboard's "unsettled rounds" count checked against a
  round deliberately left pending.

  Scope boundary: **read, trigger and correct.** No new scheduled jobs.

- [x] **Batch 70 — What kind of picks are people actually making** ✅ 2026-08-23 — the owner's fifth and
  ninth points (2026-08-23): cumulative odds and average odds pick on the league table, the
  same figures on the profile page, and whatever else is worth showing.

  These are one change rather than two. `services/scoring.py:228`'s `Standing` is the single
  ranking rule in the codebase — `standings_by_league` is read by the leaderboard, by
  `routers/players.py`'s profile and by `routers/me.py`'s cross-league summary, and its
  docstring records that this is deliberate so the three can never disagree. Add the columns to
  the aggregate once and every surface gets them, including the two the owner did not ask
  about.

  Beyond the two requested, the figures worth adding are the ones that separate two members on
  the same points: **points per pick played** (the same total from fewer rounds is a better
  record), **best single return**, **win rate**, and a **favourite/longshot split** — the share
  of picks below and above some odds line — which is the number that actually answers "what
  kind of picks is this person making". A longest-streak figure is tempting and is deliberately
  left out: it needs ordered history rather than an aggregate, which is a second query on a
  path that currently costs one.

  **Void picks are the decision to record.** `_SETTLED` counts won, lost *and* void, so a
  postponed fixture already sits in `picks_played` and drags a cumulative-odds total upward for
  a pick that never ran. Cumulative odds and average odds should almost certainly exclude void
  while `picks_played` keeps counting it — but the two figures then have different
  denominators, and a leaderboard that does not say so is lying quietly. Say so in the UI.

  **Every new field ships additive with a default.** Vercel deploys the web app from `main` on
  merge while the API waits for `/ship-prod`, so a required field breaks the leaderboard in the
  gap — the trap Batches 38, 41 and 48 each recorded, and the reason `odds_degraded` and
  `taken_at` are shaped the way they are.

  Verification: `scripts/ci-local.sh` PASS; each new figure computed independently in a test
  rather than asserted against its own SQL; a member with a void pick asserted to have the
  intended denominator on both figures; and the leaderboard, profile and home summary asserted
  to agree on one fixture set.

  Scope boundary: **`Standing` and the three surfaces that read it.** No new tables, no history
  endpoint.

- [x] **Batch 71 — Football Stats opens expanded and shows part of the results** ✅ 2026-08-23 — the owner's
  third and fourth points (2026-08-23), two small independent defects on one screen.

  The first is one line. `FootballPage.tsx:118` passes `defaultOpen={index === 0}` with a
  comment explaining that thirty divisions would otherwise open at once — true, but the answer
  is all of them closed, not one of them open. The owner wants the screen collapsed on open.

  The second needs diagnosis before a fix, and the batch must not skip it. **The prime suspect
  is the read cap, not the ingestion.** `/football/results` returns
  `football_recent_results_limit` — 20 — as a flat global cap: `recent_results`
  (`services/football_data.py:628`) orders every finished match across every pooled competition
  by kickoff and takes the newest twenty. One busy Saturday across thirty divisions is well
  past twenty matches, so every other competition falls off the end and the screen reads as
  "partially there" while being exactly what it was asked for. The ingestion side looks
  healthy by comparison — the sweep covers 30 competitions a run over a 30-day lookback — but
  Batch 45 is the reason to check rather than assume: that job returned success for weeks while
  carrying nothing, and only the summary line knew.

  So: confirm which it is against production data first, then fix. If it is the cap, a flat
  limit is the wrong shape regardless — results grouped by day want a *date* window or a
  per-competition allowance, not a global row count.

  Verification: `scripts/ci-local.sh` PASS; the screen asserted to render with no competition
  expanded; and, for the results half, a stated measurement of what production actually holds
  before and after, because "looks fuller" is not a verification.

  Scope boundary: **these two defects.** No redesign of the screen.

- [x] **Batch 72 — Live scores while the round is being played** ✅ 2026-08-23 — the remaining half of the
  owner's second point (2026-08-23), phrased there as a genuine question: "potentially live
  state if it is not too much overhead".

  It is not much overhead, and the reason is that the source is already here. FotMob ships in
  production for tables, results and form, **needs no key and has no rate limit to protect**,
  and `services/fotmob.py` already reads every match a competition lists, played or not, with
  its status — the same call Batch 64's `verify_slate` leans on. Nothing new is contracted,
  no budget is spent, and Batch 67 has already built the fixture-to-match join this would read
  through.

  Last on purpose, and separable on purpose: it is the only item on the owner's list that is
  an enhancement rather than a defect, and if the join in Batch 67 proves unreliable for a
  competition FotMob does not carry, this is the batch to drop rather than the one to force.

  **Live scores are display only and must not touch settlement.** The odds provider settles
  picks, in market and outcome terms, through `settle_gameweek`; a second source that also
  moves `Pick.status` is two authorities on one fact and the failure mode is a member seeing
  points awarded and then withdrawn. FotMob may say what the score is; only `EventSettlement`
  says what a pick did.

  Polling belongs on the scheduler, bounded to leagues with a round actually in play, not on
  the request path — the mistake `routers/football.py` opens by describing, where a read path
  that could reach upstream would be exhausted by one member refreshing.

  Verification: `scripts/ci-local.sh` PASS; a test that a live score never writes to `picks`;
  a test that polling stops when no league has a round in play; and a competition FotMob does
  not carry rendering the round without scores rather than erroring.

  Scope boundary: **display during an in-play round.** Settlement is unchanged.

- [x] **Batch 73 — A round can say "open" while it is refusing picks** ✅ 2026-08-25 *(Opus)* — the owner's fifth point
  (2026-08-25), with a second small display defect on the league screens carried alongside it.

  `2-1-hibs` has `pick_open_offset_minutes` unset, so its 29 August round carries no opening gate
  at all and today's badge is telling the truth. Setting the offset is the owner's change and
  needs no code: Batch 65's `rederive_claim_periods` already restamps every unlocked round, so
  the setting applies to each gameweek rather than only to the next one discovered. **But it
  cannot ship first.** `rederive_claim_periods` deliberately does not re-derive `status`, and
  `open_due_gameweeks` only ever flips `scheduled -> open`, never back. Save 720 minutes on that
  league today and the round keeps `status = 'open'` while `pick_refusal` answers
  `PICKS_NOT_OPEN` — `components/GameweekNav.tsx:52` reads the label, so the screen would still
  say **Open** while every pick is refused. That is the defect; the config change is what
  exposes it.

  **The label is not the authority and the screen should stop treating it as one.**
  `pick_refusal` already records that time decides in both directions and that `status` is only
  what the scheduler keeps up with — which means a round is mislabelled for up to an hour after
  either instant passes, at the lock end as well as at the opening. `GameweekSummary` already
  carries `picks_open_at_utc` and `locks_at_utc`, so the badge can mirror `pick_refusal` on the
  client and be right at both ends without a new field. Whether `rederive_claim_periods` should
  *also* flip an unclaimed round back to `scheduled` is a second, narrower question: its
  docstring refuses because a member may already hold a pick on that round, and 2-1 Hibs' 29
  August round holds none, so a flip-back bounded by `pick_count = 0` is defensible. Prefer the
  client fix; treat the flip-back as optional.

  `components/PickOpenSchedule.tsx:32` still tells the admin that a settings change "never
  restamps a round that already exists" — untrue since Batch 65, and it is the text they read
  while making this exact change.

  The second defect is independent of all of the above, paired here on Batch 71's precedent for
  two small ones: `PickShapeLine` renders `avg 2.67 · 0 at 3.00+`. Drop the longshot split and
  name the figure `avg odds selected`. **Both callers change** — the league table and the career
  profile — while `PickShapeGrid` on the player profile keeps its own separate
  `Longshots (3.00+)` figure, which is not in scope. Two tests in `PickShape.test.tsx` assert
  the current string, and the second exists only to prove the label tracks the league's
  configured line, so it loses its subject.

  Verification: `scripts/ci-local.sh` PASS; a test that the badge reads "not open" for a round
  whose `status` is `open` but whose `picks_open_at_utc` is still ahead; the mirror test at the
  lock end; and a test that the standings line renders no longshot split.

  Scope boundary: **the label, not the state machine.** No new setting — the per-league offset
  already exists — and no change to `pick_refusal`, locking or settlement. Setting 720 minutes
  on 2-1 Hibs is the owner's action once this ships.

- [x] **Batch 74 — Four rounds and three members in 2-1 Hibs are called the wrong thing** ✅ 2026-08-25 *(Opus — applied to production 2026-08-26)* — the
  owner's first and fourth points (2026-08-25). Production data, delivered the way Batch 68 was:
  one idempotent script with a dry run, an evidence note under `docs/backfills/`, and nothing
  done by hand.

  **The renumbering reverses Batch 68's decision, and the owner has made that call.**
  `backfill_august_2026.py:462` left 8 and 15 August unnumbered rather than renumber 22 August,
  on the reasoning that members had already been told it was "Gameweek 1". The owner wants the
  season to read 1-4 from 8 August, so 22 August becomes Gameweek 3 and the name people used is
  rewritten. Four rows: `8->1, 15->2, 22->3, 29->4`. No code follows — `next_gameweek_number` is
  one past the season maximum, so the next discovered round takes 5 on its own.

  **The rename changes how three people sign in.** `profiles.display_name` is globally unique
  and *is* the login identifier (`routers/auth.py:374`); the owner chose it over
  `league_memberships.display_name_override`, which is per-league and cosmetic. Craig -> Craig
  Robinson, and two members from a single name to their full name (members A and B in the
  backfill note; names withheld by Batch 155). Checked against production on
  2026-08-25: none of the three target names is held, by a live or a soft-deleted row.
  Consequences to carry rather than discover afterwards — the JWT subject is the player id so
  nobody is signed out, but the **next** sign-in and any forgotten-PIN request need the new name
  and the three must be told; and the freed names become registrable by anyone, which Batch 63's
  case-insensitive reservation otherwise prevents only for deleted members.
  `invites.display_name_hint` and the audit payloads keep the old strings, correctly — both are
  records of what was true then.

  It fails closed, like Batch 68: every round and every profile must resolve to exactly one row
  or the run raises before writing anything.

  Verification: `scripts/ci-local.sh` PASS; the script asserted idempotent by running it twice in
  a test; a test that a target name already in use aborts the whole run before writing; and the
  four rounds asserted to read 1-4 in `starts_on` order afterwards.

  Scope boundary: **one league's rounds, three profiles.** No admin rename screen — nothing in
  the product can change a display name after registration today, which is a real gap and the
  obvious follow-up, but it is not this batch.

- [x] **Batch 75 — The nightly backup pulls the whole database across the internet and throws it
  away** ✅ 2026-08-25 *(Opus)* — found on 2026-08-25 while diagnosing why the Supabase project answers 402
  `exceed_egress_quota`. Not a member-visible defect; a standing cost that buys nothing.

  `scheduler.py:484` runs `pg_dump` at 03:00 UTC every day. Three facts make it waste rather
  than insurance. It is **`--format=plain`** (`services/backup.py:89`), so the dump is
  uncompressed and larger than the 12 MB database it copies. It writes to
  `settings.backup_dir`, which is **`/tmp/the_coupon_backups`** (`config.py:214`), and the
  production service has **no volume mounted** — verified 2026-08-25, `df` shows only `overlay`
  and `tmpfs`, and the directory did not exist at all after that day's two redeploys had wiped
  it. And `docs/runbooks/backup-restore.md:3` already settles what it is worth: *"Supabase
  managed backups/PITR are the production backup source of record. The old application `/tmp`
  backups are not durable enough for launch recovery."*

  So every night the full database crosses the public internet — the API is on Railway, the
  database is on Supabase, and that transfer is metered egress — to produce a file the runbook
  says is not the backup and the next deploy destroys.

  **This is not the fix for the egress restriction and must not be written up as one.** The
  arithmetic does not reach the cap on its own: 12 MB of database and this job put The Coupon
  under roughly 1 GB a month against a 5 GB free-tier allowance, and Supabase meters egress per
  *organisation*, so the consumer may not be this project at all. Removing the job removes a
  cost that returns nothing; finding what actually spent the quota is the owner's dashboard
  question and stays open regardless.

  **Remove the schedule, keep the on-demand path.** `run_scheduled.py:48` exposes the same
  coroutine as `python -m src.run_scheduled backup`, which is the right tool before a risky
  migration and costs nothing on the days nobody runs it. So `services/backup.py`,
  `settings.backup_dir` and `test_backup.py` all stay; what goes is the `add_job` registration,
  and `scheduler.py:478`'s comment anchoring the token prune to "after the 03:00 backup" needs a
  reason that still exists. The `backup_failed` and `backup_downloaded` values in
  `models/notification.py` stay — the manual path still raises the first, and removing an enum
  value is irreversible for the reason `unlock_player` records.

  Verification: `scripts/ci-local.sh` PASS; `test_scheduler.py` asserting `daily_backup` is
  **absent** from the registered job ids rather than merely not asserting it present; and
  `test_run_scheduled.py` asserting the manual `backup` job still runs, so the removal is proved
  to be of the schedule and not of the capability.

  Scope boundary: **one `add_job` call and its comment.** No change to what a backup *is*, no
  change to the restore runbook's conclusion, and no attempt to reduce egress anywhere else —
  if the usage breakdown later points at a real consumer in this project, that is its own batch.

- [x] **Batch 76 — Notifications for the three moments that matter** ✅ 2026-08-26 *(Opus)* — the owner's request
  (2026-08-25). Three triggers the product does not have, and one gap underneath them that has
  to close first.

  `send_notification` is reached from five places and only three are domain events: a pick
  reminder, a postponed fixture, and a member joining (admins only). Nothing fires when picks
  open, and nothing fires when somebody claims a selection — which is the event the game is
  actually built around, the whole coupon being a land-grab.

  **The per-league mute has to reach `send_notification` before anything is stacked on top.**
  `notification_muted` has been a `league_memberships` column since Batch 32, but the only code
  honouring it is a `WHERE` clause inside `members_missing_picks` (`gameweek.py:1165`).
  `send_notification` takes a `user_id` and no league, so it *cannot* check it — which is why
  `fixture_postponed` (`gameweek.py:656`) ignores the mute today. The owner has declined a
  separate opt-out for pick alerts, so this column becomes a member's only recourse against the
  volume below and it must actually work. Add an optional `league_id` to `send_notification`
  and gate on the membership row there; then either drop the now-redundant filter in
  `members_missing_picks` or keep it as the cheaper query, but say which and why.

  **Picks open.** `run_open_gameweeks` (`scheduler.py:228`) already flips `scheduled -> open`
  hourly and returns the rounds it moved; it just tells nobody. Notify every active, unmuted
  member of that round's league. **This depends on Batch 73 and on the owner's config change** —
  `2-1-hibs` has `pick_open_offset_minutes` unset, so its rounds are born `open` at discovery
  (`gameweek.py:177`) and that job will never move one. Until 720 minutes is saved on the league
  there is no opening instant and the trigger is dead code in production. Ship it regardless: it
  is correct for `the-coupon`, which already carries the offset.

  **The reminder fires daily and should fire once.** `current_open_gameweeks`
  (`gameweek.py:1100`) returns every open round whose lock is ahead and the job runs at 11:00
  every day (`scheduler.py:438`, registered at `:551`), so 2-1 Hibs' 29 August round — open
  since discovery — nudges every member without a pick on the 25th, 26th, 27th, 28th and 29th.
  They share a `tag` so the tray collapses them, but each one buzzes the phone. The owner wants
  **one reminder three hours before the lock.** That is a change to which rounds the job selects,
  not to the copy: select on `locks_at_utc` falling in the target window rather than on "open
  with a future lock", and raise the cadence so a three-hour offset can be hit at all — hourly
  against a `T-3h ± 30min` predicate is the cheap shape. `_lock_label`
  (`notification_triggers.py:55`) already renders the deadline on the member's own clock and
  needs nothing.

  **Somebody picked.** The hook is `submit_pick` once the write has landed (`picks.py:198`),
  notifying every other active, unmuted member of the league. The copy carries what the owner
  asked for — who, what, which league, at what price: *"Dave took Arsenal to win at 1.80 in 2-1
  Hibs."* Everything needed is on the row already (`runner_name`, `market`, `outcome`,
  `odds_at_pick`), and **none of it is a disclosure**: `_gameweek_members`
  (`routers/gameweek.py:344`) already serves every member's pick, holder name and frozen price
  to any member of that league, before lock, because the land-grab is unreadable otherwise.

  A change notifies too, with its own copy — *"Dave moved to Celtic at 2.10"* — which is the
  owner's call and the more useful half of the event: a member switching frees their old
  selection back into the grab, and nothing in the product announces that today. `submit_pick`
  updates in place, so the trigger must capture whether the row existed *before*
  `_apply_selection` overwrites it.

  **The volume is accepted, not overlooked.** Twelve members each notifying eleven others is 132
  targeted sends per round in 2-1 Hibs, before changes. The owner has chosen this over a digest
  and over a per-league toggle. Two things keep it survivable and both are required: a collapsing
  `tag` per `(league, round)` so the tray holds one live pick alert rather than a stack of
  eleven, and the mute fix above. Reach is currently 5 active subscriptions across 13 profiles,
  so most of that volume does not land today — a reason to get the shape right now, not a reason
  to relax it.

  Verification: `scripts/ci-local.sh` PASS; a test that a member with `notification_muted` on a
  league receives none of the three and still receives another league's; a test that opening a
  round notifies that league's members and nobody else's; a test that the reminder selects a
  round locking in three hours and skips one locking in three days; a test that a pick notifies
  the other members and never the picker; a test that a *changed* pick sends the move copy rather
  than the claim copy; and a test that the alert carries the frozen `odds_at_pick` rather than a
  live price.

  Scope boundary: **triggers and the mute gate — not the delivery layer, not a new setting.** No
  notification history table: push stays fire-and-forget and a message that misses is still gone,
  which is a real limitation and a separate batch if it ever matters. No new preference beyond
  making the existing per-league mute work. Setting `pick_open_offset_minutes` on 2-1 Hibs stays
  the owner's action, and Batch 73 is a prerequisite for the opening trigger being *visible*
  rather than for this batch compiling.

- [x] **Batch 77 — A round stays labelled `open` before it has opened, and the notification pays for it** ✅ 2026-08-26 —
  found in production on 2026-08-26, the first time a league configured
  `pick_open_offset_minutes` after Batch 65 shipped. Not member-visible; it costs a
  notification that nobody would notice was missing.

  **The defect is a comment that stopped being true.** `rederive_claim_periods`
  (`services/gameweek.py:208`) records why it does not re-derive `status` alongside the
  instants, and gives two reasons. The first is sound and must survive: flipping a round
  back to `scheduled` "would tell members a round they may already hold a pick on has not
  opened yet". **The second is simply false** — it claims `open_due_gameweeks` "re-labels
  on its next run", and that function (`gameweek.py:1049`) selects `status == scheduled`
  only. A round left `open` with an opening instant in the future is never revisited by
  anything, ever.

  The state is reachable exactly one way, and it is the ordinary way. A league with no
  offset has its rounds born `open` at discovery (`gameweek.py:177`). The admin then saves
  an offset, `rederive_claim_periods` stamps `picks_open_at_utc` into the future on every
  unlocked round — correctly — and leaves the label alone. The round now reads `open`
  while `pick_refusal` answers `PICKS_NOT_OPEN`.

  **Until Batch 76 this genuinely bought nothing, which is why the comment survived
  review.** `pick_refusal` reads the instants, so picks were always refused correctly, and
  Batch 73 made the badge read the clock too. Batch 76 changed the arithmetic:
  `run_open_gameweeks` is now the trigger for the picks-open notification, so a round it
  can never select is a round whose league is never told picks have opened. Silent by
  construction — picks are refused correctly, the badge reads correctly, and the only
  symptom is a push that does not arrive.

  **`rederive_claim_periods` must set `status` back to `scheduled` when it stamps an
  opening into the future — but only where the first half of that comment does not
  apply.** The decision the row exists to settle is what "does not apply" means, and the
  honest answer is picks: a round nobody has claimed on can be relabelled freely, and a
  round holding picks cannot, because those picks were made legitimately while it was open
  and telling their owners the round has not opened is worse than a stale label. Recommended:
  revert only when the round holds no picks, and log at info when it declines to, because
  that is the case somebody will eventually have to reason about.

  Note this is the **first backwards status transition in the product**. Every job to date
  moves a round forwards only — `open_due_gameweeks` `scheduled -> open`,
  `lock_due_gameweeks` `-> locked` — and `next_gameweek_number`, settlement and scoring all
  assume monotonic progress. Check nothing keys on that assumption before adding the edge.

  **2-1 Hibs' Gameweek 4 was corrected by hand on 2026-08-26** (`status` set to `scheduled`,
  guarded on `status = 'open'`, a future `picks_open_at_utc`, and zero picks). That is the
  only round known to have been in this state; the fix here is so it does not need doing
  again.

  Verification: `scripts/ci-local.sh` PASS; a test that saving an offset onto a league whose
  round is `open` with no picks leaves that round `scheduled` **and** that
  `open_due_gameweeks` then opens it at the stamped instant — the two halves together, since
  the first alone is satisfiable by a change that breaks the flip; a test that the same edit
  leaves a round holding a pick as `open`; and a test that a locked or settled round is
  untouched either way, which `rederive_claim_periods`' existing bound already guarantees and
  must keep guaranteeing.

  Scope boundary: **`rederive_claim_periods` and its comment.** No change to `pick_refusal`,
  to `open_due_gameweeks`' own predicate, or to what any screen displays — Batch 73 already
  made every surface read the clock, so this is about the label the *scheduler* keys on, not
  the one members see.

- [x] **Batch 78 — Your pick, the combined coupon and the results are three names for one list** ✅ 2026-08-26 — the
  owner's first point (2026-08-26). Three tabs (`CouponSubNav.tsx:6`) that share a shell —
  `PageHeader`, `LeagueSwitchStrip`, `CouponSubNav`, and on two of the three `GameweekNav` — and
  then overlap five more ways underneath it. No defect: everything here renders correctly and a
  member can do everything they could before. The cost is that the same facts are read three
  times in three shapes, and the section is harder to hold in the head than the thing it
  describes.

  **The roster and the acca are the same list.** `GameweekMember` (`types.ts:157`) and `CouponLeg`
  (`types.ts:241`) carry the same seven fields — player name, home, away, competition, market,
  outcome, odds. `MemberRoster` (`MemberRoster.tsx:22`) adds the members who have *not* picked,
  which is real and which the slate genuinely cannot show, because a member with no pick appears
  nowhere in it. `CombinedAccaView` (`CombinedAccaView.tsx:60`) adds the leg index, the scoreline,
  the status, the points and Copy text. Everything else is common. Once a round locks the roster
  is the combined coupon with its numbers taken out. One component, two states.

  **Your own pick renders three times inside one section.** The green summary card
  (`CouponPickPage.tsx:230`), your row in the roster, and your `LegRow` carrying both
  `border-primary` and a `You` badge (`CombinedAccaView.tsx:163`) — four times counting the home
  card, which Batch 79 is about to give more to say.

  **The tab named Results does not show a result.** Every row navigates to the combined coupon
  (`ResultsPage.tsx:101`), because Batch 67 put the scorelines, the points and the won/lost badges
  in `CombinedAccaView` and made the eyebrow read `Result` on a settled round
  (`CouponCombinedPage.tsx:74`). So a member reads how the week finished on the tab called
  Combined coupon, and the tab called Results is a season index. That is the crossover behind the
  complaint, and it is a naming problem before it is a code one. Recommended: rename it Season and
  leave the reading of a settled round where Batch 67 put it, rather than moving that rendering
  into a list row that has no space for it.

  **Two round-pickers for the same destinations.** `GameweekNav` steps one round at a time on two
  tabs; Results jumps straight to any of them. Both are useful; neither knows about the other.

  **Two `x of y` counters with different denominators, adjacent on one screen.** `GameweekNav.tsx:52`
  prints `pick_count/fixture_count` — picks over *fixtures*. `MemberRoster.tsx:37` prints
  `n of m picked` — picks over *members*. They sit within a few hundred pixels of each other, both
  read as a fraction of the same quantity, and neither says which it is. Pick one and say it;
  members are what the sentence means.

  The structural read, for the record: this is **one round in two states plus a season index**, not
  three screens. Before the lock the combined coupon is a partial list of who has grabbed what,
  which is what the roster already is; after the lock the pick screen and the combined coupon show
  nearly the same thing. It is redundant in both states, for opposite reasons. The larger
  resolution drops to two tabs with the pick screen switching from fixtures to acca at the lock;
  the smaller keeps three and removes the duplication inside them. **Recommended: the smaller**,
  because the larger moves `usePickEditor` and the whole of `coupon-flow.spec.ts` for a gain that
  is arguable rather than obvious.

  Verification: `scripts/ci-local.sh` PASS; a test that the shared list renders both of the things
  only one of its two callers used to show — a member who has not picked, and a settled leg's
  points — from one component; a test that the pick screen shows the member's own selection exactly
  once; a test that the two counters agree on a denominator; and `coupon-flow.spec.ts` passing
  unchanged, since nothing here changes what a member can do.

  Scope boundary: **the three coupon surfaces and the components they share — no API change.**
  `/gameweek/current`, `/coupon` and `/results` keep their shapes; this is about what the web app
  does with them. No change to `PickCard`, to the competition grouping, to `OddsGuide`, or to the
  lock rule. Renaming a tab changes `ITEMS` in `CouponSubNav.tsx:6` and not the route: the
  `/results` path stays what it is, because members have it in their history.

- [x] **Batch 79 — The week ends and home has nothing to say about it** ✅ 2026-08-26 — the owner's second point
  (2026-08-26). `LeagueHomeCard` (`DashboardPage.tsx:88`) renders every league the member plays
  from one request, and when a round settles it prints the word `Settled` and stops. The week that
  just happened — whether their pick came in, what it scored, how many of the league's picks landed,
  whether they moved in the table, when the next one opens — is the thing a member opens the app for
  on a Sunday, and none of it is there.

  **Two of the five are already on the wire.** `MyPick.status` (`me.py:78`) says whether the pick
  came in and the card never reads it — the cheapest of the five by a distance. `Pick.points_awarded`
  and the won/lost split of the round are on rows `_latest_rounds` already loads (`me.py:315`), so
  the member's points and the count of legs that came in are a counter inside a loop that already
  runs: fields on `MyPick` and `CurrentRound`, not a query.

  **The result must not ride on `current_round`, or on half the leagues it will never be seen.**
  `current_round_order` (`gameweek.py:381`) ranks a round accepting picks above a round already
  started, and `accepting_picks` (`gameweek.py:285`) treats `picks_open_at_utc IS NULL` as open
  now. A league that announces no opening has next week's round born claimable at discovery
  (`gameweek.py:177`), so the moment discovery writes it, it outranks the round that just settled
  and the home card moves on — the member's result never appears at all. A league that *does*
  announce an opening holds the settled round until the opening arrives, and the identical code
  works perfectly. The feature would therefore render or not render according to a settings toggle
  nobody would ever connect to it, and it would look like a bug in the leagues where it is absent.
  `PerLeagueSummary` (`me.py:101`) needs its own `last_result`, sourced independently of which round
  is current. **This is the finding the batch turns on** — everything else here is arithmetic.

  **"When the next gameweek opens" needs a second round on the payload.** The card already counts
  down to an opening through `notOpenYet` (`DashboardPage.tsx:97`), but `_latest_rounds`
  (`me.py:275`) takes `rn == 1` and `CurrentRound` is one round, so when the current round is
  settled there is nothing to count down to. Widen the window function to two rows per league, or
  carry the next opening instant on its own — the smaller field says the whole sentence.

  **Rank movement is the only part with no foundation under it.** There is no rank history in this
  product. `models/standing.py` is the *football club* table, not the leaderboard; the leaderboard
  `Standing` (`scoring.py:237`) is computed from every settled pick on every request as one
  `GROUP BY` with no per-round dimension. `me.py:211` already records the gap in a comment — the
  sibling project reads rank from a stored snapshot and this codebase has no such table. Two routes:
  give `standings_by_league` (`scoring.py:327`) a cutoff and run it twice, or write a snapshot at
  settlement. **Recommended: the cutoff.** No migration, no backfill, nothing new to keep in step,
  and the single ranking rule stays in the one place `scoring.py:237` is emphatic about. Movement is
  then rank now minus rank with the most recently settled round excluded — the same round the rest
  of the card is reporting, so all four sentences on it refer to one week.

  **`GameweekResult` cannot say how many came in either.** It carries `all_won` and `winner_points`
  and no won count (`scoring.py:404`), so the Results row (`ResultsPage.tsx:126`) can only say the
  coupon won or lost — nothing between five of six and none of six. The same field answers the
  owner's second item on both surfaces, and it belongs in `gameweek_results` (`scoring.py:416`)
  beside the counts it already computes.

  Every new field optional with a default. Vercel ships the web app from `main` on merge while the
  API waits for `/ship-prod`, so a required field breaks home for everyone in the gap — the trap
  Batches 38, 41, 48 and 70 each recorded and `scoring.py:237` documents at length.

  Verification: `scripts/ci-local.sh` PASS; a test that a league with `picks_open_at_utc` NULL and a
  freshly discovered next round still returns the settled week's `last_result`, which is the case
  the whole batch turns on and the one a naive implementation passes by accident on the *other*
  league shape; a test that a member who won reads their points and the round's won count, and that
  a member whose pick was void reads neither as a zero; a test that rank movement is computed
  against the round being reported rather than against the whole season; a test that the next
  opening is carried when the current round is settled; and a test that an API answering without
  any of the new fields leaves the card rendering exactly as it does today.

  Scope boundary: **the home card, `/me/cross-league-summary`, and the counts behind them.** No
  snapshot table and no migration. **No change to `current_round_order`** — that ordering is correct
  for the question it answers, and the fix is to stop asking it a second question it was never
  written for. The Results page gains one number, not a layout. Nothing here touches settlement or
  scoring: every figure is read from picks that are already resolved.

- [x] **Batch 80 — A leaderboard that cannot tell a hot streak from a season average** ✅ 2026-08-26 — the owner's
  third point (2026-08-26). `LeaderboardPage.tsx` shows rank, name, total points, played, won and
  Batch 70's odds figures, and every one of them is a season aggregate: `standings_by_league`
  (`scoring.py:327`) collapses every settled pick into one row per player. A member who has scored
  nothing since July and one who has won the last four rounds read identically on every figure the
  table carries, which is the one comparison a leaderboard is for.

  **The component already exists.** `FormLine` (`FormLine.tsx`) draws the run as pips carrying the
  letter *and* the colour, holds an accessible label, and opens onto `FormMatches` when given
  `onToggle` — built for club form in Batches 52 and 53 and raised to a conformant 24x24 target in
  Batch 55. Directly reusable, with one correction: `FormResult` is `'W' | 'D' | 'L'`
  (`types.ts:78`) and a coupon pick is won, lost or **void**. A void must not borrow the draw's pip.
  A postponed fixture is a round the member took part in and a bet that never ran, which is exactly
  the distinction `Standing`'s two denominators exist to keep (`scoring.py:237`), and collapsing it
  into `D` here would undo that in the one place it is most visible.

  **Pips alone undersell this league.** Points are `round(odds × 10)` (`scoring.py:48`), so one win
  at 5.00 outscores two at 2.00 and a run of five wins can be worth less than a run of two.
  Football form is W/D/L because football points are 3/1/0; these are not. Recommended: the pips
  carry the run and the points carry the weight — five rounds with what each scored beside them,
  rather than five bare letters. This is a judgement call and the owner's to make, and it is the
  one decision in the batch that changes what gets built rather than how.

  **The read is one query, and Batch 79 half-writes it.** Per player, per settled gameweek, newest
  first, limited to the last five: `Pick` joined to settled `Gameweek` ordered by `starts_on`,
  sliced per player. Those are the same rows the rank cutoff walks. It belongs in `scoring.py`
  beside `standings_by_league`, so the one ranking rule keeps its neighbours and the leaderboard,
  the profile and the summary go on reading the same numbers.

  **It reaches three surfaces for the price of one.** `PerLeagueSummary` (`me.py:101`) mirrors
  `Standing`'s fields deliberately, so form added to `Standing` arrives on home and on the player
  profile whether or not either asked for it. Decide that on purpose rather than discovering it in
  a screenshot.

  Optional with defaults, for the deploy-asymmetry reason Batch 79 states.

  Verification: `scripts/ci-local.sh` PASS; a test that a void round renders as neither a win nor a
  loss and is not quietly dropped out of the run, which would make four rounds look like five; a
  test that a member with fewer than five settled rounds renders what they have rather than
  padding; a test that the run is ordered oldest-last, matching `FormLine`'s documented contract
  and every other form line in the app; a test that the standings query count does not grow with
  the number of members; and a test that the row renders unchanged against an API sending no form
  at all.

  Scope boundary: **the leaderboard row and the read behind it.** No new endpoint — this is a field
  on `Standing`, served by the route that already exists (`routers/coupon.py:41`). No disclosure
  panel: `FormMatches` on a member's run is a second decision, and a leaderboard row is the wrong
  place to litigate it. Depends on Batch 79 only for where the per-round read lives; either order
  ships, provided that function is written once.

- [x] **Batch 81 — Form stops at the leaderboard, and home is where the member actually looks** ✅ 2026-08-26 — the
  owner's call on 2026-08-26, immediately after Batch 80 closed. Not a defect: a decision
  taken inside Batch 80 and reversed on sight of it.

  **Batch 80 put `recent_form` behind `with_form`, defaulting off, and left it off
  `PerLeagueSummary` deliberately.** The reasoning was that `routers/me.py` calls
  `standings_by_league` twice per request to difference two tables and should not pay for
  a run it never renders, and that home had just gained Batch 79's result panel and did
  not need more. The first half is still right for *one* of those two calls. The second
  half is what the owner has overturned: home is the screen a member opens, and a run of
  five is the fastest read of how a league is going that the product has.

  Flip the default to **on**, and keep the parameter for the one caller that genuinely
  does not want it — the table `routers/me.py` rewinds to compute rank movement is never
  rendered, so it passes `with_form=False` explicitly. That inverts which call is the
  exception, which is the right way round: a table that gets drawn carries form, and a
  table that exists only to be subtracted does not.

  `PerLeagueSummary` gains `recent_form`, and the home card draws it inside Batch 79's
  result panel rather than as a fourth strip — the card is already league name, pick,
  countdown, result and standings, and a run belongs with "how the week went" rather than
  beside a tap target. **It must not go inside the standings `Link`.** `PickFormLine`
  carries `role="img"` and an `aria-label` spelling the run out in words, and nesting that
  in a link appends the whole sentence to the link's accessible name — the run would be
  read out as part of "Standings, #3 of 12".

  A member with form always has a `last_result`: both derive from a settled round holding
  that member's pick, so the panel is never the thing that hides a run. Say so where the
  code relies on it.

  Verification: `scripts/ci-local.sh` PASS; a test that the cross-league summary carries
  the run for each league and keeps them apart; a test that the rewound table used for
  rank movement still carries **no** form, since that is the whole reason the parameter
  survives; the Batch 80 equality test updated to assert the new default rather than the
  old one; and a test that the home card renders exactly as it does today against an API
  that sends no run.

  Scope boundary: **the default, the summary field, and the home card's result panel.**
  No change to `PickFormLine`, to what the leaderboard or the profile draw, or to how the
  run is computed — `recent_form_by_league` and its window are Batch 80's and are already
  proven. No new strip on the card.

- [x] **Batch 82 — Push subscriptions trust the endpoint an anonymous caller hands them** ✅ 2026-08-27
  — specified from `docs/review/2026-08-26/01-security.md`, SEC-12 (HIGH). `POST
  /api/v1/push/subscribe` (`routers/notifications.py:31-113`) accepts any string as
  `endpoint` and stores it verbatim. Delivery hands it straight to `pywebpush.webpush()`,
  which POSTs to it server-side with no host/scheme check. Since Batch 63, anyone can
  self-register, subscribe, and trigger a send via `/push/test` or an ordinary
  notification trigger — an authenticated SSRF primitive with a fully attacker-chosen,
  attacker-cadenced destination.

  Validate `endpoint` before persisting a subscription: require `https://`, reject
  loopback/link-local/private-range hosts (`127.0.0.0/8`, `169.254.0.0/16`,
  `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, and IPv6 equivalents), and prefer an
  allowlist of the known push-service hosts (`fcm.googleapis.com`,
  `updates.push.services.mozilla.com`, `*.notify.windows.com`, `web.push.apple.com`) —
  a legitimate browser subscription will only ever produce one of those.

  Verification: a test that `/push/subscribe` rejects a non-HTTPS endpoint, a
  private-range host, and a host outside the allowlist with 4xx rather than 201; a test
  that a real push-service host still subscribes successfully.

  Scope boundary: the subscribe endpoint's validation only. No change to delivery, to
  the notification triggers, or to the VAPID signing path.

- [x] **Batch 83 — Two concurrent registrations for case-variant names both succeed** ✅ 2026-08-27
  — specified from `docs/review/2026-08-26/02-correctness.md`, CORR-06 (MED).
  `/auth/register` pre-checks display-name uniqueness case-insensitively specifically to
  stop leaderboard impersonation by case variant, but the backstop —
  `uq_profiles_display_name` — is a case-sensitive constraint on the raw column. Two
  concurrent registrations for `"Dave"` and `"dave"` both pass the pre-check and both
  pass the constraint, producing exactly the duplicate identity the pre-check exists to
  prevent. Only reachable since Batch 63 opened unauthenticated self-registration.

  Close the actual race, not just the common case: either replace the unique constraint
  with a functional unique index on `lower(display_name)` (needs a migration), or take a
  `pg_advisory_xact_lock` keyed on the lowercased name before the pre-check.

  Verification: a test that fires two concurrent registrations for case-variant names
  against a real (not mocked) database and asserts exactly one succeeds.

  Scope boundary: the registration race only. No change to the case-insensitive
  pre-check's user-facing message or to login.

- [x] **Batch 84 — A league's window can be configured to land on the DST-transition hour** ✅ 2026-08-27
  — specified from `docs/review/2026-08-26/02-correctness.md`, CORR-05 (LOW, reachability
  increased). `services/odds_provider.py:264-273` constructs local instants as
  `datetime(y, m, d, tzinfo=UK_TZ) + timedelta(...)`, which is ambiguous/undefined at the
  DST-transition hour itself. `create_league`/`update_league` accept any minute on any
  weekday with no validation against this, and since Batch 63 any self-registered member
  can reach `create_league` — before that, only owner-vetted accounts could.

  Reject a league window/lock configuration whose computed local instant would fall in
  the DST-transition hour, in the `CreateLeagueRequest`/`UpdateLeagueRequest` validators
  in `routers/leagues.py`, with a clear 422 rather than a silent `fold=0` resolution.

  Verification: a test that creating or updating a league with a window landing in the
  transition hour is rejected; a test that every other window still succeeds.

  Scope boundary: validation only. No change to how non-transition windows are computed.

- [x] **Batch 85 — The "member joined" notification skips the per-league mute it was Batch
  76's job to enforce everywhere** ✅ 2026-08-27 — specified from `docs/review/2026-08-26/02-correctness.md`,
  CORR-07 (LOW). `notify_member_joined` (`services/notification_triggers.py:40-53`) is the
  one trigger Batch 76 didn't update to pass `league_id` into `send_notification`, so a
  site admin who has muted a league still gets its "new member" push.

  Give `notify_member_joined` a `league_id` parameter and pass it through at both call
  sites (`routers/league_memberships.py:93,147`, `routers/leagues.py:1466`), matching the
  other three triggers.

  Verification: a test that a muted league's "member joined" notification is suppressed,
  matching the existing coverage pattern for the other three triggers.

  Scope boundary: this one trigger only.

- [x] **Batch 86 — Login and registration are the only screens with no landmark or heading** ✅ 2026-08-28
  — specified from `docs/review/2026-08-26/03-ux-accessibility.md`, UX-07 (moderate, axe:
  `landmark-one-main`, `page-has-heading-one`, `region`). `LoginPage`/`RegisterPage`
  render outside `Layout`/`ProtectedRoute`, so they get neither the `<main>` landmark nor
  the `<h1>` every authenticated screen gets from `PageHeader`. New territory —
  `/register` didn't exist as a public route before Batch 63.

  Wrap both pages' content in a `<main>` and promote the card title ("Sign in" / "Create
  account") to an `<h1>`, or add a visually-hidden one if the current `<h2>` styling
  should stay as-is visually.

  Verification: axe-core reports zero violations of these three rules on `/login` and
  `/register` in both themes.

  Scope boundary: these two pages' shell only. No visual redesign.

- [x] **Batch 87 — The service worker caches authenticated JSON the server marked `no-store`** ✅ 2026-08-28
  — specified from `docs/review/2026-08-26/01-security.md`, SEC-13 (LOW). `sw.ts:40-50`'s
  Workbox `NetworkFirst` route caches every `/api/v1/*` 200 response for up to an hour,
  independent of `Cache-Control: no-store` (SEC-11's fix). Mitigated on logout/login-switch
  via `clearApiCaches()`, but a device that's merely *locked* (not logged out) keeps up to
  an hour of the previous reader's league data in Cache Storage.

  Either make the route's `matchCallback` skip caching when the response carries
  `Cache-Control: no-store`, or drop `CacheableResponsePlugin` for `/api/v1/*` entirely —
  `NetworkFirst`'s in-flight fallback covers the flaky-connection case this route exists
  for without persisting anything to Cache Storage.

  Verification: a test/manual check that an authenticated GET response is absent from
  Cache Storage immediately after the request completes.

  Scope boundary: the service worker's caching strategy only.

- [x] **Batch 88 — The login/register redirect guard misses the backslash open-redirect bypass** ✅ 2026-08-28
  — specified from `docs/review/2026-08-26/04-operations.md`, OPS-08 (MED). `LoginPage.tsx:37-40`
  and `RegisterPage.tsx:57-60` guard `?next=` against `//evil.com` but not `/\evil.com`,
  which browsers resolve identically for `http(s)` schemes (GHSA-wrjc-x8rr-h8h6). No fix
  exists on react-router 6.x; the complete fix is a v7 migration, out of proportion to
  this specific gap.

  Harden both guards to also reject a destination whose second character is `\`, or
  resolve `destination` through `new URL(requested, location.origin)` and compare
  `.origin` before navigating.

  Verification: a test that `?next=/\evil.com` (and `/\/evil.com`) redirect to `/`, not
  off-origin, on both pages.

  Scope boundary: the two redirect guards only. Not the react-router major-version
  migration — track that separately if it's ever taken on.

- [x] **Batch 89 — Pick submission has a per-member limit but no aggregate one** ✅ 2026-08-28
  — specified from `docs/review/2026-08-26/04-operations.md`, OPS-10, continuing CORR-03
  from the 2026-08-22 review. `PICK_SUBMIT_LIMIT = 10/hour` bounds one member; a league at
  its actual ceiling (`max_members = 50`) can generate `500/hour` against a `100/hour`
  odds-provider plan — a 5x overshoot. `consume_shared_limit` already exists and is used
  elsewhere (`routers/leagues.py:122`, `routers/admin.py:814`) but isn't wired into the
  pick-submit path. Public self-registration (Batch 63) makes a league actually reaching
  toward that ceiling a live possibility rather than a hypothetical.

  Wire `consume_shared_limit` into `POST /picks`, keyed per league per hour against the
  provider budget. Owner decision 2026-08-27: when the shared bucket is empty the pick is
  **refused with a clear, specific reason** — "too many picks being made right now, try
  again in a few minutes" — not queued and not served a cached price. That keeps the
  frozen-odds invariant intact (`routers/picks.py:72` documents why a pick can never
  freeze a price it could not confirm) and leaves the member in no doubt that their claim
  did not land, which matters in a first-come land-grab.

  Verification: `test_the_pick_path_is_not_bounded_in_total_and_this_is_known`
  (`tests/test_request_budget.py:286-301`) replaced by one asserting the real bound; a
  test that the 51st pick in an hour against a full-budget league is refused with a
  clear reason.

  Scope boundary: the pick-submit path only. No change to `PICK_SUBMIT_LIMIT` itself.

- [x] **Batch 90 — Pick submission — the app's core action — has no offline resilience** ✅ 2026-08-28
  — specified from `docs/review/2026-08-26/05-feature-gaps.md`, FEAT-B01 (HIGH).
  `usePickEditor.ts:67-86` is a bare `useMutation` around `POST .../picks`: no retry, no
  offline detection, no queued/background-sync submission. A failed request under a weak
  signal — the exact circumstance this app is used hardest under, a Saturday afternoon —
  surfaces only as a generic "Could not save your pick — try again," indistinguishable
  from a real 409 conflict, with no way for the member to tell whether their claim landed
  before someone else took the selection. Reads already get a resilient Workbox
  `NetworkFirst` cache with an offline fallback; the one write that matters gets nothing.

  Give pick submission genuine offline resilience: detect offline/flaky state before
  submitting, distinguish "definitely failed, retry" from "unknown — check before
  retrying" (a retry that silently double-submits a claim is worse than the current
  failure), and surface the real state (queued / confirmed / lost-the-race) rather than
  one generic toast.

  Verification: a test that a submission during simulated offline/timeout state does not
  silently double-submit on reconnect; a test that the UI distinguishes "your claim is
  unconfirmed" from "someone else got there first."

  Scope boundary: pick submission's client-side resilience and messaging. No change to
  the server-side lock-then-fetch-odds ordering (Batch 57), which already handles the
  server half of this correctly.

- [x] **Batch 91 — New leagues default to fully open with no explanation** ✅ 2026-08-30
  — specified from `docs/review/2026-08-26/05-feature-gaps.md`, FEAT-B02/FEAT-A05 (MED).
  `CreateLeaguePage.tsx:24` initialises `privacy = 'public_open'` with no copy explaining
  what that now means: since Batch 63 opened self-registration, "open" means any stranger
  with an account, not just people the creator already knows — in a product whose own
  one-line description is "private."

  Owner decision 2026-08-27: **change the default to invite-only.** The least-private
  option should not be what someone gets by not touching a dropdown, in a product whose
  premise is privacy — a friend spinning up "our Saturday crew" almost certainly means a
  private league. Add explanatory copy to the selector as well, so each option's actual
  consequence is legible at the point of choice.

  Verification: a test that a league created without specifying privacy is invite-only; a
  test/manual check that the selector's copy reflects the real consequence of each option.

  Scope boundary: `CreateLeaguePage`'s default and copy. No change to the privacy enum,
  and **no change to existing leagues** — production's `test` league stays `public_open`
  as it was deliberately left on 2026-08-20.

- [x] **Batch 92 — A settled result can't be shared, only the pre-lock coupon can** ✅ 2026-08-30
  — specified from `docs/review/2026-08-26/05-feature-gaps.md`, FEAT-B06 (LOW).
  `CombinedAccaView.tsx` has copy-to-clipboard for the pre-lock coupon (Batch 24); nothing
  equivalent exists for "we hit 5/6 this week" or a season rank — the two moments members
  are most likely to want to show someone outside the app. Today that requires a
  screenshot.

  Extend the existing clipboard-share pattern to the settled result view and the
  standings screen.

  Verification: a test that the settled-result share text includes the score line and
  matches the existing coupon-share format's conventions.

  Scope boundary: share text generation and the button, reusing the existing
  clipboard mechanism. No new share targets (e.g. native share sheet) beyond what
  Batch 24 already established.

- [x] **Batch 93 — Three renamed members were never told, and their old names are now
  registrable by strangers** ✅ 2026-08-30 — specified from `docs/review/2026-08-26/05-feature-gaps.md`,
  FEAT-A08 (LOW). Batch 74 renamed three members for sign-in purposes; nobody was signed
  out (the JWT subject is the player id, so their session kept working), so the surprise
  lands at next PIN reset/session expiry, days later and looking unrelated. The freed
  short names are now open to registration by anyone, per Batch 63.

  Notify the three affected members directly (in-app notification or push, per the
  existing notification path) that their sign-in name changed and what it changed to.

  Verification: confirm the three affected accounts receive the notification once,
  idempotently, on this batch's deploy.

  Scope boundary: a one-time notification for the three already-affected accounts. No
  general "display name changed" notification system unless a future batch renames
  someone again.

- [x] **Batch 94 — League admins have no audit-trail visibility into their own league** ✅ 2026-08-30
  — specified from `docs/review/2026-08-26/05-feature-gaps.md`, FEAT-B04 (MED). `AuditLog`
  rows are written for league-level admin actions (promote/demote/remove a member,
  settings changes), but the only reader anywhere in the API is the site-admin-only
  `GET /api/v1/admin/dashboard`, capped at 25 rows, global across every league in the
  deployment. In this product a league "admin" is usually just the friend who set the
  league up, not the site operator, and that person can't see who changed the fixture
  window or who was removed from their own league.

  Add a league-scoped audit endpoint (`GET /api/v1/leagues/{slug}/audit-log`, gated by
  `LeagueAdminDep`) and a page/section surfacing it, filtered to that league only, with
  pagination rather than the dashboard's flat 25-row cap.

  Verification: a test that a league admin sees only their own league's audit rows, with
  no cross-league leakage; a test that a non-admin member is refused.

  Scope boundary: read access to existing `AuditLog` rows. No change to what gets
  written or to the site-admin dashboard.

- [x] **Batch 95 — The scored history of the game has no second copy** ✅ 2026-09-25
  — specified from `docs/review/2026-08-26/05-feature-gaps.md`, FEAT-A02 (HIGH); owner
  decision 2026-08-27: **durable logical backups**, not managed PITR. `picks.odds_at_pick`,
  `points_awarded` and `status` exist in exactly one place. Batch 75 removed the nightly
  `pg_dump` because it wrote to `/tmp` on a service with no mounted volume — every dump
  was lost on the next redeploy — and explicitly disclaimed being the fix.

  Restore a scheduled logical backup, written to durable off-box storage rather than the
  container filesystem. `scripts/agent/l3-logical-backup.py` and
  `l3-restore-rehearsal.py` already exist and are the starting point; what they need is a
  destination that survives a redeploy and a schedule that runs them.

  **Two things to settle inside this batch.** The storage destination is an owner choice
  (S3, R2, Backblaze — anything off-platform). And the dump pulls the whole database out
  over Supabase egress, which is the same quota FEAT-A09 has an unattributed consumer on
  — so this batch should not land before that investigation has at least established
  headroom, or it risks re-triggering the `exceed_egress_quota` 402 that took avatar
  storage down on 2026-08-25.

  **Re-verified 2026-09-24: reproduces.** Supabase is on the Free plan (L4): no managed
  backup and no PITR. Nothing is scheduled — Batch 75's removal stands, and the on-demand
  `run_scheduled backup` still writes to `/tmp`. The production database is **17 MB**, so a
  run moves about that much across Supabase's egress.

  **Owner decisions, 2026-09-25:** **Cloudflare R2, EU jurisdiction**; **weekly, Monday
  04:00 London**; **built switched off** — the owner provisions the bucket and key, seals
  them into Railway, checks Supabase egress and switches it on, so nothing crosses egress
  until then. R2 has no write-only key, contrary to what was first said to the owner that
  day; a 30-day R2 bucket lock does that job instead (`docs/runbooks/backup-restore.md`).

  Verification: a restore rehearsal against a scratch database proving the dump is
  actually recoverable, not merely written; a test that the job's destination is
  configured and reachable before the dump starts, so a misconfigured target fails loudly
  rather than silently producing nothing.

  Scope boundary: logical backup and restore rehearsal. Not managed PITR — that was
  considered and set aside on 2026-08-27.

- [x] **Batch 96 — "Season tables" that never start a new season** ✅ 2026-08-30
  — specified from `docs/review/2026-08-26/05-feature-gaps.md`, FEAT-B03 (MED); owner
  decision 2026-08-27: **add a real season boundary**. `standings_by_league`
  (`services/scoring.py:418-460`) aggregates every settled pick a league has ever played,
  unbounded by date, despite its own docstring calling the result "Season tables." A
  league that runs three years reads as one never-ending table.

  Give standings a season boundary and archive past seasons so they stay viewable.
  `season_bounds` / `next_gameweek_number` (`services/gameweek.py:66-94`) already
  establish what a season *is* for gameweek numbering — reuse that definition rather than
  inventing a second one, so the leaderboard and the round numbers can never disagree
  about which season a round belongs to.

  Verification: a test that a settled round outside the current season is excluded from
  the live table and present in the archived one; a test that a league spanning a season
  boundary reports the correct totals on both sides of it; a test that `recent_form`
  (Batch 80) does not silently span the boundary.

  Scope boundary: the season boundary, the archive read, and the screens that draw them.
  No change to how points are computed, and no cross-league or league-vs-league
  comparison — that was a separate idea and is not being taken.

- [x] **Batch 97 — Home stops a third of the way down the screen** ✅ 2026-08-30
  — specified from `docs/review/2026-08-26/06-ux-design.md`, UX-09; owner decision
  2026-08-27: **both more content and a scale pass**. At 390×844 the home card and Batch
  79's result panel end within the top third and leave ~400px of empty background, which
  reads as unfinished rather than minimal. This is now the main lever for the app's
  visual quality, since team imagery was considered and declined (UX-10).

  Two halves, deliberately in one batch because doing either alone leaves the screen
  looking wrong. **Content:** give home more to say — the next round's opening/lock
  countdown, the member's *other* leagues (this is a multi-league product and home draws
  one card), and/or a recent-activity line. **Scale:** let what is there breathe — larger
  type, more generous spacing, a taller hero — so the screen fills by design.

  Verification: `scripts/ci-local.sh` PASS; screenshots at 390×844 in both themes showing
  the screen filling the viewport; axe-core reporting zero violations on home in both
  themes, since this batch adds new content to a screen that currently has none.

  Scope boundary: the home screen. Standings looked sparse in the review screenshots too,
  but that was a three-member test seed — a real 15-50 member league fills it, so
  standings is explicitly not in scope.

- [x] **Batch 98 — Avatar initials use fill colours as text colours** ✅ 2026-08-30
  — specified from `docs/review/2026-08-26/03-ux-accessibility.md`, UX-08 (serious,
  axe `color-contrast`); owner decision 2026-08-27: **solid fill with high-contrast
  text**. `avatar.tsx`'s `PALETTE` renders initials in raw medal/brand fill tokens over a
  15%-tint background. Bronze measures 4.05:1 against a 4.5:1 requirement, and the
  existing `--bronze-ink` only reaches 4.14:1 — a token swap does not clear it. Only 2 of
  6 palette slots were exercised by the review's seed, so the others are unverified
  rather than known-good.

  Drop the tint: solid coloured avatar, white or near-black initials chosen per slot for
  contrast. This clears AA by construction on every slot instead of tuning six colours
  against a wash, and permanently retires the fill-versus-text collision `index.css:126-131`
  already describes.

  Verification: every one of the six palette slots measured against its own background in
  both themes, all ≥4.5:1 — not just the two the seed happened to hash onto; axe-core
  reporting zero `color-contrast` violations on standings in both themes.

  Scope boundary: the avatar component's colour treatment. No change to `tintFor()`'s
  hashing, so a given member keeps their existing slot.

- [x] **Batch 99 — Every rate limit resets on redeploy** ✅ 2026-08-28
  — specified from `docs/review/2026-08-26/05-feature-gaps.md`, FEAT-A03 (MED); owner
  decision 2026-08-27: **make the security-critical limits durable, leave the rest**.
  Counters live in process memory, so a Railway restart hands every IP-keyed limiter a
  fresh bucket — and this project redeploys often.

  Move the counters where a reset is a security event to Postgres: `/auth/login` and
  `/auth/pin/reset-request`. Leave the provider-budget limiters in memory, where a reset
  costs provider requests rather than protection. The per-profile PIN lockout is already
  durable and stays as it is — this batch closes the IP-keyed half that sits in front of
  it.

  Verification: a test that a login limiter's count survives a simulated process restart;
  a test that the provider-budget limiter deliberately does *not*, so the split is
  asserted rather than assumed.

  Scope boundary: the login and PIN-reset limiters. No new infrastructure — Postgres, not
  Redis.

- [x] **Batch 100 — Migration-on-boot is safe only while nobody raises the replica count** ✅ 2026-08-28
  — specified from `docs/review/2026-08-26/05-feature-gaps.md`, FEAT-A04 (LOW); owner
  decision 2026-08-27: **guard the precondition in code**. `alembic upgrade head` runs
  inside the web process on boot, which is correct only because `railway.toml` pins
  `numReplicas = 1`. Today the constraint is held by a note asking people to read it.

  Make the app enforce it: detect a replica count above one at boot and refuse to migrate
  (failing loudly, or skipping the migration and letting a designated instance own it)
  rather than letting two processes race `alembic upgrade head` against the same database.

  Verification: a test that the guard trips when the replica count is >1, and that the
  single-replica path is unchanged.

  Scope boundary: the boot-time guard. Migrations stay in the web process — moving them
  to a separate release step was considered and set aside on 2026-08-27.

- [x] **Batch 101 — Three shipped features rest on a provider whose terms forbid us, with no trigger** ✅ 2026-08-28
  — specified from `docs/review/2026-08-26/05-feature-gaps.md`, FEAT-A07 (LOW); owner
  decision 2026-08-27: **define a trigger and alert on it**. FotMob's terms prohibit
  automated access; the owner took that knowingly and it stays revisitable. What is
  missing is the "revisit" signal: FotMob now underpins Football Stats (Batch 46/51), the
  void-fixture cross-check that removes phantom fixtures before lock (Batch 64), and live
  in-play scores (Batch 72), and TheSportsDB is named as the fallback with nothing
  tracking when to reach for it.

  Decide what counts as "this has bitten" — sustained request failures, a block, a
  changed response shape — and alert on it, so the switch is a deliberate decision rather
  than something discovered on a Saturday when the card breaks. The void-fixture
  cross-check is the one that affects whether a member's pick is valid, so it should
  carry the loudest signal.

  Verification: a test that the trigger fires on the defined failure condition and stays
  quiet on an ordinary transient error.

  Scope boundary: detection and alerting. This batch does not build the TheSportsDB
  adapter — that was considered and set aside as a separate future call.

- [x] **Batch 102 — react-router 6 has no patch for its open-redirect advisory** ✅ 2026-08-28
  — specified from `docs/review/2026-08-26/01-security.md`, SEC-10; owner decision
  2026-08-27: **migrate to react-router 7**. The advisory (GHSA-jjmj-jmhj-qwj2 /
  GHSA-wrjc-x8rr-h8h6) is genuinely unreachable in this tree — re-derived against the
  actual fix commit, not the advisory title — but there is no fix on the 6.x line at all,
  so it re-surfaces as open on every dependency scan and each scan costs someone the
  reachability analysis again.

  Take the major-version upgrade to react-router 7.18+. This has its own blast radius —
  data routers, the loader API — which is why it is its own batch rather than folded into
  the review's fixes.

  **Land Batch 88 first.** That batch closes the app's own `?next=` backslash gap, which
  is a real code-level defect independent of the framework version; this batch should not
  be what the fix waits on.

  Verification: `scripts/ci-local.sh` PASS; the Playwright deep-link smoke passing against
  the prod bundle, since routing is exactly what this batch changes; Batch 88's redirect
  tests still green on the new major.

  Scope boundary: the react-router upgrade and whatever it forces. No routing redesign.

- [x] **Batch 103 — The settings screen still asks for a privacy choice without saying what
  it does, and hides two consequences that fire on save** ✅ 2026-09-04 — specified 2026-08-30 from the
  Batch 91 close-out, which was scoped to `CreateLeaguePage` and deliberately left this.
  `LeagueSettingsPage.tsx:335-345` renders the same bare dropdown Batch 91 replaced, and the
  stakes are higher here because this screen changes a league that already has members and
  pending requests.

  Two consequences fire on save and the UI never mentions either. Switching **to**
  `public_open` auto-approves every pending join request
  (`routers/leagues.py:1232` → `_auto_approve_pending_requests`, defined at `:672`), so an
  admin tidying a setting can admit people they have not looked at. Switching **to**
  `private` cancels every pending request (`:1224`), so an admin can discard a queue without
  being told it existed. Both are the right behaviours; neither is announced.

  Give the selector the same consequence copy Batch 91 gave the create screen, and warn
  before a save that will auto-approve or cancel pending requests, naming how many. Batch
  91's `PRIVACY_OPTIONS` table is module-scoped in `CreateLeaguePage.tsx` and should be
  lifted to `lib/leagues.ts` beside `LeaguePrivacy` rather than copied — but note
  `PRIVACY_LABELS` in that file is already shared with `MyLeaguesPage` and
  `DiscoverLeaguesPage`, so changing *it* moves copy on screens outside this batch.

  Also check `LeagueSettingsPage.tsx:71`, which initialises `privacy` to `'public_open'`
  before the fetched league overwrites it at `:92`. It is probably unreachable as a
  submitted value; assert that in a test rather than leaving the least-private option as the
  fallback on a screen that saves.

  Verification: a test that each option's copy states its real consequence; a test that
  switching to `public_open` with pending requests warns and names the count before saving,
  and that switching to `private` warns that pending requests will be cancelled; a test that
  the initial state cannot be submitted as `public_open` for a league that is not.

  Scope boundary: `LeagueSettingsPage`'s privacy control, its copy and its confirmation,
  plus lifting Batch 91's options table into `lib/leagues.ts`. **No change to what the API
  does on a privacy transition** — the auto-approve and cancel behaviours are correct and
  stay exactly as they are. No change to `PRIVACY_LABELS` or the screens that read it.

- [x] **Batch 104 — Railway is retiring the config file three of our invariants are written
  in** ✅ 2026-09-04 — specified 2026-08-30 from the Group E shipment, where the CLI began warning on
  every command that Config as Code (`railway.json` / `railway.toml`) is deprecated in
  favour of Infrastructure as Code (`.railway/railway.ts`), with existing files working
  **until 2026-12-01**. `railway config migrate` is offered as the conversion.

  This is not a file swap, because `railway.toml` is load-bearing in three places that all
  assume TOML on disk. `scripts/ci-local.sh:134-139` parses it with `tomllib` and asserts
  six deploy values — healthcheck path, `numReplicas`, `sleepApplication`,
  `ipv6EgressEnabled`, the `multiRegionConfig` map and the nixpacks config path — so the
  gate stops checking anything the moment the file stops being TOML. `nixpacks.toml:13`
  carries the same replica count into the image as `DEPLOY_REPLICA_COUNT`, which
  `src/migration_guard.py` reads to refuse a migration above one replica (Batch 100), and
  `tests/test_migration_guard.py` fails if the two disagree. And `/ship-prod` verifies the
  deployed manifest against those same values after every deployment.

  Migrate the config and **carry all three couplings across**: the gate must parse and
  assert the new format, the replica count must still reach the image, and the guard's test
  must still fail when they diverge. A migration that leaves the gate asserting a file
  Railway no longer reads is worse than not migrating, because it would report PASS while
  the real deployment config drifted.

  **Do this before 2026-12-01 and not on the day.** The deadline is Railway's, the config
  is what production boots from, and the failure mode if it lapses is a deploy that ignores
  `numReplicas = 1` — the exact precondition Batch 100 exists to protect.

  Verification: `scripts/ci-local.sh` PASS with the deployment-config step asserting the new
  format rather than the old; `tests/test_migration_guard.py` still failing when the
  declared replica count and `DEPLOY_REPLICA_COUNT` disagree; and a deployment whose Railway
  manifest still reports one replica in `europe-west4-drams3a`, sleep disabled, IPv6 egress
  enabled and healthcheck `/api/v1/health/ready` at 300s.

  Scope boundary: the configuration format and the checks that read it. No change to what
  the configuration *says* — same replica count, region, healthcheck, restart policy — and
  no change to `nixpacks.toml`'s build or start command beyond whatever carrying
  `DEPLOY_REPLICA_COUNT` requires. **API + infra, so it owes a `/ship-prod`**, and it should
  ship alone: it changes how production is built. Carry the path migration into
  `scripts/check-deploy-drift.sh` too, replacing `railway.toml` with
  `.railway/railway.ts` in its API-path set so future IaC-only drift remains visible.

- [x] **Batch 105 — Coupon is one current-round job presented as two competing screens** ✅ 2026-09-04
  — specified 2026-09-03 from the owner review of Coupon, Your pick, Combined coupon and
  Season. Keep `Coupon` as the application-level destination, but replace the inner
  `Your pick / Combined coupon / Season` model with one compact Coupon shell whose two
  destinations are **Current round** and **Season**. The canonical current-round route is
  `/leagues/:slug/predictions`; `/leagues/:slug/predictions/coupon` becomes a redirect to
  it that preserves `gw` and any copy-section focus, so saved links and notification taps
  do not strand people.

  Current round owns the whole weekly task rather than making the member choose between
  their selection and everybody's selections. While picks are open it shows round
  progress, the member's pick state, league picks the rules permit them to see, and the
  fixture selector in one hierarchy. If the round locks before everybody picks, label the
  incomplete coupon honestly rather than implying completion. Once every member has
  picked, the completed coupon and its copy action become prominent. Once settled, the
  outcome is primary and the member's own selection remains identifiable. Remove repeated
  active-tab page titles, repeated fold/combined-odds summaries, and repeated frozen-price
  prose.

  Rebuild the combined rows around the information people scan and share: **person,
  selection and frozen odds must always remain visible**. Fixture context may wrap onto a
  controlled second line; competition and market labels are secondary and must not repeat
  information already expressed by the selection or fixture. Long team and player names
  must not be clipped. Apply the same editing discipline to copied text: one entry per
  person with selection, odds and only the context needed to disambiguate it, followed by
  one frozen-odds disclaimer for the whole coupon.

  Verification: route and navigation tests for `Current round / Season`; open,
  submitted, locked-incomplete, all-picked and settled state tests; a legacy
  combined-coupon deep link that preserves `gw` and copy focus; long
  team/player/competition fixtures at mobile width without clipping; clipboard assertions
  for concise non-repeating text; 390×844 visual checks in both themes; keyboard and axe
  checks for the merged surface.

  Scope boundary: Coupon information architecture, current-round presentation, pick-row
  layout and share text. No API or schema change, no change to pick eligibility, odds,
  locking, settlement or Season scoring. Purposeful state colour may be added here, but
  this is not a general restyle.

- [x] **Batch 106 — Home mixes the next round's clock with the previous round's odds** ✅ 2026-09-04
  — specified 2026-09-03 from the owner review of league-card content and layout. Give
  every league card one explicit current state: **Pick required**, **Pick submitted**,
  **Round in progress**, or **Between rounds**. The primary part of the card owns only the
  current or next action.
  When a settled round is followed by a future opening, show the future opening there and
  move all prior pick, fold and odds data into the clearly labelled `Last result` area;
  never place `Next opens` beside unlabeled historical odds. While a round is open,
  prioritise the action, deadline and picked/member progress over volatile combined odds.

  Keep each league independent: its window, round and progress must come from that
  league's summary rather than from a global Saturday assumption. Tighten the card's
  reading order and use restrained, semantic accents for action and status so home feels
  less flat without turning large surfaces decorative. Contain or soften the hero's
  top-right and bottom-left colour glows so no coloured layer appears to protrude beyond
  the rounded section in supported browsers.

  Verification: a settled-round-plus-future-opening regression proving old odds do not
  remain in the primary card; all four card states; two leagues with different windows
  and progress; single- and multi-league 390×844 screenshots in both themes; visual checks
  of both hero corners, including WebKit/Safari behaviour; existing contrast and axe gates.

  Scope boundary: home hero and league-card content, hierarchy and restrained semantic
  colour. No change to the summary API, Coupon screens, league rules or a broader palette
  rewrite.

- [x] **Batch 107 — Pick notifications do not say how close the league is to a complete
  coupon** ✅ 2026-09-04 — specified 2026-09-03 from the owner notification review, after Batch 105 has
  established the canonical current-round and copy-section destination. For an ordinary
  new or changed pick, send one concise league-scoped event in the form
  `Dave picked Arsenal @ 1.80 · 3/12 picked`: who picked, what they picked, their frozen
  odds and active-member progress, with no repeated league/coupon prose. Deliver this
  ordinary event to other eligible members as today; the picker does not need a push about
  their own action. Its tap continues to the normal current-round position.

  The transition to `Y/Y` (for example `12/12`) is a distinct completion event that
  **replaces**, rather than accompanies, the ordinary pick alert:
  `Dave picked Arsenal @ 1.80 · 12/12 picked — all picks are in`. Deliver it to every
  eligible active member, including the final picker, and deep-link to that exact league
  and gameweek with the Coupon copy section focused.
  Count all active league members in the denominator independently of subscription or
  per-league mute state; apply those preferences only when deciding delivery recipients.

  Make completion concurrency-safe and retryable. Persist a single durable completion
  event keyed to the gameweek as part of the final transition, then claim/deliver it
  through the existing notification path so simultaneous last picks cannot fan out the
  all-picked event twice and a failed delivery attempt is not silently forgotten. Extend
  the successful pick response with `picked_count`, `member_count` and `all_picked` so the
  client can render the same completion state immediately without racing a refetch.

  Verification: API/service tests for ordinary `3/12`, final `12/12`, changed picks,
  active versus inactive membership, league mute and absent subscription, inclusion of
  the final picker, the exact ordinary and completion URLs, simultaneous final-pick
  attempts, retry after a delivery failure, and no second completion event after the
  gameweek is already complete. The full PostgreSQL-backed gate is mandatory.

  Scope boundary: pick-created/changed push events, progress fields on the pick response,
  and the durable all-picked transition. No notification inbox, result alert, leaderboard
  alert or general queue rewrite. **API/data only; stop for `/ship-prod` before Batch 108.**

- [x] **Batch 108 — Notification UI promises events the product does not send and leaves
  the final picker without a completion hand-off** ✅ 2026-09-04 — specified 2026-09-03 and dependent
  on Batch 107 being live in production. Consume the progress fields returned by pick
  submission. Only when that submission completes the round, show the final picker an
  immediate in-app action: **All picks are in — open and copy coupon**. It opens the exact
  gameweek and focuses the copy section; it must not copy to the clipboard without a
  separate user gesture. The final picker also receives the completion push established
  by Batch 107, subject to their real push subscription and league notification setting.

  Rewrite the push opt-in explanation to name only notifications the application actually
  sends: picks opening, the real scheduled pre-lock reminder, other members' picks and
  all-picks completion. Remove the promises of a 30-minute-before-kickoff reminder, result
  alerts and leaderboard changes unless those events exist by the time this batch starts.
  In Settings, rename the per-league `reminders` control to **notifications**, because it
  suppresses all league-scoped pushes rather than reminders alone. Keep the on-screen and
  push wording aligned with the concise content contract in Batch 107.

  Verification: final versus non-final submission tests; exact gameweek/focus navigation;
  no automatic clipboard write; completion push/CTA wording parity; opt-in and Settings
  copy assertions against implemented events; mobile, keyboard and axe checks.

  Scope boundary: frontend handling and truthful notification copy. No new notification
  event, service worker redesign or inbox. Do not begin until Batch 107's API has shipped
  and `scripts/check-deploy-drift.sh` reports in sync.

- [x] **Batch 109 — Football results are a long archive when the task is moving through
  matchdays** ✅ 2026-09-04 — specified 2026-09-03 from the owner request for carousel-style date
  navigation. Show one result-bearing date at a time. Provide labelled previous/next
  controls and a horizontally scrollable, snap-aligned date strip that works by keyboard
  and touch/swipe. Persist the selected day as `?date=YYYY-MM-DD`, restore it on back/forward
  navigation, and default to the latest available result-bearing day rather than inserting
  empty calendar dates. Keep competitions grouped beneath the selected date.

  Verification: latest-day default, valid date deep link, invalid/unavailable date
  fallback, browser back/forward, first/last boundaries, multiple competitions on one day,
  selected-state semantics, keyboard operation, touch-sized controls and a long mobile
  strip at 390×844 in both themes.

  Scope boundary: frontend Football Results navigation and presentation using data the
  existing endpoint already returns. No football API, ingestion or provider change, and no
  team page in this batch. Restrained competition/date accents are welcome; no global
  palette redesign.

- [x] **Batch 110 — The football store cannot answer a team's complete selected season**
  ✅ 2026-09-04 — specified 2026-09-03 from the owner request to open a table team and see all of its
  past results and fixtures for the season. Extend the provider-neutral football port and
  scheduled ingestion so the database retains the complete fixture list for an explicit
  competition and season: finished matches plus scheduled, live, postponed and cancelled
  fixtures. FotMob ingestion must stop discarding every non-finished match, and repeated
  syncs must update status, kickoff and score idempotently rather than duplicate rows.

  Add a DB-only team-season endpoint under `/api/v1/football/` addressed by stable team id,
  competition and season. Return all matches for that team in that selected league season,
  with stable identity, opponent, home/away, kickoff, status and nullable score. The read
  path must never call FotMob or any provider. Do not leak similarly named teams, another
  competition, another season or another league's data into the response.

  Verification: recorded provider payloads covering scheduled, live, postponed,
  cancelled and finished states; repeat-sync and status-transition tests; team,
  competition and season isolation; complete chronological endpoint output; nullable-score
  handling; and a never-call-provider router test. Run migrations and the full
  PostgreSQL-backed gate.

  Scope boundary: provider-neutral match retention, ingestion and the team-season read
  contract. No team-page UI or request-path provider fetch. **API/data only; stop for
  `/ship-prod` before Batch 111.**

- [x] **Batch 111 — League-table teams are labels when they should open the season story**
  ✅ 2026-09-04 — specified 2026-09-03 and dependent on Batch 110 being live in production. Make the
  team name or row in a league table an accessible link to the addressable route
  `/football/teams/:teamId?competition=<id>&season=<season>`. Replace the hidden
  form-pip-only disclosure with one consistent interaction rather than leaving two
  competing ways to inspect results.

  The team view shows the complete selected league season: all completed results newest
  first and all remaining fixtures chronologically, with the next fixture highlighted.
  Every row makes opponent, home/away, competition, kickoff or score, status and W/D/L
  outcome clear; postponed and cancelled fixtures remain visible. Direct links work, and
  returning to the table restores competition, season and scroll context.

  Verification: direct deep link and back restoration; complete-season rendering;
  result-only, fixture-only, live and postponed/cancelled states; next-fixture emphasis;
  long team and competition names at 390×844 in both themes; keyboard focus and axe checks.

  Scope boundary: team links, route and season presentation over Batch 110's contract. No
  provider access from the browser, no additional football ingestion and no unrelated
  table redesign. Do not begin until Batch 110's API has shipped and
  `scripts/check-deploy-drift.sh` reports in sync.

- [x] **Batch 112 — A window change strands the rounds built against the old one** ✅ 2026-09-12
  Specified 2026-09-04 from a live report. A league created at 21:19 on Friday 4 September
  with a Friday 19:00 window, then edited to Saturday 12:00 ninety seconds later, ended up
  holding four rounds on two cadences — Fri 4 Sep, Sat 5 Sep, Fri 11 Sep, Sat 12 Sep —
  numbered 1, 3, 2, 4 in date order, with both Friday rounds holding no picks and the
  Fri 4 Sep one already past its deadline when it was written.

  Three defects compound. `populate_cadence_rounds` and `discover_fixtures` only ever add,
  so nothing retires a round built against a window the league no longer plays;
  `refresh_rounds` names this exact case in its own docstring and does not close it, and
  `unlocked_round_dates` then keeps the stranded round inside the discovery horizon, so it
  is re-synced daily and never ages out. `upcoming_slate_dates` includes today by date
  alone, so a league created on its own window day after the lock mints a round whose
  deadline has already passed. And `in_play` puts that dead round in tier 0 of
  `current_round_order` — ahead of every round still accepting picks — until
  `IN_PLAY_GRACE_MINUTES` past its own window closing, so the Coupon tab, the home card and
  the pick screen all default to a locked round nobody can claim on. Measured against
  production: the stranded Fri 4 Sep round and the real Sat 5 Sep round held the *same* 204
  fixtures, and the stranded Fri 11 Sep round would have taken the league over again a week
  later.

  **A league's rounds are its cadence and nothing else.** Remove
  `POST /api/v1/leagues/{slug}/gameweeks` and the "Add a one-off round" card in
  `LeagueSettingsPage`. Owner decision 2026-09-04: an extra week becomes a deployment-level
  fact in Batch 113 — declared once by a site admin, played by every league — so a league
  admin no longer writes rounds that a shared numbering has to accommodate. Production holds
  **zero** one-off rounds, so nothing anyone has used is being taken away, and the gap before
  113 lands is accepted rather than bridged.

  That is what makes the retirement rule derivable with **no new state**: a stranded round is
  one whose `starts_on` is not a cadence date for the league's current window over the
  horizon, which holds no picks, and which has not settled. No origin column, no migration,
  no backfill that could condemn a legitimate round. The no-picks condition is what makes it
  safe to retire a round whose lock has already passed — what `rederive_claim_periods`
  protects is a deadline members claimed against, and with no picks there is no claim; a
  settled round is history and is left alone whatever its date. A delete leaves a gap in the
  numbering, which `next_gameweek_number` already documents as correct.

  Retirement runs in the cadence populate behind creation and "refresh rounds", **and in the
  daily discovery job before it syncs** — so a league already in this state heals itself at
  06:00 without an admin touching it, and `unlocked_round_dates` cannot re-feed a date that
  has just been retired.

  Never mint a round whose lock has already passed. The populate skips a cadence date whose
  derived `locks_at_utc` is in the past *and* which the league does not already hold a round
  on — so a dead round is never created, while an existing round is never dropped by the
  same rule.

  Verification: a window edit moving the weekday, with and without picks on the stranded
  rounds; a stranded round that has locked but holds no picks (retired) beside one holding a
  pick (kept) and a settled one (kept); league creation on its own window day both before and
  after the lock; the daily discovery job retiring and then not resurrecting a stranded date;
  `current_round_order` over the resulting set; and the ad-hoc round endpoint and its settings
  card gone, with no route left behind. Reproduce the production shape — four rounds on two
  cadences — and assert it converges on two. Run the full PostgreSQL-backed gate.

  Scope boundary: retiring stranded cadence rounds, refusing to create an already-locked one,
  and removing the per-league ad-hoc round. No change to `in_play` or `current_round_order`,
  no change to how rounds are numbered or labelled, and no replacement for the removed
  endpoint — that is Batch 113. **API and web; stop for `/ship-prod` before Batch 113.**

- [x] **Batch 113 — The deployment has no season calendar, so every league counts alone** ✅ 2026-09-13
  Specified 2026-09-04 on the owner's decision, taken against the alternative of leading every
  round label with its date; amended 2026-09-05 with the backfill protocol below. Production holds
  two leagues and they already disagree about the
  same Saturday: 2-1 Hibs calls 5 September **Gameweek 5** while McCann's Defenders calls it
  **Gameweek 3**, because `next_gameweek_number` counts each league's own rounds from its own
  first one. Every league created mid-season starts that gap again, and the home card renders
  leagues side by side, so the disagreement is visible in one glance.

  Give the deployment a **season calendar** — one stored row per season, owned by site admins,
  carrying the week-1 anchor and the extra weeks. It is the object Batch 112 left a hole for
  when it removed the per-league one-off round, and the object deployment-wide numbering has
  been assuming all along.

  **Numbering.** A round's number is the football week it falls in, not how many rounds its own
  league has played. Week N is the week centred on the Nth canonical Saturday of the season,
  running Wednesday to the following Tuesday in UK local time — so a Friday-evening league and
  a Saturday league on the same weekend share a number, and a midweek round belongs to the
  weekend beside it rather than the one behind it.

  **The anchor is stored once and never recomputed**: the first canonical Saturday of the season
  on which any league in the deployment holds a round. Recomputing it would renumber a settled
  season the moment a league added an earlier round. Against the existing data the anchor is
  Saturday 8 August 2026, which leaves 2-1 Hibs's four settled rounds numbered exactly as its
  twelve members were told — 1 to 4, with 5 September as 5 — and moves McCann's Defenders' 5
  September round from 3 to 5, which is the alignment this batch is for. A round created earlier
  than the stored anchor takes week 1 alongside the existing week-1 rounds, separated by the
  within-week ordinal below; moving the anchor instead is refused once any round in that season
  has settled.

  **The backfill is a dry run before it is anything else.** Renumbering is a script in the shape of
  `backfill_names_and_numbers.py` (Batch 74, applied and independently verified on 2026-08-26), not
  an implicit side effect of the migration. It reports every round whose number moves — league,
  date, `was Gameweek N -> now Gameweek M` — and writes nothing until it is run a second time with
  an explicit apply flag. Renumbering a round members have already played is **permitted but never
  silent**: refusing it would leave a league that joined mid-season permanently unalignable, which
  is the invariant this batch exists to create, so the cost is recorded rather than prevented. That
  is the same tension Batches 41, 68 and 74 each landed on, and the same answer.

  Against today's data the dry run is nearly a no-op — 2-1 Hibs moves nothing, because the anchor is
  its own first round, and McCann's Defenders moves two rounds that hold no picks. The first real
  cost falls on the first league that joins mid-season with settled rounds behind it.

  **Applying it to production is not part of this batch's ship** (owner decision 2026-09-05). The
  batch delivers the script, its dry-run output and its tests; running it against production is a
  separate, explicit owner action, as Batch 74's was.

  **Extra weeks are global and are not optional.** A site admin declares an extra week by date;
  **every** league plays it, with no opt-out (owner decision 2026-09-04 — an opt-out or an opt-in
  would recreate by another route exactly the divergence this batch removes). The calendar
  declares the *date*; each league materialises it through its own kick-off times and competition
  selection, as the removed per-league endpoint did, so a league whose selection carries nothing
  on that date simply gets no round rather than an error — which is how `populate_cadence_rounds`
  already treats an empty date. Materialisation happens **on the discovery job, never in the
  request path**: the removed endpoint walked the provider inline while one admin waited, and that
  does not scale to every league in the deployment. Cost stays bounded because `discover_fixtures`
  groups by window, so an extra week costs one sweep per *distinct window* — two today, not two
  per league. Batch 112's retirement rule extends to match: a league's legitimate dates become its
  cadence **union** the declared extra weeks, so a round on a withdrawn extra week is retired by
  the rule that already exists.

  **A second round in one football week** — an extra week declared beside a weekend — takes a
  within-week ordinal in `starts_on` order: the bare number is that week's first round, a second
  takes `b`, a third `c`. Because extras are global the suffix is a property of the calendar
  rather than one league's private disambiguation, so "Gameweek 6b" names the same date
  everywhere. Every surface that prints a round label must render a non-integer one.

  `Gameweek.number` and `next_gameweek_number` are **kept exactly as they are**, and stop being
  displayed. They remain the league's internal ordinal: the never-reuse guarantee Batch 41 wrote
  down, the key `seasons_played` and the standings archive read, and the number a deleted round
  must not hand back. The season week is additive beside it, so nothing about picks, settlement,
  points or the leaderboard changes. `season_for` and `season_bounds` stay the single definition
  of where a season starts — the rollover is read from them rather than expressed a second time,
  which is the drift `seasons_played` already warns about.

  Placeholder rounds for the weeks a league joined too late to play are **deliberately not
  created**. They would enter `current_round_order` tier 3 and could open a new league's home card
  on an empty August round; they would need a denominator exemption in Batch 70's `picks_played`;
  and they would add an empty-round state to the round nav, the Season tab and `PickOpenSchedule`.
  A league's Season tab lists the rounds it actually played, under numbers the rest of the
  deployment agrees with. This is the owner decision in this batch most worth revisiting if the
  season shape reads wrong.

  The calendar's surface is the admin console, beside Dashboard, Sync and Results (Batch 69):
  read the season's weeks, declare an extra one, withdraw one that has no picks against it.
  Withdrawing a week any league has picks on is refused rather than cascaded.

  Verification: the week rule over a Friday, Saturday, Sunday and Wednesday round in one football
  week, and either side of a season rollover; the stored anchor surviving a later-added earlier
  round; an anchor move refused after a settlement; the backfill dry run naming every moved number
  and writing nothing without the apply flag, including a round that already holds settled picks;
  two leagues on different weekdays agreeing on
  a number; a declared extra week reaching every league including one whose competition selection
  excludes it; an extra week materialised by discovery rather than in the request path, charged
  one sweep per distinct window; withdrawal refused once a pick exists; the backfill reproducing
  2-1 Hibs's settled numbering unchanged and moving McCann's Defenders as stated; and a suffixed
  label rendering in the round nav, the home card, the Season tab and the combined coupon at
  390×844 in both themes. Run migrations and the full PostgreSQL-backed gate.

  Scope boundary: the season calendar — its anchor, its extra weeks, the within-week ordinal and
  the labels drawn from them. No change to `Gameweek.number`, to how picks or points are computed,
  or to `current_round_order`. No placeholder rounds, and no return of a per-league ad-hoc round.
  Do not begin until Batch 112 has shipped and `scripts/check-deploy-drift.sh` reports in sync.

- [x] **Batch 114 — The card offers prices that do not exist, and asking spends the quota** ✅ 2026-09-05
  Specified 2026-09-05 from a live outage. Members were refused with `ODDS_UNAVAILABLE` on the
  morning of a match day — Burnley v Bristol City (`72339770`) at 08:06:10 UTC, then `72204256`
  and `72202632` — on a round whose lock was still five hours away. odds-api.io was answering
  `429`: the free plan's 100/hour was gone by 08:06, and the hour had to roll over before anyone
  could pick again.

  The card was not the one the budget was sized for. 2-1 Hibs's open round held **202 fixtures,
  103 of them `england-fa-cup`** — the qualifying round, non-league ties from AFC Portchester
  down. `config.py` sizes the whole request budget on a measured 131-fixture Saturday: 14
  requests a sweep at ten ids per `/odds/multi`, 28/hour at the tightest tier. 202 fixtures is 21
  a sweep and 42/hour, before a single pick is submitted.

  And the log reads `fixtures=202 priced=99`. 202 − 103 = 99: **Bet365 priced not one of the
  103.** They cost 11 of the 21 requests in every sweep, and every one of them rendered on the
  card as a row no member could ever pick.

  **1. Learn that a price does not exist, and stop asking.** `CachingOddsProvider._snapshot`
  stores an unpriced event as `_Entry(None, stored_at)` — the same `stored_at` a real price gets
  — and `_stale` cannot tell the two apart, so a fixture the bookmaker will never price expires
  on the same thirty-minute clock as a Premier League match. At the near tier those 103 alone are
  22 requests an hour: a rate that spends the whole 500/day plan in a day, on the answer *no*.
  Give the negative entry its own far longer ceiling, and **persist it** — a marker on `fixtures`
  written by the sweep, not an in-process flag, because a restart otherwise re-shows every
  unpickable row and re-spends every request. Re-check on a bounded interval so a market a
  bookmaker opens late is still found.

  **2. Keep unpriceable fixtures off the card.** Owner decision 2026-09-05. The filter reads the
  stored marker, **never this request's fetch result** — a provider we cannot reach is not
  evidence that a fixture has no price, and filtering on a failed sweep would blank the whole
  card exactly when it is least affordable. `odds_degraded` must therefore never remove a row.
  Two floors: a fixture that becomes priceable reappears on the next re-check, and a filter that
  would empty a round which has fixtures shows them unfiltered instead. An empty card is a worse
  answer than an honest one.

  **3. The price a member clicks is the price they get.** Owner decision 2026-09-05. Today the
  card shows a price up to thirty minutes old and the submit path freezes a sixty-second one, so
  what a member taps has never been quite what they are scored on. Carry the displayed price on
  `SubmitPickRequest` and freeze it only if it still matches what the cache holds; otherwise
  refuse with a new `PRICE_MOVED` carrying the current price, and let them take it or leave it.
  The check costs **no upstream request** — it is read against the same cache entry the card was
  built from. This is what makes the guarantee independent of the TTLs: the pick path can go back
  to being strict and fresh without ever silently scoring somebody on a number they never saw.
  `pickErrorMessage` needs the copy for it.

  **4. A `429` must stop costing requests.** On the failure path `_snapshot` deliberately writes
  nothing, so a recovered provider is served fresh on the next page load rather than the next TTL
  boundary — and that reason holds for a network blip. It does not hold for a `429`, which says
  the quota is already spent: `72204256` was refused twice inside one second by a member tapping
  again, and each tap was a fresh upstream request against an empty budget. Hold a short cooldown
  after a `429` — serve the cache, and raise on the pick path without calling upstream — so a
  rate limit costs one request rather than one per retry.

  **5. Count the budget, reserve it, and bend before breaking.** Nothing counts what has been
  spent, which is why a five-hour-old card and an exhausted plan looked identical from the
  outside. Add per-hour and per-day counters on the provider, logged and shown on the admin
  dashboard. Then use them: **reserve a floor of the hourly allowance for the pick path**, so
  browsing can never starve the one action with a deadline, and widen the browse TTL as the
  remaining budget falls rather than refreshing at full rate into a wall. Freshness should
  degrade along a slope the counters can explain, not stop at a cliff nobody can see.

  With 1 and 2 in place a sweep costs roughly ten requests rather than twenty-one, and the near
  tier can *tighten* to around twenty minutes inside the same daily cap — fresher than the design
  that broke. Take that number from the counters once they exist rather than from this paragraph.

  **The guard for exactly this existed, and was green throughout.**
  `tests/test_request_budget.py` asserts the whole arithmetic against a real
  `CachingOddsProvider`, and claims in its own docstring that *if this passes, real traffic cannot
  exhaust the quota*. It passes because `LAUNCH_SATURDAY_FIXTURES = 131` is a hardcoded constant.
  Set it to the 202 production actually carries and **five of its twenty-one tests fail**: the
  saturated day, both ad-hoc round limits, one member changing their mind, and a league's whole
  pick allowance. `test_saturated_browsing_near_lock_stays_inside_the_hourly_limit` still passes —
  21 a sweep is 42/hour — which is why this arrived as a burst on a match morning rather than as a
  drift anyone could watch coming. The constant has to stop being a constant: derive it from the
  largest round the deployment actually holds, so a card that grows is what turns the suite red
  rather than what surprises a member.

  **Move the late slate refresh clear of the lock.** `refresh_slate` is pinned at `hour="9,13"`
  Europe/London in `create_scheduler` — 08:00 and 12:00 UTC in BST — and the second lands ninety
  minutes before a Saturday 13:30 lock, spending ~30 requests in the hour members are hardest to
  serve. Owner decision 2026-09-05: by then most members have already picked, so the freshness it
  buys is worth less than the quota it costs. Re-time it clear of the lock window, and take the
  schedule out of the source — a cron a deployment cannot change without a release is one nobody
  can move during an incident.

  **Production is running on a temporary override that this batch must retire.** On 2026-09-05 at
  09:02 UTC, to get members picking before that afternoon's lock,
  `ODDS_CACHE_NEAR_TTL_SECONDS` and `ODDS_CACHE_PICK_TTL_SECONDS` were both set to `3600` on the
  Railway `api` service — deliberately reversing the *this path must not degrade* rule in
  `_snapshot_selection` so a pick freezes whatever the cache holds. Item 3 replaces that bargain
  with a better one. Both variables are absent from the repository defaults, so the deployment and
  `config.py` currently disagree. Land this batch, delete both, and confirm the defaults hold.

  Verification: an unpriced event re-fetched once per negative ceiling rather than once per sweep,
  and its marker surviving a restart; a priced one unaffected; a fixture that turns priceable
  reappearing on the card; a degraded sweep removing **no** rows, and a round whose every fixture
  is unpriced still rendering; a submission carrying a stale displayed price refused with
  `PRICE_MOVED` and no upstream call, and the matching one accepted; a `429` followed by ten
  retries costing one upstream request, with the eleventh after the cooldown costing one more; the
  pick reserve holding when browsing has spent the hour; the TTL widening as the budget falls;
  and the late refresh no longer firing inside the hour before a lock. Reproduce the production
  shape — 202 fixtures, 103 never priced — and assert a day's browsing stays inside 500.
  `test_request_budget.py` must fail before the fix and pass after it, off a fixture count it
  derives rather than declares. Run migrations and the full PostgreSQL-backed gate.

  Scope boundary: what the provider's absence of a price means — to the cache, to the card, and to
  a submission — plus the counters and the late refresh's timing. No change to how points are
  computed from a frozen price, to the lock rules, or to the other scheduled jobs. Narrowing
  `leagues.competitions` is **not** the mechanism for item 2: the FA Cup third round in January is
  priced, and a league that excluded the competition would lose it; the deployment learning per
  fixture is right where a per-competition filter is wrong. API and web. No dependency on Batch 112
  or 113 — this is a live production defect and should be taken before both.

- [x] **Batch 115 — The budget certifies a round that no longer exists** ✅ 2026-09-27
  **Rescoped 2026-09-27 (owner decision): item 2 below, and nothing else.** This row was
  recorded on 2026-09-11 as superseded by Batch 119, folding both its items in, but 119's own
  row carried only item 1. That half shipped with it: the warm pass is
  `services/odds_warm.py`, run by the scheduler over the horizon `odds_warm_horizon_weeks`
  sets (default 1). Item 2 never did — `tests/test_request_budget.py` still declares
  `OBSERVED_LARGEST_ROUND = 202` and `OBSERVED_UNPRICED = 103` by hand, and its tripwire
  compares the database against that literal (checked 2026-09-27). So item 1, its open
  decision and its verification lines are done; the title has dropped their half, which was
  "Nothing learns until a member arrives". The primary change is to tests. The live
  measurement made the certified budget red, so the owner also approved the item 2 lever
  on 2026-09-27: browse TTLs move from 2h / 1h / 30m to 4h / 2h / 1h, while the 60-second
  pick tier stays fixed. `scripts/check-deploy-drift.sh` counts anything under `apps/api`
  as reaching the image, so a `/ship-prod` follows close-out.
  Specified 2026-09-06 from the `/ship-prod` of Batch 114, which closed the outage and left
  two things measurably open. Both are about the same thing: the deployment now *can* learn
  which fixtures a bookmaker prices, and nothing makes it learn at a useful moment or feeds
  what it learns back into the number the suite certifies.

  **1. The marker is written on the critical path, and only there.** Measured against
  production fifteen minutes after `023` applied: `odds_checked_at_utc` is **`never`** across
  all 1,003 fixtures, and zero are marked. That is correct behaviour and it is the problem —
  `record_observations` runs in `current_gameweek`, so the only thing that teaches the
  deployment anything is an authenticated member opening a pick screen. The consequence
  falls exactly where Batch 114 was written to defend: the **first** member to open the card
  on a match morning pays the whole cold sweep — `ceil(264 / 10) = 27` requests against a
  100/hour plan — in the hour everyone else is trying to pick, and every member after them
  picks for free off what that one member bought. The six-hour re-check has the same shape:
  whichever card load happens to land after it falls due pays for all of it.

  `refresh_slate` already exists to firm up the imminent card, and its docstring still says
  *"Odds themselves are snapshotted onto each pick at pick time and served through the
  provider's own TTL cache, so there is nothing to warm here."* Batch 114 made that sentence
  false. There is now something to warm, and it is the one thing that is expensive exactly
  when it is least affordable.

  **Warm the marker on the scheduled pass, so a member never pays to discover it.** The job
  sweeps each open round's askable fixtures once, writes the marker from what comes back, and
  commits — the same `askable` / `record_observations` pair the card runs, called from a job
  that has no member waiting on it.

  **This is not free, and the arithmetic should be stated rather than implied.** A brand-new
  round costs one full sweep — 27 requests at today's largest — wherever it is paid. Warming
  it means paying that on the job *and* a cheaper priced-only sweep when the first member
  arrives, so the absolute daily total rises by roughly one sweep per new round. What it buys
  is the removal of a 27-request spike from the hour before a lock, replaced by about ten.
  The daily cap has the room and the hourly one does not, which is the whole reason the tiers
  are shaped the way they are. Steady state is cheaper still, because the marker persists and
  only the re-check cadence re-pays.

  Open decision for the owner: whether the warm pass covers **every** open round or only the
  imminent one. `refresh_slate` already uses a horizon of 1 and says why — the far weeks have
  not firmed up. The same argument applies here, and the counter-argument is that a league
  whose round opens early then gets no warming at all.

  **2. The certification is sized on a round that no longer exists, and it went stale in a
  day.** Batch 114 recorded `OBSERVED_LARGEST_ROUND = 202` / `OBSERVED_UNPRICED = 103` from
  the outage. Preflight for its own shipment, the next day, measured the largest round at
  **264** — and 242 behind it — with **zero** FA Cup fixtures: the long tail is now 40
  `england-amateur-fa-trophy` plus a spread of `england-amateur-*` divisions. The shape
  recurred within twenty-four hours under a different competition, which is the strongest
  argument yet for the scope boundary Batch 114 drew: the deployment learning *per fixture* is
  right where a per-competition filter would already be catching nothing.

  `test_the_budget_covers_the_largest_round_the_database_holds` is the tripwire Batch 114 added
  for exactly this and it is already red against production data. It passes on the gate only
  because CI runs against a scratch database with no rounds in it — which is honest, and is
  also why a hand-maintained constant will go stale again the moment nobody re-measures.

  **Stop maintaining the number by hand.** The suite should read the largest round *and* its
  unpriced share out of the database when one is present, and fall back to the recorded
  measurement only when there is not — with the recorded pair kept as a dated floor rather
  than as the thing being trusted. That is the difference between a constant that lied for a
  month and a measurement that re-takes itself. Record today's as 264, and record that its
  unpriced share was not yet knowable when this was specified, because item 1 had not run.

  Then re-run the whole budget suite against the real numbers and **fix whatever turns red**.
  That is the part that cannot be sized in advance: at 264 fixtures the answer depends on the
  priced share, and if it does not fit, the fix is a decision — a tighter horizon, a different
  tier, or a bigger plan — not a smaller assertion. Never reach green by loosening the guard;
  that is what made this necessary twice.

  **Explicitly out of scope: tightening the near tier.** Batch 114 observed that a cheaper
  sweep might let the near tier tighten to around twenty minutes — *fresher* than the design
  that broke — and said to take that number from the counters rather than from the paragraph.
  The counters shipped; they have no production data through them yet, and item 1 is what will
  give them some. Deciding it here would be taking the number from the paragraph after all.
  The 2026-09-27 decision goes the other way: the derived 264 / 89 shape cannot satisfy the
  free plan at the old ceilings, so browsing deliberately loosens to 4h / 2h / 1h. Pick
  submission remains on its separate 60-second ceiling and still refuses `PRICE_MOVED`.

  Verification: the scheduled pass writing the marker with no member involved, and a member's
  first card load afterwards costing the priced subset rather than the whole round; the pass
  being a no-op for a round already learned inside its re-check window; a degraded or
  rate-limited pass writing **nothing**, on the same evidence rule the card uses; the pass not
  running inside the hour before a lock, beside the `refresh_slate` timing Batch 114 moved; the
  budget suite deriving both figures from a seeded database and falling back to the recorded
  pair without one; the tripwire passing against a round larger than the recorded floor once
  the derivation is live; and the full suite green against the production shape as measured at
  the time the batch is built rather than as written here. Run migrations and the full
  PostgreSQL-backed gate.

  Scope boundary: when and by what the marker is learned, and where the budget suite gets its
  figures. No change to what the marker *means*, to the card filter, to `PRICE_MOVED`, to the
  `429` cooldown, or to the reserve. The only runtime change is the owner-approved browse TTL
  move from 2h / 1h / 30m to 4h / 2h / 1h; the 60-second pick tier does not move. **API only
  — no web half, so nothing reaches members until `/ship-prod`.** Depends on Batch 114, which
  shipped 2026-09-06; independent of Batches 112 and 113.

- [x] **Batch 116 — A pick alert names a selection nobody can place, and stamps the product's
  name over the league's** ✅ 2026-09-12
  Specified 2026-09-11 from the owner's live use of the alerts Batch 107 shipped. Two defects
  in the same three-line tray entry, specified together because both decide whether the alert
  is usable without opening the app.

  **1. Half the selections the product offers cannot be named in an alert.** `notify_pick_made`
  interpolates `pick.runner_name` raw (`notification_triggers.py:281`), and `_runner_name`
  (`odds_api.py:301`) composes that string from the market alone: Match Odds returns a team
  name, but **BTTS returns the bare word `Yes` or `No`, and a draw returns `The Draw`**. So a
  BTTS claim reaches the league as *"Dave picked Yes @ 1.80 · 3/12 picked"* — a price, a
  progress count, and no fixture. The alert exists because the coupon is a land-grab and the
  rest of the league needs to know what has gone; on a BTTS or draw claim it says something
  has gone and refuses to say what.

  The product's vocabulary for this already exists — the API's does not. `selectionSummary()`
  (`lib/coupon.ts:145`) renders exactly the right phrase, `Both teams score (Forfar v
  Brechin)`, and every coupon row, pasted line and home card has used it since Batch 105. The
  alert is the one surface that never got it, because the API composes its own copy. The two
  are not merely unimplemented on one side: the API says `The Draw` where the web says `Draw`
  and `Yes` where the web says `Both teams score`, so this is a divergence to close, not a
  helper to port verbatim. `fixture.home` and `fixture.away` are already loaded at both call
  sites (`picks.py:379` and `:412`), so naming the fixture costs no query.

  **The completion alert has the same defect and a harder fix.** `_completion_body`
  (`notification_triggers.py:296`) reads `completion.selection`, a stored `String(120)`
  written from `pick.runner_name` at the transition (`gameweek_completion.py:56`). That row is
  deliberately frozen — a retry must quote the round as it completed, not as it stands — so
  naming the fixture means either composing the phrase before the insert or carrying the teams
  as their own columns. **Prefer columns to a composed string:** the stored value is a datum
  today and would become a rendered sentence, which is what makes the next copy revision a
  migration. Either way this is migration `024`.

  **2. The product's name arrives twice, and only one of the two is ours to remove.** The owner
  reports the alert reading as being *from Coupon* when it does not need to. Nothing in the
  payload says it — `notification_triggers.py:280` sets the title to `member.league_name`,
  `push_notification_service.py:164` encodes `{title, body, data}` verbatim, and `sw.ts:90`
  hands it straight to `showNotification`. There are exactly two candidates, with different
  fixes:

  * **The platform's own attribution.** `short_name: 'Coupon'` (`vite.config.ts:49`) is what
    iOS and Android stamp above every notification from an installed PWA. It cannot be
    suppressed, only renamed.
  * **The title.** For the league whose slug is `the-coupon` — whose name is very likely the
    `DEFAULT_LEAGUE_NAME` of `"The Coupon"` (`seeds.py:35`) — the title *is* "The Coupon",
    sitting under an OS header reading "Coupon". Batch 107 moved the league name into the
    title precisely because the tray is already league-scoped; on this one league that
    decision prints the product's name twice and the league's name never.

  **Owner decision, and the batch should not start without it: a screenshot of the actual
  notification.** If it is the OS header the fix is a manifest rename and is cosmetic. If it
  is the title the fix is behavioural — a league whose name is the product's name needs a
  different title, and that is a rule to choose rather than a string to edit. Guessing here
  ships copy the owner did not ask for, into the one surface that reaches a phone unprompted.

  Verification: a BTTS claim and a draw claim each reaching the tray naming their fixture, and
  a Match Odds claim not naming it redundantly — the `fixtureContext` rule, where a team
  selection takes the *other* team and a draw or BTTS call takes the pairing; the completion
  alert naming the fixture off the frozen row, including on a retry that runs after the final
  picker has moved their pick; the copy assertions at `test_notification_batch_76.py:398` and
  `test_pick_progress_batch_107.py:338` updated to the new phrasing rather than loosened;
  migration `024` applying and rolling back on clean `pgserver`; and the full
  PostgreSQL-backed gate.

  Scope boundary: what a pick alert *says*. No change to who receives one, to the per-league
  mute, to quiet hours, to the `tag` collapsing, or to the progress counts Batch 107
  established. No change to the pick-reminder or picks-open copy. **API only, plus the one
  manifest line if item 2 resolves that way — otherwise no web half, so nothing reaches
  members until `/ship-prod`.** Independent of Batches 112, 113 and 115.

- [x] **Batch 117 — Home names the round it has finished with and never the one it is asking
  about, and the coupon is the last thing on the coupon page** ✅ 2026-09-12
  Specified 2026-09-11 from the owner's live use. Two complaints about the same failure from
  opposite ends: a member cannot tell which round a surface is talking about, and the thing
  the whole game builds toward is below the fold for the entire window in which it can be
  acted on.

  **1. The only round home names is the one that is over.** `LastResultPanel` prints `Last
  result · {round.label}` (`DashboardPage.tsx:579`), resolved through `roundName()` to
  "Gameweek 4". The card above it — the live one, carrying the deadline, the member's own
  claim and the progress count — prints a state badge, a clock and a selection, and **never
  names its round at all**. The owner's reading is exact: last result says Gameweek 4 and this
  week says nothing.

  **The frontend cannot fix this alone.** `LastResult` carries `number` (`me.py:122`);
  `CurrentRound` does not (`me.py:86`). That absence is why `lastRoundView`'s fallback branch
  degrades to a bare date instead of calling `roundName` — the field is not there to call it
  with. So this is an API addition, a type addition, and a label.

  Add `number` to `CurrentRound`, **optional and nullable on the web side**, for the reason the
  rest of `types.ts` already documents: Vercel releases the web app on merge while the API
  waits for `/ship-prod`, so for that window the field is absent and the card must print the
  date rather than a blank. `roundName(number, fallbackDate)` (`coupon.ts:80`) already encodes
  that fallback and needs no change.

  **2. The coupon leads only once it is too late to act on it.** `CurrentRoundPage.tsx:444`
  orders the page `couponFirst ? couponBlock : slateBlock`, and `couponLeads` (`coupon.ts:287`)
  is true only for `complete`, `locked_incomplete` and `settled`. While picks are open — the
  whole period in which a member has anything to do — the fixture slate leads and the combined
  coupon sits beneath a list Batch 105 sized for a hundred fixtures. The owner wants it at the
  top unconditionally.

  **And there is no collapse to put it behind.** `CouponSection` always renders the fold card
  and the full `<ol>` of every member's leg. Moving it up without collapsing it would push the
  slate down by the league's entire membership, so the two halves of this item are one change
  rather than two. `CompetitionSection` (`CurrentRoundPage.tsx:476`) is the house accordion
  pattern and should be followed rather than reinvented.

  **Owner decision: what a deep link does to a collapsed section.** The completion alert links
  to `#coupon` (`coupon_section_url`, `notification_triggers.py:220`), `CouponCompleteNotice`
  scrolls there, and `focusCouponSection` (`CurrentRoundPage.tsx:57`) focuses it. All three
  exist to put a member in front of the finished coupon and all three would land them on a
  closed accordion. Auto-expanding on arrival is the obvious answer and it is still a
  decision, because it means the section's open state is not purely the member's.

  Note what this retires: if the coupon always leads, `couponLeads` has no callers. Delete it
  rather than leaving a phase helper nothing consults.

  Verification: the home card naming its round on an API that sends `number` **and** falling
  back to the date on one that does not — both directions tested, because the second is the
  live state between this batch's close-out and its `/ship-prod`; the coupon section rendering
  above the slate in every `RoundPhase`, `not_open` included; the section collapsed on first
  paint with its state surviving a re-render; arrival via the completion notice, the `#coupon`
  fragment and `focusCouponSection` each behaving as the decision above settles; the
  accessibility suite passing on the new accordion; and the full gate.

  Scope boundary: which round a surface names, and where the coupon sits on the page. No
  change to what the coupon *contains*, to `buildCouponShareText`, to the pasted text, to
  `RoundStatus`, or to the home card's states and clocks (Batch 106). **Both halves — the web
  half reaches members on close-out and `number` does not until `/ship-prod`, which is why the
  fallback is the tested case and not the incidental one.** Independent of Batches 112, 113
  and 115.

- [x] **Batch 118 — Every word the product says to someone outside it describes a flow that no
  longer exists, and the page that says it properly cannot be reached** ✅ 2026-09-12
  Specified 2026-09-11 from the owner's live use. The invite message and the browser landing
  page are one problem with two faces: together they are the entire first impression, neither
  has kept up with the app behind them, and a working version of one is already written and
  orphaned.

  **1. The invite tells people to get their PIN from an admin.** `buildInviteMessage`
  (`invite.ts:17`) says *"Then sign in with the display name and PIN from your admin."* That
  flow is gone, and the codebase already records it: `BrowserOnboarding.tsx:11` notes that
  *"signup became public on 2026-08-22, so the old 'your admin will provide your details' line
  was describing a flow that no longer exists."* The onboarding copy was corrected then; the
  invite copy was not — and the invite is the half that gets sent to strangers.

  Two further drifts in the same fourteen lines. It routes the recipient through *"Open
  Leagues → Join by code"* (`invite.ts:19`) while `/join/:token` invite links exist as a
  one-tap path that `LeagueAdminInvitesPage.tsx:84` already mints, so the message explains only
  the clunkier of the two flows it could offer. And it opens with *"Install the app first:"*
  over the bare origin (`invite.ts:15`), which is wrong for a desktop recipient and drops
  every other recipient onto item 2.

  **2. The landing page that works is orphaned; the one people reach has holes.** There are two
  onboarding surfaces and the product routes to the weaker one.

  `WelcomePage` is already close to what the owner is asking for: per-platform install steps
  for iOS, Android and desktop, with register and sign-in links. **Nothing links to `/welcome`
  and nothing redirects there.** Its only reference outside the route table is the
  `SELF_MANAGED` exclusion at `InstallPromptController.tsx:9` — the one piece of code that
  mentions the page does so in order to stay out of its way.

  What visitors actually reach is `BrowserOnboarding`, via `InstallPromptController`, and it
  has two holes:

  * **Desktop gets nothing at all.** The controller returns `null` when `!isMobile`
    (`InstallPromptController.tsx:57`), so a desktop visitor lands on the login screen with no
    statement of what the app is. The invite message sends them there.
  * **Android without `beforeinstallprompt` gets nothing either.** The install button renders
    on `canInstall` and the manual steps on `isIos` (`BrowserOnboarding.tsx:39` and `:46`).
    Firefox Android, Samsung Internet, or Chrome before the event fires satisfies neither: the
    explainer renders and beneath it there is no install instruction of any kind.

  **The fix is mostly routing, not writing.** Settle which surface is the landing page and
  delete the other before drafting a word — two components answering the same question is how
  one of them went stale unnoticed. Then fill the two holes: a manual Android path that does
  not depend on an event firing, and a desktop story that says plainly what the app is.

  **Owner decision: whether desktop is a supported way to play or a prompt to install.**
  `DesktopInstructions` (`WelcomePage.tsx:57`) says the app works in a desktop browser and
  offers register and sign-in; `InstallPromptController` gates nothing on desktop, which is
  consistent with that; the invite message tells everyone to install first. Two of the three
  agree and the copy is the odd one out, but the owner should confirm that reading before the
  invite is rewritten around it.

  Verification: the invite message naming no PIN-from-admin flow, offering the invite link as
  the primary path with the join code as the alternative, and reading correctly for a desktop
  recipient; one landing surface reachable from a cold visit on each of iOS Safari, iOS
  non-Safari, Android with the install event, Android without it, and desktop — with install
  instructions present in every mobile case and a description of the product present in all
  five; the orphaned surface deleted rather than left behind; `BrowserOnboarding.test.tsx` and
  `invite.test.ts` asserting the new copy's claims rather than its old strings; the
  accessibility suite passing on whichever surface survives; and the full gate.

  Scope boundary: what the product says to a person who is not signed in, and which component
  says it. No change to registration, to the join-by-code or invite-token endpoints, to
  `JoinPage`'s claim flow, or to the PWA manifest. No change to anything behind the login.
  **Web only — it reaches members on close-out, with no API half and nothing owed to
  `/ship-prod`.** Independent of Batches 112, 113 and 115.

- [x] **Batch 119 — Discovery cannot afford to run, and nothing said so for a week** ✅ 2026-09-12
  Specified 2026-09-11 from a live investigation, and it supersedes Batch 115 (fold that
  row's two items into this one). **No round was created by any scheduled job between
  2026-09-04 20:21 and this batch being written** — a week in which 2-1-Hibs's twelve
  members had nothing to play, their 12 September round did not exist, and the only thing
  that surfaced it was somebody going looking.

  **`fetch_slate` costs one request per UK competition, and the catalogue is 67.**
  `config.py` documents "~30" and `test_request_budget.py` hardcodes `UK_COMPETITIONS = 30`.
  Measured live on 2026-09-11: `fetch_competitions` returns **67**, and one `fetch_slate`
  logged `uk_leagues=67`. `discover_fixtures` fetches once per `(window, date)`, so the
  daily run costs

      2 distinct windows x 2 cadence dates x 67 competitions = 268 requests

  against a plan of **100/hour**. It cannot complete. It takes a `429` partway, raises out
  of `_league_events` -> `fetch_slate` -> `discover_fixtures`, and `run_discover_fixtures`
  catches it as `log.exception("fixture discovery failed")` and returns `False`. Reproduced
  by hand: the first `fetch_slate` returned 176 fixtures; the next raised
  `odds-api.io /events rate-limited (429), not retried`.

  **Worse, the run discards what it achieved.** `run_discover_fixtures` commits once at the
  end, so an exception anywhere skips the commit and the `async with` rolls the whole
  session back. Every completed `(window, date)` — bought and paid for — is thrown away.
  A run that got 100 requests in has nothing to show for them, and tomorrow's run starts
  from the same place and fails the same way. **Commit each `(window, date)` as it lands**,
  so a run that cannot finish still leaves the deployment better off than it found it.

  **The dates and the logic are fine, and that is worth recording** so nobody re-debugs it:
  `active_leagues` returns both leagues, `window_for` is right, `upcoming_slate_dates`
  returns `['2026-09-12', '2026-09-19']`, and a hand-run `fetch_slate` -> `verify_slate` ->
  `sync_slate` produced a 12 September round for 2-1-Hibs with 176 fixtures. Nothing is
  broken except the budget.

  **This is the same defect as Batch 114, in the same file, one constant along.** Batch 114
  existed because `LAUNCH_SATURDAY_FIXTURES = 131` described a world that had grown to 202,
  inside a suite whose docstring claims that if it passes, real traffic cannot exhaust the
  quota. `UK_COMPETITIONS = 30` is the identical shape:
  `test_discovery_is_a_fixed_daily_cost_independent_of_traffic` asserts `30 x 2 = 60 <= 100`
  and passes, while the real burst is 268. **Derive it the way Batch 114 derived the fixture
  count** — from the provider catalogue or from the deployment's own leagues — so the number
  re-takes itself. A second hand-maintained constant beside the one just fixed is not an
  oversight to correct quietly; it is evidence that the fix was too narrow.

  **Then make discovery fit the plan. Owner decision, 2026-09-11, in two halves** — taken
  against the alternatives of shortening the horizon or spreading the run across hours, both
  rejected because the horizon exists so a member picking on Tuesday already has a full card.
  The cost is `windows x dates x competitions`, and both halves attack the last factor.

  **The product half: the deployment stops playing competitions nobody wants to pick.**
  Remove every `england-amateur-*` competition **except the national leagues**, remove the
  FA Trophy, and remove Ireland — which in practice means Northern Ireland, because the
  catalogue carries no Republic of Ireland competition at all. Northern Ireland is a UK
  division and dropping it is a deliberate product call, not a side effect of the wording.
  Measured against the pool on 2026-09-11: of the **33** competitions that have ever carried
  a fixture onto a round, this removes **13** and keeps **20** — the eleven English amateur
  divisions (Isthmian, Northern Premier, both Southern League Premiers, Super League 2 Women
  and five more) plus the FA Trophy, plus the two Northern Ireland divisions.

  This half is **member-visible**: the card shrinks, and it is meant to. It is also what
  makes the 264-fixture rounds stop happening — the long tail that exhausted the plan on
  2026-09-05 and again on 2026-09-11 was exactly this set.

  **The cost half: discovery stops walking competitions that have never carried a fixture.**
  The catalogue holds 67 UK competitions and the pool holds 33, so **34 have never once put a
  fixture on a round** and every daily run pays a request each to find that out again. This
  half is invisible to members — those competitions return nothing whether they are asked or
  not.

  Together the daily run is roughly `20 x 2 windows x 2 dates = 80` requests against a
  100/hour plan. **Take that 67 from a live `fetch_competitions` when the batch is built, not
  from this paragraph** — the number in Batch 114's suite was stale within a day, and this one
  is a week old already.

  **The residual, which this batch must handle rather than leave:** a competition that is
  never walked can never be discovered, so skipping the never-used ones is a ratchet that
  slowly starves the catalogue. A periodic full-catalogue walk is required — weekly is the
  obvious cadence — and it costs the untrimmed count, so it needs a slot where that fits
  (its own hour, or a single date) rather than being folded into the daily run.

  **Silence has to become an alarm.** The admin dashboard shows stuck rounds and scheduler
  state, and neither could see this: the scheduler was running perfectly and every round it
  held was in the past. Two reads would have caught it on day one — **the newest round
  creation time across the deployment**, and **any league with members and no open round**.
  Both are one query and neither spends a provider request. A job that fails every day for a
  week while reporting nothing is the actual defect here; the arithmetic is only its cause.

  **A second, independent defect found in the same investigation.** `/odds/multi` answers
  `400 One or more eventIds not found` when **any** id in the chunk is unknown, and
  `_event_odds` loops chunks with no per-chunk handling, so one dead id raises out of the
  whole sweep. Observed in production: `fixtures=202 priced=0` three times in one evening,
  with the degraded banner, on a settled round. The 20 failing ids were all matches played
  between 29 August and 5 September — odds-api.io expires an id after its match — and **738
  already-played fixtures are still pooled**, so this grows. Isolate the chunk: a `400` on
  one chunk should cost that chunk's ten their prices, not the card its prices. And an id
  the provider says does not exist is a durable fact about that fixture, which is exactly
  what Batch 114's marker is for — record it rather than re-asking forever.

  **Folded in from Batch 115**, whose premise this investigation confirmed and sharpened.
  The marker read `0 checked` across all 1,003 fixtures a week after `023` shipped, and the
  reason was not only that a member has to arrive: every sweep that did run was degraded by
  the defect above, so `observed` was empty and `record_observations` correctly wrote
  nothing. Warm the marker on a scheduled pass as 115 specifies; and note the related
  observability gap in Batch 114's own design — a fixture that was priced and still is
  writes nothing at all, so "never swept" and "swept, everything priced" are
  indistinguishable in the data. That ambiguity cost real time in this investigation.
  Record a sweep timestamp per round, or accept the ambiguity deliberately and write down
  why.

  **The 12 September round was created by hand** on 2026-09-11 to unblock the twelve
  members, via `populate_cadence_rounds` with `provider=None` — pool only, zero provider
  requests — after a rolled-back dry run. It is gameweek 6, 179 fixtures, locking
  13:30 UTC, picks opening 02:00 UTC, which matches the league's own cadence exactly. That
  is a manual intervention standing in for a job, and it is the thing this batch exists to
  stop being necessary.

  Verification: the measured catalogue size driving the budget assertions rather than a
  literal, and `test_discovery_is_a_fixed_daily_cost_independent_of_traffic` failing against
  67 before the fix and passing after it; the trim removing exactly the thirteen named
  competitions and keeping the national leagues, asserted against the slug rules rather than
  a hand-listed set; a competition with no stored fixture skipped by the daily run and still
  reached by the periodic full walk; a discovery run that exhausts the plan partway
  leaving every completed `(window, date)` committed; a run that completes leaving the same
  rounds it does today; the two silence alarms firing against a database whose newest round
  is a week old and whose league has members and no open round, and staying quiet against a
  healthy one; a `/odds/multi` chunk answering `400` costing only that chunk its prices,
  with the rest of the card priced; an expired id recorded rather than re-asked; and the
  warm pass writing the marker with no member involved. Reproduce the production shape — 67
  competitions, 2 windows, 2 dates — and assert the daily run fits 100/hour and 500/day. Run
  migrations and the full PostgreSQL-backed gate.

  Scope boundary: what discovery costs, what survives a partial run, what the deployment
  says when a job stops producing, and per-chunk isolation of the odds fetch. No change to
  what a round *is*, to the cadence, to pricing rules, to `PRICE_MOVED`, or to the TTL
  tiers. Does not fix Batch 112's stranded rounds, which are visible in the same data and
  stay 112's. **API only — nothing reaches members until `/ship-prod`.** Supersedes Batch
  115; independent of 112 and 113, and should be taken before both.

- [x] **Batch 120 — The member who loses a simultaneous claim is told the app failed, not that someone beat them to it** ✅ 2026-09-22
  — specified from `docs/review/2026-09-13/02-correctness.md`, CORR-08 (HIGH, live).
  Ten or more concurrent submissions for one selection produce exactly one winner — the
  uniqueness invariant holds — but several losers receive **500** instead of 409. The
  handler catches the integrity error and rolls back correctly, then builds the conflict
  message from the league object the rollback has just expired, which needs a database
  round trip in a context that cannot do one. The 500 carries no CORS header, so the
  browser sees a network failure and the offline queue reports "we didn't hear back" and
  then "didn't land — ready to send again" when the selection is in fact gone. Fixture
  scope behaves the same way.

  Read whatever the conflict message needs into a local before the commit (or refresh the
  object before using it) and return the 409 the code already intends.

  Verification: a test firing ≥10 concurrent submissions for one selection in both claim
  scopes, asserting exactly one 201, zero 500s, and the rest carrying the documented
  conflict code; and that the response carries the CORS header.

  Scope boundary: the pick router's conflict path only. No change to the uniqueness
  constraints or to the client. **API-carrying.**

- [x] **Batch 121 — A round stranded by a window change can be picked, settles, and scores** ✅ 2026-09-22
  — specified from `docs/review/2026-09-13/02-correctness.md`, CORR-09 (HIGH, live) and
  CORR-13 (MED). Changing a league's window strands the current week's round. Retirement
  is bounded by the furthest date in the new cadence, so a round one day past it survives
  the next couple of discovery runs while still being listed to members; the pick path
  checks only status and time, so anyone browsing the rounds list can claim it, and once
  it holds a pick it can never be retired. Settlement has no per-week guard and standings
  sum every settled round, so both rounds in that football week settle and both count —
  reproduced as 100 points over five scoring rounds against 80 over four on otherwise
  identical play. Both rounds also render the same bare week label.

  Extend the retirement bound through the end of the football week (the following
  Tuesday) so a same-week stray is retired before it can be picked, and refuse to settle
  more than one round per league per football week.

  Verification: the reproduction — a Saturday-to-Friday window change mid-week — leaves
  exactly one scoring round and one label; a stray round that already holds a pick is
  reported rather than silently scored; Batch 112's existing retirement rules still hold.

  Scope boundary: retirement bounds and the settle guard. No change to what a round is,
  to the cadence, or to scoring arithmetic. **API-carrying.**

- [x] **Batch 122 — A league admin can clear any member's PIN, including a site admin's, and take over the account** ✅ 2026-09-22
  — specified from `docs/review/2026-09-13/01-security.md`, SEC-15 (HIGH, live).
  `POST /leagues/{slug}/members/{id}/reset-pin` is gated by league-admin of that league and
  checks only that the target is an active member, never the target's role. It clears the
  PIN and opens the claim window that the **unauthenticated** `/auth/pin/set` closes — so
  the admin sets the victim's PIN and signs in as them. Reproduced end to end against a
  site admin who was an ordinary member of the attacker's league: the attacker reached the
  admin console their own account had been refused from minutes earlier. Anyone can create
  a league and become its admin, and the victim is never notified.

  Refuse the reset when the target holds the site-admin role, and when they are an admin of
  any league; those resets go through the site console only.

  Verification: a test that a league admin resetting a site admin is refused; a test that
  an ordinary member reset still works; the existing admin-console suite stays green.

  Scope boundary: the league-scoped reset endpoint's target check. No change to the reset
  mechanism, the claim window, or the site console. **API-carrying.**

- [x] **Batch 123 — A named member can be locked out of sign-in for a whole Saturday for five requests every fifteen minutes** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/01-security.md`, SEC-18 (HIGH, live).
  Five wrong PINs lock an account for fifteen minutes and the lock is account-wide: the
  correct PIN from a different address is refused. Display names are on every leaderboard,
  so any member can sustain the lock on a rival indefinitely. The client makes it worse —
  on a cold start with an expired access token it forces a PIN unlock rather than using
  the still-valid thirty-day refresh token, and shows every failure as "Invalid PIN".

  Two halves. **Web:** attempt a token refresh with the stored refresh token before
  falling back to a PIN login, so a member holding a valid session is admitted during a
  griefing lock. **API:** per-source backoff alongside the account lock, and a push when an
  account locks. Do not admit a correct PIN during a lock — that reopens unlimited guessing.

  Verification: a test that a valid refresh token signs a member in while their account is
  locked; a test that brute force is unchanged; a test that a lockout notifies the member.

  Scope boundary: the unlock path and the lockout limiter. No change to the lockout
  duration or attempt count. **API + web — the web half helps on its own.**

  **Review 2026-09-28 (SEC-28): the API half does not hold.** The per-source budget is
  charged after the lock is written and never checked first, so one address still locks any
  number of accounts; the batch's test asserts only that some response was a 429.

- [x] **Batch 124 — A removed member walks back in with the old join code, and approval-gated leagues are not gated** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/01-security.md`, SEC-16 (MED, live). Removal
  never rotates the join code, join-by-code has no removed-or-banned check, and the
  membership upsert restores the soft-deleted row — so a member who saw the code, was
  removed, and pasted it back was in again immediately. Separately, a `public_request`
  league that refuses a join request as pending admits the same person through
  join-by-code without approval.

  Rotate the join code on removal (or record an exclusion), and make join-by-code respect
  `public_request`.

  Verification: a test that a removed member's old code is refused; a test that
  join-by-code on a `public_request` league creates a request rather than a membership.

  Scope boundary: removal and the join-by-code path. No change to invites or to the
  privacy enum. **API-carrying.**

- [x] **Batch 125 — A site admin can consume a selection in a league they never joined** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/01-security.md`, SEC-17 (MED, live). The
  league-membership dependency lets site admins bypass the membership check, and the bypass
  covers writes as well as reads. A non-member site admin submitted a pick that took the
  selection from a genuine member, appeared in no member list or standing, and could not
  undo it by leaving.

  Split the dependency into a read variant (bypass kept, for oversight) and a write variant
  that requires real membership.

  Verification: a test that a non-member site admin is refused on the pick path; a test
  that site-admin read access to any league is unchanged.

  Scope boundary: the dependency and its call sites. No change to the admin console.
  **API-carrying.**

- [x] **Batch 126 — A member can display another member's exact name on the league table** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/01-security.md`, SEC-20 (MED, live). The
  per-league display-name override stores whatever it is sent, bounded only by length: no
  uniqueness within the league, no charset or confusable handling. The roster, standings
  and coupon all render the override, so two members can appear under one name. The
  registration path does enforce case-insensitive uniqueness; this path is the gap, and it
  matters because the owner's text-only decision makes the name the whole of a member's
  identity.

  Enforce uniqueness on the effective name within a league and reuse the registration
  path's charset rules.

  Verification: a test that an override colliding with another member's effective name is
  refused; a test that clearing the override still works.

  Scope boundary: the override endpoint. No change to global display names.
  **API-carrying.**

- [x] **Batch 127 — The web app is built and tested on a runtime that stopped receiving security fixes in April** ✅ 2026-09-24
  — specified from `docs/review/2026-09-13/04-performance-operations.md`, OPS-11 (HIGH,
  live). Node 20 reached end-of-life on 2026-04-30 and is still what CI and the web build
  use; the engines floor has never been raised. Python 3.12 is fine until late 2028.

  Move CI, `scripts/ci-local.sh` and the Vercel build to Node 22 and raise the engines
  floor. Fold in OPS-15's toolchain refresh and PIPE-09's pnpm pin if they come cheaply.

  Verification: the full gate green on Node 22, locally and in CI; the deployed web app
  serving the same bundle behaviour.

  **Re-verified 2026-09-24: reproduces for testing, not for the production build.** CI's three
  Node jobs, `scripts/ci-local.sh`, the root engines floor (`>=20.0.0`) and `.nvmrc` were all
  Node 20. But the production Vercel project builds from `apps/web`, which set no engines,
  and was configured for Node 24.x at launch (L4 record, 2026-08-03) — so production was most
  likely built on 24 and tested on 20. Not confirmable that day: the Vercel CLI token
  answered 403.

  **Owner decision, 2026-09-24: Node 24, not 22.** It matches the production build's
  configured runtime and is supported to April 2028, against 22's April 2027.
  `apps/web/package.json` now pins `engines.node` to `24.x`, so the repository rather than
  the dashboard decides the Vercel build's runtime. Node 24.21.0 was installed on the
  owner's Mac through nvm (checksum verified) and pnpm 9.15.0 comes from corepack's cache.
  PIPE-09 is folded in — the gate's install step refuses any pnpm but `packageManager`'s — and
  OPS-15 is left out: Vite 5, ESLint 8, Tailwind 3 and Vitest 2 are each a major migration,
  not a cheap refresh.

  **Gate maintenance approved (owner, 2026-09-24).** This batch may change three protected
  files and no others: `.github/workflows/ci.yml`, `scripts/ci-local.sh`, and
  `apps/web/package.json` — the last because the production Vercel project builds from
  `apps/web`, so that file's `engines` field is the only pin in the repository on the Vercel
  build's Node version. Recorded in `scripts/assert-quality-guardrails.sh` by Batch 153.

  Scope boundary: the toolchain. No application code changes. **Tooling-only (no deploy),
  but it changes what every later batch is verified on, so it goes first in its group.**

- [x] **Batch 128 — Every shipment that carries a migration leaves nothing to roll back to** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/04-performance-operations.md`, OPS-12 (HIGH,
  live). A previous image can only be rolled back to if it boots against the database as it
  now stands, so any shipment applying a migration removes the rollback target until the
  next shipment that applies none. `STATUS.md` has recorded this repeatedly as a one-off;
  it is structural, and it applies to the owed migration 025.

  Require a written forward-recovery note for any batch that adds a migration, and make the
  deployment workflow assert one exists before it uploads. Prefer expand-then-contract
  migrations so the previous image can always boot.

  Verification: the deployment workflow refuses to proceed when a migration is present with
  no recovery note; a rehearsal on staging.

  Scope boundary: the deployment workflow and the migration convention. **Tooling-only.**

- [x] **Batch 129 — The alarms that watch for a silent scheduler only reach a dashboard** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/04-performance-operations.md`, OPS-14 (MED,
  live). The discovery-silence alarms and the provider trigger write to the admin dashboard
  and the logs; nothing pushes to the owner. The failure they exist to catch once ran for a
  week unnoticed, and the mechanism that would surface it still needs somebody to look.

  Route the existing alarms to the push channel the product already has, to site admins.

  Verification: a test that a stale-discovery condition sends one push and does not repeat
  it every run; a test that a healthy deployment sends none.

  Scope boundary: alert delivery. No change to what the alarms detect. **API-carrying.**

- [x] **Batch 130 — A round completed by someone leaving never announces itself, and later credits the wrong member** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/02-correctness.md`, CORR-14 (MED, live). A round
  can become complete because the last member who had not picked leaves, is removed, or is
  deactivated. None of those paths fires the completion notification or writes the
  completion row, so nothing tells the league the coupon is ready; a later unrelated pick
  change then fires the event and names that member as the one who completed it.

  Re-evaluate completion on membership change, and attribute the event to the transition
  rather than to whoever wrote last.

  Verification: a test that a member leaving as the last outstanding picker completes the
  round once, with the right attribution; a test that a later pick change does not
  re-complete it.

  Scope boundary: completion evaluation and attribution. No change to the notification copy
  or the mute gates. **API-carrying.**

- [x] **Batch 131 — A void pick lowers win rate exactly like a loss** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/02-correctness.md`, CORR-10 (MED, live). Win
  rate is wins over picks *played*, and played includes void, while the product contract
  says a void "scores nothing rather than counting as a loss". A member whose only pick was
  voided shows 0%; one win plus one void shows 50% where it should be 100%. Points are
  correct; only the derived percentage is wrong. The scoring module already excludes void
  from the odds denominator and explains why — the reasoning was never carried across.

  Divide by the priced count.

  Verification: a test that a void-only member's win rate is not 0 but undefined-or-100 per
  the chosen convention; a test that win and loss rates are otherwise unchanged.

  **This changes an oracle test that currently encodes the wrong behaviour**, which under
  `AGENTS.md` is a decision to report rather than to take silently — say so in the close-out.

  Scope boundary: the win-rate denominator and its oracle. No change to points.
  **API-carrying.**

- [x] **Batch 132 — Declaring an extra week renames a round already played, and the season anchor is whichever round arrived first** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/02-correctness.md`, CORR-11 and CORR-12 (both
  MED, main-only). `declare_extra_week` validates only the season and that the date is not
  a canonical Saturday — no past-date or settled check, unlike the anchor move and the
  extra-week withdrawal — so declaring a past Wednesday renamed an already settled, already
  picked round from "5" to "5b". Separately the season anchor is taken from the first round
  discovery happens to write, never recomputed, so a Friday league discovered before a
  Saturday league left the anchor a week late, splitting week 1 into "1" and "1b".

  Refuse past dates and settled weeks in `declare_extra_week`, mirroring the anchor rule;
  anchor from the earliest canonical Saturday across all leagues' first rounds of the season.

  Verification: a test that declaring an extra week in a settled or past week is refused;
  a test that the anchor is the earliest canonical Saturday regardless of discovery order.

  Scope boundary: the two calendar guards. No change to label derivation.
  **API-carrying — both defects only exist once migration 025 ships, so this batch follows
  that shipment.**

- [x] **Batch 133 — Daily discovery has no budget of its own, and a third window would exhaust the plan** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/02-correctness.md`, CORR-15 (MED, live). The
  daily run costs roughly windows × dates × competitions. Competitions are narrowed but not
  per window, and the horizon is two weeks, so a third distinct window across the deployment
  puts the run near 120 requests against a 100/hour plan — it would take a 429 partway and
  starve the later window. Batch 119 fixed this class of failure at two windows; the cliff
  has moved to three.

  Give the run its own budget and make it degrade window by window rather than by
  exhausting the plan.

  Verification: a three-window deployment shape completing inside 100/hour, with the last
  window still served; a run that does exhaust the budget leaving every completed
  `(window, date)` committed, as Batch 119 requires.

  Scope boundary: discovery's cost control. No change to the competition trim or the
  cadence. **API-carrying.**

- [x] **Batch 134 — A mis-settled pick can only be corrected by running a script against production** ✅ 2026-09-25
  — specified from `docs/review/2026-09-13/05-feature-gaps.md`, FEAT-A10 (HIGH, live). The
  manual settle endpoint refuses to re-settle anything already settled and its own docstring
  says a genuine override "means correcting the pick, which is a different act and is not
  this endpoint". No correction route exists. This has already been needed once and was done
  with a bespoke one-off script explicitly scoped as not a general import path.

  An audited, site-admin-only correction that re-settles one pick and recomputes the
  affected standings, writing an audit row.

  **Re-verified 2026-09-25: reproduces.** The admin router's only settlement route,
  `POST /admin/results/{gameweek_id}/settle`, refuses a settled round with 409 and touches
  only pending picks; no route rewrites a settled pick. Standings are computed from `picks`
  on every read — the stored `standings` table is football league tables — so the pick row
  is the whole correction.

  Verification: a test that correcting a settled pick updates points and standings and
  writes an audit row; a test that a non-site-admin is refused; a test that the correction
  is idempotent.

  Scope boundary: correcting an already-settled pick. No change to ordinary settlement.
  **API-carrying.**

- [x] **Batch 135 — Nothing tells a member their round has been settled** ✅ 2026-09-26
  — specified from `docs/review/2026-09-13/05-feature-gaps.md`, FEAT-B08 (MED, live). Five
  notification triggers exist — member joined, provider trouble, the pick reminder, picks
  opening, and a pick being made including the all-picked hand-off. None fires when a round
  settles, so the weekly loop's payoff is the one moment the product never mentions.

  A settlement notification per league, gated by the existing per-league mute, naming the
  member's own result.

  **Re-verified 2026-09-26: reproduces.** Neither settle path sent anything — the evening
  sweep and an admin's hand-entered results both commit and return. Six tests written
  before any code failed on the unchanged code: a four-member round settled and 0 messages
  went out.

  **Built:** every active, unmuted member of the round's league is told what their own
  pick did, in the coupon's words — won and its points, lost, void, or no pick at all.
  Both settle paths announce, after the settlement commits and only for a round that
  settled in that call. A round settles once and nothing moves it back, so that is the
  once-only marker and no migration was needed; the price is that a crash mid-send leaves
  the rest of that league untold. The August backfill, which also settles, announces
  nothing.

  Verification: a test that settling a round sends one notification per eligible member; a
  test that a muted league sends none; a test that re-settling does not re-send.

  Scope boundary: one new trigger on the existing notification path. **API-carrying.**

- [x] **Batch 136 — A member cannot delete their account or get their data** ✅ 2026-09-25
  — specified from `docs/review/2026-09-13/05-feature-gaps.md`, FEAT-B07 (MED-HIGH, live).
  The only deletion is a site-admin soft delete that deliberately keeps the display name
  reserved, so a departed member's real name stays on historic leaderboards permanently.
  There is no self-service deletion and no export. Since Batch 74 the login identifier is a
  real name, and the product is UK-facing.

  Self-service deletion that anonymises the display name while preserving scoring history,
  plus a data export of the member's own picks, points and profile.

  **Owner decision, 2026-09-22: anonymise and keep history.** The member disappears from
  view and their display name is freed for reuse, while their settled points still sum
  into historic standings so past leagues stay coherent.

  **Re-verified 2026-09-25: reproduces.** No self-service deletion or export existed; the
  site-admin delete keeps the name and writes it into its own audit row. A member's name
  also sat in per-league names, invite name hints, other audit payloads and login-throttle
  keys (`login:<name>:<ip>`), and standings count only *active* memberships — so ending a
  leaver's memberships would have taken their points out of past tables.

  **Owner decisions, 2026-09-25:** erase **everything that names them**; show them as
  **"Former member"**; **immediately, after re-entering the PIN**; **refused while they are
  the only admin** of a league somebody else plays in. Memberships are therefore kept and
  the profile marked deleted, as the site-admin delete does, and the stored name becomes
  `Former member <8 hex>` — unique, as the column must be — which member-facing reads show
  as "Former member". A site admin cannot delete themselves here; the About page says any
  backup is kept for no more than 90 days.

  Verification: a test that a deleted member's name is anonymised everywhere it renders
  while their points still sum into historic standings; a test that the export contains the
  member's own data and nobody else's.

  Scope boundary: self-service deletion and export. No change to the site-admin delete.
  **API + web.**

- [x] **Batch 137 — Four more public screens still render outside the app shell** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/03-ux-accessibility.md`, UX-12 (MED, live).
  `/forgot-pin`, `/set-pin`, `/join/:token` and `/welcome` have no `<main>` landmark, no
  level-one heading, and content outside any landmark — the defect Batch 86 fixed for login
  and register, whose scope boundary said "these two pages' shell only". `/set-pin` is the
  worst and is the screen a member lands on after a PIN reset.

  Wrap all four in the same shell Batch 86 applied, or move them inside the shared layout.

  Verification: axe-core reports zero violations of `landmark-one-main`, `region` and
  `page-has-heading-one` on all four screens in both themes; extend the prod-bundle
  accessibility smoke to cover every public route so this class stops escaping.

  Scope boundary: these four pages' shell and the smoke's route list. No visual redesign.
  **Web-only.**

- [x] **Batch 138 — A 70% opacity drops two AA-tuned surfaces below contrast** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/03-ux-accessibility.md`, UX-13 (MED, live). Two
  surfaces apply an opacity utility over text already tuned to the AA threshold: the
  team-season kick-off time measures 2.83:1 in light mode and the season strip's "now"
  badge 3.57:1, against a 4.5:1 requirement. This is the third appearance of the same
  mistake — a colour tuned on one surface reused on another — this time as an opacity
  utility rather than a token. A related use on the results-day carousel was spotted but
  not measured.

  Remove the opacity and use the existing muted-ink token, or add a token that is AA at the
  opacity actually rendered. Check the carousel while in there.

  Verification: axe-core reports zero `color-contrast` violations on the team-season page
  and the standings archive in both themes.

  Scope boundary: these components' text colours. **Web-only.**

- [x] **Batch 139 — The pick screen opens with every fixture hidden, and every outcome arrives as the same red toast** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/06-premium-design.md`, DES-02 and DES-03 (both
  high impact). Arriving at the round, every competition group is collapsed: the member sees
  headings and counts, no fixture and no price, and must tap before the screen shows what
  they came for. Separately, losing the race for a selection, a price that moved, the league
  being busy, a genuine failure, and the reassurance that an offline pick was queued all
  arrive through the same error toast — the app has 57 error toasts, 44 success, two
  informational, and zero warnings or action buttons.

  Open the first competition by default (or the one holding the earliest kick-off); add a
  warning variant for "someone got there first" and "the price moved", each carrying the
  action that follows, and an informational variant for queued-offline.

  Verification: a test that the first group renders expanded; tests that each refusal
  renders its own variant and action. Pairs with Batch 120, which makes the lost-race
  response correct in the first place — take 120 first.

  Scope boundary: the round screen's default state and the toast variants. **Web-only.**

- [x] **Batch 140 — The desktop layout is the phone layout stretched** ✅ 2026-09-28
  — specified from `docs/review/2026-09-13/06-premium-design.md`, DES-01 (high impact).
  There is not one large-breakpoint utility in the application (45 small, 9 medium, zero
  large or extra-large) and the shell pins the same maximum width at every viewport; the
  current-round, leaderboard and results pages have no responsive utilities at all. At 1280
  the product is one narrow column of phone-sized cards in a wide empty frame — and the
  owner has decided desktop is a supported way to play.

  A real two-column arrangement at the large breakpoint for the three screens that carry
  lists — round beside coupon, standings beside form — and a wider shell maximum.

  Verification: screenshots at 1280×800 in both themes showing the two-column arrangement;
  the 390×844 layouts unchanged; axe-core clean at both widths.

  Scope boundary: responsive layout for those three screens and the shell width. No new
  components, no imagery, no token changes that could affect contrast. **Web-only.**

- [x] **Batch 141 — The web app ships no Content-Security-Policy and can be framed** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/01-security.md`, SEC-19 (MED, live).
  `apps/web/vercel.json` sets only `Cache-Control`, `Permissions-Policy`,
  `Referrer-Policy` and `X-Content-Type-Options`. There is no CSP and no
  `frame-ancestors`/`X-Frame-Options`. The API's own headers are exemplary by contrast.
  This matters here because the client keeps a thirty-day refresh token in
  `localStorage`: with no CSP there is no second line of defence if script ever runs on
  the origin, and with no frame-ancestors the app can be framed.

  Add a CSP to the web headers, tight enough to be worth having (`default-src 'self'`,
  an explicit `connect-src` for the API origin, `frame-ancestors 'none'`), and confirm
  the bundle, the service worker and the fonts still load under it.

  Verification: production headers carry the policy; the prod-bundle Playwright smoke
  passes with zero CSP violations reported in the console.

  Scope boundary: response headers only. No change to token storage — that is a larger
  question and is not this batch. **Web-only.**

- [x] **Batch 142 — The cryptography pin has gone stale and web push has no timeout** ✅ 2026-09-24
  — specified from `docs/review/2026-09-13/01-security.md`, SEC-21 (LOW-MED) and SEC-23
  (LOW), both live. A live OSV query over 900 pins found `cryptography==48.0.1` — the
  version SEC-09 pinned as clean — now carrying three advisories, fixed in 49.0.0 and
  50.0.0. None is reachable: the application never uses the library directly, only
  transitively for VAPID signing. Separately `webpush()` is called with **no timeout**, so
  eleven blocking sends on a request path can stall the worker if a push service hangs,
  and the endpoint allowlist does not restrict the port.

  Bump `cryptography` past the advisories and give `webpush()` an explicit timeout;
  restrict the endpoint port while in there. **Owner decision, 2026-09-22: hold at 48.0.1.** 49.0.0 is where macOS wheels stop and
  `scripts/ci-local.sh`'s `--only-binary` guard exists to catch exactly that, so the bump is
  not taken. Instead **document the three advisories as unreachable** where the pin lives,
  with the reasoning (the application never calls `cryptography` directly; the only path is
  transitive VAPID signing), so the next dependency scan does not re-derive this from
  scratch. The web-push timeout and port restriction are still this batch's work.

  **Re-verified 2026-09-24: two of three parts reproduce.** `webpush()` was called with no
  timeout, and pywebpush hands `None` straight to `requests`, so a hung push service held
  the send indefinitely; and `_validate_push_endpoint` accepted an allowlisted host on port
  8443 or 22. The third part had largely been done already: `requirements.in` has recorded
  the same three advisories as unreachable since 2026-08-26 — OSV lists exactly those three
  against 48.0.1 today — only without their CVE and GHSA numbers, which are now added.

  Verification: the gate green on the chosen version; a test that a hanging push service
  does not block the request beyond the timeout.

  Scope boundary: the pin and the push call. No change to the VAPID flow.
  **API-carrying.**

- [x] **Batch 143 — Logout leaves the last league on screen, and an invite to a deleted league still resolves** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/01-security.md`, SEC-25 and SEC-26 (both LOW,
  live). `clearTokens()` removes the access, refresh and player keys only, so
  `coupon_last_viewed_league` — a private league's slug and name — survives a logout on a
  shared browser and pre-selects for whoever signs in next. Separately `claim-invite` looks
  the league up without the `deleted_at` filter every other lookup applies, so an invite to
  a deleted league resolves instead of failing cleanly.

  Clear the league-recency and switch-scroll keys in `clearTokens()` and on identity
  switch; add the `deleted_at` filter to the invite's league lookup.

  Verification: a test that no league key survives logout; a test that claiming an invite
  to a soft-deleted league is refused.

  Scope boundary: those two lookups. **API + web.**

- [x] **Batch 144 — Home reads every round in the deployment, twice, to draw its labels** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/04-performance-operations.md`, PERF-01 (MED,
  main-only) and OPS-16 (INFO). `labels_for_gameweeks` loads every round in the deployment
  as ORM objects to derive a label, and the cross-league summary calls it **twice**
  (`me.py:442` and `:527`). Measured at 3.5 ms per call over 76 rounds and 16 ms over 963,
  growing with every round every league ever plays; a distinct-value projection measured
  7.6× cheaper. Not live yet — it arrives with migration 025. While in the file, `me.py`'s
  docstring claims nine queries where there are fifteen.

  Project only the columns the labels need, and resolve once per request rather than per
  call site.

  Verification: the summary's statement count and row volume measured before and after at
  both the production and stress shapes, with the label output identical.

  Scope boundary: the labelling helper and its call sites. No change to the labels
  themselves. **API-carrying — worth taking before the 025 shipment if it can be.**

- [x] **Batch 145 — The biggest thing a member downloads is served uncompressed** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/04-performance-operations.md`, PERF-03 (MED,
  live). A fully-priced 264-fixture slate is about **84 KB of JSON**, and there is no
  compression middleware anywhere in the API, nor `vary: accept-encoding` from production.
  That is the single largest payload on the Saturday-morning path, on a phone.

  Add response compression for JSON above a sensible threshold and confirm the reverse
  proxy passes it through.

  Verification: the slate response measured compressed and uncompressed; `content-encoding`
  and `vary` present in production after the shipment; the prod-bundle smoke unaffected.

  Scope boundary: response compression. No change to payload shape — trimming the slate is
  a separate question. **API-carrying.**

- [x] **Batch 146 — The queries that sweep rounds cannot use the indexes that exist** ✅ 2026-09-24
  — specified from `docs/review/2026-09-13/04-performance-operations.md`, PERF-04 (MED,
  live, as corrected in `09-reconciliation.md`) and PERF-05 (LOW). `picks` carries a
  composite `ix_picks_league_gameweek` on `(league_id, gameweek_id)`, which is left-anchored
  on `league_id` and therefore cannot serve the lookups that filter on `gameweek_id` alone
  — the existence check inside stranded-round retirement and the settle sweep — and
  `gameweeks.starts_on`, which retirement and discovery range over, has no index at all.
  Invisible at today's size; it is the first thing to bite as rounds accumulate. Separately
  the pool allows ten connections plus ten overflow from a process that executes one
  statement at a time.

  Add an index on `gameweeks.starts_on` and one that serves a `gameweek_id`-only pick
  lookup; right-size the pool to what one worker can use.

  Verification: `EXPLAIN (ANALYZE)` on the retirement and settle queries at the stress
  shape showing index scans where they sequentially scanned; the full gate green.

  Scope boundary: indexes and pool sizing. No query rewrites beyond what the indexes need.
  **Migration.**

- [x] **Batch 147 — The reminder job skips the repeated hour when the clocks go back** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/02-correctness.md`, CORR-17 (LOW, live). The
  reminder runs on a wall-clock cron in Europe/London (`scheduler.py:903-914`,
  `CronTrigger(minute=15)`), so on the October fall-back the firing jumps from 23:15 to
  01:15 UTC and a round locking in the repeated hour — roughly 03:45 to 04:30 GMT — gets no
  reminder. Spring forward has no gap, and the hourly lock sweep has none either, so
  locking and settlement are unaffected.

  Drive reminders from the UTC lock instants rather than a wall-clock cron, or accept the
  gap and document it where the job is defined.

  Verification: a test that a round locking inside the repeated hour on 2026-10-25 is
  reminded exactly once; the existing reminder tests unchanged.

  Scope boundary: the reminder trigger. No change to the reminder's content, window or
  recipients. **API-carrying, low priority.**

- [x] **Batch 148 — A renamed member with no push subscription can never be told** ✅ 2026-09-27
  — specified from `docs/review/2026-09-13/05-feature-gaps.md`, FEAT-A11 (MED, live).
  `rename_notice.py` delivers by web push only and writes its "told them" marker only when
  a push is actually delivered, so a member with no active subscription is retried on every
  boot and never informed through any channel. One of the three members renamed by Batch 74
  is in exactly that state. `STATUS.md` records it as a timing note ("watch for that third
  marker"); it is a design gap, because there is no second channel to watch for.

  Add an in-app notice shown on next sign-in as the fallback, and treat that as delivery
  for the marker.

  Verification: a test that a member with no push subscription is shown the notice once on
  next sign-in and the marker is then written; a test that a member who got the push is not
  shown it again.

  Scope boundary: the rename notice's delivery channels. No general display-name-changed
  system. **API + web.**

- [x] **Batch 149 — Toasts collide with the tab bar, skeletons do not match what replaces them, and errors look like empty states** ✅ 2026-09-28
  — specified from `docs/review/2026-09-13/06-premium-design.md`, DES-04, DES-05 and DES-06
  (med impact, live). The toaster is anchored bottom-right with no offset for the 60px tab
  bar or the safe area, so on a phone a toast lands on the navigation. Loading states are
  generic grey bars that do not match the shape of the content, which jumps 53px when they
  resolve — and an `.animate-shimmer` class exists in the stylesheet (`index.css:398`) with
  **zero users**. An error state renders identically to an empty state, with no retry.

  Offset the toaster above the tab bar and the safe-area inset; shape the skeletons to the
  content they stand in for and use the shimmer that already exists; give error states
  their own treatment and a retry control.

  Verification: screenshots at 390×844 in both themes showing a toast clear of the tab bar,
  a skeleton matching its resolved content, and an error state distinct from the empty one
  with a working retry.

  Scope boundary: these three presentational concerns. No data-layer changes. **Web-only.**

- [x] **Batch 150 — The first screen a new member sees stops at 58% and its only action is a text link** ✅ 2026-09-28
  — specified from `docs/review/2026-09-13/06-premium-design.md`, DES-07 (med impact,
  live). Batch 97 made home fill the viewport — measured at 81% of 844px with the full-page
  height equal to the viewport — but only for the state where a member already has a
  league. First-run home ends at 58% and offers a single inline text link as its call to
  action. It is the first impression, and it is the one home state the fill-the-viewport
  work never reached.

  Give first-run home a real primary action and enough content to reach the fold, reusing
  the patterns Batch 97 established rather than inventing new ones.

  Verification: a first-run screenshot at 390×844 in both themes reaching the fold, with a
  button-weight primary action; axe-core clean.

  Scope boundary: the no-league home state. No change to the populated home.
  **Web-only.**

- [x] **Batch 151 — The same statistic is drawn two ways, and there is no type scale** ✅ 2026-09-28
  — specified from `docs/review/2026-09-13/06-premium-design.md`, DES-08 and DES-09 (med
  impact, live). The hero statistic and the card statistic are the same object rendered
  five different ways, including different colours for the figure itself. And
  `tailwind.config.ts` defines no `fontSize` or `lineHeight` at all, so type is chosen per
  component: 84 nodes render at 11px or smaller and four at 9px, which is below comfortable
  for odds and points on a phone.

  Unify the two statistic components behind one, and define a type scale in the Tailwind
  config, raising the smallest sizes as part of it.

  Verification: both statistic surfaces rendering from one component; no node below the new
  minimum; axe-core contrast clean in both themes at both viewports; screenshots before and
  after.

  Scope boundary: the statistic component and the type scale. Raising sizes only — no
  colour changes, so contrast cannot regress. **Web-only.**

- [x] **Batch 152 — The gate can pass without testing the bundle, and nothing notices a weakened gate** ✅ 2026-09-22
  — specified from `docs/review/2026-09-13/07-agent-pipeline.md`, PIPE-03, PIPE-04 and
  PIPE-05 (MED, tooling and live). Three holes in the machinery that stands between an
  agent and production. `ci-local.sh:154` starts `vite preview` with **no `--port` and no
  `--strictPort`**, then sleeps five seconds, while the Playwright config targets a fixed
  URL — so if that port is already held (the repository's own `.claude/launch.json` defines
  a preview server on it) the smoke silently tests whatever was already there. The `step()`
  helper discards each check's output on success, so **no test count is ever recorded** and
  a batch that deletes or skips tests passes identically to one that does not. And
  `phase-closeout.md` pushes `main` at step 8 and runs the drift check at step 9 — *after*
  the deploy — with nothing refusing a close-out whose web half needs an API that has not
  shipped. There is a live instance of that right now.

  Force the preview port and wait for readiness instead of sleeping; record the backend and
  frontend test counts in the close-out report and fail when they fall; assert the gate
  script and the lint/type configuration are unmodified in the batch's own diff; run the
  drift check **before** the push and refuse to close out a split-half batch until a
  shipment is scheduled.

  Verification: the gate fails loudly when the preview port is occupied; a close-out report
  showing counts; a rehearsal where a deliberately deleted test fails the gate; a rehearsal
  where a web half depending on an unshipped route is refused.

  Scope boundary: the gate script and the close-out workflow. No change to what the checks
  themselves assert. **Tooling-only (no deploy).**

- [x] **Batch 153 — The instructions quote a gate that has not existed for a month, and the hook argues against the policy** ✅ 2026-09-24
  — specified from `docs/review/2026-09-13/07-agent-pipeline.md`, PIPE-06 and PIPE-02 (MED,
  documentation and live). "509 passed, 151 skipped" and "88 seconds" appear as present-day
  fact in `AGENTS.md:123`, `batch-verify.md:21` and `:26`, and `phase-closeout.md:20`.
  Measured on `2ce6f42`: **734 passed / 438 skipped** without a database and **1,172 passed
  / 0 skipped** with one, in 4m48s — more than three times the quoted figure, which matters
  because that figure is the argument for not skipping the database run. `batch-verify.md:18`
  also undercounts the full gate as ten checks; it is eleven. Separately both stop hooks
  print, on a clean feature branch, that close-out should run "only when the user asks",
  contradicting `AGENTS.md:50-56` at the exact moment an agent is deciding.

  Apply the corrections listed in `docs/review/2026-09-13/08-sequencing.md`, date the
  numbers so the next drift is visible, and realign the hook text. **The hook change is
  approved (owner, 2026-09-22)**: both stop hooks should say close-out is automatic here
  and should not wait to be asked, matching `AGENTS.md`.

  **Re-verified 2026-09-24: reproduces.** All six quotes stood, and both stop hooks still said
  "only when the user asks". Measured the same day: without a database **780 passed, 520
  skipped**; with one **1,300 passed, 0 skipped**; the whole gate 11m10s and 13m09s on two
  runs. The review's "fifteen queries" for `me.py` had itself gone stale — Batch 144 brought
  the read to eleven, twelve when a rank can move — so the module docstring now defers to the
  function's measured count instead of quoting one. That docstring sits under `apps/api`, so
  close-out classes this batch API-only; it changes nothing at runtime and rides with the
  `/ship-prod` Batch 155 already owes.

  **Owner decision, 2026-09-24: a named, one-off guardrail exception.** `phase-closeout.md` is
  a protected file, so this batch could not pass its own gate, and nothing in the guardrail
  could record an approval. `scripts/assert-quality-guardrails.sh` now lets a named batch
  change named protected files, on its own branch and only while its row is open: **153**
  (`phase-closeout.md` and the guardrail itself) and **127** (see its row). Rehearsed: an
  unapproved protected edit still fails, 153's files fail on a 127 branch, and a ticked row
  makes the entry inert.

  Verification: the quoted numbers match a fresh run; the hook text and `AGENTS.md` say the
  same thing.

  Scope boundary: documentation and hook text. No workflow logic changes.
  **Tooling-only (no deploy).**

- [x] **Batch 154 — Two documents cost 106k tokens to read and under 2% of one is current** ✅ 2026-09-24
  — specified from `docs/review/2026-09-13/07-agent-pipeline.md`, PIPE-07 (MED,
  documentation). `STATUS.md` is 1,937 lines (~34.5k tokens) and under 2% of it is current
  state: both major sections are historical narrative, one walking backwards through
  completed batches. `docs/BUILD_PLAN.md` is 4,094 lines (~71.4k tokens) with 117 closed
  rows against a handful open, and `session-log.md` duplicates the per-batch narrative
  one-for-one. `/next-batch-prompt` and `/group-start` instruct an agent to read **all of
  both** to find the first unchecked row. Worse, `STATUS.md` contradicts itself in ways
  visible only on a full read — a group described as "one batch in" and then "complete"
  fifteen lines later, renamed members "not told" and then "two of three, correctly",
  a rollback baseline "usable" and later "not usable" — with no dates on the bold claims.

  Cut `STATUS.md` to a current-state page of about 150 lines (what is live, what is owed,
  what is open, the toolchain) and move the history into `session-log.md`, which already
  holds it; separate the build plan's open rows from its closed ones; point the two command
  workflows at the trimmed head.

  **Re-verified 2026-09-24: reproduces, and has grown.** `STATUS.md` was 2,268 lines and
  this file 5,001 — about 126k tokens together against the 106k specified — with 15 open
  rows against 153 closed. Measured after the change, by bytes of the reads
  `/next-batch-prompt` instructs (both documents, the row grep and the latest log entry):
  **529 KB (~131k tokens) before, 38 KB (~9k) after**, and both reach Batch 95. The old
  `STATUS.md` is archived verbatim at the top of `session-log.md`; the closed rows moved
  intact to `## Closed batches` below the open ones.

  Verification: a cold `/next-batch-prompt` reaching the right batch having read an order of
  magnitude less; no statement in the trimmed `STATUS.md` contradicted by another.

  Scope boundary: documentation structure and the two command workflows' reading
  instructions. No change to the batch checklist's content. **Tooling-only (no deploy).**

- [x] **Batch 155 — Two people's real names and old sign-in names are in a public repository** ✅ 2026-09-24
  — specified from `docs/review/2026-09-13/07-agent-pipeline.md`, PIPE-08 (MED, privacy,
  live). `STATUS.md`, `docs/BUILD_PLAN.md` and `docs/backfills/2026-08-names-and-numbers.md`
  carry two **non-owner** real names together with their old and new sign-in names, all
  tracked, in a repository `STATUS.md` itself describes as an owner-approved public origin.
  Neither prior review flagged it.

  Redact the names from the working tree, replacing them with stable non-identifying
  references where the history needs to make sense.

  **Owner decision, 2026-09-22: redact the working tree only.** A history rewrite
  invalidates every existing clone and every shipped commit SHA, including those recorded
  in the deployment and launch logs, and is explicitly **not** authorised by this batch.

  **Re-verified 2026-09-24: reproduces, and wider than specified.** GitHub reports the
  repository `PUBLIC`. The two names were in the three documents above and in three more
  (`session-log.md`, the 2026-08-26 review, the rounds backfill note); in live code — the
  Batch 93 boot-time rename notice found both members *by full name* and quoted both names
  in its push; in the two applied backfill scripts; and in six test files. The Batch 68
  backfill, its test and its note also carried **nine more** members' first-and-surname
  display names beside their picks, which the review did not flag — and L0 already said
  real display names must not be committed.

  **Owner decision, 2026-09-24: every non-owner member, everywhere.** Eleven members become
  "Member A" to "Member L" (no I), the same letter in code and documents; A and B are the
  two renamed members. The rename notice finds its three profiles by id, read from
  production read-only, and its copy says the old sign-in name has gone instead of quoting
  it. That makes the batch **API-carrying**: `/ship-prod` is owed for the notice to switch.

  Verification: the names appear nowhere in the tracked tree; the backfill document still
  reads coherently.

  Scope boundary: redaction in the working tree. History rewriting is explicitly out of
  scope unless separately authorised. **API-carrying** since the 2026-09-24 decision above
  (originally tooling-only, no deploy).

- [x] **Batch 156 — A voided leg's price still multiplies into the combined coupon** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/02-correctness.md`; owner decision 2026-09-22:
  **exclude void legs**. `build_coupon` appends every pick's `odds_at_pick` into the
  accumulator unconditionally, verified as `53.01 = 3.75 x 1.90 x 3.10(void) x 2.40`. The
  contract's wording ("multiplies every member's frozen odds") literally permits it, but a
  real accumulator settles a voided leg at 1.0, and the contract's own rule is that a void
  "scores nothing rather than counting as a loss" — carrying its price into the product is
  the coupon-level version of counting it.

  Exclude void legs from the combined-odds product and say so on the coupon where a leg was
  voided, so the number is explainable rather than merely different.

  Verification: a test that a round containing a void reports the product of the non-void
  legs; a test that a round with no voids is unchanged; the clipboard share text agrees with
  the screen.

  Scope boundary: the combined-odds calculation and its label. No change to scoring — a void
  already scores nothing — and no change to the frozen prices themselves. **API-carrying.**

- [x] **Batch 157 — The cross-league summary aggregates rank, which the contract says it does not** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/02-correctness.md`, CORR-18 (LOW, live); owner
  decision 2026-09-22: **drop the field**. The contract states that across leagues, points
  and win rate aggregate and rank does not; `me.py` computes and returns `avg_rank` and
  `avg_rank_leagues` on the cross-league summary anyway. It is arguably meaningless as well
  as contradictory — an average of ranks across leagues of different sizes.

  Remove both fields from the summary and from whatever the web reads them into.

  Verification: the summary response no longer carries either field; the screens that read
  them render without them; the contract and the code now agree.

  Scope boundary: those two fields. No change to the points and win-rate aggregates beside
  them. **API + web — remove the web's use first, or in the same batch, so the field's
  removal cannot break a deployed client.**

- [x] **Batch 158 — Keyboard focus is invisible on every button in the app** ✅ 2026-09-22
  — specified from `docs/review/2026-09-13/03-ux-accessibility.md`, UX-14 (HIGH, live).
  `button.tsx:11` sets `focus-visible:outline-none` and replaces the native outline with
  `focus-visible:shadow-glow`, where `--shadow-glow` is `0 0 0 3px rgba(16,185,129,0.25)`.
  Measured from rendered pixels: **1.49-1.53:1 in dark, 1.27-1.28:1 in light**, against the
  3:1 WCAG 2.2 requires of a focus indicator. Text inputs clear it (7.07 / 3.77) only
  because they also get `focus-visible:border-primary`. **axe has no focus-indicator rule**,
  which is why 88 clean automated runs said nothing about it.

  Give buttons a focus ring that clears 3:1 in both themes — reuse the existing border
  token rather than inventing a colour — or drop `outline-none` and style the native outline.

  Verification: computed contrast of the focus indicator against its background measured
  ≥3:1 on buttons, selection rows and the bottom-nav items, in both themes; existing axe
  runs stay clean.

  Scope boundary: focus styling. No change to hover or active states. **Web-only.**

- [x] **Batch 159 — The hourly slate refresh walks every competition, and a third window breaks the plan** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/04-performance-operations.md`, PERF-06 and
  PERF-07 (both HIGH, live). `run_refresh_slate` calls discovery with **no competition
  list**, so it walks the full pool — 41 competitions where the daily job, narrowed by
  Batch 119, walks 20. That is 82 of a Saturday's 283 requests, and at three windows it
  alone is **123 in one hour**, twice a day. Two windows already sits at 82; a third takes
  the hour to **145** and the day to **527**, breaking both the 100/hour and 500/day plan.
  Production runs one window today, so this is one league-settings change away, and nothing
  refuses it.

  Pass the narrowed competition set to the refresh job as the daily job does. Take this
  before Batch 133's discovery budget: it halves the cost of every additional window, which
  changes the budget that batch has to fit.

  Verification: the refresh job's request count measured against a counting fake before and
  after; a three-window deployment shape fitting inside 100/hour and 500/day.

  Scope boundary: the refresh job's competition scope. No change to the cadence, the
  horizon, or what a round is. **API-carrying.**

- [x] **Batch 160 — The request counter cannot see the requests that matter most** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/04-performance-operations.md`, PERF-08 (HIGH,
  live). The plan counter is charged **only from the odds cache**, on `fetch_odds`
  refreshes. `fetch_slate`, `fetch_competitions` and `settle` are separate provider entry
  points that never reach it, so the gauge sees roughly **127 of 283** requests. Both the
  cache's widening valve and the **50-request reserve that protects the pick path** read
  that gauge. Batch 114 built that reserve so a member could still freeze a price on a busy
  morning; it is reserving against a number that misses half the spend.

  Charge every provider entry point, not only the cached one, so the counter measures the
  plan rather than a fraction of it.

  Verification: a counting fake driving a full Saturday shows the counter and the fake
  agreeing; the pick reserve refuses at the real boundary rather than late.

  Scope boundary: where the counter is charged. No change to the tiers, the valve's
  thresholds or the reserve's size — those are re-tuned once the gauge is honest.
  **API-carrying.**

- [x] **Batch 161 — Twenty leagues can spend ten times the provider plan** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/04-performance-operations.md`, PERF-09 (HIGH,
  live), closing the OPS-10 residual the 2026-08-26 review left open. The pick path charges
  a per-league bucket of 50/hour against an installation plan of 100/hour. At **5 leagues
  that is 250/hour — 150 over**; at **20 leagues, 1,000/hour**. It is real spend rather than
  a ceiling, because the refusal path deliberately exempts the pick path.

  Charge a shared installation bucket beneath the per-league one, so a league's share is
  bounded by what the deployment actually has left.

  Verification: a test that N leagues each spending their bucket cannot exceed the
  installation plan; a test that a single league's experience at today's scale is unchanged.

  Scope boundary: the shared bucket. No change to `PICKS_BUSY`'s message or to the
  per-league limit. **API-carrying.**

- [x] **Batch 162 — Submitting a pick waits for every phone in the league** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/04-performance-operations.md`, PERF-10 (MED,
  live). Measured: `notify_pick_made` performs **49 sequential sends taking 8,759 ms**,
  added to the submitting member's own request on a 50-member league — about **1.7 seconds
  at production's twelve**. The event loop is not blocked; the member's request is, on the
  one action the whole product is built around.

  Hand the fan-out to a background task and answer the member as soon as the pick is
  committed. Batch 107's delivery guarantees stay — the completion row and its retry are
  what make that safe.

  Verification: submit latency measured with and without the fan-out at 12 and 50 members;
  a test that every eligible member still receives exactly one alert.

  Scope boundary: when the fan-out runs. No change to who receives what.
  **API-carrying.**

- [x] **Batch 163 — The service worker downloads the whole app, including screens a member cannot open** ✅ 2026-09-24
  — specified from `docs/review/2026-09-13/04-performance-operations.md`, PERF-11 (MED,
  live). The app splits routes properly — a `lazyRoute` helper, 67 emitted chunks — and then
  the service worker precaches **all 82 files, 974 KiB**, admin console chunks included, on
  install. The splitting works and the precache undoes it.

  Exclude role-gated chunks from the precache manifest and let them load on demand; keep
  precaching the shell and the routes every member actually uses.

  Verification: precache manifest size measured before and after; the offline fallback and
  the deep-link smoke still pass; an admin screen still loads for an admin.

  Scope boundary: the precache manifest. No change to the runtime caching strategies.
  **Web-only.**

- [x] **Batch 164 — An animation library is a seventh of the JavaScript and mostly unused** ✅ 2026-09-24
  — specified from `docs/review/2026-09-13/04-performance-operations.md`, PERF-12 (MED,
  live) and PERF-17 (LOW). framer-motion is **107.1 KB minified, 13.9% of all JavaScript,
  and 62.2% unused on home**. Three of four font files load on the sign-in screen (49 KB,
  one preloaded) where one would do.

  Replace the handful of transitions that use it with CSS, or import only what is used;
  trim the sign-in font payload. The reduced-motion block at `index.css:419` already exists
  and must keep working.

  Verification: bundle bytes before and after; the reduced-motion behaviour unchanged;
  Lighthouse re-measured on home.

  Scope boundary: the animation dependency and font loading. No visual redesign.
  **Web-only.**

- [x] **Batch 165 — The lock countdown re-renders the entire pick screen once a second** ✅ 2026-09-24
  — specified from `docs/review/2026-09-13/04-performance-operations.md`, PERF-13 (MED),
  PERF-15 and PERF-16 (LOW), all live. `useCountdown` sits in the page body, so every tick
  re-renders the whole round screen; there is **no `React.memo` anywhere in the codebase**
  to stop the cascade. The auth and league context values are rebuilt on every render. Query
  keys are ad-hoc strings with no factory, and the standings key omits the season it depends
  on, so two seasons share one cache entry.

  Move the countdown into its own component, memoise the two context values, and introduce a
  query-key factory — starting with the standings key, which is a correctness bug as well as
  a hygiene one.

  Verification: commits per idle five seconds measured before and after on home and the
  round screen; a test that two seasons do not share a standings cache entry.

  Scope boundary: these three. No data-fetching redesign. **Web-only.**

- [x] **Batch 166 — Standings blocks a phone's main thread for nearly a second** ✅ 2026-09-24
  — specified from `docs/review/2026-09-13/04-performance-operations.md`, PERF-14 (MED,
  live). Lighthouse mobile, median of three throttled runs: login 98, home 92, current round
  95, **standings 77 with 915 ms of total blocking time** — the worst figure in the set. The
  number is solid; the cause was not isolated.

  **Take this after Batches 164 and 165 and re-measure first** — the animation library and
  the countdown cascade may account for most of it, and chasing it before they land risks
  optimising the wrong thing.

  Verification: Lighthouse mobile re-run on standings, median of three, with the blocking
  time attributed to a named cause before any change is made.

  Scope boundary: whatever the re-measurement identifies. **Web-only.**

  **Closed by the re-measurement, with no code change.** Re-run on 2026-09-24 after Batches
  164 and 165, against the production bundle with the standings payload seeded to 5.4 KB
  across 4 calls (the review measured 4.3 KB). Thirteen Lighthouse mobile runs: **score 87
  median / 92 best, total blocking time 265 ms median / 128 ms best**, against the review's
  77 and 915 ms. Attributed cause: the remaining blocking time is framework boot, not this
  page — `react-vendor` contributes 508 ms of scripting and a 309 ms task, the leaderboard's
  own chunk 45 ms. The animation library PERF-12 named is absent from the trace. The review's
  own hypothesis was correct: **PERF-12 and PERF-13 accounted for the 915 ms**, so there is no
  standings-specific work left. Measured on a contended machine, so the absolute scores read
  low; the three-page interleaved control is in the session log.

- [x] **Batch 167 — Three keyboard and reflow defects the automated sweep cannot see** ✅ 2026-09-23
  — specified from `docs/review/2026-09-13/03-ux-accessibility.md`, UX-15, UX-16 and UX-17
  (MED, live). Pick-market labels clip at 320 CSS px — "No — not both score" needs 106px in a
  68px box — and three more elements clip under the WCAG 1.4.12 text-spacing override.
  Escape on the bottom-nav "More" sheet drops focus onto `<body>` instead of returning it to
  the trigger, which the account menu does correctly. Error toasts share sonner's single
  polite region with successes, so a failed pick never interrupts — which matters more now
  that a lost claim race can arrive looking like a network error.

  Let the market labels wrap at the narrow breakpoint; return focus to the trigger on
  Escape, copying the account menu; render failures into an assertive region.

  Verification: no clipping at 320px or under the text-spacing override; focus returns to
  the trigger; a failure toast carries an assertive role.

  Scope boundary: these three. **Web-only.**

- [x] **Batch 168 — Two links are under the minimum target size and 200% zoom gives a third of the screen to navigation** ✅ 2026-09-28
  — specified from `docs/review/2026-09-13/03-ux-accessibility.md`, UX-19 and UX-20 (LOW,
  live). "Forgot PIN?" renders 316×**16** and "About & scoring rules" 358×**20**, both under
  the 24px minimum of WCAG 2.2 SC 2.5.8 ("Create account" is inline text and exempt). At 200%
  zoom on a 1280 viewport the layout falls back to mobile chrome, which then eats 142px of
  the 450px usable height.

  Raise both targets to 24px; keep the desktop chrome at 200% zoom, which follows naturally
  from Batch 140's responsive work and should be verified together with it.

  Verification: both targets measured ≥24px; usable viewport at 200% zoom measured before
  and after.

  Scope boundary: those two targets and the zoom breakpoint. **Web-only — pairs with Batch 140.**
