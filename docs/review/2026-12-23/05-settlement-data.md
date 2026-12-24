# Batch 289 — Settlement, odds and football data review (December 2026 full review, pass R5)

**Pass R5** · reviewed SHA `057c19f` (production `587ae33`, migration 033) · lens: a bookmaker's
settlement analyst · read-only · paid calls: none ($0) · no odds-api.io, FotMob or Monzo call ·
one public Wikipedia page read.

## 1. Summary

Grade **B+**. Every pick that can be re-derived was settled right, and every price was scored as
stored. The gaps are in what happens when the provider is late or wrong. Nothing checks a result
against a second source, and a called-off match waits for the owner. From 9 Jan the reserve
depends on both.

- **Correct and safe:**
  - Every settled leg with a stored result was re-settled with the app's own rules: 214 of 214
    Fantasy and 46 of 46 Group agree (`computed`).
  - The four legs without a stored result were checked by hand: 1 Bundesliga loss (alias miss,
    right) and 3 voids on a Scottish League Two match. The provider marked that match cancelled
    at 14:05, and Wikipedia shows it rearranged to 16 Jan.
  - 0 points are wrong on 81 winners, including 11 winners priced at x.x5 (half-up rounding,
    `computed`).
  - The reserve's four rules hold in 9 of 9 drills, including two voids, its own match void,
    and a late correction that flips a starter to void and back. Week totals return exactly
    (`proved`).
- **Honest:**
  - All 223 prices came from Betfair Sportsbook through odds-api.io. Every quote was at most
    58.6 s old at save (`computed`).
  - No price has a third decimal, so the 2 dp shown is the 4 dp stored.
  - The rules screen states the 90-minute rule and the reserve's rules as the code applies
    them (`implemented`).
- **Doing its job:**
  - 163 of 163 settled fixtures were settled by the provider, with 0 hand settles and 0 weeks
    re-settled. There is one result event per game (`observed`).
  - Our stored Scottish League Two table equals Wikipedia's on 10 of 10 rows (`observed`).
  - 0 duplicate fixtures on any card since 20 Nov and 0 doubled clubs (`observed`).
- **Failure noticed:**
  - A missing result pushes the site admins 4 h after kick-off (`implemented`).
  - A *wrong* result is noticed only if a member spots it (SX289-02).
  - A tie settled on its extra-time score leaves only a log line (SX289-03).
- **Cheap to run:** settlement spends one provider read per picked fixture, from 125 min after
  kick-off. The one standing waste is a stuck fixture's hourly read, which runs until the owner
  acts.

## 2. Findings (Highs first)

No defect hurts a member now. No settled pick is wrong and no price differs from the one scored.
There are 0 High and 0 Med-High findings. The two Medium findings matter most from **Sat 9 Jan**:
the first reserve week, and probably the FA Cup third round.

### SX289-01 — Medium — A called-off match the provider still calls "pending" waits for the owner, and from 9 Jan the reserve waits with it

- **Evidence:**
  - `implemented`:
    - A pick turns void only when the provider says a void word (cancelled, postponed,
      abandoned and six others) or the owner voids it in Admin → Results.
    - Otherwise settlement asks every 6 min until 4 h after kick-off, then hourly with no end.
      The site admins get one push at +4 h.
    - The pre-lock fixture check that once caught these needed FotMob, which has been off since
      9 Dec.
  - `observed`: the provider does say void words. Its 990 stored fixture states hold 19
    `cancelled` and 3 `postponed`, and the 12 Dec Scottish League Two call-off was caught an
    hour before kick-off.
  - Project history records two cases where it did not: on 22 Aug a called-off Scottish Premiership round
    stayed "pending" for a day, and on 24 Oct an abandoned tie stayed "pending" until the owner
    voided it by hand.
  - `implemented`: no rule says when an unplayed match becomes void. The rules screen says a
    reserve comes in when a starter's match is "called off (postponed, abandoned or made
    void)". It does not say who decides, or by when.
- **What members and the owner experience:**
  - A Fantasy week with such a leg never goes final, so Home stays on it and nobody gets a
    weekly result.
  - From 9 Jan a member whose starter is called off sees no reserve come in until the owner
    voids the match by hand.
  - The owner's only signal is a push about 19:00 on Saturday, and the fix is a judgement call
    with no written rule.
- **Bookmaker comparison (weak evidence):** I could not find Betfair Sportsbook's own football
  rules. Betting guides say UK books usually void a match that does not start on its scheduled
  date unless it is played within a window, usually 24–72 h. The app has no window at all.
- **Fix and cost:**
  - (a) Write the rule into the rules screen and runbook, for example "a match not played by
    Monday 00:00 is void". Owner wording; size S.
  - (b) Let the Monday 00:00 finalise void any leg still pending on a match that has not been
    played, push the admins, and keep any later real result as a correction. Size M. This
    *removes* waiting, so it waits for the roadmap.
  - (c) Until then, keep a short runbook for the owner on what to check before voiding by hand.
