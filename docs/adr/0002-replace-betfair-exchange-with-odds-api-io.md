# ADR 0002 — Replace the Betfair Exchange with odds-api.io, priced by Bet365

Status: **accepted**, 2026-08-04, and implemented by Batch 7 the same day. Amended on
2026-10-31: Betfair Sportsbook replaces Bet365 as the price basis (below). Amended on
2026-12-20: a cup tie settles on its score after 90 minutes (below). Amended by Batch 295: a tie
with extra time and no 90-minute score waits for a person, and a morning check compares settled
legs with the stored results (below).

## Amendment — Batch 295: a tie with no 90-minute score waits for a person

Specified by the December 2026 review (SX289-03 and SX289-02) and built by Batch 295. It replaces
the third point of the 20 Dec amendment below for a match that went to extra time:

- A finished reply that shows extra time (`ot` in `scores.periods`) and no score after 90 minutes
  settles nothing. Every pick on the match stays pending, as if it were still being played, and
  the site admins are pushed once per fixture to enter the score after 90 minutes in
  Admin → Results. A match without extra time still settles on its headline, as before.
- Each morning at 09:45 UK time, every Group and Fantasy leg settled won or lost on a match from
  the last seven days is settled again from the stored past results, matched by the same
  name-and-date rule the coupon's scorelines use. Any disagreement pushes the admins once per
  fixture. A stored match that went to extra time or penalties is skipped, because its stored
  goals include extra time. The check reads only the database and makes no provider request.

## Amendment — 20 Dec 2026: a cup tie settles on its score after 90 minutes

Owner decision, 2026-12-20 (Craig Robinson), implemented by Batch 278:

- A bookmaker's price on either market is for 90 minutes and stoppage time. The score this ADR
  settles on, the event's headline, includes extra time. On 5 Dec Rochdale v Newport County was
  2-2 after 90 minutes and 2-3 after extra time, and a pick on Newport at 2.70 was paid 27 points.
- Both markets now settle on the score after 90 minutes, the `ft` entry of `scores.periods` in the
  same reply. Extra time and penalties never count, in either game and in legacy rounds.
- When a reply has no 90-minute score, the headline settles the match as before, with a warning in
  the log if the match went to extra time.
- Nothing already settled changes. The owner left the 27 points where they are.
- A result an admin types in settles on the score as typed, so for a tie with extra time that has
  to be the score after 90 minutes.

On 20 Dec the first read of football data covered 1,339 settled matches in 30 competitions. All nine
ties with extra time carried a 90-minute score, different from the headline in eight. No match
without extra time had a 90-minute score that differed from its headline. 83 had no 90-minute score,
and a match like that settles on its headline.

Those reads use `/historical/events`. Settlement reads `/events/{id}`, which answered 404 for matches
three days old, so a tie with extra time has not been seen there yet.

## Amendment — 31 Oct 2026: Betfair Sportsbook replaces Bet365

Owner decision, 2026-10-31 (Craig Robinson), during that morning's open round:

- odds-api.io moved Bet365 onto its paid plans at 19:00 UTC on 26 Oct 2026. Since then a
  free key gets `403 {"error":"Bet365 is only available on our paid plans. ..."}` on every
  Bet365 request, and Bet365 was taken out of the key's selected bookmakers. New free keys
  are paused. The cheapest paid plan, Solo, is £49/mo or £490/yr for 2 bookmakers and
  5,000 requests/hour.
- Every pick needs a live price, so the 31 Oct round refused every pick from its 03:00 UTC
  opening (`pick refused: odds unavailable`, a 503). The card meanwhile showed Bet365
  prices cached before the cut-off. The application logged the 403 as "rejected the API
  key", which hid the real reason for five days.
- The price basis is now **Betfair Sportsbook**, the one book still selected on the free
  key. It was set through `ODDS_API_BOOKMAKER` on Railway production at 10:36 UTC on
  31 Oct, with no code change. The rule above still holds: one bookmaker prices the
  whole game.
