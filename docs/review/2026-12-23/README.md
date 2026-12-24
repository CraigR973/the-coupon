# Full-app review, December 2026 — the front page

Six expert passes over The Coupon at `057c19f` (production `587ae33`, migration 033), run
23–24 Dec 2026 as Batches 285–290, synthesised as Batch 291. Read-only, $0 spent. The game is a
private weekly football picks league for about a dozen friends, with £1 weekly dues read from
the owner's Monzo pot.

**In one line: B−. The game's decisions and money are right to the penny; the weak side is what
surrounds them: an exposed dependency, keys nobody sealed, and alarms nobody outside the API
would raise.**

## Grades

| Lens | Grade | In one line |
|---|---|---|
| R1 code, architecture, tests | B+ | 8 of 9 risky fixes pinned by tests |
| R2 security, privacy, public repo | C+ | one High; the app's own access control holds |
| R3 operations, reliability | B− | every job on time; nothing watches the watcher |
| R4 money, ledger, protection | B | reconciles exactly; exception paths unbuilt |
| R5 settlement, odds, data | B+ | 260 of 260 picks re-settle the same |
| R6 product, UX, scorecard | B | accessible both themes; states without words |

## Counts

| Severity | Findings | Problems, merged |
|---|---|---|
| High | 1 | 1 |
| Med-High | 3 | 3 |
| Medium | 9 | 6 |
| Low-Med | 14 | 12 |
| Low | 15 | 12 |
| **Total** | **42** | **34** |

Eight findings were the same problem seen by two or three lenses (the void rule, the Monzo lapse,
protected files, silent failure, the About page). `07-roadmap.md` section e lists them.

## The top findings

1. **A stranger can sign up and reach a library with critical memory-safety advisories**
   (SP286-01, High). Re-verified today. The fix is a dependency bump, by Wed 30 Dec (row 292).
2. **Monzo's approval lapses Thu 14 Jan 21:32 UTC.** Unless the owner re-approves on 10–13 Jan,
   members who pay on Sat 16 Jan are refused with no reason given (MN288-01).
3. **Nothing outside the API watches it, and a called-off match or a wrong result waits for the
   owner.** Both matter from Sat 9 Jan, the first reserve week (OP287-01, SX289-01, SX289-02).

For members, the void rule matters most (a week that never ends; a reserve that cannot come in).
For running the app, silent failure matters most (a stopped scheduler tells nobody).

## Decisions for the owner

1. **Go for row 292 now: bump the flagged dependencies and watch advisories in CI.**
   - Recommend: yes. Build Mon 28 Dec after the usage reset; `/ship-prod` Tue 29 or Wed 30 Dec.
   - Reason: the one High, and public sign-up stays open by your call of 24 Dec.
   - Cost: about a day with the gate, one release, 10–15% of a week's usage. A major-version
     step may need test updates. Nothing destructive; no protected file.
2. **Public sign-up and the site admin's 4-digit PIN** (R2 asks you to reconsider both).
   - Recommend: keep sign-up open, but if 292 has not shipped by Thu 31 Dec, switch it off
     until it has. Give the site-admin role alone a 6+ digit PIN (row 303, after 16 Jan).
   - Reason: since October that one PIN controls every balance and every PIN reset. Members
     keep 4 digits; invites keep working either way.
   - Cost: sign-up off is one variable, no code, back in minutes. The admin PIN is about a day
     of build, and a longer PIN for you.
