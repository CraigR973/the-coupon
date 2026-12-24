# Batch 286 — Security, privacy and the public repo review (December 2026 full review, pass R2)

**Pass R2** · reviewed SHA `057c19f` · lens: application security engineer with a privacy eye ·
read-only · paid calls: none ($0). Production read Thu 24 Dec 2026, 00:00–00:20 UTC (date from a
server's `Date` header and the database clock).

## 1. Summary

Grade **C+**. The app's own access control is good and the Monzo token is handled well; the
weak points sit around it: a dependency with a critical advisory that a stranger can reach,
production keys that are not sealed, and one platform key that can read and write every table.

1. **Correct and safe?** Mostly, in the app's own code. 104 of the 116 route-methods refuse a
   caller with no token. The other 12 are public by design, and IDs swapped in from another
   league are refused. But one stranger-reachable route runs a library under a published
   critical advisory (SP286-01). Two production keys also reach far more than they need
   (SP286-02, -03).
2. **Honest with its user?** Partly. "RLS forced on 42 of 42 tables" is true, but it binds
   nobody: both services sign in as a role that bypasses RLS. "0 grants to the public roles"
   leaves out `service_role`, which can read and write every table (SP286-02).
3. **Doing its job?** Yes. Nobody, the site admin included, sees another member's Fantasy picks
   before the lock. Fee fields are for the site admin alone. The Monzo client can only make
   read calls, and it never logs a token, a code or a payer name.
4. **Would a failure be noticed?** Only in part. Lockouts and PIN resets push the member. But
   money and admin actions leave no durable audit row, and the log lines that record them are
   deleted with each deployment (SP286-06). Nothing watches for dependency advisories
   (SP286-01).
5. **Cheap to run and change?** Yes, once the dependencies are fixed. The fixes are small: bump
   pins, seal variables, one Supabase setting, and two guards in the payments service.

## 2. Findings (at most ten, Highs first)

### SP286-01 — High — A stranger can reach a library that has a published critical memory-safety advisory, and nothing watches advisories

- **Evidence:** computed and implemented, plus one public production read.
  - OSV (24 Dec) over the 68 pinned Python packages: 9 carry advisories, 86 GHSAs in all
    (7 critical, 45 high), all fixed upstream. The oldest was published 19 Jun, most in
    Oct–Dec.
  - One of the 9 sits on a code path that any signed-in account can reach, and production's
    public sign-up switch reads open, so a stranger can get such an account. Its critical
    advisory is a memory-safety flaw.
  - The auth library has 15 advisories. The app's use (static HS256 secrets, refresh matched on
    id plus hash) avoids the bypass classes; a nested-header token costs one 500.
  - CI and the gate run no Python advisory check and the repo has no Dependabot; SEC-30's OSV
    pass covered npm only.
  - The web's lockfile now has 22 npm advisories (2 critical, both in dev tooling; react-router
    and zod are the shipped ones).
  - **Withheld until fixed:** the package, route and advisory ids are in the scratch folder.
- **What the user or operator experiences:** nothing until someone tries it. Exploited, it
  would run code in the API container. That container holds the database login, both token
  signing secrets and the platform keys, but not the Monzo key.
- **Fix and cost:**
  - Caution first: turn public sign-up off. Invite registration and existing members are
    unaffected. One variable, no deploy of code.
  - Then bump the 9 pins (one is a major-version step), run the gate and `/ship-prod`: half a
    day.
  - Add an OSV check of `requirements.txt` and the pnpm lockfile to CI, failing on critical:
    about an hour.
- **Where it goes:** fast lane for the sign-up switch (it only adds caution); new row
  (dependency bump + CI advisory gate) first in the roadmap.

### SP286-02 — Med-High — The platform's service key can read and write every production table over the public Data API, and it is an unsealed variable

