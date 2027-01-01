# Status — The Coupon

**Review, 24 Dec 2026:** the December full review is done (Batches 285–291, six passes, grade B−, one High: SP286-01). Front page `docs/review/2026-12-23/README.md`; remediation rows 292–307 in `docs/review/2026-12-23/07-roadmap.md`, written to BUILD_PLAN only after the owner's go.

Current state only, and every claim carries the date it was last checked. History is in
`session-log.md`: one entry per batch, newest last, plus this page's old narrative archived
at the top of that file. Open work is at the head of `docs/BUILD_PLAN.md`.

**Keeping it this size.** When a fact changes, rewrite its line and its date; do not add a
paragraph beneath it. A batch's story belongs in its `session-log.md` entry, not here.

## Live

Each line carries the date it was last checked; a line with none predates 10 Oct 2026.

| | |
| --- | --- |
| API | `api-production-109b1.up.railway.app` and payments serve `3d6efb0` at migration `036` (31 Dec: Batch 301, every money and admin action leaves an audit row and a league with a fee or payments can't be deleted; Batches 306 and 308, the old single-pick game's five jobs are stopped and a new league waits for its first two-game week; Batch 309, FotMob and API-Football are gone and either name in the provider setting stops the start; Batch 318, the August name notice is gone; Batch 211, access rules for two narrower database logins; the payments service has signed in with its own since 1 Jan), with Batch 322 (31 Dec: payments up to 25 Nov, some put right by hand, are neither listed nor movable under "Top-ups booked to an admin"), with Batches 300, 307 and 321 (30 Dec: a payment through a league's old link waits to be matched, a declined payment is taken back off, a top-up moves to its member in one step, and a site admin's PIN is not reset from the player list), with Batch 303 (30 Dec: the site admin's account has a PIN of 6 to 12 digits and its admin routes refuse it until one is chosen), with Batch 312 (28 Dec: a correction also lists the Fantasy reserve it brings in or sends back out), with Batch 297 (28 Dec: the library that seals the stored Monzo tokens is cryptography 50.0.2), with Batches 302, 304 and 305 (28 Dec: Batch 302, a save answers as saved when the step after it fails; Batch 304, a correction no longer reports a reserve that was not needed; Batch 305, the Tables list drops competitions that left every card), with Batch 296 (27 Dec: a row per scheduled job run, alarms for a silent job, backup or weekly dues, and `/api/v1/health/scheduler`), with Batch 295 (27 Dec: a tie with extra time and no 90-minute score waits for a person, and a 09:45 check settles last week's legs again from the stored results), with Batch 294 (24 Dec: the Monday 00:00 void rule, late results that correct, and the 4 h late line), with Batch 293 ( 24 Dec: a Monzo connect starts only from a one-time link a site admin mints, any Monzo account but the owner's is refused, and a member's pay strip says when payments may show late), with Batch 292 (24 Dec: 8 of 9 flagged pins bumped and an early refusal for an unconfigured upload backend), with Batch 283 (23 Dec: the Fantasy reserve pick, switched on from 9 Jan), with Batch 274 (Batch 274, 22 Dec: `GET /api/v1/football/results/week`, results by football week for the whole season), with Batch 281 from 22 Dec: a club is one club in its league and in the cups, with Batches 278 and 279 from 22 Dec: a cup tie settles on its score after 90 minutes, and a match the odds source lists twice counts once), with Batches 273 and 277 from 20 Dec: each club's last five from odds-api.io's past results and league tables from Wikipedia), with Batch 276 from 19 Dec: the cards show a club's division position and form only while its table was read within 7 days, never a cup's table, and Release 1 from 16 Dec: Batch 269's football data alert, which pushes once per outage, and Batch 270's Fantasy picks from the lock and one member's every week, on top of Batch 261's first result read 125 minutes after kick-off (with Batches 253, 254 and 260 from 2 Dec); 241 and 268 changed only tests |
| API deployment | Railway `a3cb50b9-3598-4fe2-b73f-f01a6ef9ce41` succeeded by 11:24:48 UTC, one replica, `europe-west4` (31 Dec); payments `abc4c458` by 11:26:08 UTC. **No image rollback past migration `036`**: every earlier image, `031642d` (api `8bb02e8d`, payments `9c092e5f`) included, expects `034` or older and will not start. Fix forward, per `docs/runbooks/migration-035-recovery.md` and `docs/runbooks/migration-036-recovery.md`. Failed uploads (production unchanged each time): one on 22 Nov, and six between 09:05 and 09:17 UTC on 22 Dec, each stuck at `SNAPSHOT_CODE` on a ~60 KB/s uplink; `ship-prod.md` now sets `RAILWAY_HTTP_TIMEOUT=1500` and records each one (Batch 297) |
| Payments | `payments-production-0aa1.up.railway.app` serves `3d6efb0` at `036`, Railway `abc4c458-3f4c-4b26-8e26-239481e4095e` (31 Dec; no image rollback past `036`; first Monzo read after the release at 11:25:55 UTC; it still signs in to the database with the API's login), one replica, `europe-west4`, no access log; a connect start without a minted token answers 403 (24 Dec); **Monzo connected** at 21:32 UTC (owner's account, confidential client, webhook registered); payments count from 21:29 UTC (16 Oct); **2-1 Hibs moved to a new payment link and pot on 25 Nov**: link id `unipaylink_0000BCfe…` and the new Pay URL set at 09:55 UTC by a guarded database write at the owner's request (audited as `league_updated`); its first payment (09:50 UTC) was matched automatically by the 09:59 read, which also learned the new pot; payments through the old link no longer count, and the owner is closing it (25 Nov); before that, all 20 link payments from members were read and matched through the five-minute read in the 24 Oct observation; retained logs also prove a webhook-matched payment, and a 9 Nov probe confirms selective `400 bad_request.app_version_outdated` refusals; the owner's own top-ups into the pot are matched since Batch 216 (the pot's `pot_…` name learned from Monzo's filings), and the first one waits in the queue once; Monzo was approved again at 00:07 UTC on 30 Dec, so the approval lapses about 30 Mar 2027 (30 Dec) |
| Web | `the-coupon-production.vercel.app` builds every push to `main`. Since 11:04 UTC on 31 Dec (Batches 301, 308 and 318, `3d6efb0`, bundle `index-BI0iVO9W.js`), a league that has not begun reads "This league hasn't started yet. Its first week shows here once the organiser sets it." on Home and on its own page, "Delete league" in Settings sends the typed name (it never had, so it was always refused), the Activity screen titles cash, balance, payment and fixture entries, and the August name notice is gone. Since 14:51 UTC on 30 Dec (Batches 307 and 321, `e5e7c64`, bundle `index-u5Ey2mzG.js`), Payments lists the top-ups booked to an admin, each with a Move to its member, and a site admin's row in Admin → Players has no "Reset PIN". Since 10:25 UTC on 30 Dec (Batch 303, `63fb0fc`, bundle `index-CL1Aq0QZ.js`), sign-in, the unlock screen and deleting an account carry a small link, "My PIN is longer than 4 digits", and the site admin's account is asked for a longer PIN before anything else opens. Since 17:31 UTC on 29 Dec (Batch 320, `c689c0b`, bundle `index-DrUXdbiN.js`), a member who has blocked notifications in the installed iPhone app reads "Go to iPhone Settings → Notifications → Coupon and turn on Allow Notifications." in Settings; a browser tab and other browsers read what they did. The live Settings chunk carries the line (29 Dec). Since 13:17 UTC on 29 Dec (Batch 316, `01efc7c`, bundle `index-ODsAtIGU.js`): an old-format round's card says "per round" or "No entry fee for this round." and its link "Open this round"; the "Swap a pick" sheet shows prices to 2 decimals; a two-game Home card's chip speaks only of its own week ("Pick submitted", then "Round in progress", where it read "Fantasy open" from Saturday noon) and changes at each lock by itself; for league admins, the Activity screen reads settings changes as "{Setting}: {old} → {new}" and titles the two-game switches, where it printed "[object Object]"; for the site admin, the sentence above "Correct a settled result" says members are told if the result was already final. The new words are in the live chunks (29 Dec). Since 06:32 UTC on 29 Dec (Batch 315, `a3214f0`, deployment `the-coupon-production-kpt8kx1tm`, bundle `index-aEWjTTAW.js`), for admins only: after a correction in a two-game league Admin → Results says how many picks were re-scored, of which kind ("3 picks re-scored: 1 Group, 2 Fantasy. Members are told if the result was already final."), where it read "Nothing changed"; and a league's Activity screen titles a correction "Result corrected", with its match, score or "not played", picks and reason, where it read "Settings changed" over "[object Object]". The live Admin Results and Activity chunks carry the new words (29 Dec). Since 02:00 UTC on 29 Dec (Batch 314, `f6879a1`, deployment `the-coupon-production-9aqyq29nu`, bundle `index-5GyMzoPa.js`) a two-game member with every open pick in, before any lock that week, reads "All open picks are in. You can change them until the lock." on Home, over "Fantasy locks Sat 12:00 · Saturday Group locks at 14:30" (only the open games are named), where the card read "Results so far · 0 pts" or counted down to the Group's opening; and on a week that is not past and does not list one of its games yet, such as next week's on a Saturday afternoon, that game's button in the week bar says "Not open yet" and leads nowhere. The live Home, week bar, Fantasy and Group chunks equal the batch's build (29 Dec). Since 23:38 UTC on 28 Dec (Batch 298, `606bf53`, deployment `the-coupon-production-jpgon4e5h`, bundle `index-BvzmEWwM.js`) About says "Pay what you owe, including any earlier weeks, before you pick in either" and has a Prize section; after the lock the Group card reads "Didn't pick: …", over a plain footer; the pay strip says "Credit after your fees"; old rounds read "Round"; the Fantasy price buttons' accessible names match the price shown; and a saved-pick notice leaves after 3 seconds without redrawing the Fantasy screen. The live JavaScript carries the new words and not "Legacy round" (28 Dec). Since 21:39 UTC on 28 Dec (Batch 299, `22c1a6c`, deployment `the-coupon-production-78hq8d2p1`, bundle `index-CXDtibeP.js`) a two-game member whose Group pick is not due and whose Fantasy is short of six reads "Fantasy open" on Home, in a neutral chip and over "{league} Fantasy locks in …", rather than "Pick required"; the week card counts down only to a game the member has not finished; and the week bar says "Opens Sat 03:00", not "Pick needed", for a listed game that is not open. The live Home and week bar chunks equal the batch's build (28 Dec). Since 16:50 UTC on 24 Dec (Batch 293, `e138062`) an unpaid member's pay strip says "Payments may take longer to show; the organiser has been told." while the league's Monzo link is failing, and Admin → Payments tells the owner to record cash only for money nobody paid through the link, with a "Connect Monzo" button; the live bundle carries both (24 Dec). Since 22:09 UTC on 23 Dec (Batch 284, `a23d301`, deployment `the-coupon-production-q9odisxqe`, bundle `index-B0FVvRxW.js`) the Fantasy week shows the reserve from the first week whose read says `reserve_available` (Sat 9 Jan, opening Sat 2 Jan 12:00): a 7th tile marked Reserve, "Make reserve" / "Make starter" before the lock, "Came in for …" / "Not needed" / "Waiting" after it in the week, the member list and weekly history, "n of 6 + reserve", Copy for chat with the reserve last, and the reserve's four rules on About; nothing shows in the 26 Dec and 2 Jan weeks. The live Fantasy, About and member-weeks chunks equal the batch's build (23 Dec). Since 12:37 UTC on 23 Dec (Batch 275, `a8942bb`, deployment `the-coupon-production-hyxkyaku9`, bundle `index-DRIGWP8K.js`) Football → Results shows one Monday-to-Sunday week, named by its Saturday: Monday to Friday it opens on last weekend's week, Saturday and Sunday on this weekend's, and an empty week falls back to the newest with results; ‹ › and the chips step through the season's weeks with results, and `?week=<Saturday>` names the week in the address. The live Football chunk equals the batch's build (23 Dec). From 16:25 UTC on 22 Dec (Batch 280, `395e9ff`, deployment `the-coupon-production-ph3qmpq6e`, bundle `index-BM2Fw9DG.js`) Settings → About & scoring rules describes the game each member plays: a two-game member reads the Group pick, the Fantasy picks and the 90-minute rule, a member on the old format keeps the one-pick rules with the 90-minute line, and a member of both sees both; the sign-in, register, join and first-open screens say "Two games. One coupon. Every Saturday."; Admin → Results asks for the score after 90 minutes. The live About and Admin Results chunks equal the batch's build. Since 15:09 UTC on 20 Dec (Batch 277) the Tables screen credits each Wikipedia table under it and shows the Lowland League as East and West (bundle `index-b0579W2L.js`; its Football chunk equals the batch's build). Batch 272 went live at 18:43 UTC on 17 Dec from `2e60c52` (deployment `the-coupon-production-2y1fk82io`, bundle `index-D759oEDC.js`). Member names in standings, Group, Fantasy and Home's Last result open their league's weekly history. The production alias served `MemberWeeksPage-Cr8KRwPz.js` and its deep link (17 Dec). Since 23:55 UTC on 14 Dec (Batch 267), a star on each fixture row of both game screens keeps a shortlist on that phone, shown with "Shortlist · N" and forgotten when the week locks or at sign-out. Since 21:22 UTC on 11 Dec (Batch 264) Football → Tables starts with every table folded, and a tap opens only that one; a `?competition=` link, such as the way back from a club's season, still opens the division it names; the live Football chunk equals the batch's build (11 Dec). Since 20:19 UTC on 11 Dec (Batch 263), in the app installed on an iPhone or iPad, the top bar sits 32px lower, clear of the blur iOS draws below the status bar (phone layout only). Since 19:41 UTC on 11 Dec (Batch 262) a tap anywhere on a two-game Home row opens that week's game, and each Last result line opens its game. Since 14:37 UTC on 28 Nov (Batch 259) every competition on both game screens starts folded unless the week has only one, and its header, its jump chip or Group's Change opens it. Since 01:04 UTC on 27 Nov the four European leagues sit after the eight named British divisions (Batch 256). On 26 Nov: a moved Fantasy price is confirmed on the row that was tapped ("Price moved: Home is now 3.25", Pick or Cancel; Batch 251, 11:51 UTC), the moved price at 2 dp (Batch 250, 10:59 UTC) and, from Batch 249 (09:49 UTC), plain words on both game screens ("2 of 4 picked", "Waiting on …", "Your pick", "Copy for chat", "Waiting for results") and each Fantasy pick's price at 2 dp. On 25 Nov: Fantasy's picks as one card of six tiles with a slim bar, and Group's status card leading with the member's pick before one coupon card (Batch 246, 23:46 UTC); both games' fixtures as compact rows under sticky competition headers with jump chips (Batch 245, 22:12 UTC; it opened every competition, folded again since Batch 259), the game screens' week bar above the Group | Fantasy switch (Batch 244, 20:05 UTC), Home showing one football week per league, with a countdown, both games as rows, the week's £1 once and one button (Batch 243, 18:34 UTC), labels in the app font, colours that render on won and lost results and the bell in the top bar (Batch 242, 15:25 UTC), a paid week's payment strip on one line (Batch 247, 14:33 UTC) and badges that no longer fade (Batch 248, 14:06 UTC). Both games' fixtures show club form, position and competition names (Batch 235). The API has served the two-game screens to 2-1 Hibs since its activation at 17:08 UTC on 23 Nov. |
| Database | Supabase `pugujiiojitstkilphrz`, London, owned by `postgres`; RLS forced on 43 of 43 tables (31 Dec), no public-role table or schema grants; the two-game tables hold 2-1 Hibs' rollout, its four games and 12 dues since 17:08 UTC (23 Nov) |
| League data | 2 live leagues (31 Dec); 13 active accounts, 7 active push subscriptions (2026-09-24) |
| Odds | `odds-api.io` priced by **Betfair Sportsbook** since 10:36 UTC on 31 Oct (ADR 0002's 31 Oct amendment). Bet365 has been paid-only since 26 Oct, 19:00 UTC, and a free key gets a 403. Free key: 100 requests/hour and 500/day for the whole deployment. On the 31 Oct card it priced 78 of 85 fixtures, none in the Highland League (31 Oct). The owner chose to keep it rather than pay £49/mo for Bet365 (31 Oct). The 07:05 warm pass asks the provider nothing: the 50-request pick reserve withholds it because 06:05 discovery's requests are still inside the rolling hour, so it only reports prices left in memory (22 and 23 Nov) |
| Football data | **On** since 15:42 UTC on 20 Dec (ADR 0010, the owner's go at 15:07:46 UTC): `FOOTBALL_DATA_PROVIDER=oddsapi` and `FOOTBALL_TABLES_PROVIDER=wikipedia`. Once a day at 06:30 London the cards' last five come from odds-api.io's past results (about 30 of the day's 450 requests, in their own allowance, none on Saturdays from 10:00 to 15:00), then 18 league tables from Wikipedia in one request, taken only when they agree with our results. Tables screen: 18 tables, all read on 20 Dec and credited. FotMob and API-Football were removed on 31 Dec (Batch 309). Admins get one push when an outage starts, one when it ends, and one when a table on the cards goes 3 days without being renewed. Still off: live scores and the fixture check before lock (fallback: the stuck-result alert and Admin → Results). To switch it all off, set both to `none` and redeploy (about 2 minutes). Before that: FotMob until 9 Dec (401 since 3 Dec), nothing from 9 to 20 Dec |
| Scheduler | on (`SCHEDULER_ENABLED=true`); every run writes a `job_runs` row, and `/api/v1/health/scheduler` answered 200 with nothing overdue (28 Dec); no uptime monitor points at it yet |
| Avatars | built and off (`AVATAR_STORAGE=none`) |
| Backups | weekly off-site `pg_dump` to Backblaze B2 (EU), Mondays 04:00 London (Batch 95, switched on 21 Nov); newest weekly run 28 Dec 04:00 UTC, 2,398,731 bytes; first weekly run 23 Nov 04:00 UTC, 912,932 bytes; by hand before the flag 23 Nov 13:51 UTC, `production/the-coupon-20261123T135112Z.dump`, 912,317 bytes, 17,964 rows, restore-checked at 17:07 UTC from the owner's download: 42 of 42 tables and every row count identical, the `2115540` API ready on the copy (23 Nov). Runbook: `docs/runbooks/backup-restore.md` |
| Two-game format | `TWO_GAMES_ENABLED=true` on both services since 14:04 (API) and 14:07 (payments) UTC on 23 Nov. **2-1 Hibs is activated** from Sat 28 Nov (17:08:50 UTC, 23 Nov; rounds 17 and 18 retired untouched): its 28 Nov fantasy card (125 fixtures) is open and locks Sat 12:00, its group card (95 fixtures) opens Sat 03:00 and locks 14:30, and 12 members owe £1 for 28 Nov. At 00:31 UTC on 24 Nov the fantasy card showed a price on 44 of 125 fixtures: Premier League 7 of 9, Championship 9 of 11, League One 10 of 11, League Two 12 of 12, Scottish Premiership 6 of 6. None of the Scottish Cup (19), National League tiers (35), Lowland (9), Welsh (10) or Highland (3) fixtures shows one; of the 81 unpriced, Betfair Sportsbook returned 72 as unavailable and 9 were still to be asked. The 5 Dec cards are complete (group 93, fantasy 130, 16 priced). No picks or payments yet. Yer Leagues A Joke stays legacy; its round 3 settled under the flag at 21:00:35 UTC on 23 Nov, with no picks (24 Nov) |

`scripts/check-deploy-drift.sh` is the authority on what the API is running, never
`git log`: shipments have gone unrecorded before.

## Shipment state

- **Batches 301, 306, 308, 309, 318 and 211 are live** (31 Dec, `3d6efb0`, API and web; shipped together with migrations
  `035` and `036`, API by 11:24:48 UTC and payments by 11:26:08 UTC): a record of every money and admin action; a league
  with a fee or payments can't be deleted; the old single-pick game's jobs are stopped; a new league waits for its
  first two-game week; FotMob, API-Football and the August name notice are gone; access rules for a payments login and
  a read-only login, which the owner has still to create. No image rollback past `036`.
- **Batch 322 is live** (31 Dec, `031642d`, API-only; shipped on its own, API by 00:32:00 UTC and payments by
  00:33:44 UTC): payments up to 25 Nov cannot be moved, because some were put right by hand. No migration.
- **Batches 300, 307 and 321 are live** (30 Dec, `e5e7c64`, API and web; shipped together, API by 15:10:35 UTC and
  payments by 15:11:56 UTC): old-link payments wait to be matched, a declined payment is taken back off once, a top-up
  moves to its member in one step, and a site admin's PIN is not reset from the player list. No migration.
- **Batch 303 is live** (30 Dec, `63fb0fc`, API and web; shipped on its own, API by 10:42:20 UTC and payments by
  10:43:40 UTC): the site admin's account has a PIN of 6 to 12 digits; everybody else keeps exactly four. No
  migration. A forgotten one: `docs/runbooks/site-admin-pin.md`.
- **Batch 320 is live on the web** (29 Dec, `c689c0b`, web-only; no `/ship-prod` owed): the installed iPhone
  app, with notifications blocked, names its own switch under iPhone Settings instead of Safari's.
- **Batch 317 is on `main`** (29 Dec, `c0bf988`; no `/ship-prod` owed, and members see no change): the guard
  counts a story's `await expect(` as a check and protects the web's lint config, and the gate lints and
  type-checks the browser stories. It judges batches from the next one on.
- **Batch 316 is live on the web** (29 Dec, `01efc7c`, web-only; no `/ship-prod` owed): five wrong lines, listed
  on the Web line above. The iPhone hint did not ship with it: Batch 320 shipped it later that day.
- **Batch 315 is live on the web** (29 Dec, `a3214f0`, web-only; no `/ship-prod` owed): admins are told what a
  result correction changed, on Admin → Results and in the league's log. Members see no change. Settings
  changes in that log read "[object Object]" until Batch 316 (29 Dec).
- **Batch 314 is live on the web** (29 Dec, `f6879a1`, web-only; no `/ship-prod` owed): Home says the open
  picks are in and when each game locks, and the week bar no longer shows this week's Group on next week's
  screens. Members on the old single-pick format see no change.
- **Batch 298 is live on the web** (28 Dec, `606bf53`, web-only; no `/ship-prod` owed; closed out 29 Dec): the
  copy pass on About, the Group screen and the money words, and saved-pick notices that leave after 3 seconds.
  The iPhone hint's new wording did not ship with it: Batch 320 shipped it on 29 Dec.
- **Batch 299 is live on the web** (28 Dec, `22c1a6c`, web-only; no `/ship-prod` owed): Home says "Fantasy
  open" when only Fantasy is short, counts down to the unfinished game, and members on the old single-pick
  format see no change. Next week's Group screen read "Pick needed" in its week bar until Batch 314 (29 Dec).
- **Batch 312 is live** (28 Dec, `3d2424a`, API-only; shipped on its own as `169cc9f`, API by 21:05:38 UTC and
  payments by 21:07:09 UTC): a correction that brings a Fantasy reserve in, or sends it back out, lists that
  reserve with its old and new points in the admin's answer and the league's audit row. Points and notices are
  unchanged. No migration.
- **Batch 297 is live** (28 Dec, `ee32322`, API and web; shipped on its own as `02bea40`, API by 15:30:26 UTC
  and payments by 15:31:58 UTC): cryptography, the library that seals the stored Monzo tokens, moves from
  48.0.1 to 50.0.2. The link stayed connected, and the first read after the release was at 15:36:54 UTC. A made-up
  token sealed under either version opens under the other, so a rollback to `3bbc4b2` can still read them. No
  migration. The web half carries the router, bundler and `zod` bumps, with no change to what members see.
- **Batch 305 is live** (28 Dec, `07a415b`, API-only; shipped as `3bbc4b2` with 302, 304 and 305 together, API by 10:14:18 UTC and payments by 10:15:54 UTC): for
  the current season, Football → Tables lists only competitions with a fixture on a card in the last 30 days or
  still to come, so the eight that left every card in October drop off. A past season still lists everything.
- **Batch 304 is live** (28 Dec, `ff7a6e1`, API-only; the same release as 305): a
  corrected result no longer reports or audits a change to a Fantasy reserve that was not needed, and entering
  the same correction twice changes nothing.
- **Batch 302 is live** (28 Dec, `5e53d28`, API-only; the same release as 305, on the owner's "yes lets do
  them" of 27 Dec; drift in sync, RLS 43 of 43, 0 public grants, settled picks and final games unchanged): creating a league, registering through an invite and
  saving a single-game pick answer as saved when the step after the save fails. They used to answer 500.
- **Batch 296 is live** (27 Dec, `04e5f54`, API-only; shipped as `a8ac340` with migration `034`, API by 18:13:55
  UTC and payments by 18:15:42 UTC, on the owner's "I want it as soon as the code is done"; drift in sync, RLS 43
  of 43, 0 public grants, settled picks and final games unchanged): one `job_runs` row per scheduled run; admin alarms for a silent
  job, 8 days without a backup and missing weekly dues; `/api/v1/health/scheduler` for an uptime monitor; a
  weekly GitHub check for an owed `/ship-prod`. No image rollback past `034`.
- **Batch 295 is live** (27 Dec, `9ca0f46`, API-only; shipped as `43ef734`, API by 17:33:54 UTC and payments by
  17:35:35 UTC, on the owner's "I want it as soon as the code is done"; drift in sync, RLS 42 of 42, 0 public
  grants, settled picks and final games unchanged): a cup tie with extra time and no 90-minute score settles nothing and pushes the
  admins once; at 09:45 London each day last week's settled legs are settled again from the stored results,
  and a disagreement pushes the admins once. No provider request.
- **Batch 310 is merged** (27 Dec, `2fe29a7`, docs only; nothing to ship): the release, rollback and
  verify commands name the Railway tool and Node 24.24.0 installed on the new Mac.
- **Batch 311 is merged and shipped** (27 Dec, `d7213d1`, test-only under `apps/api`; carried by 295's
  release): `test_pick_correction` deletes every row it commits, so its settled
  rounds no longer lock the Christmas football week and `main` is green again from 25 to 31 Dec.
- **Batch 294 is live** (24 Dec, `6e84624`, API and web; API 21:43:34 UTC and payments 21:45:22 UTC, on
  the owner's "Release tonight" at 21:10:19 UTC; both `/health` report `6e84624`, drift in sync, RLS 42 of 42,
  0 public grants, settled picks and final games unchanged). A leg on a match not played by the Monday 00:00
  that ends its week is made void (a reserve can come in) and the admins are pushed; a late result for a
  match played in time corrects it; Home and both games say when a result is 4 h late. Game reads carry
  `void_rule: true`, so About and the reserve tile now state the rule. First live deadline: Mon 28 Dec 00:00.
- **Batch 293 is live** (24 Dec, `e138062`, API and web; API 16:53:34 UTC and payments 16:55:17 UTC, on
  the owner's "Tonight"; both `/health` report `e138062`, drift in sync, RLS 42 of 42, 0 public grants,
  Monzo still connected). A Monzo connect starts only from a ten-minute link minted by a site admin;
  another Monzo account is refused in every link state.
- **Batch 292 is live** (24 Dec, `c9194f9`, API-only; API 14:03:38 UTC and payments 14:05:10 UTC, on the
  owner's "go with all 3"; both `/health` report `c9194f9`, drift in sync, RLS 42 of 42, 0 public grants). 8 of 9 flagged pins bumped (cryptography held for Batch 297),
  an early refusal for an unconfigured upload backend, and a new Advisories workflow (OSV, every push
  and Mondays, fails on a critical).
- **Batch 283 is live** (23 Dec, `206eabd`, API-only; shipped as `587ae33` with migration `033`; API
  20:38:27 UTC and payments 20:40:05 UTC, on the owner's "ship it when the gate's green"). A 7th Fantasy
  pick as the reserve, which scores in place of one void starter. `FANTASY_RESERVE_FROM=2027-01-09`: the
  first reserve week is Sat 9 Jan (opens Sat 2 Jan 12:00); the 26 Dec and 2 Jan weeks take none.
  Switch off: `FANTASY_RESERVE_FROM=none` and redeploy. No image rollback past `033`.
- **Batch 284 is live on the web** (23 Dec, `a23d301`, web-only, Vercel 22:09:39 UTC; no `/ship-prod`
  owed): members can save, swap and see the reserve from Sat 2 Jan 12:00, ahead of the deadline.
- **Batch 282's data fix is done** (23 Dec, 15:11:30 UTC, on the owner's go: "Yes, run it now"; no code,
  no `/ship-prod`). 262 FA Cup, FA Trophy and Welsh Cup matches from 2025/26 that FotMob had stored as season
  2026 now carry season 2025, so a club's 2026/27 cup page shows only this season's ties (0 from last season;
  524 before). No stored match now carries a season other than its kick-off date's. The saved rows and the
  undo are in `.local/release-282/` (owner-only); the production copy used for the rehearsal was deleted.
- **Batch 275 is live on the web** (23 Dec, `a8942bb`, web-only; deployed 12:37:22 UTC by the push, no
  API change). Football → Results steps through the season by week from Batch 274's week read, opening
  on the week the owner chose on 23 Dec (last weekend's Monday to Friday, this weekend's on Saturday and
  Sunday, London time).
- **Batch 274 is live** (22 Dec, `18fc003`, API-only; shipped as `959ec6f`, no migration; API
  23:21:30 UTC and payments 23:23:07 UTC, as the owner scheduled: "Yes, ship it", 22 Dec, about
  23:16 UTC). `GET /api/v1/football/results/week` serves one Monday-to-Sunday week, named by its
  Saturday, and the season's weeks with results; nothing calls it until Batch 275's Results tab.
  Read live at 23:25 UTC: 25 weeks from Sat 11 Jul to Sat 26 Dec, 186 results for Sat 19 Dec, and
  with nothing asked it opens on the 26 Dec week, which holds only Monday 21 Dec's 2 matches.
- **Batch 280 is live on the web** (22 Dec, `395e9ff`, web-only; deployed 16:25:58 UTC by the push,
  no API change). The rules screen, the sign-in lines and Admin → Results describe the two games
  and the 90-minute rule, in the wording the owner approved on 22 Dec ("Yes, build it").
- **Batch 281 is live and its joins are done** (22 Dec, `f687a7a`; shipped as `5b2e267`, no
  migration; API 12:19:43 UTC and payments 12:21:27 UTC, as the owner scheduled: "Yes, ship and
  join", 22 Dec, about 12:14 UTC). A club's new odds-api.io id joins a stored club of the same exact
  name in its country. At 12:23–12:24 UTC the 30 Lowland clubs stored twice and the 2 Cymru North
  pairs (Rhyl 1879, Bangor 1876) became one record each, matching the rehearsal row for row. The
  four open cards now show no Lowland club short a match (13 before), the 16 Jan Scottish Cup ties
  show position and form, and Rhyl 1879's last five ends on 14 Nov. The saved rows for an undo are
  in `.local/release-281/` (owner-only).
- **Batches 278 and 279 are live** (22 Dec, `0fb4144` and `7c8afaf`; shipped as `7979862`, no
  migration; API 10:00:22 UTC and payments 10:01:42 UTC, as the owner scheduled: "Yes, ship now",
  22 Dec 09:03:28 UTC). A cup tie settles on its score after 90 minutes, in both games and in legacy
  rounds; extra time and penalties never count. When the odds source lists a match twice, one
  listing is used. The one wrong fixture was put back at 10:02 UTC (Cove Rangers v East Kilbride,
  1 May 2027), and the cards now show Cove Rangers LWDLW and East Kilbride WDWWW. The 06:30 read on
  23 Dec is the first to run with the fix: it must leave that fixture on 1 May.
- **Batches 273 and 277 are live and switched on** (20 Dec, `82c0a73` and `00387da`; shipped as
  `3fc9c80`, no migration; API 15:39:41 UTC, payments 15:41:07 UTC, both sources on from 15:42
  UTC, as the owner scheduled: "I am good with all of this apart from removing the 27 points",
  15:07:46 UTC). The first read took 94 s and 52 requests: 1,284 results in 26 of 30
  competitions, and 18 of 18 tables taken with one score put right (Auchinleck Talbot 0-0 Albion
  Rovers; the page had 1-0). Three women's competitions arrive with no club ids, so they show
  nothing. On the 26 Dec cards all 98 Group fixtures show both clubs' position and form; all 139
  Fantasy fixtures show form and 124 show positions (the other 15 are Cymru North and South, which
  have no table).
- **The two faults found in that form on 20 Dec are fixed** (by checking every stored match): a
  match listed twice (Batch 279) and clubs stored twice (Batch 281), both 22 Dec.
- **Batch 276 is live** (19 Dec, `21b1e8f`, API-only; shipped as `ddf87d0`, no migration; API
  00:39 UTC and payments 00:41 UTC, as the owner scheduled: "Yes, ship tonight", 18 Dec,
  17:16:34 UTC). On both cards a club's position comes from
  its division's table, never a cup's (Forfar, Kelty Hearts and Spartans had shown Challenge Cup
  places), and a club whose division table was last read over 7 days ago shows no position or
  form. With football data off since 9 Dec, the four upcoming cards showed no club position or
  form at 00:42 UTC (19 Dec), and will not until a source reads tables again.
- **Batch 272 is live** (17 Dec, `2e60c52`, web-only). A member's weekly history shows this
  London football week first and earlier weeks newest first, including legacy rounds. Group
  picks are unpriced and unscored. The API reveals a member's own Fantasy picks and reveals
  other members' picks and totals from the Fantasy lock. Standings, Group, Fantasy and Home's
  Last result link names to weekly history, as does the profile's “How each week went”.
- **Batch 271 is live** (17 Dec, `a198aa6`, web-only). After Fantasy locks, the disclosure
  in Member weekly totals shows each member's picks in slot order, with the saved price at
  2 dp and the result. Since Batch 272 the name opens weekly history and the adjacent
  disclosure opens that week's picks. The owner confirmed the group had been told before 271.

- **Release 1 is live** (16 Dec, `7b564ac`, no migration; API 15:09 UTC and payments 15:11
  UTC, as the owner scheduled: "ship now", 16 Dec 14:37:55 UTC): Batches 241, 268, 269 and
  270 in one `/ship-prod`. Gate 12 of 12 on `main` at the first attempt; health, readiness,
  drift, smoke, CORS and the read-only RLS and grants check clean. The week's results read
  names Fantasy picks from the lock (visible on the Fantasy week since Batch 271), the member read answers, and the
  football data alert will push once per outage when a source is switched back on.
- **Batch 270 is live** (16 Dec, `6ab7f49`, API-only): from the Fantasy lock, the week's
  results read names each member's picks (fixture, selection, the price taken, result and
  points); Home and league history keep the totals only, as the owner chose (16 Dec). A new
  read, `GET /api/v1/leagues/{league_id}/players/{player_id}/weeks`, returns one member's
  picks in both games for every week of a season, newest first, under the same lock rule,
  for members and site admins. No migration. The owner approved the two changed assertions
  (16 Dec). Shipped in Release 1 (16 Dec). The Fantasy week shows picks from Batch 271
  (17 Dec). Batch 272 uses the member read on the web (17 Dec).
- **Batch 269 is live** (15 Dec, `f1347ee`, API-only): the football data alert pushes once
  per outage. The first refusal, or a card left unchecked before lock, opens an outage with
  one push to the site admins; nothing more is pushed while it lasts, and one "Football data
  is back" push closes it. The outage is kept in the audit log, so a redeploy neither pushes
  again nor forgets it; no migration. The owner approved the two changed assertions (15 Dec).
  Production stays on `FOOTBALL_DATA_PROVIDER=none`, so nothing pushes until a source is
  switched on. Shipped in Release 1 (16 Dec).
- **Batch 268 is live** (15 Dec, `ce72918`, test-only under `apps/api`; Vercel redeployed
  `main` at 16:34 UTC as `the-coupon-production-5t0v0xiq7` with the same bundle
  `index-Dnw74JaL.js`): the backend suite passes after the season turns on 1 Jul 2027. Twelve
  tests put their rounds in 2026/27, or just ahead of today, and read screens that cover only
  the season being played; they now date their rounds inside it, name 2026/27, or pin it. The
  owner approved the exact 49 lines (15 Dec). Shipped, behaviour-neutral, in Release 1
  (16 Dec).
- **Batch 241 is live** (15 Dec, `d541f7a`, test-only under `apps/api`; Vercel redeployed `main`
  at 12:53 UTC with the same bundle `index-Dnw74JaL.js`): the discovery-health and capacity tests
  pass in any order. The health test's expected value is the newest legacy round, which is what
  the read counts; the capacity test counts only its own quotes; the Fantasy tests switch off every
  league they create. The owner approved the exact 20 lines (15 Dec). Shipped,
  behaviour-neutral, in Release 1 (16 Dec).
- **Batch 267 is live** (14 Dec, `51aa1f6`, web-only; Vercel released it at 23:55 UTC, deployment
  `the-coupon-production-lrp7n2x8k`, bundle `index-Dnw74JaL.js`, and the live page chunks equal the
  gated build): a star on every fixture row of both game screens puts the fixture on a shortlist kept
  on that phone, per member, league, week and game; "Shortlist · N" shows only those rows, with live
  prices and "Picked by", and "Clear shortlist" empties it. A star reserves nothing; the list is
  forgotten when the week locks and at sign-out. Drift in sync; no API shipment added.
- **Batch 266 is live** (13 Dec, `ad30d14`, test-only under `apps/api`; shipped as `77f2168`, API
  00:53 UTC and payments 00:57 UTC on 14 Dec, as the owner scheduled: "Ship now", 13 Dec 23:27:01
  UTC): `test_home_last_result` deletes every row it commits, so its settled rounds no longer lock
  the Christmas football week and `main` stays green from 24 Dec to 6 Jan. The whole backend suite
  passed at a pretend 24 Dec, 1 Jan and 6 Jan (2,152 each). Behaviour-neutral: drift in sync for
  both services; smoke, CORS and the read-only RLS and grants check clean.
- **Batch 265 is merged** (13 Dec, `8894505`, test-only; Vercel redeployed `main` at 13:00 UTC,
  deployment `the-coupon-production-dkckggyim`, with the same bundle `index-BgsR73fq.js`): the
  seeded journey's Batch 178 inset check waits for the top bar and tab bar before measuring
  them, closing the header-null race that failed CI on 11 Dec. No test line removed.
  Drift in sync; no API shipment added.
- **Batch 264 is live** (11 Dec, `b9e5fdd`, web-only; Vercel released it at 21:22 UTC, deployment
  `the-coupon-production-bteieqtxf`, bundle `index-BgsR73fq.js`, and the live Football chunk equals the
  gated build): Football's tables all start folded instead of opening the Premier League.
  Its two test-line changes ran through the owner's exact-line approval (`5b5fe1d`, `1b52ebe`).
  Drift in sync; no API shipment added.
- **Batch 263 is live** (11 Dec, `e432b99`, web-only; Vercel released it at 20:19 UTC, deployment
  `the-coupon-production-iedf35qao`, bundle `index-CYGrpJs7.js`, and the live CSS equals the gated
  build): a Home Screen app on iOS or iPadOS is marked before React mounts, and its top safe area
  grows by 32px under 1024px, as MCU's measured fix did. **The owner confirmed on their iPhone that
  the blur is gone** (13 Dec, 15:02 UTC). Drift in sync; no API shipment added.
- **Batch 262 is live** (11 Dec, `4b59ae6`, web-only; Vercel released it at 19:41 UTC, deployment
  `the-coupon-production-3deqlxhg4`, bundle `index-l0KUgOcX.js`, and the live Home chunk equals the
  gated build): on a two-game league's Home card the whole of each game row opens that week's game,
  not only its name, and the Last result lines open theirs. Drift in sync; no API shipment added.
- **Batch 261 is live** (4 Dec, `ec7ca05`, API-only; API released 19:58 UTC and payments 21:12 UTC at
  `be5ab93`, as the owner scheduled: "Yes, before Saturday", 4 Dec 18:39:09 UTC): settlement's first
  result read waits 125 minutes after kick-off instead of 105, so the 3pm results should land at
  about 17:10 instead of 17:47. The payments upload failed once when this Mac's network dropped
  ("Network is down") after its commit stamp; it kept serving `2a41828`, identical for payments,
  until the retry at 21:10. Drift in sync; smoke and CORS clean. The read-only RLS and grants check
  could not run: this Mac's network intercepted SSH and database connections that evening, and
  the release changed no schema (it passed, 42 of 42, on 2 Dec).
- **Batches 253, 254 and 260 are live** (2 Dec, API-only; API and payments released 22:25–22:28 UTC
  at `2a41828`, as the owner scheduled: "Yes, all three", 1 Dec 19:16:27 UTC, by Thu 3 Dec 18:00
  UTC). 253 (`24c4eca`): Admin → Results lists a two-game week once a match that has kicked off has
  no result, and its Settle action scores or voids it; four hours after kick-off settlement asks
  hourly and site admins get one push a match. 254 (`99316ad`): settlement first asks for a result
  105 minutes after kick-off, so Saturday's 200 reads no longer run out; the 3pm results then come
  together at about 17:47 (Batch 261, proposed, would bring them to about 17:10). 260 (`03e325d`):
  the "entries open", "no entry yet" and "entries locked" notices show what their own reader has to
  pay, the deadline on the reader's own clock, and "1 pick"; read-only after the release, the live
  code gave every one of the 12 members the pick gate's own figure for the 5 Dec and 12 Dec weeks.
  The first upload (16:42 UTC) failed when this Mac lost its network ("No route to host") after the
  API had been stamped with the new commit; production kept serving `079aea3` until the retry at
  22:25. Drift in sync; boot logs, smoke, CORS, RLS (42 of 42) and grants clean.
- **Batch 259 is live on the web** (28 Nov, `5afeca3`, web-only, pushed 14:36 UTC after the
  14:30 Group lock, as the owner chose: "After the 14:30 lock (Recommended)"): every
  competition starts folded again on both game screens, as Batch 238 had them, unless the week
  has only one. Batch 245's sticky headers, counts and jump chips stay; a chip opens its
  competition, and Group's Change opens the one holding the member's pick. What a member opens
  survives the 30-second refresh, not a new visit. No API change; drift in sync before the push.
- **Batch 258 is live** (28 Nov, `89aa487`, API-only; API and payments released 05:51–05:55 UTC
  at `079aea3`, scheduled by the owner's standing instruction for the Saturday watch, 27 Nov
  22:59:48 UTC: "I am happy for the session to fix anything it finds rather than waiting for
  me"): a newer reply from odds-api.io sets the app's copy of its remaining calls, instead of the
  copy only ever falling until it refused every call for an hour. Before the release the copy
  was cleared by a guarded one-row write at 04:39:16 UTC (17 by the copy, 95 by the provider's
  next reply); the first call on the new image (05:55:36) set it to 95 where the old code gave
  90. Drift in sync; smoke, CORS and boot logs clean.
- **Batch 257 is live** (27 Nov, `f46a1d6`, API-only; API and payments released 11:33–11:37
  UTC at `3b8eb2c`, as the owner scheduled: "Yes, today"): a due census goes first, and the
  background odds lane spends its 120 daily calls evenly, one every 12 minutes, instead of making
  none from about 07:00 to 17:10 UTC every day. The worker asks the budget before claiming, so a
  closed lane restamps and records nothing, and a fixture Betfair has not priced is asked again
  in 3 h, 6 h or a day by distance to kick-off. The `TWO_GAME_NEGATIVE_RECHECK_SECONDS=21600`
  stopgap (set 09:29 UTC) was removed by the weekend-check session at 11:17, before the
  release. The lane is at its daily ceiling until about 17:11, when all six censuses run first.
- **Batch 256 is live on the web** (27 Nov, `424e418`, web-only, pushed 01:04 UTC): the four
  European leagues sit straight after the eight named British divisions (LaLiga, Serie A,
  Bundesliga, Ligue 1) on the Fantasy card and Football Stats, instead of below every lower
  British tier. Their headings are the API's names ("Spain - LaLiga"). No API change; drift in
  sync before the push.
- **Batch 255 is live** (27 Nov, `6cd8996`, API-only; API and payments released 00:31–00:35
  UTC at `d6826d9`, as the owner scheduled): Fantasy also plays LaLiga, Serie A, the Bundesliga
  and Ligue 1, for every two-game league, with no switch (owner, 26 Nov: "one rule and not have
  the switch … implement and enable this overnight"); Group and legacy rounds stay British.
  The weekend census keeps the four at no extra request. Live pre-flight on 26 Nov: 31 of their
  games in the 28 Nov Fantasy window, Betfair Sportsbook priced 10 of 10 sampled. Batch 256
  (their place in the card order) follows the shipment.
- **Batch 252 is live** (26 Nov, `a4728c3`, tests only; API and payments released
  17:37–17:42 UTC): a backend test pins that nobody sees another member's Fantasy picks
  before lock, and only totals and counts after it. Released straight after the push, as
  the owner chose, because the drift check counts any commit under `apps/api`; drift is in
  sync.
- **Batch 251 is live on the web** (26 Nov, `5647cff`, web-only, pushed 11:50 UTC): when a
  Fantasy save is refused because its price moved, the tapped row offers the new price ("Price
  moved: Home is now 3.25", Pick at 3.25, Cancel) in view, instead of only in the picks card
  (on a phone, the Review sheet or the foot of the page); until it is saved the row shows no
  tick or "Your pick". Found by the owner's first real picks; the owner chose it. No API
  change; drift in sync before the push.
- **Batch 250 is live on the web** (26 Nov, `8971554`, web-only, pushed 10:58 UTC): when a
  price moves during a Fantasy save, the slot says "The price changed to 3.25" and offers
  "Confirm odds 3.25 for slot 1", in the member's odds format, instead of 4 dp; the
  confirmation still sends the API's own price. The owner approved the five changed test
  lines (26 Nov). No API change; drift in sync before the push.
- **Batch 249 is live on the web** (26 Nov, `3e73a89`, web-only, pushed 09:49 UTC): plain
  words on both game screens. Group's status card says "N of M picked", "Waiting on …" and
  "Your pick: X", and the coupon's button "Copy for chat"; Fantasy's tiles show the price at
  2 dp in the member's odds format, without "Frozen odds", and "Waiting for results" with no
  points for a pick still to play; both games say "Waiting for results" for pending. The
  owner approved the 17 changed test lines (26 Nov). The badges and the price buttons'
  screen-reader names keep their words; the moved-price confirmation followed as Batch 250.
  No API change; drift in sync before the push.
- **Two-game mode passed an overnight test pass** (26 Nov, on `ce5deae`): all 30 two-game
  browser stories 4 runs in a row with no failures; a realistic league walked through a whole
  week (Wed, Sat morning and afternoon, results final, Monday) with no console or page errors
  and no 320px overflow; backend 2,106 and web 1,629 tests pass with the clock at Sat 28 Nov
  and Mon 30 Nov; production healthy (no server errors in 24 hours of API traffic). Report:
  `.local/overnight-2026-11-26/two-game-test-report.md`.
- **Batch 246 is live on the web** (25 Nov, `b243ac0`, web-only, pushed 23:45 UTC), the last
  batch of the redesign: Fantasy's picks are one "Your picks" card of six tiles (tap a held
  one to remove it, "+ Pick" goes to the fixtures) with a slim bar; Group's status card leads
  with the member's pick and Change, then a dot per member, and the coupon is one card with
  each leg's initials and the copy in its header. Plain words and 2 dp prices followed as
  Batch 249 (26 Nov). No API change; drift in sync before the push.
- **Batch 245 is live on the web** (25 Nov, `2f47e82`, web-only, pushed 22:12 UTC): each
  fixture on both games is a compact row (clubs with position and form, the kick-off between,
  Home, Draw and Away as three buttons), about 110px instead of about 400px; Group rows take
  the same shape, with both teams to score in a sheet (owner's choice). Competitions start
  open under sticky headers with jump chips; unpriced Fantasy fixtures fold into one row.
  The owner checked it on a phone (25 Nov). No API change; drift in sync before the push.
- **Batch 244 is live on the web** (25 Nov, `8454296`, web-only, pushed 20:04 UTC): both game
  screens open with a week bar, Home, ‹ week › and the archive, whose arrows step through the
  live weeks and the last five finished ones (a dot when next week's Fantasy is open), above
  the Group | Fantasy switch for that week; one status line, and the rules as one line with a
  "How it works" sheet. The Games tab opens this week until its results are final. The
  archive has no underlined links. The owner checked it on a phone (25 Nov). No API
  change; drift in sync before the push.
- **Batch 243 is live on the web** (25 Nov, `7ea6bfc`, web-only, pushed 18:33 UTC), the Home
  rebuild: each two-game league's card shows one football week, the earliest whose results
  are not final, with the soonest deadline as a countdown, Fantasy and Saturday Group as two
  rows, the week's £1 once as a chip and one button; next week's open Fantasy is one line until
  this week is final. The hero opens with the date and keeps the cross-league totals as one
  slim row; combined prices carry thousands separators. The owner checked it
  on a phone (25 Nov). No API change; drift in sync before the push.
- **Batch 242 is live on the web** (25 Nov, `3a78a50`, web-only, pushed 15:24 UTC), the first
  batch of the Home and Games redesign: one label style in the app font instead of spaced-out
  monospace capitals (60 labels), 21 dead `text-*-ink` colour names fixed (won and lost labels
  were uncoloured), the bell beside the avatar on every screen, the light/dark switch only in
  Settings, and price tiles that neither cut off their points line nor fade. No API change;
  drift in sync before the push.
- **Batch 247 is live on the web** (25 Nov, `b348150`, web-only, pushed 14:32 UTC): a paid
  week's payment strip is one line (a tick, "Paid through this week", and the status check
  and Details as icon buttons); owed, its text stacks above the buttons on a phone. Every paid
  member had seen it squeezed to a word a line at the top of both game screens since Batch 238.
  No API change; drift in sync before the push.
- **Batch 248 is live on the web** (25 Nov, `f59fd41`, web-only, pushed 14:05 UTC): the `Badge`
  base class no longer transitions colour. Muted competition chips (on every group fixture card
  since Batch 235) faded text and background together and crossed mid-fade, so the group
  story's light-theme axe scan failed 1 run in 5 on `main`; it then passed 10 repeats in a row.
  No API change; drift in sync before the push.
- **Batch 240 is shipped and verified** (24 Nov, `7205e84`, no migration; API `07b1640b`
  23:36 UTC, payments `733c3ae4` 23:38 UTC). Each minute's dues pass reads one snapshot without
  the league lock and takes the lock only when a member needs a membership interval or a due; the
  money rules are unchanged. The first passes took 0.23–0.34 s (were 3.9 s, up to 4.9 s), with no
  error. Still to observe: Monday 30 Nov's catch-up writing the 5 Dec dues.
- **Batch 239 is live on the web** (24 Nov, `6bac303`, web-only, pushed 21:41 UTC): the old home
  page is back for every member. The hero shows the season's points, picks won and win rate from
  the season table and the next thing that needs them, two-game entries included; each league
  has its old card again, and a two-game league's card holds that week's entries, its last
  result and run, and the Standings line. No API change; drift in sync before the push.
- **Batch 235 is live on the web** (24 Nov, `38d3f7f`, web-only, pushed 21:10 UTC): both games'
  fixture cards show club form, table position and the competition's own name (the group still
  unpriced); tapping your own pick again removes it through Batch 234's `DELETE`s; the Fill and
  Replace slot buttons are gone (a tap fills the fixture's slot or the first free one, each slot
  offers Remove, a full slip keeps Swap a pick); the group status card names who is still to
  pick. No API change; drift in sync before the push.
- **Batch 234 is shipped and verified** (24 Nov, `85fa1ae`, no migration; API `45ae5d94`
  17:13 UTC, payments `b994b98f` 17:15 UTC): competition names and club position and form on
  both games' fixtures, removing a fantasy slot or a group pick (`DELETE`, replayable, refused
  after the lock, while suspended and for others), and the group view naming who is still to
  pick. 17:13–19:22 UTC: settlement 1.2 s, dues 3.9 s, discovery 12 s a pass, no QueuePool error.
- **Batch 238 is live on the web** (24 Nov, `b1c089b`, web-only): a payment strip heads both
  game screens (Pay £1, one fee for both games, details folded), every competition starts
  folded unless the week has one, the group's status card and coupon come first on phones, the
  fantasy screen drops its recent weeks and refresh button, and the season table's money card
  folds. No API change; drift in sync before the push.
- **Batch 237 is shipped and verified** (24 Nov, `65cc0c9` with the IaC fix, no migration;
  API `77d0cf36` 15:09 UTC, payments `a07f7352` 15:11 UTC). Game reads take no league lock;
  discovery's setup holds none; the first passes took discovery 2.2–2.7 s, settlement 1.2–1.6 s
  and weekly dues 3.8–4.3 s (were 80–89 s, 80–89 s and the 10 s pool timeout), with no QueuePool
  error. The first preflight stopped on an IaC plan that would have deleted `TWO_GAMES_ENABLED`;
  `65cc0c9` preserves it. Still to observe: read times under member traffic and the first real
  fantasy PUT.
- **Batch 236 is live on the web** (23 Nov, `61a9700`, web-only, pushed 23:32 UTC): a group refresh
  that fails on the connection keeps the last view with a notice instead of "Group game
  unavailable"; a failed first load or a server refusal still shows that screen. No API change;
  drift in sync before the push.
- **Batch 233 is live on the web** (23 Nov, `5198ab5`, web-only, pushed 22:22 UTC): the Saturday
  group on the old coupon layout — status card, folded competitions, a game another member holds
  greyed as "Picked by <name>", the member's own as "Your game", and the coupon's legs, fold and
  Copy text. Same-time fixtures on both screens now run by home club. No API change; drift in
  sync before the push; revert is one push of `main`.
- **Batch 232 is live on the web** (23 Nov, `05cf820`, web-only, pushed 19:14 UTC): the fantasy
  week on the old coupon layout, each tapped price saved straight into the slip (the held
  fixture's slot, else the first free one; a seventh price asks which pick to swap), a Group |
  Fantasy switch on both game screens, and the Games tab opening the game that needs the
  member. No API change; drift in sync before the push. 2-1 Hibs' 28 Nov fantasy is open, so
  members meet it this week; revert is one push of `main`.
- **2-1 Hibs is on two games a week from Sat 28 Nov** (23 Nov, 17:08:50 UTC, owner's go 2:
  "Yes, after restore"). The 13:51 backup was restore-checked first (17:07, every table
  identical). A fresh preview matched the approved one; the apply retired rounds 17 and 18
  (untouched) and restarted nothing. Within a minute: four games, calendar `ready`, 12 dues of
  £1, the fantasy game open with the app's 12 notices; both 28 Nov cards complete at 17:17.
  The discovery-silence alarm fired once (admin push 17:09:45) until the first card filled.
  Recovery is forward-only or the 13:51 backup; the emergency stop is `suspend`, never the
  flag (`docs/runbooks/two-game-activation.md`).
- **`TWO_GAMES_ENABLED` is on for both services with no rollout row** (23 Nov, owner's go 1,
  moved to 14:03 UTC by the owner). A fresh backup came first (13:51 UTC, 912,317 bytes,
  counts identical before and after). API redeploy `fd64e4a4` succeeded 14:04:40, payments
  `d2faa3eb` 14:07:48, both `2115540` / `032`; drift in sync; the read-only audit matches 13:30
  exactly. The lossless 032 undo ends with the first row in a two-game table (the next
  odds-api.io request or membership change); recovery after that is a forward fix or the
  13:51 backup. Not an emergency stop: see `docs/runbooks/two-game-activation.md`.
- **The erasure-test fix is shipped and verified** (23 Nov, `2115540`, no migration,
  behaviour-neutral). It pins one weekly-fees test's clock, which had turned `main` red from
  00:47 to 12:40 UTC when the real date crossed Monday's fee week. The IaC apply and both
  uploads ran 13:19–13:26 UTC: API `add870dc`, payments `92a2821c`, both `2115540` / `032`;
  drift is in sync and the audit (run through the pooler, `railway ssh` refused) matches.
  Image rollback: API `95dad76c`, payments `07fdefcc` (both `eaf8ca7`). The lossless 032 undo
  still holds until `TWO_GAMES_ENABLED` goes on.
- **Batch 231 is shipped and verified with the format off** (23 Nov, `eaf8ca7`, no
  migration). The owner moved it from Tue 24 Nov to the night of 22–23 Nov. The IaC apply
  (the four reporting-only changes) and both uploads ran 00:20–00:27 UTC: API `bcf945c9`,
  payments `3d3fcc6e`, both `eaf8ca7` / `032`; drift is in sync and the read-only audit
  matches 22 Nov (RLS 42 of 42, no public-role grants, 37 rounds all `legacy`, the 15 new
  tables empty). Image rollback: API `fe1a286e`, payments `6b56c9ee` (both `874d89c`). The
  lossless 032 undo still holds until `TWO_GAMES_ENABLED` goes on.
- **Batches 219–228 are shipped and verified with the format off** (22 Nov, `874d89c`,
  migration `032`). API and payments went first (10:17 and 10:19 UTC), the web at 11:04 UTC;
  both services report `874d89c` / `032`, drift is in sync, and the read-only audit found RLS
  forced on 42 of 42 tables with no public-role grants, every round `legacy` and the 15 new
  tables empty. Until a league is activated, `docs/runbooks/migration-032-undo.sql` returns
  the database to `031` without losing legacy writes; afterwards recovery is forward-only
  (`docs/runbooks/migration-032-recovery.md`). Recovery point: the 22 Nov 10:03 UTC backup.
- **Batch 215 is shipped and verified** (9 Nov, `c18e81e`, no migration). Both services
  report `c18e81e` / `031`, readiness is `db: ok`, drift is in sync, and the catalogue audit
  found RLS forced on all 27 tables with no public-role table or schema grants. The exact
  listed transaction is recovered after `400 bad_request.app_version_outdated`; the
  five-minute read and matching are unchanged. The complete local gate and both exact-SHA
  CI runs passed (1,650 backend, 1,418 frontend, journey 1, zero skips). Both services
  restarted twice, clear of locks and settlement sweeps. Natural-payment acceptance
  remains open; no webhook was deliberately deregistered or re-registered.
- **Batch 205 is shipped and verified** (13 Oct, `9731776`). API health and database
  readiness report `028`, drift is in sync, and the read-only audit found RLS forced on all
  24 tables with no `anon`, `authenticated` or `PUBLIC` table or schema grants. The web alias
  is Ready on the same SHA. Pay to pick is inert until a site admin sets a league's fee.
- **Batch 217 is shipped and verified** (7 Nov, `0d00825`, no migration). Both services report
  `0d00825` / `031`, drift is in sync, and the read-only audit found RLS forced on 27 of 27
  tables with no public-role grants. A refused odds key or bookmaker now carries the
  provider's reason, holds the odds cache off for 15 minutes and tells the site admins.
  Shipped at 19:03 UTC, after the 7 Nov lock and clear of the settlement sweeps.
- **Batch 218 is live on the web** (7 Nov, `2fa77bd`, web-only). "Take <new price>" now sends
  that price, a moved price re-reads the round, and the member's own hourly pick limit is named
  instead of "API error 429". It went out at 17:27 UTC, after the 7 Nov lock: two members lost
  up to an hour of picking to the dead button that morning (06:58 and 11:53 UTC).
- **Batch 206 is live on the web** (13 Oct, `32a8aef`, web-only, exact-SHA CI green): the pay
  panel, the season pot, the site-admin fee fields and the Payments screen. No league has a
  fee, so no member sees any of it yet.
- **Batch 209 is shipped and verified** (14 Oct, `335e986`, no migration). Every member of a
  league with a fee gets the payment link with no 18+ step, and pick cards grey out while a
  member owes. Health reports `335e986` / `028`, drift is in sync, and the read-only audit found
  RLS forced on 24 of 24 tables with no `anon`, `authenticated` or `PUBLIC` grants. Vercel serves
  the same SHA. Still inert until a site admin sets a league's fee.
- **Batches 207 and 208 are shipped and verified** (16 Oct, `5dd1fbe`, migration `029`). Both
  services report `5dd1fbe` / `029`, drift is in sync for both, and the read-only audit found
  RLS forced on 25 of 25 tables with no `anon`, `authenticated` or `PUBLIC` grants.
  **Monzo is connected** (16 Oct): the owner created a new confidential client, sealed its id and
  secret, connected at 21:29 UTC and approved in the app; the service marked itself connected and
  registered its webhook at 21:32 UTC with no error. Payments count from 21:29 UTC. Nothing is
  read until a league has a `monzo_link_id`, which a site admin now sets in League settings
  (Batch 210). The connect's one-time OAuth code appeared in the payments access log once; it was
  spent, and since `bca0aaa` (shipped 17 Oct) the service writes no access log.
- **Batch 203 shipped unrecorded on 11 Oct** (Railway `de1b8aa8`, `5882b0f`), found from
  Railway's deployment list on 13 Oct and now in the L4 record.
- **Batch 216 is shipped and verified** (25 Oct, `b7a4d72`, no migration). Both services report
  `b7a4d72` / `031` and drift is in sync. The first read learned the pot's `pot_…` name from a
  link payment's filing and wrote nothing; the owner's two earlier moves fell before it.
- **The bookmaker switch is live** (31 Oct, API `205b3765`, no code change, no migration).
  Every pick in the 31 Oct round was refused until `ODDS_API_BOOKMAKER` moved from `Bet365`
  to `Betfair Sportsbook`. Health reports `b7a4d72` / `031` and drift is in sync. A refused
  fixture's live odds call now returns Betfair Sportsbook prices, and a member's pick then
  saved (`201`). The restart emptied the app's odds budget counter, so a `429` at 11:05
  refused picks again until about 11:10, and they have saved since. The payments service was
  not touched. Record: L4, 2026-10-31.
- **The 24 Oct round is settled by hand** (31 Oct, 17:33 UTC, no code change). The owner
  approved voiding the abandoned Cumbernauld Colts v Banks O'Dee tie, so its one pick scores
  nothing; the round's other 10 picks had already settled, and all 12 members were told. It
  ran the admin settle endpoint's own code from the owner's Mac, because Railway SSH was
  dropping connections; the audit row names the owner. Record: L4, 2026-10-31.
- **Batch 214 is shipped and verified** (25 Oct, `06d6070`, migration `031`). Both services
  report `06d6070` / `031`, drift is in sync, and the catalogue audit found RLS forced on 27 of 27
  tables with no public-role grants. The payments service learned 2-1 Hibs' pot from its link
  payments, but Monzo names that pot by a different id in pot deposits, so the owner's top-ups
  are still not matched (Batch 216). Migration `031` requires forward recovery:
  `docs/runbooks/migration-031-recovery.md`.
- **Batch 213 is shipped and verified** (18 Oct, `0a7457b`, migration `030`). Both services
  report `0a7457b` / `030`, drift is in sync, and the catalogue audit found RLS forced on 26 of 26
  tables with no public-role grants. The `payment_notices` job runs every ten minutes; its first
  run sent nothing. Migration `030` requires forward recovery:
  `docs/runbooks/migration-030-recovery.md`.
- **Migration `029` requires forward recovery.** It is additive, but the older images'
  boot checks cannot start against revision `029`. Use
  `docs/runbooks/migration-029-recovery.md` for forward repair. Production has no backup
  restore point, so do not describe a downgrade as a data-preserving rollback.

## Waiting on the owner

These are not batches; nothing here will happen unless the owner does it or authorises it.

- **The season-calendar backfill**, unblocked since Batch 188 shipped on 2026-10-04.
  Production's `season_calendars` table is empty
  (2026-09-24). `python -m src.backfill_season_calendar --dry-run`, review every move,
  then a separately authorised `--apply`; see `docs/backfills/2026-season-calendar.md`.
- **The local agent configuration** (review finding PIPE-01, by hand, not a batch).
  `.claude/settings.local.json` still enables the Supabase MCP server — bound to a
  different product — with its write-capable query tool allowed, a blanket shell allow,
  and delete rules for other repositories (checked 2026-09-24).
- **Avatars stay off** until the owner follows `docs/runbooks/avatar-storage.md`. They
  would share the Supabase project whose egress quota was exceeded.
- **Stop recording the owner's own £1 by hand** (2026-10-25). Since Batch 216 a move from the
  owner's account into the pot is read; the first one waits in "Waiting to be matched" once,
  and assigning it to the owner books every later one automatically.
- **Monzo needs approving again by about 14 Jan 2027.** Monzo makes the owner re-approve a
  developer app every 90 days, and the payments service was approved on 16 Oct; after
  that nothing is read until the owner connects again from the payments service. Batch 214
  adds a warning a week before (2026-10-24).
- **Delete the old Monzo spike's OAuth client** at developers.monzo.com (ADR 0009 launch
  step 1, still open). Its client secret, echoed into a transcript on 7 Sep, still works: a
  token refresh with it succeeded on 2026-10-24. Its data access lapsed the same day, and
  the payments service has its own client, so nothing needs it.

## Members

- **Member B has not been told their sign-in name changed** (2026-09-27, 10:45 BST). Batch
  74 renamed the owner and members A and B on 2026-08-26; the boot-time push reached the
  other two on 2026-08-30. Member B has no push subscription, but five live sessions, the
  latest issued 2026-09-26 06:11 UTC. Batch 148's in-app notice has been live since 09:42
  BST, so it reaches them on their next open; the API logs `rename notice seen in the app`
  when it does, and production then holds the third `display_name_changed` row.
- A rename releases the old sign-in name outright, so nothing reserves the three names
  Batch 74 released.

## Open batches

**Next: the owner's list from Mon 18 Jan** (300, 303, 307 and 321 went out early, 30 Dec). 316 (five wrong lines) and 320 (the installed iPhone app's notification hint) are live on the web and 317 (three gaps in the gate) is on `main` (29 Dec). The owner approved 316, 317, 300, 301, 303, 306, 307, 308, 309 and 211 on 29 Dec (10:37 UTC); the dates are in `docs/BUILD_PLAN.md`. 315, what a result
correction says, is live on the web (29 Dec).

Batches **267–275** come from the owner's decisions of 14 Dec (`docs/BUILD_PLAN.md`). 267, the
phone shortlist, is live (14 Dec); 241, 268, 269 and 270 are live (Release 1, 16 Dec).
Batches 271 and 272, the locked Fantasy member picks and member weekly history, are live (17 Dec).
Batch 276 (found 18 Dec: the cards showed 2 Dec positions and 29 Nov form, undated) is live
(19 Dec). 273 (last five from odds-api.io's past results) and 277 (league tables from
Wikipedia) are live and switched on (20 Dec). 278 (a cup tie settles on its 90-minute score) and
279 (a match the source lists twice counts once) are live (22 Dec). 281 (a Lowland club is one
club in its league and in the cups) is live with its joins done (22 Dec). 280 (the rules screen
describes the two games and the 90-minute rule) is live on the web (22 Dec). 274 (results by
football week) is live (22 Dec); 275 is next. 282 (262
cup matches from 2025/26 stored as season 2026) waits for the owner's go.
The owner dropped TheSportsDB's $9 plan on 19 Dec (ADR 0010).
211 waits for late January, after Monzo's re-approval; 230 stays deferred.

Batches **237–241** are the first two-game week's fixes (owner, 24 Nov: all of 237, 238, 234,
235 and 239 today, in that order, with a `/ship-prod` after 237 and after 234). 237 is closed
and owes `/ship-prod`; 240 (the dues pass's lock) was found in 237 and waits for the owner;
241 (two order-dependent tests) is merged (15 Dec).

Batches **232–235** put both two-game games on one coupon screen (owner, 23 Nov). 232 (fantasy
with a pick slip, `05cf820`) and 233 (the Saturday group, `5198ab5`) are closed and live on the
web (23 Nov), as is 236 (the group screen keeping its last view through a dropped connection,
found in 233, `61a9700`). 234 (API:
competition names, club form, removing a pick in either game, who is still to pick;
`/ship-prod` owed) and 235 (the screens using it) were amended and moved to 24 Nov by the owner.

Batches **219–228** are closed (22 Nov) and live with the two-game format off. Batch
**231** — activation, suspension and resume for one league, audited, from a site-admin
route or `python -m src.two_game_rollout` — is closed (22 Nov, `97c9555`) and shipped with
the format off (23 Nov, `eaf8ca7`). Nothing
activates without Batch 228's activation checkpoint and a separate owner decision naming
the league and its first Saturday (`docs/runbooks/two-game-activation.md`). The note kept
frozen during the 219–228 stack is in `session-log.md`.

Batches 170-203 are drafted from the 2026-09-28 review and every owner decision they needed
was answered on 30 Sep. Group AG is complete, shipped and verified. Group AA is complete
(172, 173, 174 and 170, closed 3 Oct; web-only, nothing to ship). Group AC is complete,
shipped and verified (180, 179, 181 and 182; shipped 3 Oct as `9be47cef`). Group AD's first
checkpoint shipped on 4 Oct as `bb09760b` (Batches 183 and 188), and its closing checkpoint
shipped on 5 Oct as `546db3f` (Batches 184-187 and fix `f0710b0`); Group AD is complete. Batch
204 (docs-only close-out fast path, owner-approved gate maintenance) is complete. Group AE is
complete, shipped and verified (Batches 189–193; shipped 7 Oct as `c530469`); Group AB is
complete (Batches 171, 175–178; web-only, closed 8 Oct); Group AF is complete, shipped
and verified (Batches 196, 195, 197 and 194; final shipment 10 Oct). Group AH: Batches 202
(web toolchain refresh) and 203 (pipeline and operations hygiene) are complete (11 Oct).
Batch 203 shipped on 11 Oct, unrecorded until 13 Oct.

Batches 205-209 are pay to pick in 2-1 Hibs (ADR 0009). Batch 205 — the API ledger, weekly
dues and the paid-up check, migration `028` — is complete and shipped (13 Oct, `9731776`).
Nothing changes for members until a site admin sets a league's fee. Batch 206 — the screens —
is complete and live on the web (13 Oct, `32a8aef`). Batch 209 — the link with no 18+ step,
and greyed pick cards while a member owes (ADR 0009 amended 13 Oct) — is complete (14 Oct,
`b53ddf9`) and shipped as `335e986`. Batch 207 — the `payments` Railway service declared and
switched off, with a boot that never migrates — is complete (14 Oct, `71a0c5a`); production's
service was switched on on 16 Oct (`8b26336`). Batch 208 — the payments service reads the
league's Monzo link payments into the ledger, migration `029` — is complete (16 Oct,
`22bc3cb`) and not shipped; one `/ship-prod` covers both. Batch 210 — the admin-screen half of
208 (the link-id field and link health) — is complete and live on the web (17 Oct, `1e12109`,
web-only). Batch 211 —
a least-privilege database login for `payments` — is complete and shipped (31 Dec, `3d6efb0`);
the owner moved the service to it on 1 Jan. Batch 212 — members see the prize fund, both targets and everyone's status,
and the pay panel's earlier balance — is complete and shipped (17 Oct, `06a32f6`, shipped as
`88d8541`). Batch 213 — notifications for queued payments, Monzo link trouble and payments
received, migration `030` — is complete and shipped (18 Oct, `8797aa7`, shipped as `0a7457b`).
2-1 Hibs has its fee, link and link id, and members' link payments are read and matched (24
Oct); making sure every member is 18 or over stays the owner's check (ADR 0009). Batch 214 —
the owner's own top-ups into the pot, a warning before Monzo's 90-day approval lapses, and
the refused webhook re-reads logged, migration `031` — is complete and shipped (25 Oct,
`d4880b1`, shipped as `06d6070`). Batch 216 — the owner's top-ups matched by the pot's
`pot_…` name, learned from Monzo's filings, which are never counted — is complete (25 Oct,
`bbedccf`) and shipped (25 Oct, as `b7a4d72`). Batch 215 — why Monzo refuses every webhook
re-read — is complete and shipped (9 Nov, `c18e81e`): the exact refused id is recovered from recent authenticated account feeds; natural-payment acceptance remains open. Batch 217 — the odds provider's own reason on a refused request, a
quarter-hour hold-off after a refused key or bookmaker, and a notice to site admins when picks
are refused for odds — is complete (31 Oct, `4d28412`) and shipped (7 Nov, as `0d00825`). Batch 218 — "Take the new
price" sends the price it names — is complete and live on the web (7 Nov, `2fa77bd`, web-only).
Batch 229 — CI's three jobs pinned to Ubuntu 24.04, because GitHub's `ubuntu-latest` became
Ubuntu 26.04, where Playwright 1.60.0 cannot install Chromium — is complete (19 Nov, `bf9d5f5`,
tooling-only, nothing to ship). Batch 230 — moving CI back once Playwright supports the newer
image — is open and not urgent.

