# Batch 290 — Product, UX and the member scorecard (December 2026 full review, pass R6)

**Pass R6** · reviewed SHA `057c19f` (production `587ae33`, migration 033, web Batch 284) · lens: product designer · read-only · paid calls: none ($0) · no production access, no Monzo, odds-api.io or FotMob call.

## 1. Summary

Grade **B**. The app is accessible, light and says most states in plain words. Its gaps are states it never names: a late match, a Monzo lapse, and a chip that says "required" for something optional.

- **One story:** mostly. Home, both game screens, the pay strip and the pushes agree on money and locks. Three places disagree (UX290-03, 05, 08), and the owner's Payments screen advises the one step R4 proved double-credits (UX290-02).
- **Every state in words:** unpaid, unpriced, offline, a failed read and "not open yet" all have words. A late or called-off match does not (UX290-01), and a Monzo lapse says nothing to members (R4's MN288-01).
- **Lines added since September:** 556 candidate strings extracted from the diff, and every screen walked read as a phone shows it. The copy is plain and phone-sized, with a handful of project words left in (UX290-07, 08).
- **Accessibility and speed:** axe (WCAG 2.0/2.1 A and AA, contrast included) is clean on every screen walked, in both themes, at phone and desktop width. Text is never under 12 px. First open is about 130 kB of JavaScript and 16 kB of CSS, gzipped.
- **Members' words:** of 13 requests in this lens since 28 Sep, 10 are fixed (7 seen working, 3 only partly re-driven), 2 are partly done and 1 could not be seen (section 5). One fix overcorrected: saved picks now leave a notice that never clears (UX290-06).
- **Nothing here hurts a member today.** No High or Med-High. Two Medium items have dates: the 9 Jan reserve week and the 14 Jan Monzo lapse.

### What the rig could and could not show

The screen walk used a local seeded stack (scratch Postgres, the project's two-game e2e API, Vite, Chromium). Phone is 390×844 and desktop 1280×800, both themes. WebKit cannot run on this Mac, so iOS rendering is judged from files, as in September. Football → Results and Tables are empty on the rig, so they were read in code. No real iPhone was available.

## 2. Findings (Highs first; none High)

### UX290-01 — Medium — A late or called-off match has no words, so the week just sits on "Waiting for results"

- **Evidence:**
  - `implemented`: no screen text says a result is late. A search of the web source for "results are late", "delayed", "taking longer", "still waiting" and "expected by" finds none. Every unsettled pick reads "Waiting for results", at 17:00 on Saturday and on the Wednesday after.
  - `observed` on the rig: Home keeps the week and says "Results so far… Final once every game has finished". Nothing changes if a match never finishes.
  - R5's SX289-01 and SX289-06 show how it happens: a called-off match the provider still calls "pending" waits for the owner, and an unused reserve can hold the whole league's week open.
  - The About reserve rule says a reserve comes in when a starter's match is "called off (postponed, abandoned or made void)". It does not say who decides or by when.
- **What a member experiences:** a week that never ends, with no sign that anyone knows. From 9 Jan, a member whose starter is called off cannot tell whether the reserve is coming in.
- **Fix and cost:**
  - (a) After the owner picks the rule (SX289-01a), add one line to About and to the reserve tile: "A match that is not played by Monday 00:00 counts as void" (or whatever he chooses). Size XS.
  - (b) Show a plain line on both game screens and Home when a locked game has a pick still pending 4 h after its kick-off: "A result is late. The organiser has been told." The API already pushes the admins at +4 h. Size S.
- **Where it goes:** fold into SX289-01's row, before Sat 9 Jan.

### UX290-02 — Medium — The owner's Payments screen tells him to "record payments by hand" while Monzo is lapsed, which is the step R4 proved double-credits

- **Evidence:**
  - `implemented`: the Monzo card on the league Payments screen says "Nothing is read until the owner connects Monzo again. Record payments by hand meanwhile". When no link is shown it says "Until then, record payments by hand".
  - `proved` by R4 (MN288-01): a payment cash-recorded during the gap is credited again when the reconnect reads the member's real link payment, so the pot is overstated by £1 per member.
  - `implemented`: members see no Monzo text anywhere. The pay strip keeps saying "owed" and both games refuse the pick (R4).
- **What the owner and members experience:** the owner follows the screen's own advice and over-credits. Members who paid on Saturday morning see "£1.00 owed", with a Pay button and no reason.
- **Fix and cost:**
  - Change the two owner sentences to the safe advice. For example: "Members who pay now are credited when you reconnect. Record cash only for money nobody paid through the link." Size XS, no logic.
  - Add one member line on the strip while the connection is failing (R4's MN288-01b): "Payments may take longer to show; the organiser has been told." Size S, and it needs a read flag from the API.
- **Where it goes:** the XS copy before Sun 10 Jan. The member line goes with R4's MN288-01 row. Decision 2 in R4 (re-approve on Sun 10 Jan) makes both moot for 16 Jan, but not for a later lapse.

### UX290-03 — Low-Med — On a Saturday afternoon Home and the week bar disagree about what is due

- **Evidence:** `observed` on the rig, `implemented` in `lib/home.ts` (`twoGameEntryFacts`), `DashboardPage` and `GameHeader.standing`.
  - Fantasy counts as "needs a pick" until all six slots are full. The code comment reads "an empty slot can only add points". So the Home headline "1 league needs a pick" and the amber "Pick required" chip show all week for any member short of six picks.
  - At 12:05 on Saturday a member whose Group pick is in, and whose Fantasy has just locked, still sees "Pick required", because next week's Fantasy is open and empty. The card's countdown is "Saturday Group locks in 2h 24m", the game they have already done. The headline counts down "6d 23h" to next week's Fantasy.
  - At 14:35, with everything locked, the card shows "Pick required" beside "Results so far" and "Locked".
  - The week bar shows next week's Group as "Pick needed" while the page below says "Not open yet. Picks open in 6d 16h".
- **Who it touches:** `computed` from the pack. 5 of 12 members played fewer than all four Fantasy weeks (one played none, one played one, one played two, two played three). They see an amber "required" chip every week for a game they do not have to play.
- **What a member experiences:** a warning colour that cries wolf, so the one real warning (a Group pick before 14:30) is harder to see.
- **Fix and cost:**
  - Say "Fantasy open" (neutral) rather than "Pick required" when only Fantasy is missing.
  - Count down only to the game that is actually unfinished.
  - Make `standing()` say "Opens Sat 03:00" for a Group game that is not open.
  - Size S, web only, and the project's Home tests pin some of these phrases, so it needs the owner's exact-line approval.
- **Where it goes:** new row after the roadmap's first web row. Not before 2 Jan.

### UX290-04 — Low-Med — The "notifications blocked" help names the wrong Settings screen for the installed app

- **Evidence:** `implemented` (`SettingsPage`): on an iPhone the hint reads "Go to iOS Settings → Safari → Notifications and allow this site." The code checks for iOS but not for the installed Home Screen app.
  - Apple's WebKit team says Home Screen web apps manage permission in the app's own Notifications settings, "just like any other app" (WebKit blog, "Web Push for Web Apps on iOS and iPadOS"). On iOS, web push exists only for the installed app.
  - `observed` (LIVE §2): 8 of 14 active profiles hold a push route, and 6 of 14 do not.
- **What a member experiences:** a member who tapped "Don't allow" is sent to a screen where nothing can be changed, and stays without push. The in-app bell is their only inbox.
- **Fix and cost:** when the page runs as the installed app, say "Settings → Notifications → The Coupon". Size XS. Verify the exact label on the owner's iPhone before wording it.
- **Where it goes:** fold into the roadmap's first copy row. Not date-bound.

### UX290-05 — Low-Med — The rules screen understates what blocks a pick, and the reserve rules leave out who decides

- **Evidence:** `implemented` (`AboutPage`), `observed` on the rig.
  - "Pay your £1 for the week before you pick in either." The paid-up check also needs every earlier unpaid week and any negative adjustment (R4's MN288-06). This is the copy item R4 left here.
  - The reserve's four rules show only in a week that takes a reserve (`reserve_available`). Before Sat 2 Jan 12:00 nothing about the reserve appears anywhere, which is right. From 12:00 the rules appear on About and the tile appears on the week. Nothing announces the new feature to a member who does not open the Fantasy screen.
  - About says nothing about the prize: that every £1 goes to the season's winner, that a tie splits it, or that the app never moves money. Those lines exist only on the Standings money card.
- **What a member experiences:** a member owing an old week reads "pay your £1 for the week", pays £1, and is still refused.
- **Fix and cost:** three sentences, size XS, owner wording.
  - "Pay what you owe, including any earlier weeks, before you pick in either."
  - The called-off rule (UX290-01a).
  - A "Prize" paragraph copied from the money card.
- **Where it goes:** the roadmap's copy row. The first sentence is the only one with a date, and it is gentle.

### UX290-06 — Low — Every saved Fantasy pick leaves a "Saved choice confirmed. Dismiss" notice that never clears

- **Evidence:** `observed` on the rig, `implemented` (`gameIntents.ts` sets the "confirmed" message with no timer, and `GameIntentStatus` draws it on the tile until dismissed).
  - Filling six starters and a reserve left seven stacked notices, one full-width row on each tile.
  - Batch 232's own comment says the compact line exists so "six saved picks do not stack six boxes". It stacks six lines instead.
- **What a member experiences:** a slip full of green notices to dismiss one at a time.
- **Fix and cost:** clear a confirmed notice after about 3 s, or show one line in the slip header. Size XS. The accessible live-region text can stay. It changes a pinned test line, so it needs the owner's approval.
- **Where it goes:** the roadmap's web polish row.

### UX290-07 — Low — The Group screen reads like the contract, and its "Waiting on" line outlives the game

- **Evidence:** `observed` on the rig, `implemented` (`GroupCoupon.tsx`).
  - Every Group screen ends: "Incomplete participation is valid. Void legs are neutral; all void is void. Zero contributions means No coupon." This is the API contract's words, in a game members call "the coupon" in their chat.
  - Once the Group game is Final, the page still says "4 of 12 picked. Waiting on" followed by the eight names who did not pick, and then "8 of 12 never picked" below.
- **What a member experiences:** a line that names people as late after nobody can pick any more, in a group of friends.
- **Fix and cost:** say "Didn't pick:" after the lock. Replace the footer with "A void pick doesn't count against the coupon. With no picks there is no coupon." Size XS.
- **Where it goes:** the same copy row as UX290-05.

### UX290-08 — Low — Money lines and labels still carry developer words and mixed formats

- **Evidence:** `observed` on the rig, `implemented`.
  - The pay strip's detail says "regardless of participation, fixtures or suspension" and "Pooled credit after recorded fees: £0.00".
  - Amounts appear as "£13" on Home, "£13.00" on the strip and "Pay £1" on the button. The week strip said "£14.00 owed through this week" for the next week while Home said "£13", which is correct (it includes next week's due) but looks like a mismatch.
  - Old rounds show "Legacy round" in the archive, on member weeks and on profiles. It is a project word for rounds members played.
  - The price buttons' accessible names read "3.4000" while the screen shows "3.40" (Batch 249's 2 dp rule stops at the label).
  - The legacy pay panel still says "You can pick once the organiser has recorded it". Payments now arrive by Monzo read within about five minutes. It shows only for a legacy round, and none is live.
- **What a member experiences:** nothing wrong, but small stumbles in the one place they read about money.
- **Fix and cost:** size XS each. "Round" for old rounds, "credit" for pooled credit, one money format, round the label to 2 dp.
- **Where it goes:** the copy row. The legacy panel goes with CR285-05's decision.

## 3. Follow-through corrections (rows of the pack's table in this lens)

| Row | Pack says | Corrected to | Evidence |
|---|---|---|---|
| DES-10 | fixed; R6 re-measures contrast in dark | holds: toast text 20.5:1 in dark and 17.9:1 in light | `computed` from the DOM on a live toast |
| DES-11 | claimed; R1 checks the test fails if reverted | fixed, but the guard no longer guards. With the colour function reverted to plain `var(--x)`, `opacityUtilities.test.ts` still passes, because Tailwind 4 (Batch 202) makes an opacity rule for any colour. The rendered colours are right (axe clean, screenshots). The old fault cannot recur, and the test cannot catch a new one | `proved` in a throwaway clone, test run with and without the revert |
| DES-13, DES-14 | "first price at 427 px" | shipped differently. Competitions start folded on both game screens (Batch 259, owner decision), so no price shows until one tap | `observed` on the rig |
| DES-12 | one ordered column at desktop | not re-driven: the desktop leaderboard was not captured | limitation |
| DES-01, DES-05 | layout shift 0 claimed | not measured: no Lighthouse run (load stayed above 6 for most of the pass) | limitation |
| UX-25 | failures shown as empty; drive both games | holds for both. Fantasy and Group each show "Fantasy week unavailable" / "Group game unavailable" with the server's message and "Try again". The server's text is shown as it comes | `observed` with a forced 500 |
| UX-31, DES-17 | offline spinner | holds on Group: "You're offline — some content may be outdated" over the cached coupon | `observed` |
| FEAT-B10, B11 | notices land in the inbox | the bell is in the top bar on every screen, 44 px, with an unread count and "even without push" wording. Push reach is still 8 of 14 | `implemented` + `observed` |
| FEAT-B09 | check the API filters by season | not driven (no season data on the rig) | limitation |
| DES-18 | icon palette | files only; no iPhone available | limitation |
| FEAT-A13 | results correction screen | not driven; admin pages were not opened | limitation |

## 4. Queued and parked items in this lens, re-verified

| Item | Verdict |
|---|---|
| Reserve on 9 Jan (saving opens Sat 2 Jan 12:00) | accurate for the web. Nothing about the reserve shows in a week that takes none. In a week that does, the tile, the "Make reserve" / "Make starter" swap, the "(reserve)" line in Copy for chat and the four rules on About all appear (`observed` on the rig, FANTASY_RESERVE_FROM set to the second week). Gaps: UX290-01 and UX290-05 |
| Batch 211, Batch 230, season-calendar backfill | not in this lens |
| Football data provider `none` | the Tables card carries "As of" and its source, so an October table says October (`implemented`). R5's SX289-05 question is answered: stale tables are dated, not hidden. Club pages still list old scheduled matches (not driven) |

## 5. The members' words since 28 Sep, and the scorecard

### Each request or complaint

| What was said (role, date) | Now |
|---|---|
| Two members lost up to an hour to a dead "Take new price" button (7 Nov, Batch 218) | fixed (`claimed`, tests; not re-driven by R6) |
| The moved-price confirm sat in the wrong card (26 Nov, 251) | fixed (`claimed`); the save notices that followed are UX290-06 |
| The pay strip squeezed to one word a line (25 Nov, 247) | fixed. At 390 px the owed strip stacks text over buttons (`observed`) |
| The top bar sat under iOS's blur (263) | fixed, confirmed on the owner's iPhone (memory) |
| Every toast unreadable in dark (169) | fixed (DES-10, `computed`) |
| No table should open by itself (264) | fixed (`implemented`; tables start folded) |
| A phone shortlist for both games (14 Dec, 267) | partly. The Fantasy star is there at 32×32 px (above the WCAG 24 px floor, below 44). I could not find the Group star on the rig, so I did not verify it |
| Fantasy picks open to the league after the lock; a member page (14 Dec, 270–272) | fixed on paper. The member weeks page works (`observed`). The after-lock member list showed names and points on the rig; I did not open a member's six picks |
| Results by week for the whole season (14 Dec, 274–275) | not seen. The rig has no football data (limitation) |
| Plain words on the game screens, prices at 2 dp (249–250) | fixed, with the 4 dp accessible name as the leftover (UX290-08) |
| Notices should show what each member owes (260) | fixed (`implemented`; R4 confirms) |
| Pay-to-pick wording: what is owed, how to pay (206, 212) | fixed for the strip; the About understatement remains (UX290-05) |
| The owner wanted to hear when a source stops, once (269) | outside R6; R3 covers it |
| The group misses posting picks and the double-pick banter (memory) | partly. "Copy for chat" exists on both games and on the reserve and reads well. Nothing else helps people post, and the app cannot post for them |

That is 14 rows, one of them (269) outside R6. Of the other 13: 7 fixed and seen working (247, 263, 169, 264, 249–250, 260, 206/212), 3 fixed but only partly re-driven (218, 251, 270–272), 2 partly done (267 and the chat banter) and 1 not seen (274–275). The one overcorrection is UX290-06.

### Member scorecard

Kept in scratch (`R6/SCORECARD__scratch_only.json`), roles not names, never published. The aggregate, `computed` from the pack's pick and ledger extracts for the four settled weeks (28 Nov–19 Dec):

- **Group:** 11 of 12 members picked all four weeks, one picked three.
- **Fantasy:** 7 of 12 played every week. One never played, one played once, one twice, two three times. Those five are the members UX290-03 nags.
- **Prices taken:** average frozen price per Fantasy member runs from 1.55 to 4.63. Three average above 3.5 (long-shot players) and four average below 2 (favourites).
- **Paying:** 8 of 12 paid before the Saturday noon lock in all four weeks. The other four paid after it in some weeks (one in three weeks, one in two, two in one week). The two who paid late most often are among the five who skip Fantasy weeks, and pay by the Group lock instead. Payment mostly follows participation. One member who played one Fantasy week still paid early every time.
- **Reading notices:** not measurable. No per-member read or push-open data is kept apart from inbox read-state. 8 of 14 profiles can receive a push at all.

## 6. For reconsideration · Hypotheses · Limitations · Probe log

**For reconsideration (settled, with new evidence):**
- Batch 259 (competitions start folded) and DES-13: the owner chose folded, and the first price is now a tap away. Not a defect, but the old "first price visible" target is gone.
- Batches 239 and 243 ("Fantasy wants all six"): the nudge makes five members see an amber chip weekly (UX290-03). Cite when the owner reads the roadmap row.
- CR285-05 (legacy format with no live league): About's "Your other leagues" block, the legacy pay panel and the legacy round screens are dead copy until that decision.
- 14 Dec decision 4: members read "Prize fund so far £122" against an expected £242 (R4). The card defines the figure honestly ("the weekly fees paid so far"). The fix is the owner's.

**Hypotheses (not verified):**
- Apple's exact Settings label for a Home Screen web app, "The Coupon" under Notifications, is inferred from the WebKit post. Check it on the owner's iPhone.
- The Group shortlist star was not found on the rig. It may be a probe error.
- Lighthouse on a mobile profile would give a load figure. None was run.

**Limitations:**
- Chromium only. No WebKit and no iPhone, so iOS standalone rendering, the notch and the push prompt are unchecked.
- No production access, so counts come from the pack. No member was named.
- The rig's seeded clock is fixed at 21–23 Nov, so Saturday states were set by moving the clock, not by waiting.
- Admin, league settings, results correction, notifications content, Football → Results and the moved-price confirm were read in code, not driven.
- Section 1's accessibility claim covers the screens listed. Dialogs opened only on tap (Review sheet) were scanned in the dark theme only.

**Probe log (no production reads, no paid calls):**
- Local stack: scratch Postgres at migration 033, the two-game e2e API, Vite, Chromium. About 35 captured states (phone, plus 4 at desktop width), each scanned by axe in two themes.
- 8 scripted scenarios on the rig, with 12 seeded members and the project's own seed.
- 1 throwaway clone of `apps/web` for the DES-11 revert test.
- 1 production-bundle build (108 precache entries, 982 KiB, entry JS about 130 kB gzip including the router shell and the two-game page chunk, CSS 15.7 kB).
- 1 web search (WebKit's push post) to check the iOS Settings path.
- Load averaged 3–18 while the scripts ran. Timings other than the build are not claimed.
- The rig was stopped, with no leftover Postgres, Vite or Chromium process of mine. `apps/web/.env.local` was never edited. The build and the dev server took `VITE_API_URL` from the process environment, which beats it.