- **Evidence:** observed.
  - `service_role` has schema USAGE, SELECT and UPDATE on 42 of 42 public tables, and
    BYPASSRLS.
  - PostgREST is connected (`authenticator` session), so the Data API is live.
  - The API holds `SUPABASE_SERVICE_KEY` as a plain variable: `railway variables` shows it,
    and every `railway run` injects it.
  - The code uses it for one optional storage feature only, and project memory says that
    feature's bucket is empty.
  - Both services sign in as `postgres`, which also has BYPASSRLS, so "RLS forced" binds no
    app login.
  - What really holds: `anon`, `authenticated` and PUBLIC have 0 table, 0 function and
    0 sequence privileges, and no schema USAGE.
- **What the user or operator experiences:** anyone who gets this key (a transcript echo, a
  leaked `.env`, the agent shell on the operator Mac) gets full read and write access from
  anywhere. That covers PIN hashes, the ledger and the sealed-token rows, with no database
  password needed.
- **Fix and cost:** the owner, in the Supabase dashboard, takes `public` out of the Data API's
  exposed schemas (minutes; the app does not use PostgREST). Then either drop the key (if
  that storage feature stays unused) or rotate it and seal it. Alternatively, revoke
  `service_role` grants on `public` in a migration (a small batch).
- **Where it goes:** owner action (dashboard) plus a new row; before 2 Jan if possible.

### SP286-03 — Med — The API's master secrets are plain Railway variables, readable by any shell or agent on the operator Mac