## Toolchain

Checked 2026-10-03.

- **The gate is `scripts/ci-local.sh`**: twelve checks and no skips, the twelfth being the seeded
  coupon journey (2026-09-30). GitHub's `coupon-journey` job runs the same runner through
  `ci-local.sh --journey-only`. The `gate` job runs the same trusted-main guard, ratchets and
  zero-skip checks as local close-out. A full green run stamps the exact Git tree; close-out reuses
  that stamp when only `docs/BUILD_PLAN.md`, `session-log.md` and `STATUS.md` changed, otherwise it
  reruns the gate, and waits for both pushed SHAs to pass CI before the group continues. It refuses a test
  count that falls, or that rises without `scripts/ci-test-counts.env` being raised
  (backend 2,616, frontend 1,795, journey 1; checked 2026-12-28). About 9 minutes on the
  Apple-silicon Mac the project moved to on 27 Dec (2026-12-27). Without a database the backend
  suite is 800 passed and 550 skipped at 1,350 tests (2026-09-29) — not the gate.
- **Backend** runs from the gate's own venv, `~/.cache/the-coupon/ci-local-venv`, built from
  `apps/api/requirements-dev.txt`: Python 3.12, FastAPI 0.141.1, ruff 0.5.4. app-starter's
  venv cannot import the suite.