- **Where it goes:** a decision for the owner (the rule). Then a new row before 9 Jan if the
  owner wants (b) live for the first reserve week, otherwise after it.

### SX289-02 — Medium — A wrong result from the provider settles silently; nothing compares it with the second results feed the app already holds

- **Evidence:**
  - `implemented`: settlement reads only the provider's live-events endpoint. Since 20 Dec the
    app also stores the same provider's past results, and Wikipedia tables, but only to show
    form and tables. Batch 277 checks Wikipedia tables against our results, never against a
    settled pick.
  - `computed`: this pass did that comparison by hand. It joined each pick to its stored match
    by the app's own name-and-date rule and re-settled it with the app's scoring functions.
    260 of 260 resolvable legs agree, so the two feeds have agreed so far.
- **What members experience:** if the live endpoint ever reports a wrong score, or a 90-minute
  score that is wrong, the pick settles, the week finalises at Monday 00:00, and only a member
  who knows the real score would notice.
- **Fix and cost:** a daily read-only check, after the 06:30 sync, that re-settles the past
  week's legs against the stored past results and pushes the admins on any disagreement. It
  makes no provider call. This pass's script is the prototype (`.local/review-2026-12-23/R5/`).
  Size S–M. It only adds caution.
- **Where it goes:** a new row, and a standing guard for the synthesis. It may go through the
  fast lane as a caution-only change on the owner's yes.

### SX289-03 — Low-Med — A cup tie settles on its extra-time score, with only a log line, whenever the provider leaves out the 90-minute score

- **Evidence:**
  - `implemented`: Batch 278 settles on the provider's 90-minute score (`ft`). If that score is
    missing or half-filled, the code falls back to the headline score, which includes extra
    time. When the match says it went to extra time, it logs one warning. Logs are lost with
    each redeployment.
  - `observed`: no tie that went to extra time has settled since 278 went live on 20 Dec. The
    last ones were 5–12 Dec (7 ties, 2 of them picked, 3 legs). So the 90-minute path has never run in
    production.
- **What members experience:** a winning 90-minute draw pick could read "lost", or the reverse,
  in a third-round FA Cup or Scottish Cup tie. That is the 5 Dec case again, which the owner
  closed "from now on".
- **Fix and cost:** when a finished match carries extra time but no 90-minute score, keep the
  pick pending and push the admins, instead of settling on the headline. Size S. It only adds
  caution. Pair it with SX289-02's check.
- **Where it goes:** fast-lane candidate (adds caution) before the first January cup weekend.
  Otherwise a new row before 9 Jan.

### SX289-04 — Low — A fixture correction reports a points change on an unused reserve that never happens, and repeats write fresh audit rows

- **Evidence:**
  - `implemented`: a correction compares each settled pick's stored points with its own
    result's points.
  - An unused reserve that won stores 0 (its effective value), so the correction always sees
    "0 → N".
  - The correction lists the reserve as changed in the admin's response and in each league's
    audit row. Then the reserve rule puts it back to 0.
  - So a correction on such a fixture is never idempotent, despite the handler's promise.
  - No member is told, because the game's result signature is unchanged.
- **Who sees it:** only the owner, from 9 Jan, after correcting a fixture that holds an unused
  winning reserve.
- **Fix and cost:** compare a reserve against its effective points (run the reserve rule before
  comparing), or skip reserves without cover in the comparison. Size S, with a test.
- **Where it goes:** a new row with the next reserve or correction work. Not urgent.

### SX289-05 — Low — Eight competitions stopped updating in mid-October but are still served, with about 690 past matches shown as still to come

- **Evidence:** `observed`:
  - Four English step-3 divisions, the NI Premiership, the FA Trophy, the EFL Cup and the
    Scottish Challenge Cup have had no result since 10–13 Oct. Their tables were last updated
    12–14 Oct (26 Oct for the Challenge Cup).
  - About 690 of their past matches still read "scheduled".
  - The Tables screen serves every competition ever in the fixture pool (`implemented`).
  - No two-game pick has been on these competitions (`computed`).
- **What members experience:** an October table on Football → Tables, and club pages listing
  matches from October and November as still to come. R6 should check whether the screen shows
  each table's date.