3. **The void rule for a match that is not played** (needed by Mon 4 Jan for Sat 9 Jan).
   - Recommend: "A match not played by the Monday 00:00 that ends its football week counts as
     void, and a reserve can come in for it. A late result for a match played in time still
     counts." The app applies it (row 294).
   - Reason: today such a week never ends until you void it by hand, and from 9 Jan a member's
     reserve waits on you. UK books void a match not played as scheduled (weak evidence: no
     primary source for Betfair Sportsbook's own rule).
   - Cost: about a day, in Release B on Tue 5 Jan. It changes when a week finalises.
4. **Migration 034, a job record table (row 296), on Wed 6 Jan.**
   - Recommend: yes, midweek, as its own release.
   - Reason: "when did this job last run?" has no answer past the current deployment, and a
     stopped scheduler or a missed backup raises nothing. The same rows feed the new alarms.
   - Cost: an additive table and about a day and a half. Like 033, the image cannot roll back
     past it; recovery is a forward fix.
5. **Protected-file approval for row 297, and exact-line approvals as rows 293–299 ask.**
   - Recommend: approve 297 as one gate-maintenance batch, midweek after Release B.
   - Reason: approval commits turn `main` red by design (33 of 46 red runs), the instructions
     mislead agents again, and two members' names sit in the public tree.
   - Cost: one approval commit (itself red once, by design), half a day to a day, no release.
6. **The old single-pick game, which no live league has used since 11 Dec (CR285-05).**
   - Recommend: freeze it as a read-only archive, after 16 Jan (row 306).
   - Reason: about 4,000 lines, five scheduled jobs and 57 hand-written format checks serve
     nobody, and every new read must remember the filter.
   - Cost: two or three batches. A new league could no longer choose the single-pick format;
     its history stays readable. The alternative is to keep it with one named check (half a day).
7. **Which rows to build.**
   - Recommend: 292–296 now (Releases A to C, done by Wed 6 Jan); 297–299 in January; 300–307
     after 16 Jan in order; defer OP287-04 and OP287-07 with their triggers.
   - Reason: the first five rows carry every dated risk.
   - Cost: 16 rows, about 14 days of build, two to three weeks of usage limits, 6–8 releases.

After your go: `/review-wave rows` writes the rows into BUILD_PLAN, then `/batch-start 292`.

## Owner jobs (no decision needed)

1. **Read the league pot in your Monzo app.** Expect £242.00 in the league pot and £0 in the
   old pot. Send any other figure and it is traced from the ledger alone.
2. **Re-approve Monzo between Sun 10 and Wed 13 Jan** (Sun 10 Jan suggested): reconnect from the
   payments service, then approve in the Monzo app. The warning arrives about Thu 7 Jan.
3. **Send the Supabase figures:** this cycle's egress and storage, the plan, any restriction notice.
4. **R3's checks:** Railway's usage page, and whether failed-deploy emails reach you; a free
   uptime monitor on the API's readiness page and the payments health page; a test push to
   your phone; the Backblaze lifecycle rule (hide at 90 days, delete 30 days later).
5. **On your iPhone,** read the name the installed app shows under Settings → Notifications.
6. **R2's actions:**
   - take `public` out of the Supabase Data API's exposed schemas (minutes);
   - seal the two token-signing secrets, the push signing key, both provider keys and the
     Supabase service key, or delete that key while the feature that uses it stays off;
   - close PIPE-01: remove the blanket shell allow, the other product's SQL tool and its
     server from this project's local agent settings;
   - delete the July Monzo spike folder and its OAuth client.

Rotating the signing secrets is optional and signs everyone out once; do it midweek if at all.

## Settled, and not raised again

- The 5 Dec extra-time legs: the owner's 20 Dec decision stands and those points stay.
- The prize-fund gap of £120: the owner's decision of 14 Dec stands.
- Members' names in git history: tree only (owner, 22 Sep).
- Public sign-up stayed open during the review (owner, 24 Dec); stage 2 ran on 24 Dec on the
  owner's word.

## What wasn't covered

- **Security:** the role-by-route matrix was proved for anonymous callers only; other roles
  were read in code.
- **Phones:** no WebKit and no iPhone, so iOS rendering and the push prompt are unchecked.
- **Dashboards:** none was opened (Supabase, Railway, Vercel, Backblaze), and no real restore was run.
- **Providers:** no Monzo, odds-api.io or FotMob call, so the provider's 90-minute score field
  was never seen live; the settlement worker was not run against a database.
- **Not driven:** the admin and correction screens, Saturday load, two webhook re-reads at once.

## Guards: what stops each class coming back

| Row | Standing check |
|---|---|
| 292 | advisory workflow on every push and weekly; early-refusal test |
| 293 | tests: other Monzo user refused in every state; 402 under the lock |
| 294 | tests: Monday voids an unplayed leg; a late result corrects it |
| 295 | the daily result cross-check job |
| 296 | overdue alarms for jobs, backup and dues; uptime and drift checks |
| 297 | the name-list gate step; approval commits report their own status |
| 298, 299 | vitest pins the new phrases; DES-11's guard replaced |
| 300 | tests: an old-link payment is queued; a declined one is reversed |
| 301 | a route walk fails when a money or admin route writes no audit row |
| 302–307 | each row's own test, named in the roadmap |

## Files

| File | What |
|---|---|
| `00-scope.md` | the panel, the decisions at scoping, the guardrails |
| `01-` to `06-` | one report per pass |
| `07-roadmap.md` | rows 292–307, releases, coverage, guards |
| `08-follow-through.md` | what happened to the 28 Sep review's 99 findings |

Exploit and gaming detail stays out of this folder until each item is fixed.