- **Frontend** is Node 24.24.0 through nvm (2026-12-27), with pnpm 9.15.0 from corepack; the gate refuses
  any other pnpm. CI and the Vercel build are Node 24 too (`apps/web` pins `24.x`). The
  ambient `node` is too old for the tooling, and nvm's default alias is still 20. Since Batch
  202 (2026-10-11): Vite 8 (Rolldown), Vitest 5, Tailwind 4 reading `tailwind.config.ts`
  through `@config`, ESLint 10 with `apps/web/eslint.config.js`; OSV finds no npm advisory.
  `index.css` holds the rules that keep Tailwind 3's rendering — change them only with a
  before/after screenshot check. Since Batch 317 (29 Dec) the guard protects `eslint.config.js`, `pnpm lint`
  and `pnpm typecheck` also read the browser stories, and changing a story's check needs the owner's approval
  by exact line.
- **Scratch PostgreSQL** is pip `pgserver`, started and discarded by the gate.
- **Two-game browser stories** (`scripts/verify-two-game-web.py`, outside the gate) pass 38 of 38 on this Mac,
  three runs in a row (28 Dec, Batch 313): every axe scan waits for the 220 ms page fade to end, and for no other
  animation.
- **Protected files**: `scripts/ci-local.sh` runs `main`'s guard, which reads the owner's
  approvals from `main`'s `scripts/gate-approvals.txt` (Batch 297), not the branch's. Recording
  an approval is a commit to `main` that changes only that file and the batch's row, so its own
  CI run is green; a batch branch that edits the file fails the guard. The guard protects gate, close-out, CI, lint, type and test-discovery configuration by
  pattern; it also refuses recorded skip, suppression and weakened-oracle forms. An approved
  gate-maintenance batch must have its exact file list quoted in its open row on `main`.