- **Fix and cost:** bound the Tables and club reads to competitions on a card in the last few
  weeks (the sync's own `since` bound already exists), or label a table older than 7 days.
  Size S.
- **Where it goes:** fold into R6's football-screen rows.

### SX289-06 — Low — An unused reserve holds the whole league's Fantasy week open while its own match is pending

- **Evidence:** `implemented`. A league's Fantasy game finalises only when no pick of any
  member is pending, and a pending reserve counts even when all six starters played and it
  cannot score. `proved` for the member's own week: a pending reserve keeps that member's
  entry pending.
- **What members experience:** normally nothing, because a reserve's match falls in the same
  weekend. With SX289-01's lagging provider, though, the whole league's weekly result waits on
  a pick that cannot change a point.
- **Fix and cost:** treat a reserve as settled-out once every starter is resolved and none is
  void. Size S, with a test. This changes when a week finalises, so it waits for the roadmap.
- **Where it goes:** with SX289-01's row.

## 3. Follow-through corrections

| Row | Pack says | Corrected to | Evidence |
|---|---|---|---|
| `LIVE.md` §5, 06:30 sync | no durable evidence | **Durable evidence exists:** 18 tables carry `updated_at` between 06:30 and 06:31 UTC on 24 Dec | observed |
| CORR-25 | the backfill is not run | Still 0 `season_calendars` rows. It is now **moot for the live league**: the two-game weeks are named by Saturday, and the legacy league was deleted on 11 Dec | observed |
| CORR-21 | one accumulator rule, re-check every surface | No two-game surface prices an accumulator: Group has no odds and Fantasy sums points. Moot with no legacy league | implemented |
| CORR-13, 20, 23 | legacy rounds | Legacy only, and inert: no live legacy league | observed |
| CORR-22 | corrections notify | For two-game weeks, notice goes through a `game_corrected` event once a game is final. 0 corrections so far | implemented, observed |
| PERF-23 | 50/h, 211/d vs a "100/day" line | Both are real: the per-league bucket is 50/h and 100/d, the installation bucket 50/h and 211/d. Fantasy saves go through quote leases instead | implemented |
| CORR-16 | July rollover, watch | 0 matches whose season label disagrees with the kick-off date | observed |
| FEAT-A13/A14 | correct per fixture, audited | Holds, except the reserve wrinkle (SX289-04) | implemented |

## 4. Queued and parked items, re-verified

| Item | Verdict |
|---|---|
| Season-calendar backfill (owner-gated) | **Decayed:** still unrun, and no longer needed for the live league. Recommend closing it unless a legacy league returns |
| Live scores and the pre-lock fixture check (off, no source) | Accurate. Its cost is SX289-01 |
| Reserve on 9 Jan | Accurate. Slot 7 is refused before the switch week (`implemented`; the switch is `proved` false for 26 Dec and 2 Jan, true for 9 Jan), and the rules are `proved` in 9 drills |
| Football provider `oddsapi` + `wikipedia` | Accurate. It runs daily, and the sampled table matches Wikipedia exactly |

## 5. For reconsideration · Hypotheses · Limitations · Probe log

**For reconsideration (settled, with new evidence):**

- 20 Dec decision: cup ties settle on 90 minutes from now on, and the 27 points of 5 Dec stay.
  New evidence: two more legs on 5 Dec were settled on a score that includes extra time, on a
  tie that went to penalties. One is a Fantasy away pick (lost) and one a Group
  both-teams-to-score pick (won). Their 90-minute outcome is unknown here. They fall under the
  same decision, and this is not raised as a finding.
- Void on abandonment: the app voids every market on an abandoned match. Books usually let a
  market already decided stand (for example both teams to score, once both have scored). It is
  rare, and the rule is not written anywhere. Owner's call.

**Hypotheses (not verified):**

- The void list includes `suspended` and `interrupted`. If the provider ever used those words
  for a brief stoppage, picks would void at once and permanently, even if play resumed. None
  appear in 990 stored fixture states.
- A match marked `postponed` but replayed the same weekend would still void at once.

**Limitations:**

- The reserve and scoring rules were driven as the app's own functions in memory. The
  settlement worker was not run against scratch Postgres, so locking and ordering are
  `implemented`, not `proved`.
- No provider call, so the shape of the `ft` period was not observed live.
- I read one Wikipedia page, and found no primary source for Betfair Sportsbook's rules.

**Probe log** (all read-only; production through `railway run` with explicit selectors, the
London session pooler, `readonly` transactions, a 90 s watchdog, rolled back; afterwards 0 idle
in transaction):

- q1, 24 Dec 08:52 UTC: 11 statements, 298 lines. Stored settlement per picked fixture (174),
  void or moved fixture states (55), two-game events (33), games (12), duplicate matches (0),
  doubled teams (2, both a men's and a women's side), `season_calendars` (0), provider-work
  errors (2 kinds), work kinds (4), stale matches by source (4), season-label mismatches (0).
- q2, 24 Dec before 08:58 UTC: 6 statements, about 100 lines. Stale matches by competition and month,
  replay and second-feed joins, last finished result by competition, table freshness (24).
- q3, before 08:58 UTC: fixture-state vocabulary (5 rows); a duplicate-fixture query failed on a
  table name (no data read). Rerun: duplicate fixtures since 20 Nov (0), same-named clubs
  stored twice (0).
- q4, before 08:58 UTC: stored Scottish League Two table (10 rows), session check (1 row).
- Wikipedia: one page, *2026–27 Scottish League Two* (table and first-half grid).
- Scratch: `resettle.py` and `reserve_drills.py` over the pack's extract. Nothing committed.
- Paid calls: none.