- **Evidence:** observed (variable names and value lengths only).
  - Sealed: the backup secret and all four `MONZO_*`.
  - Not sealed: `DATABASE_URL` on both services, both JWT signing secrets (enough to mint a
    token for any account, the site admin's included), the VAPID private key and both
    provider keys.
  - The operator Mac's agent configuration still allows any shell command without a prompt
    (PIPE-01).
  - Project memory records two earlier secret echoes into transcripts.
- **What the user or operator experiences:** a single `railway variables` in any session
  prints the keys to every member account.
- **Fix and cost:** seal the JWT secrets, the VAPID private key and the provider keys
  (minutes each; the IaC's `preserve()` keeps sealed values). Leave `DATABASE_URL` readable
  for the audits, but give operator reads a read-only database role, as part of Batch 211.
  Rotating the JWT secrets signs everyone out once; do it midweek.
- **Where it goes:** owner action (seal) plus fold the read-only role into Batch 211.

### SP286-04 — Med — The Monzo connect flow is open to anyone, keeps one pending attempt, and its "never another account" guard stops holding when the approval lapses

- **Evidence:** implemented, with docs.monzo.com (Introduction, Authentication) read 24 Dec.
  - The connect routes take no authentication.
  - Each new start replaces the single pending state.
  - The check that refuses a different Monzo user applies only while the link is awaiting
    approval or connected. After a refused refresh (the lapse, ~14 Jan) a new grant replaces
    the owner's and resets what is counted.
  - Monzo itself lets only the developer's own account or "a small set of users you explicitly
    allow" authorise. That external rule is the only barrier today.
  - **Withheld until fixed:** the sequence.
- **What the user or operator experiences:** on reconnect day, a stray visit can make the
  owner's connect page say the link expired. In the worst case, an allowed account other than
  the owner's could become the account read for the pot.
- **Fix and cost:**
  - Pin the owner's Monzo user id as a plain setting and refuse any other in every state.
  - Start a connect only with a one-time token minted from a site-admin route.
  - About half a day with tests.
- **Where it goes:** new row, **before the re-approval (~14 Jan)**.

### SP286-05 — Med — Every money write and every PIN reset rests on the site admin's 4-digit PIN

- **Evidence:** implemented and computed.
  - The site admin (one account, also league admin and a player) alone can record cash,
    payouts, adjustments and queue assignments for any member. It also clears PINs: the
    cleared account goes to whoever names it first in the claim window, and the member is
    pushed.
  - Login allows 5 failures, then a 15-minute account lock, kept in the database. That slows
    a guesser to days rather than years against a 4-digit PIN, and human-chosen PINs fall
    faster despite the weak-PIN list (arithmetic in scratch).
  - Each lock pushes the owner, so an attack would be noticed. Settled design (4-digit PINs) is
    not re-argued: the new evidence is that this account gained money powers in October.
- **What the user or operator experiences:** nothing, unless the account is guessed. Then
  balances, and so who may pick, could be changed silently.
- **Fix and cost:** a second factor, or a longer secret, for the site-admin role only (a passkey
  or a 6+ digit admin PIN). About a day.
- **Where it goes:** for reconsideration with the owner (see section 5); defer until the owner
  decides.

### SP286-06 — Low-Med — Money and admin actions leave no durable audit trail

- **Evidence:** observed.
  - `audit_log` has 160 rows of 7 action types. The last row of any kind was written 11 Dec,
    and December added only 113 football-source rows and 1 league deletion.
  - Cash entries, adjustments (10, all by a person) and queue assignments write no audit row.
    The same goes for corrections, settlement, rollout changes, unlocks and reserve swaps.
  - Ledger rows keep `created_by`, but the log line that records each write disappears with
    the next deployment (P6).
- **What the user or operator experiences:** after a dispute, "who changed my balance and
  when" can be answered only from the ledger row, never from a record of the request.
- **Fix and cost:** one audit row per money write and per admin action (actor, target,
  amounts), with the action types added in a migration. About a day.
- **Where it goes:** new row (with R4, which owns the money side).

### SP286-07 — Low-Med — Two members' full names are back in the current tree, and nothing stops a third

- **Evidence:** computed. Each production display name was matched in memory against the tree
  and all history; only counts and paths were printed.
  - Two non-owner full names are in the tree. One sits in a committed review note added
    29 Sep, beside a test assertion. The other is in the session log, which Batch 155's
    "every non-owner member, everywhere" sweep missed.
  - 12 of 13 non-owner names remain in history. That follows the owner's decision of 22 Sep:
    tree only, no history rewrite. Not re-argued.
  - The live league's join code, its pay link id and URL, and every Monzo user id: 0 hits in
    tree or history.
  - STATUS shows only a prefix of an earlier link id.
  - The 698 committed screenshots show seeded test data.
- **What the user or operator experiences:** a search of the public repo finds two members by
  full name, one of them beside a pick.
- **Fix and cost:**
  - Redact the two lines (minutes).
  - Add a gate step that checks staged text against a name list kept in a gitignored file
    (about an hour).
- **Where it goes:** new row (small); can ride with any docs batch.

### SP286-08 — Low-Med — A league admin can delete a league that holds money

- **Evidence:** implemented and observed.
  - Deleting a league needs only league-admin rights and the name typed back.
  - There is no check of the fee or the ledger, no site-admin step and no route to undo it.
    Every membership is closed.
  - Today the live league's only league admin is the site admin (observed), so the risk is
    latent.
  - The 11 Dec deletion was done by that account, with 2 members.
- **What the user or operator experiences:** if a co-admin is ever appointed, one request can
  remove a season's pot and table from every member's view.
- **Fix and cost:** refuse deletion while a fee is set or ledger rows exist, unless a site admin
  asks; push the members. About half a day.
- **Where it goes:** new row (with R4).

### SP286-09 — Low — The operator Mac keeps the owner's raw bank history from the July spike

- **Evidence:** observed (file names and sizes only, contents not read).
  - The old spike folder holds about 1.7 MB of raw account, balance, pot and transaction JSON
    for two of the owner's accounts, from 26 Jul. Its config holds the spike client's id and
    secret. No spike token file is present now.
  - Without a token, and without the owner approving in the Monzo app, the secret alone
    reaches nothing.
  - With PIPE-01 any agent session can read the folder.
- **Fix and cost:** the owner deletes that folder and the spike's OAuth client (P5): minutes.
- **Where it goes:** owner action.

## 3. Follow-through corrections (rows of the pack's table in this lens)

| Row | Pack says | Corrected to | Evidence |
|---|---|---|---|
| SEC-29 | data step status unknown | **done or never needed**: 0 of 20 memberships carry a name override | observed 24 Dec |
| SEC-30 | fixed; npm "none" claimed | **decayed**: 9 of 68 Python pins carry advisories (7 critical); npm 22 (2 critical, dev only) | computed (SP286-01) |
| SEC-32 | fixed, implemented | **accurate**: only the site console clears a PIN; `/auth/pin/set` single-use within the window; member pushed on reset and set | implemented |
| SEC-27 | fixed, claimed | **accurate**: no league-scoped reset among 116 route-methods | proved (route walk) |
| SEC-28 | fixed, claimed | **accurate in code**: a spent source is refused before the PIN check; not re-driven | implemented |
| PIPE-01 | open | **open, wider than stated**: blanket shell allow, the other product's SQL tool allowed, its server enabled with no project pin and no read-only flag | observed 24 Dec |
| OPS-13 (exposure) | B2 key list+write | **unchanged** (key sealed; bucket not listed). The storage feature's bucket is public-read | observed |
| LIVE §6 grants | 0 to anon, authenticated, PUBLIC | **true but incomplete**: `service_role` reads and writes 42 of 42 tables; both app logins bypass RLS | observed (SP286-02) |
| LIVE §5 audit log | 107 rows | **160 rows**; last write 11 Dec stands | observed |
| 28 Sep baseline | 73 routes × 7 roles | **105 paths, 116 route-methods**: anonymous column proved, others read in code | proved / implemented |

## 4. Queued and parked items in this lens, re-verified

| Item | Verdict |
|---|---|
| Batch 211 (own database login for `payments`, late Jan) | **Accurate, and the case is stronger.** Both services carry a `DATABASE_URL` of the same length, and the app login (`postgres`) has BYPASSRLS. A compromised `payments` process can read PIN hashes, refresh-token hashes and push endpoints. Add a read-only operator role to the same batch (SP286-03). The timing (after the re-approval) still makes sense. |
| PIPE-01 (owner action since 30 Jul) | **Still open** (observed 24 Dec): 47 allows, including any shell command and the other product's SQL tool. That server is enabled for the whole project with no project pin and no read-only flag, so its reach is whatever the owner's Supabase sign-in covers. Whether that includes this project was not checked: calling that tool is out of bounds. Fix: remove the two allows and the server from this project's local settings (minutes, owner). |
| P5 (spike client secret) | **Narrower than feared, still owed:** no token on disk, so the secret alone reaches nothing. But the raw bank-history files sit beside it (SP286-09). |
| Audit-log coverage lead | Confirmed and filed as SP286-06. |
| Batch 252 (nobody sees others' Fantasy picks before lock) and Q2 | **Holds for the site admin, too** (implemented). The member-weeks, week-results and league reads reveal another member's Fantasy picks only from that game's lock, with no role bypass. A test pins the case of a site admin outside the league (read, not run). A site admin who plays is treated as any member. The admin results screen counts pending picks only after the first lock and after kick-off. Settled-history reads leave out a reserve that never came in. |
| Cross-league ID swap (Q1) | **Holds** (implemented). Two-game, dues and member-weeks reads check that the week belongs to the league in the path and that the caller is an active member. Money routes are for the site admin only and check that the member belongs to the league. Fee fields (fee, pay link, link id) are refused for league admins. |
| Monzo token (Q3) | **Encrypted, scoped in code, not logged** (implemented, observed). The token is encrypted at rest (Fernet) under a key only `payments` holds, and that key is sealed. The client permits only read calls (token, accounts, transactions, webhooks) and refuses anything else before sending. No log line carries a token, code or payer name: 0 hits in 2,405 log lines. The webhook body is never believed, and its path secret is compared in constant time. **If the token and client secret were stolen** (docs.monzo.com, read 24 Dec): 90 days of the owner's transactions, balances and pots. Also deposit into or withdraw from the owner's own pots, post items to the owner's Monzo feed, and register a webhook that streams new transactions. No payment to anyone else exists in that API. |

## 5. For reconsideration · Hypotheses · Limitations · Probe log

**For reconsideration (settled decisions, new evidence only)**

- **Open self-sign-up** (owner, 22 Aug). New evidence: it is the door to SP286-01. The one live
  league is private, charges a fee and admits by invite. Keeping sign-up closed by default
  removes most of the attack surface for strangers and costs nothing for members.
- **4-digit PINs.** New evidence: since October the site-admin account also controls every
  balance (SP286-05). Suggest a stronger sign-in for that one role; members keep their PINs.
- **History rewrite for names** (owner, 22 Sep: tree only). No new evidence beyond SP286-07's
  two tree lines; the decision stands.

**Hypotheses (not verified)**

- Lock-day griefing. Anyone who knows a member's display name might keep that account locked
  around the noon lock. Not probed; it is the documented trade-off of the account lock.
- The other product's Supabase server (PIPE-01) may reach this project if both sit under the
  same sign-in.
- The storage feature's public bucket serves any object by URL. Project memory says it is empty.

**Near-optimal already**

- API security headers: strict CSP, HSTS, no-store, frame-deny.
- The web's CSP allows only its own scripts plus one hashed inline script, so tokens kept in
  `localStorage` are a fair trade here.
- Durable login limits keyed to the rightmost forwarded address.
- No responses under 4 KB are compressed (credential responses).
- Docs and OpenAPI off in production on both services.
- Refresh tokens matched on id plus hash.
- Monzo calls on an allow-list.

**Limitations**

- The full role-by-route matrix against a scratch API was not run, to stay inside stage 1's
  usage stop.
  - The anonymous column is proved for all 116 route-methods (no database: 104 refused,
    12 public by design).
  - The member, league-admin, site-admin, other-league and erased-member columns are read in
    code, not driven.
  - The existing route-walk and read tests were read, not run.
- No B2 listing. No Monzo, odds-api.io or FotMob call.
- The Supabase dashboard settings (Data API exposure) were not seen; inferred from the live
  PostgREST session and the grants.

**Probe log** (production unless marked; every database read was a read-only transaction,
rolled back; 0 idle-in-transaction afterwards)

| When (UTC, 24 Dec) | Probe | Size |
|---|---|---|
| 00:00 | server date check (`Date` header) | 1 HEAD |
| 00:00 | columns of 7 tables (information_schema) | 7 rows |
| 00:02 | security audit: roles, owners, policies, relkinds, function/sequence/schema/table privileges, RLS, buckets, sessions, name overrides, deletions, audit counts, league/profile/ledger counts, refresh tokens | 22 statements, 75 lines |
| 00:04 | identifier scan: display names (16), payer names (6), join codes (7), link id/URL (1), Monzo user ids (7), live league admins (1), held in memory and matched against the repo; counts only printed | 6 selects |
| 00:06 | identifier trace (names → commits and paths; values never printed) | 1 select, 16 rows |
| 00:07 | context of the 2 tree hits, names masked | 1 select, 2 lines printed |
| 00:08 | Railway variables, both services: names and value lengths only | 2 CLI calls |
| 00:10 | `service_role` privileges; idle-in-transaction check | 2 statements |
| 00:11 | public `GET /api/v1/auth/signup-status` | 1 request, 13 bytes |
| local | anonymous route walk (every API route-method, no database; the payments service's 5 routes read in code) | 116 requests |
| local | secret and identifier regex scan of 499 commits since `eb18bcb` and 2,216 tracked files | — |
| external | OSV querybatch (68 packages) and about 90 advisory lookups; pnpm audit; docs.monzo.com read once | $0 |

Paid model calls: none.