- **Production reads**: use `railway run` with the explicit production selectors and a local
  asyncpg script. The direct Supabase hostname did not resolve locally on 2026-10-01, so the
  read-only audit used the exact project's London session-pooler route in memory; `railway ssh`
  worked on 2026-09-26. On the new Mac it stops at "Host key verification failed", because Railway's
  host key was never accepted there; the pooler route works (2026-12-27). Probe rather than trusting either route. The Railway CLI's default
  link is staging, and the Supabase MCP here is a different product — never read Coupon data
  through it.
- **Operator CLIs**: Railway 5.91.2 (`/opt/homebrew/bin/railway`) and Vercel 69.10.0 are signed in
  on the new Mac (2026-12-27), and the release docs name their paths (Batch 310). Vercel's stored token is short-lived and refreshed by any `vercel` command, so run
  `vercel whoami` before reading it for a REST call (2026-09-26).
- **Deploys**: the web app ships on every push to `main`; the API ships only through
  `/ship-prod`. Close-out refuses API+web work, and web work over existing API debt, until the
  owner schedules the shipment; its durable verdict records who scheduled it and the UTC time.
- **CI runners**: all three Quality jobs run on `ubuntu-24.04`, not `ubuntu-latest` (Batch 229,
  19 Nov). On GitHub's Ubuntu 26.04 image Playwright 1.60.0 cannot install Chromium, so both
  browser jobs failed at install on every push from about 18 Nov. Batch 230 moves back.

**Next** (1 Jan): Batches 300 to 309, 316 to 318, 320 to 322 and 211 are done. Left: 319 and 230, when the owner says. No
`/ship-prod` is owed. Before activating Yer Leagues A Joke, stop the silence alarm firing between activation and the first complete
card. Confirm a natural payment on the organiser's Payments screen. The
season-calendar backfill remains owner-gated, unblocked since 4 Oct.