- On the 31 Oct card it priced 78 of 85 fixtures with both `ML` and `Both Teams To
  Score`. It prices nothing in `Scotland - Highland League`, so those fixtures render
  unpriced and cannot be picked.
- Rounds up to 24 Oct were scored on Bet365 prices, and rounds from 31 Oct on Betfair
  Sportsbook's. As with the Exchange change below, points either side of that line are
  not strictly comparable. No round mixes the two, because nobody had picked in the
  31 Oct round before the switch.
- Going back to Bet365 needs a paid plan, then `ODDS_API_BOOKMAKER=Bet365`, plus the new
  key if the upgrade issues one. The last bullet under Consequences no longer holds: the
  free key now has one selected book, not two, and it is not Bet365.
- The owner then chose to stay on Betfair Sportsbook rather than buy a paid plan (Craig
  Robinson, 2026-10-31, after that round locked). The Highland League stays unpriced. The
  basis changes again only if that coverage comes to matter or odds-api.io changes its
  free tier.

## Context

The application sources fixtures, prices, and settlement from the Betfair
Exchange. The Exchange does not price the lower British divisions, which the
owner requires. Verified on 2026-08-04 by four independent methods: the full
98-competition list held only `Scottish Premiership` and `Scottish
Championship`; competition ids 106 and 108-110 returned zero events; an
unfiltered sweep of every soccer event on 2026-08-08 found no Scottish
lower-league fixture; and a text search on twenty lower-league clubs across all
sports returned nothing.

The prices the owner could see are on the Betfair **Sportsbook**
(`betfair.com/betting/...`), a different product from the Exchange.
`SportsAPING` serves the Exchange only, so no configuration change reaches them.

`odds-api.io` aggregates 273 bookmakers, including both Bet365 and Betfair
Sportsbook, and carries the missing divisions.

## Decision

Replace the Betfair Exchange as the odds source with `odds-api.io`, pinned to a
single bookmaker. **Bet365 is the price basis**, chosen by the owner.

One bookmaker, not several. The game scores by odds, so mixing books — or
mixing a book with an exchange — would make a member's score depend on which
source priced their fixture rather than on the risk they took.

## Verified before deciding, 2026-08-04

- 727 football leagues. UK coverage is complete: all four Scottish divisions
  (`Scotland - Premiership`, `- Championship`, `- League One` with 61 events,
  `- League Two` with 55), England's full pyramid including `National League`
  and the amateur tiers, plus Wales and Northern Ireland.
- Free plan: £0, two bookmakers, 100 requests/hour and 500/day.
- For all five `Scotland - League One` fixtures on 2026-08-08, **Bet365 carries
  both `ML` and `Both Teams To Score`** — 5/5 on each. Betfair Sportsbook
  matches it. Bet365 additionally exposes handicap, corners, and totals markets
  the application does not use.
- Sample price, Airdrieonians v East Kilbride: `ML` home 4.75, draw 3.90, away
  1.67; `Both Teams To Score` yes 1.75, no 2.05.

Note the league naming is `Scotland - League One`, not `Scottish League One`.
An early probe reported these as missing purely because of that; exact-string
matching against a provider's own vocabulary has now caused three separate
defects in this project and must be treated as a hazard, not a detail.

## Scope

### The port is already narrow

Outside `apps/api/src/services/betfair.py`, only three adapter methods are used
anywhere: `fetch_slate`, `fetch_odds`, and `settle`. The `list_competitions` /
`list_events` / `list_market_catalogue` / `list_market_book` primitives are
Betfair's own RPC vocabulary and are internal.

Extract a provider-neutral port with those three domain methods plus the
`login` / `keep_alive` / `close` lifecycle. `Betfair`, `FakeBetfair`, and the
new provider all implement it. Rename `BetfairAdapter` to `OddsProvider` and
`BetfairDep` accordingly; `deps.py`, `betfair_session.py`, `scheduler.py`,
`services/gameweek.py`, `services/scoring.py`, `routers/gameweek.py`, and
`routers/picks.py` reference the old name.

### Provider implementation

- Slate: `GET /v3/events?sport=football&league=<slug>` per UK league slug, then
  the existing rule — Saturday 15:00 Europe/London, British only. Event dates
  are UTC with a `Z` suffix.
- Odds: `GET /v3/odds?eventId=<id>&bookmakers=Bet365`. Map `ML` →
  `MATCH_ODDS` with `home`/`draw`/`away`, and `Both Teams To Score` →
  `BOTH_TEAMS_TO_SCORE` with `yes`/`no`. Prices arrive as **strings** and must
  become `Decimal`, not `float`, to match `odds_at_pick`'s `Numeric(6, 2)`.
- Retain the existing rule that only priced selections are offerable.

### Settlement is the hard part

Betfair settlement reads runner status from Exchange market books. odds-api.io
exposes `status` and `scores: {home, away}` on the event instead, so settlement
must be derived: `MATCH_ODDS` from the score comparison, `BOTH_TEAMS_TO_SCORE`
from both scores being non-zero.

This must be proven before the batch closes, not assumed. Confirm that scores
populate, that `status` transitions to a terminal value, and how quickly after
full time — the scheduler settles at Saturday 22:00 with Sunday and Monday
retries, so a provider that lags beyond Monday breaks scoring. Also confirm
behaviour for a postponed or abandoned fixture, which the current
implementation handles as a `void` pick.

### Rate limits force a cache

500 requests/day and 100/hour. A slate refresh plus odds for roughly forty
fixtures is about forty-five calls, which is fine daily. But `fetch_odds` is
currently called **in the request path** — `routers/gameweek.py:132` and
`routers/picks.py:207` — so fifteen members loading the pick page repeatedly
would exhaust the daily quota.

Add a short-lived server-side cache for odds keyed by event, or refresh odds on
the scheduler and serve stored snapshots. This is a required part of the batch,
not a follow-up.

### Schema

Three columns carry the provider's name and will hold odds-api.io identifiers:
`fixtures.betfair_event_id`, `picks.betfair_market_id`, and
`picks.betfair_selection_id`. All are `NOT NULL`; the unique constraint
`uq_fixtures_gameweek_event` depends on the first.

odds-api.io has no per-selection identifier, so `picks.betfair_selection_id`
(`BigInteger`) has no natural value. Decide between widening the model to a
provider-neutral pair and dropping the unused column, or synthesising a stable
identifier. Either way this is a migration — revision `005` — and production
already holds a bootstrapped administrator, so it must be forward-only and
safe on populated tables.

### Configuration

- `ODDS_PROVIDER` selecting `oddsapi`, `betfair`, or `fake`, defaulting to
  `oddsapi`, with production rejecting `fake` exactly as it rejects
  `BF_FAKE_MODE` today.
- `ODDS_API_KEY` and `ODDS_API_BOOKMAKER`, the latter defaulting to `Bet365`.
- Retire or gate the `BF_*` variables. The Betfair certificate materialisation
  in `runtime_secrets.py` and its production file-permission validation become
  dead once the Exchange client is removed.

## Verification

- Unit tests against canned payloads captured from the real API, including the
  `Scotland - League One` shapes recorded above.
- A test proving a Bet365-priced Scottish lower-division fixture reaches the
  slate — the exact case the Exchange could not serve.
- Settlement tests for home win, away win, draw, both-teams-scored, clean
  sheet, and a postponed fixture.
- A rate-limit test proving repeated pick-page loads do not issue repeated
  upstream calls.
- The full existing gate: ruff, strict mypy, clean-PostgreSQL migrations
  through `005`, the API suite, frontend lint/typecheck/tests/build, the
  production-bundle Playwright flow, and the deployment-config assertions.
- A live coverage re-run of `.launch-private/weekend-fixtures.py` against the
  new provider, showing at least fifteen distinct priced selections for the
  intended launch Saturday.

## Verified during implementation, 2026-08-04

Against the live v3 API. Four of the assumptions above were wrong, and each one would
have shipped a broken game.

**Settlement does not come from the odds endpoints.** The scope above says the event
exposes `status` and `scores`, which is true — on `/events`. Once a fixture settles,
`/odds` returns it with `status: "settled"` but **no `scores` key and no bookmakers**,
and `/odds/multi` omits it from the response entirely; both carry only what is still
priced. Settlement reads `GET /v3/events/{id}`. There is no batch form — `/events`
ignores an `eventIds` filter and returns the whole book — so it is one request per
fixture still awaiting a result.

**Status is the gate, not the presence of a score.** A *pending* fixture already reports
`scores: {home: 0, away: 0}`, and a *live* one reports the score so far. Deriving
settlement from a score's presence would have resolved the entire slate as goalless
draws before kick-off, and paid out in-play matches at half time. The live vocabulary is
`pending` → `live` → `settled`, plus `cancelled`.

**Settlement timing is comfortable.** Sampling 227 football events: fixtures reach
`settled` from roughly **two hours** after kick-off (13 of 13 between 2-4h, 9 of 11
between 4-6h). A 15:00 kick-off settles well before the scheduler's first 18:00 Saturday
run, so the Sunday/Monday retries are slack rather than load-bearing. The ADR's worry
about a provider lagging past Monday does not arise.

**Leagues carry no `country` field, and England's lower tiers are qualified.** The
catalogue returns `{name, slug, eventsCount}` for 728 competitions, so the country is
only ever in the name. England's amateur tiers sit under `England Amateur - …` — the same
pattern Austria, Denmark, Germany, Sweden and Turkiye use — and reading the whole prefix
as the country silently drops eight competitions including National League North and
South. Matching must also stay exact after normalisation: `Ukraine` begins with `uk`.

Two smaller corrections: event `id` is a JSON **number** and `league` a nested
`{name, slug}` object, so both need coercion; and `/odds/multi` rejects more than **ten**
event ids per request.

**Coverage, for the intended launch Saturday 2026-08-08:** 30 UK leagues, **131**
qualifying 15:00 fixtures, 56 of them priced by Bet365, giving **280 distinct priced
selections** against the 15 a full league needs. All five `Scotland - League One` and all
five `Scotland - League Two` fixtures carry both markets — the coverage the Exchange
never had.

**Consequence for the rate limit.** 131 fixtures batched ten at a time is 14 requests per
full odds refresh, so `ODDS_CACHE_TTL_SECONDS` defaults to 900 rather than 300: at 300s
the pick page would cost 168 requests/hour against a 100/hour plan. The 500/day cap is
the tighter constraint under sustained match-day refreshing and is the first thing to
raise if the provider starts returning 429s.

## Consequences

- The module docstring's premise — that Betfair was chosen for Scottish
  lower-division pricing — is inverted and must be rewritten.
- `docs/LAUNCH_PLAN.md` platform notes citing Betfair certificate login and the
  delayed key stop applying once the Exchange client is removed.
- L4's Betfair probe evidence and the `BF_*` sealed variables become historical.
  L4 should close on its own terms first; this batch then supersedes part of it.
- Prices become Bet365's, which carry a bookmaker's margin. Exchange prices ran
  higher, so scores computed after this change are not comparable with any
  computed before it. Irrelevant before launch; material afterwards.
- The free plan pins two bookmakers and changing the selection requires a `PUT`.
  Bet365 must be one of them.

## Sequencing

`/batch-start 7` requires a clean worktree on `main`. The current tree holds the
uncommitted L4 branch, so L4 must be closed out first.

The three Betfair defects fixed on 2026-08-04 — certificate login field names,
sponsored English competition names, and the country-based slate rule — stay
valuable regardless. They are what makes the Exchange usable as a fallback and
they keep production working until this batch lands.
