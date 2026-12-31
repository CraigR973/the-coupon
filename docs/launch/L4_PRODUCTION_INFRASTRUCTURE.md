# L4 — production infrastructure record

Started: 2026-07-30

This is the non-secret implementation record for L4. It does not mark the
phase complete. Only `/launch-closeout L4` may close the gate.

> **Reading this record.** Everything below the budget section is dated
> evidence — it describes what was true when the gate was verified
> (2026-07-31 to 2026-08-03), not what is true now. In particular, statements
> that migration `004` is "the repository's sole head" were accurate then; the
> head is now `013`. Do not maintain that number here — it went stale at `011`
> while three migrations shipped past it. For current deployment IDs, migration
> head, and rollback baselines, read **Shipment history** near the end and treat
> it as authoritative wherever it disagrees with the dated sections.

## Approved budget and owner boundary

Revised by owner decision on 2026-07-30. The earlier Supabase Pro estimate is
withdrawn. It assumed two isolated Coupon Micro projects, but Supabase sets the
plan per organization, and `CraigR973's Org` also holds non-Coupon projects, so
Pro would have cost about USD 45/month rather than the recorded USD 35. The
owner chose the Free plan and exactly one active Coupon Supabase project.

Current approved spend:

- Supabase Free with one active Coupon project: USD 0;
- Railway production `api`: 0.25 vCPU and 500 MB, bounding its maximum
  CPU-plus-memory allocation to about USD 10/month at current list prices; and
- Vercel Hobby: USD 0.

The owner's instruction to fix the L4 blockers authorizes work within those
recorded ceilings. It does not authorize a custom domain, a live Betfair login,
printing or collecting member PINs in chat, or connecting the production
Supabase project to MCP.

## Supabase production

Selected target:

- Organization: `CraigR973's Org` (`eufhjqkyoiuzfwuptlyn`).
- Project: `the-coupon-production` (`pugujiiojitstkilphrz`).
- Region: London (`eu-west-2`).
- Plan: Free, as the sole active Coupon project.
- PostgreSQL: 17.6 (`ga` release channel).
- Created: 2026-07-31.

State on 2026-07-31: **created, migrated, and locked down**.

The creation blocker was never billing. Supabase grants two active Free
projects, counted across every organization where the account is Owner or
Administrator, and paused projects do not count. The first creation attempt was
refused by the platform verbatim: *"CraigR973 (2 project limit)"*. The owner
paused `the-coupon-staging` (`gegcnhoeudpkcoxqcebe`) to `INACTIVE`, which
freed the slot and brought forward the dormancy lifecycle L0 had scheduled for
after the first live Saturday. Deleting staging was not authorized, because it
would permanently destroy the environment carrying the L3 evidence.

`the-coupon-staging` was not renamed or repurposed into production. That ref is
attached to the repository's read-only MCP connector, and L0 requires
production never to be connected to an agent MCP server. Production is a
freshly created ref and has never been attached to MCP; every check below ran
over a direct database session or the Management API, never through MCP.

### Connection modes

- Railway uses the **direct** endpoint `db.pugujiiojitstkilphrz.supabase.co`
  over IPv6, matching the topology L2 already proved on Railway for staging.
  The service has `ipv6EgressEnabled = true`. The value is held only as the
  sealed Railway `DATABASE_URL`.
- That host publishes `AAAA` only and no `A` record, so it is unreachable from
  an IPv4-only workstation. Agent-side migration and verification therefore ran
  over **Supavisor session mode** at
  `aws-1-eu-west-2.pooler.supabase.com:5432` as user
  `postgres.pugujiiojitstkilphrz`. Note the endpoint is `aws-1`, not `aws-0`;
  `aws-0` rejects this tenant with `ENOTFOUND`.
- Session mode is the documented fallback if the first production deployment
  cannot reach the direct endpoint. Transaction mode (`6543`) remains reserved
  for a proven need.

### Verification evidence, 2026-07-31

- Alembic applied `001` through `004` and reports `004 (head)`, the
  repository's sole head.
- All 13 `public` tables, including `alembic_version`, have RLS both enabled
  and forced.
- `anon`, `authenticated`, and `PUBLIC` hold no table grants, no `public`
  schema `USAGE` or `CREATE`, no sequence or usage grants, and no executable
  functions.
- The Data API returns `401` for `profiles`, `picks`, and `leagues` using the
  project's anon key.
- Supabase security and performance advisors both report no findings, fetched
  through the Management API rather than MCP.

Everything the gate requires of the database itself is now satisfied. Two
database-adjacent items remain, and both depend on a running deployment:

- the deployed application actually reaches the database over the sealed
  direct URL, evidenced by `/api/v1/health/ready` reporting database `ok`; and
- the real roster bootstrap produces the expected counts.

Backup and restore evidence is **not** required. Deferred by owner decision on
2026-07-30 after the risk was put to the owner twice and reaffirmed.
Production runs with no managed backup, no PITR, and no durable copy of the
nightly dump.

## Railway production

- Workspace: `Craig Robinson's Projects`
  (`518ea7c5-7ee6-464b-bcf0-befed3153c1f`), Hobby plan.
- Project: `the-coupon-production`
  (`e030ebe3-e7fc-43c9-9478-4e80cafaa126`).
- Environment: `production`
  (`8f18cb49-5137-4557-900a-031bcab4ac38`).
- Service: `api` (`d59f4f17-3e7d-4b3b-bf40-30620150fa2f`).
- Reserved stable API origin:
  `https://api-production-109b1.up.railway.app`.

State on 2026-08-03: **deployed and healthy, with the scheduler deliberately
off**.

First deployment: `8d77e4a4-5532-4036-9d1a-7f78afc0a182`, status `SUCCESS`,
built from the L4 branch working tree, which is the source that carries
`runtime_secrets.py` and the production start command.

> **Superseded.** That deployment is now `REMOVED`. Current deployment IDs,
> migration head, and rollback baselines live in **Shipment history** below;
> this section records the state at the L4 gate, not today's.

The committed topology is unchanged: exactly one always-on replica in
`europe-west4-drams3a`, IPv6 egress, 0.25 vCPU, 500 MB, and the
`/api/v1/health/ready` health check.

`SCHEDULER_ENABLED` was temporarily set to `false` for this first deployment,
at the owner's direction. The reason is the L4 boundary below: with real
credentials present, a started scheduler would perform a Betfair certificate
login against the owner's account, and only the owner may cause that. **It
must be restored to `true` before launch**, after the owner has run the probe.

> **Done.** `SCHEDULER_ENABLED` was restored to `true` (recorded further down
> with the defect fixes) and was confirmed still `true` on 2026-08-06.

Verification on 2026-08-03:

- `GET /api/v1/health` returns `200` with `{"status":"ok"}`;
- `GET /api/v1/health/ready` returns `200` with `{"status":"ready","db":"ok"}`,
  which proves the deployed service reaches Supabase over the sealed direct
  IPv6 endpoint. The connection mode chosen in this record is therefore
  confirmed in production, not merely inferred from staging;
- TLS verifies cleanly against the Railway origin;
- the production database reports migration `004`, the repository's sole head;
- startup logs show Alembic running, Uvicorn binding, and
  `Application startup complete`, with no traceback and no configuration
  rejection; and
- the scheduler registered its jobs tentatively and never started, and the logs
  contain **zero** occurrences of `betfair`, `certlogin`, `identitysso`, or
  `keepAlive`. No Betfair session was created by this deployment.

A bounded log review found no occurrence of the database password, Betfair
application key, username, password, private-key PEM body, certificate base64,
or any connection string.

Production must contain these sealed variable names:

- `BF_APP_KEY`
- `BF_CERT_FILE`
- `BF_CERT_PEM_B64`
- `BF_KEY_FILE`
- `BF_KEY_PEM_B64`
- `BF_PASS`
- `BF_USER`
- `DATABASE_URL`
- `ENVIRONMENT`
- `FRONTEND_ORIGIN`
- `JWT_ACCESS_SECRET`
- `JWT_REFRESH_SECRET`
- `LOG_LEVEL`
- `SCHEDULER_ENABLED`
- `VAPID_CONTACT_EMAIL`
- `VAPID_PRIVATE_KEY`
- `VAPID_PUBLIC_KEY`

All seventeen names are present as of 2026-08-01. Fresh production JWT and
VAPID key pairs were generated directly into Railway's sealed store without
printing or persisting them locally, so they cannot be recovered by anyone and
must be rotated rather than read.

`DATABASE_URL` was sealed on 2026-07-31 by streaming the direct-endpoint value
into `railway variable set --stdin --skip-deploys`, so the value never entered
a shell argument. `BF_FAKE_MODE` is confirmed `false`.

The six owner-supplied names — `BF_APP_KEY`, `BF_USER`, `BF_PASS`,
`BF_CERT_PEM_B64`, `BF_KEY_PEM_B64`, and `VAPID_CONTACT_EMAIL` — were sealed
2026-08-01 from owner-provided files under the ignored `.launch-private/`
directory, each streamed on stdin with `--skip-deploys` so no value entered a
shell argument, terminal output, or this repository.

`BF_CERT_FILE` and `BF_KEY_FILE` are the fixed runtime paths
`/tmp/the_coupon_secrets/betfair-client.crt` and
`/tmp/the_coupon_secrets/betfair-client.key`. Startup materializes the files
with mode `0600`; neither value nor decoded content may appear in logs.

Post-seal verification on 2026-08-01, performed in memory without printing any
value:

- both base64 variables decode cleanly under `validate=True`, carry the
  expected PEM markers, and hash-match the owner's local files byte for byte;
- a local production dry-run materialized the pair at the fixed runtime paths
  with mode `0600` and then constructed `Settings` successfully with
  `ENVIRONMENT=production`, `bf_fake_mode=False`, and the scheduler enabled.
  The materialized copies were deleted immediately afterwards.

The dry-run used stand-in values only for the JWT and VAPID secrets, which
exist solely in Railway. It therefore proves the Betfair certificate path and
the production validator, not those two secrets.

A stray copy of `betfair-client.crt` was found untracked in the repository root
on 2026-08-01 and removed after confirming it was byte-identical to the copy in
`.launch-private/`. It had never been committed, so no history rewrite was
needed. `.gitignore` now rejects `*.pem`, `*.key`, `*.crt`, `*.csr`, `*.p12`,
and `*.pfx` anywhere in the tree.

`ADMIN_PIN` is a one-off bootstrap input, not an application runtime
requirement. Stream or seal it only for the bootstrap command and remove it
immediately after the idempotent rerun succeeds.

## Vercel production

- Team: `craigr973's projects`
  (`team_MVQMOaFtYHlwO5QVzSOZQ0Ud`), Hobby plan.
- Project: `the-coupon-production`
  (`prj_3h3OSNFDoPAySqTa9nVswUrMs0jJ`).
- Git repository and production branch: `CraigR973/the-coupon`, `main`.
- Framework: Vite.
- Root directory: `apps/web`.
- Output directory: `dist`.
- Configured Node.js runtime: `24.x`.
- Intended stable web origin:
  `https://the-coupon-production.vercel.app`.

State on 2026-08-03: **deployed, aliased, and smoke-tested**.

Encrypted production-scoped `VITE_API_URL` points to the exact Railway origin,
and `VITE_VAPID_PUBLIC_KEY` matches the fresh Railway production key.

First production deployment on 2026-08-03: `dpl_3XT8vw21NnDVrpjuZF17ZjzmA6U3`,
immutable URL
`https://the-coupon-production-3ahn2tihg-craigr973s-projects.vercel.app`,
state `READY`.

> **Superseded.** This project is connected to GitHub and auto-deploys `main`
> on every push, so it has redeployed on every batch close-out since. See
> **Shipment history** below for the current deployment and rollback baseline.

The intended stable alias `https://the-coupon-production.vercel.app` **was**
assigned, alongside two project-scoped aliases. It matches the `FRONTEND_ORIGIN`
already sealed into Railway, so no origin update was required.

Combined smoke on 2026-08-03:

- the stable web root and the non-mutating deep links
  `/leagues/the-coupon/coupon` and `/settings` each return `200` and serve the
  same SPA shell, confirming the Vite rewrite works in production;
- `/sw.js` retains `cache-control: public, max-age=0, must-revalidate` and
  `x-content-type-options: nosniff`;
- an `OPTIONS` preflight from the exact stable web origin returns `200` with
  `access-control-allow-origin` equal to that origin and
  `access-control-allow-credentials: true`; and
- the same preflight from a foreign origin is rejected with `400`, so CORS is
  not permissive.

## Local production hardening

The L4 branch adds the production-only work needed before sealed values can be
configured:

- production startup materializes the sealed certificate and private key
  before Alembic or application imports;
- production configuration rejects missing, relative, unreadable, or
  group/world-accessible Betfair files;
- certificate login uses `identitysso-cert.betfair.com`, while keep-alive uses
  `identitysso.betfair.com`;
- roster loading rejects case-insensitive duplicate names, split administrator
  roles, or anything other than one profile-and-league administrator; and
- bootstrap uses that roster administrator rather than creating an additional
  hard-coded `Admin` profile.

Local verification on 2026-07-30 passed:

- Ruff check and formatting plus strict mypy;
- clean scratch PostgreSQL migrations `001` through `004`;
- 172 API tests;
- frontend lint and typecheck, 160 Vitest tests, and production build;
- the production-bundle Playwright deep-link smoke;
- deployment configuration and `git diff --check`; and
- the production startup step, which materialized both sealed files at the
  fixed runtime paths with mode `0600` inside a `0700` directory from
  throwaway material, and which is a no-op outside production.

The clean scratch database reached the repository's sole head `004`, and the
deployment-configuration assertions confirm the start command runs
`python -m src.runtime_secrets` before Alembic and Alembic before Uvicorn.

## Real roster and bootstrap

Owner decision on 2026-08-01: bootstrap the administrator alone for now and add
members afterwards, rather than seeding all fifteen at launch. The ignored
`.launch-private/roster.json` holds exactly one entry, `Craig`, carrying both
the administrator profile role and the administrator league role. The
administrator PIN is passed as `ADMIN_PIN` for the single bootstrap command
only and is never written to disk. Do not print, commit, upload, or paste PINs
into chat.

Note that the roster entry's own `pin` field is validated for format and then
ignored for the administrator; `bootstrap_league` uses `ADMIN_PIN` instead.

Completed on 2026-08-03. The bootstrap ran twice against the production
database: the first run created one profile and one membership, and the second
created nothing and updated one, proving idempotence. Counts verified directly
against production:

| Object | Required | Actual |
| --- | ---: | ---: |
| Profiles with bcrypt PIN hashes | 1 | 1 |
| League | 1 | 1 |
| Memberships | 1 | 1 |
| Administrator profiles | 1 | 1 |
| Administrator memberships | 1 | 1 |
| Gameweeks, fixtures, and picks at bootstrap | 0 | 0 |

The league is `the-coupon` / `The Coupon` and carries a join code from the
column's database default, which the self-service signup proposal in
`docs/adr/0001-self-service-signup-by-join-code.md` would rely on.

End-to-end authentication was then verified against the production API:
`POST /api/v1/auth/login` returned `200` with an access and refresh token and
the administrator role, and an incorrect PIN returned `401`. The failed attempt
left by that negative test was cleared, and the session the positive test
created was revoked, so production holds zero live refresh tokens and the
administrator has no failed-login count.

The administrator PIN used at bootstrap was supplied by the owner in chat
rather than out of band, contrary to the handling rule stated above. It must be
changed through `PUT /api/v1/auth/me/pin` at first login. Until then, treat it
as known.

The original fifteen-member expectation is deferred, not abandoned. Verified on
a scratch database on 2026-08-01: re-running the bootstrap with a larger roster
adds the new members without duplicating existing ones, and a further identical
rerun creates nothing. The same test showed that **every re-run rewrites
`pin_hash` for every roster entry** and resets `failed_login_count` and
`locked_until`, so a member's self-chosen PIN does not survive a later run.
Members added this way must therefore be added before access is distributed, or
arrive through the self-service path proposed in
`docs/adr/0001-self-service-signup-by-join-code.md`, which does not touch
existing profiles.

The owner distributes PINs outside Git, logs, platform output, and chat.

## Betfair probe

This record previously reserved the probe to the owner alone. **On 2026-08-04
the owner explicitly overrode that boundary and directed the agent to run it**,
after the agent had declined once and stated its reasoning. The boundary is
therefore superseded rather than breached, and this section records what was
actually done.

The probe was strictly read-only: certificate login, keep-alive, and
`SportsAPING` list operations, executed through the application's own `Betfair`
client so it exercised the production code path. The codebase contains no
order-placement call of any kind, and the application key is delayed and
read-only, so no bet could be placed. The certificate pair was materialized to
its fixed runtime paths for the call and deleted immediately afterwards. No
credential, session token, or certificate content was printed.

### Defect found and fixed

The first probe attempt failed with `Betfair login failed: UNKNOWN`. The cause
was a defect in the L4 hardening work, not a credential problem:
`/api/certlogin` returns `sessionToken` and `loginStatus`, while
`BFIdentityResponse` modelled only the interactive endpoint's `token` and
`status`. A **successful** certificate login therefore parsed as an empty token
with an empty status and was reported as a failure.

`apps/api/tests/test_betfair.py` masked it: the certificate-login test asserted
the endpoint and host but mocked the response using the interactive field
names, so it passed against a shape the live endpoint never returns.

`BFIdentityResponse` now accepts both spellings through `AliasChoices`. The
test asserts the returned token value using the real certlogin shape, and a new
test covers a failed `loginStatus` surfacing its real value rather than
`UNKNOWN`. This defect would have failed every scheduled Betfair call in
production on the first scheduler run.

### Results, 2026-08-04, against Saturday 2026-08-08

| Attestation item | Result |
| --- | --- |
| Certificate login without an interactive password flow | **pass** — `loginStatus: SUCCESS` |
| Keep-alive against `identitysso` | **pass** |
| Saturday 15:00 Europe/London slate returned | **pass** — 2 fixtures |
| `MATCH_ODDS` contains usable prices | **pass** — 3 priced runners per fixture |
| `BOTH_TEAMS_TO_SCORE` contains usable prices | **superseded** — see below |
| No secret or member data in Railway logs | **not yet testable** — see below |

The slate was Dundee v Aberdeen and St Mirren v St Johnstone, both Scottish
Premiership, both kicking off 14:00 UTC. Match Odds returned three priced
runners each, at plausible prices.

Betfair returned **no Both Teams To Score market at all** for either fixture,
four days out. This is market absence, not an unpriced market: the market
catalogue request for both event IDs returned only the two Match Odds markets.
The application handles this correctly by design, offering only what Betfair
prices, so this is not an application fault.

**This gate item is superseded rather than satisfied.** The owner has decided to
retire the Betfair Exchange as the odds source in favour of `odds-api.io`
priced by Bet365, scoped as Batch 7 in
`docs/adr/0002-replace-betfair-exchange-with-odds-api-io.md`. Requiring Both
Teams To Score evidence from the Exchange would be requiring proof about a
component being removed.

The underlying capability is covered by the incoming provider, not waived:
Bet365 carries both `ML` and `Both Teams To Score` on **five of five**
`Scotland - League One` fixtures for 2026-08-08, verified live on 2026-08-04.
The market therefore exists for the game; it is the Exchange that lacks it.

This is recorded as a deliberate gate amendment, made by the owner with the
evidence above, not as a passing result.

### Scheduler restored and log attestation

On 2026-08-04, at the owner's explicit direction, production was redeployed
with the three defect fixes and `SCHEDULER_ENABLED` was restored to `true`.

Deployment history for that sequence:

| Deployment | Purpose |
| --- | --- |
| `8d77e4a4-5532-4036-9d1a-7f78afc0a182` | first deployment, scheduler off |
| `68d9d234-4a3d-427a-abe0-9fe8703a555e` | carries the three fixes, scheduler still off |
| `9f7109db` | scheduler enabled |

Startup on the scheduler-enabled deployment logged `Scheduler started` after
registering its six jobs, with `Application startup complete`, no traceback,
and no configuration rejection. Railway labels the Alembic and Uvicorn startup
lines at `error` severity because those tools write to stderr; their content is
`INFO` throughout and contains no failure.

The `run_connection_warmup` job has executed successfully every ten minutes
since. A bounded review of all scheduler and Betfair activity found no
credential, session token, certificate content, connection string, or member
data. **The log attestation is satisfied.**

### Betfair is geo-blocked from Railway, and no region fixes it

The `run_refresh_slate` job fired on schedule at 11:00 UTC and failed:

```text
BetfairAuthError: Betfair login failed: BETTING_RESTRICTED_LOCATION
```

The certificate login reached Betfair and returned HTTP 200; Betfair then
refused the session on location grounds. Railway runs this service in
`europe-west4-drams3a`, which is the Netherlands, where Betfair does not
operate.

The evidence is unambiguous because it isolates location as the only variable:
the same application key, username, password, and certificate pair completed a
successful login, slate fetch, and price fetch from the owner's machine minutes
earlier the same day.

**No Railway region resolves this.** The platform offers only EU West
(Netherlands), three US regions, and Southeast Asia (Singapore). Betfair
Exchange is unavailable to all three jurisdictions, so relocating the service
cannot help.

This is the decisive argument for Batch 7. Replacing the Exchange with
`odds-api.io` was scoped for coverage; it is now also the only way the
application can obtain odds in production at all. `odds-api.io` is a data
provider rather than a betting operator and is not geo-restricted.

Note that this failure was only legible because of the certificate-login fix
made earlier the same day. The previous code discarded `loginStatus` and would
have reported the misleading `Betfair login failed: UNKNOWN`, hiding the
location cause entirely.

**Consequence for this phase:** production infrastructure is provisioned,
secured, migrated, deployed, and healthy, but the application cannot build a
slate until Batch 7 lands. No gameweek, fixture, or pick can be created before
then.

### Second defect found: competition names

The coverage probe on 2026-08-04 showed only three of the eight configured
target competitions matching Betfair's live list. Betfair carries the three
English divisions below the Premier League under **sponsored** names:

| Configured | Betfair's live name |
| --- | --- |
| `English Championship` | `English Sky Bet Championship` |
| `English League 1` | `English Sky Bet League 1` |
| `English League 2` | `English Sky Bet League 2` |

Competition matching is exact, so those three matched nothing and the
application would have been blind to the entire English Football League for the
whole season — the three divisions that supply most Saturday 15:00 kick-offs.
The constant's own comment had flagged this as pending exactly this probe.

`TARGET_COMPETITION_NAMES` now carries both the sponsored and unsponsored
spellings, and `apps/api/tests/test_betfair.py` fails if the sponsored names are
removed. Verified after the fix: the three divisions return twelve real fixtures
each across the following sixty days, beginning Saturday 2026-08-15.

### Exchange versus Sportsbook

The owner could see prices for Scottish League One on
`betfair.com/betting/football/scottish-league-one/c-109` while the API returned
nothing. The `/betting/` path is the Betfair **Sportsbook**; the Exchange lives
under `/exchange/plus/`. `SportsAPING`, which this application uses throughout,
serves the Exchange only.

The Sportsbook prices considerably more football than the Exchange, including
lower-division Scottish football. Those markets are unreachable from this
application by design, and no configuration change exposes them.

Moving to Sportsbook pricing would not be a small change. Settlement also reads
Exchange market books through `listMarketBook`, so both the pricing and the
settlement halves of the integration would need replacing, and Betfair gates
Sportsbook API access differently from Exchange access. It is recorded here as
a rejected option rather than a backlog item.

### Scottish coverage is incomplete

Only two of the four Scottish divisions exist on Betfair as of 2026-08-04:
`Scottish Premiership` (id 105) and `Scottish Championship` (id 107). League One
and League Two are absent. This is market availability rather than a naming
mismatch — the full 98-competition list contains no other `scot` entry, no
competition is labelled as a League or Division One/Two that could be them, and
probing competition ids 106 and 108-110 directly returns zero events.

Betfair appears to open lower-profile Scottish markets close to matchday: the
Championship itself had a single fixture listed across the following sixty days.
Both plausible spellings are configured speculatively, and the names must be
re-probed once those divisions appear.

This is worth flagging beyond configuration. The Betfair module's own docstring
gives Scottish lower-division pricing as the reason the integration exists, and
`test_covers_scottish_lower_league` encodes that against canned data. Against
the live API that expectation is currently unmet.

### Consequence for launch timing

The unique-selection rule `uq_picks_league_gameweek_selection` means no two
members may hold the same `(fixture, market, outcome)`. Two fixtures with Match
Odds only yields **six** distinct selections. A fifteen-member league therefore
cannot seat nine of its members on that Saturday, and would not seat them even
if Both Teams To Score were priced, which would raise the total only to ten.

This is a launch-date constraint, not a defect. Measured with the corrected
competition names using `.launch-private/weekend-fixtures.py`:

| Saturday | Qualifying 15:00 fixtures | Distinct Match Odds selections | Members seatable |
| --- | ---: | ---: | ---: |
| 2026-08-08 | 2 | 6 | 6 of 15 |
| 2026-08-15 | 25 | 75 | **15 of 15** |
| 2026-08-22 | 3 | 9 | 9 of 15 |

2026-08-15 is the first viable Saturday. The 08-22 figure is low only because
Betfair publishes roughly two to three weeks ahead, so the English divisions
below the Premier League were not yet listed for that date when measured; it
should improve nearer the time and must be re-measured rather than assumed.

Before committing to a launch Saturday, re-run the fixture report for that date
and confirm at least fifteen distinct priced selections.

## Shipment history

The two stacks ship by **different mechanisms**, which is the single most
important operational fact about this deployment:

- **Vercel** is connected to GitHub and auto-deploys `main` on every push.
- **Railway** is not connected; it moves only when `/ship-prod` runs.

Between 2026-08-04 and 2026-08-06 that gap grew to thirteen batches and broke
the Coupon tab in production. `scripts/check-deploy-drift.sh` now reports the
gap, and `/phase-closeout` step 9 runs it.

| Date | Stack | Deployment | Commit | Migration head |
| --- | --- | --- | --- | --- |
| 2026-08-03 | Railway `api` | `8d77e4a4-…` (`REMOVED`) | L4 branch tree | `004` |
| 2026-08-04 | Railway `api` | `a43dbcdc-…` (`REMOVED`) | `ea1cc9d` | `006` |
| 2026-08-06 | Railway `api` | `7a5862cb-1279-4625-b5fa-3603df64c52e` (`REMOVED`) | `aae3b51e` | `011` |
| 2026-08-06 | Vercel web | `dpl_71cUU3Tau76XgoWVZpHcxufGp8vF` | `aae3b51e` | — |
| 2026-08-15 | Railway `api` | `4f993b38-181b-4379-ad67-a51b9bdafb13` | `634467c8` | **`011`** |
| 2026-08-15 | Vercel web | `dpl_bvZ8sB5xhtrH66L7RVsVvRhx2Sjy` | `634467c8` | — |
| 2026-08-15 | Railway `api` | `df6626e0-c7cf-492e-a5aa-9fb4a6a12988` | `6fe96f0e` | `011` |
| 2026-08-15 | Vercel web | `dpl_CQoP87t1wXgnqZrrWWvzDCuXro8G` | `6fe96f0e` | — |
| 2026-08-16 | Railway `api` | `f54fa403-51bc-4fa7-ac53-e2d748bed834` | `13560cdb` | **`012`** |
| 2026-08-16 | Vercel web | `dpl_2oJN39b62QTWu1tLkctde33yasze` | `13560cdb` | — |
| 2026-08-17 | Railway `api` | `c5426392-ac0a-496d-b251-452596d490ca` | `dae9c953` (Batch 30) | `012` |
| 2026-08-18 | Railway `api` | `492037b0-5925-4c94-b59a-88fe4c17911a` | `a1f01dd` (Batches 31–32) | **`013`** |
| 2026-08-18 | Vercel web | `dpl_VAeKEfvhKUgyFDno1SkGWB5hTXTa` | `a1f01dd` | — |
| 2026-08-19 | Railway `api` | `1765f0aa-493f-4123-aeed-4657047d2ab5` | `0bc699a4` (Batch 35) | `013` |
| 2026-08-19 | Vercel web | `dpl_iH9P5dbpRRdjBo3ihXgodfdpqCDg` | `0bc699a4` | — |
| 2026-08-20 | Railway `api` | `d0660dac-5103-4f5a-89d7-aeb26d5c86da` | `2f708c82` (Batches 36–38, 41–42) | **`015`** |
| 2026-08-20 | Vercel web | `dpl_ELLXJuw66Hx47MAAyN6VJJc7Xkxh` | `2f708c82` | — |
| 2026-08-20 | Railway `api` | `5e6e522e-499b-410c-a226-f045df59246a` | `2f708c82` (config only) | `015` |
| 2026-08-20 | Vercel web | `dpl_DKaASWWLERHoihuBkZaDAAjjAjsC` | `33191ba2` (Batches 43–45) | — |
| 2026-08-20 | Railway `api` | `88c4885c-21b5-429c-9726-532a98f7859f` | `33191ba2` (Batches 43–45) | `015` |
| 2026-08-21 | Vercel web | `dpl_2PU8zAe4emT5LXWhgNefPmV4kAna` | `16a64eff` (Batch 46 + pinned deps) | — |
| 2026-08-21 | Railway `api` | `8201bfac-aa5e-45db-bb6b-15f94193d9ac` | `16a64eff` (Batch 46 + pinned deps) | `015` |
| 2026-08-21 | Vercel web | `dpl_FfGCr4FcbFaGnzaEzN33D6qAHFVE` | `1272dde` (Batches 47–48) | — |
| 2026-08-21 | Railway `api` | `854a24ec-943b-409f-97bc-4a9e6caedc1a` | `1272dde` (Batches 47–48) | `015` |
| 2026-08-21 | Railway `api` | `10fcb862-62cd-4398-81ac-8eb13ab64c53` (`REMOVED`) | `308bc163` (Batches 49, 51, 53) | `015` |
| 2026-08-22 | Vercel web | `dpl_2wZLwfKo5tUostnfggM8JhanGvoH` | `87cae2e7` (review + Batches 54–62) | — |
| 2026-08-22 | Railway `api` | `3de32d48-66f3-4df8-a1a4-548dbbf40e36` | `87cae2e7` (Batches 56–59) | `015` |
| 2026-08-22 | Vercel web | `dpl_3hnnyDkhAzoasUgiodL7sRL3H1yN` | `b9e78fa` (odds hotfix) | — |
| 2026-08-22 | Railway `api` | `b96c15f4-2fdf-4f26-81ba-75b694af3765` | `b9e78fa` (odds hotfix) | `015` |
| 2026-08-22 | Vercel web | `dpl_CT48uzP7g4LA1VFp4ZhKDbr6eZ6k` | `82a7a120` (Batch 64 + three-bug fix) | — |
| 2026-08-22 | Railway `api` | `5af73dae-58a3-4574-b28b-a70166fe04a3` (`REMOVED`) | `82a7a120` (Batch 64 + three-bug fix) | `015` |
| 2026-08-24 | Vercel web | `dpl_52QhjHArVNNyof4mFksBJuyFXVyz` | `df8304f` (Batches 65–67, 69–72) | — |
| 2026-08-24 | Railway `api` | `e2cbbf2d-0626-4fdb-b2c2-c348d97165d8` (`REMOVED`) | `df8304f` (Batches 65–67, 69–72) | **`016`** |
| 2026-08-24 | Vercel web | `dpl_ALgZHtgeDFXGVWD73m3rVH164txg` | `18dfb9f` (Batch 68 backfill module) | — |
| 2026-08-24 | Railway `api` | `5922cf17-1767-4ab8-b225-9c0d2fd6b44f` | `18dfb9f` (Batch 68 backfill module) | `016` |
| 2026-08-24 | Vercel web | `dpl_4omNbVGwXhBM8hRZAQ2cESTbND86` | `af50d22` (Batch 68 close-out, docs only) | — |
| 2026-08-25 | Railway `api` | `a5728aa4-8ac2-4a69-8d56-aaed9b1b9e7d` (`REMOVED`) | `18dfb9f` (redeploy, no new commit) | `016` |
| 2026-08-25 | Railway `api` | `691128d6-619f-4b8c-949c-af3667c6e50b` (`REMOVED`) | `18dfb9f` (redeploy, no new commit) | `016` |
| 2026-08-26 | Vercel web | `dpl_6co4m3VtCnLMz1JPJY5GYdXUiezH` | `a7573e32` (Batches 61, 73–76) | — |
| 2026-08-26 | Railway `api` | `53a76dcd-ece2-4813-80a4-3f81739467d9` | `a7573e32` (Batches 61, 73–76) | `016` |
| 2026-08-26 | Railway `api` | `a8ab5234-06c2-41d3-8358-405d95910d15` | `f41a383a` (Batches 79–81) | `016` |
| 2026-08-27 | Vercel web | `dpl_AA5mjrASLwSikRYYxuYHtC1Xajcm` | `3cb8b4f1` (Batches 82–85) | — |
| 2026-08-27 | Railway `api` | `caeb17c2-732c-4195-9322-e7b84e7db3d8` | `3cb8b4f1` (Batches 82–85) | **`017`** |
| … | … | … | … | … |
| 2026-09-06 | Vercel web | `dpl_6Qvw3kDe8epXjinnGq3n4gQ4MTgs` | `4fb18923` (Batch 114) | — |
| 2026-09-06 | Railway `api` | `45bca567-03bb-48a8-b1da-e2e8f9ff13a1` | `4fb18923` (Batch 114) | **`023`** |
| 2026-09-06 | Railway `api` | `aadbc897-7e8b-415c-aab3-0138cf4ec2a1` | `4fb18923` (retire TTL overrides) | `023` |
| 2026-09-12 | Railway `api` | `f4a2b87b-9732-4188-9180-90fa6673b67f` | `7dd8f3df` / `87cae2e7` era | `025` |
| 2026-09-23 | Railway `api` | `1ead8cc4-8249-4d71-96e6-e3ae9441076b` | `f5136b1b` (Batch 123) | `025` |
| 2026-09-23 | Railway `api` | `bdceb421-fb25-446c-99ca-711bc62db9ce` | `4b84b193` (Batch 124) | `025` |
| 2026-09-23 | Railway `api` | `031548df-5d29-434d-bda1-16b31ba2a4a2` | `07e77ce0` (Batches 125, 126) | `025` |
| 2026-09-23 | Railway `api` | `91f2ce51-87d0-4082-a3a4-ec56363b1d62` | `ac54a71b` (Batches 141, 143) | `025` |
| 2026-09-23 | Railway `api` | `1d73c835-17d5-434a-b6d7-091d562668a1` | `ec5d9223` (Phase 5: 159, 160, 161, 133, 162, 129, 147) | `025` |
| 2026-09-23 | Vercel web | `dpl_41q5xerBMkH2R8fVy1MPiofAGe7D` | `ec5d9223` | — |
| 2026-09-23 | Railway `api` | `adc3c65e-8bca-4ae5-8a66-0ac270af089a` | `42e79d8b` (Phase 6: 130, 131, 132, 156, 157) | `025` |
| 2026-09-23 | Vercel web | `dpl_D8ssU6XvfEaDZFvbFpsFLccFSths` | `42e79d8b` | — |
| 2026-09-24 | Railway `api` | `8701d8c3-7102-4fa5-a108-515bd762937e` | `13431987` (Phase 7: 144, 145, 146, 128) | **`026`** |

The 2026-08-19 shipment carries Batch 35 and is the **first API deployment since
`013` that applies no migration**, which is what restores the rollback target the
entry below had recorded as absent. Its Vercel row is the GitHub-linked
auto-deploy, which already held the stable alias when `/ship-prod` ran, so
section 4 was skipped by design; the deployment's `githubCommitSha` was read from
the Vercel API to confirm it carried the shipped commit rather than inferred from
timing.

The 2026-08-20 shipment carries Batches 36–38 and 41–42 and applies **two**
revisions, `014` and `015` — the first two-revision shipment since `007`–`011`.
Its rollback baselines were Railway `1765f0aa-493f-4123-aeed-4657047d2ab5` and
Vercel `dpl_8JMd9jWaxzAmWgM1tu1HK1RdyqQ8`; **the Railway one is now unusable**,
per the forward recovery plan above, because a pre-`014` image cannot boot
against a database stamped `015`. Section 4 was skipped by design again — the
GitHub auto-deploy already held the stable alias. Post-deploy verification:
`/health` reports sha `2f708c82` and migration `015`, `/health/ready` agrees at
`015` with `db: ok`, and `014`'s backfill was confirmed by
`SELECT count(*) FROM gameweeks WHERE number IS NULL` returning 0.

The 2026-08-21 `308bc163` shipment (Batches 49, 51, 53) was made from a separate
session and **its row was never added here**, so the table was stale when the next
shipment's preflight read it. Both rows are backfilled above. If a shipment ends
without updating this table, the next one starts from a wrong baseline.

The 2026-08-22 shipment carries Batches 56–59 and applies **no migration** — head
stays `015`, which is what keeps `10fcb862-62cd-4398-81ac-8eb13ab64c53` usable as a
rollback target rather than merely recorded as one. Section 4 was skipped by design
for the fourth time running: Vercel's GitHub integration had already built
`87cae2e7` and the stable alias resolved to `dpl_2wZLwfKo5tUostnfggM8JhanGvoH`,
confirmed with `vercel inspect` on the alias rather than inferred from timing.

Its content is the 2026-08-22 review (`docs/review/2026-08-22/`): the backend half
is a PIN change that now revokes every session, a reset request that reaches an
admin, a lockout that decays, `X-Forwarded-For` read from the right so the IP rate
limits are no longer bypassable, refresh-token reuse detection, correlation-ID
validation, nightly `refresh_tokens` pruning, a weak-PIN blocklist,
`Cache-Control: no-store`, two endpoints that answered 500 to a malformed UUID, a
deadline re-checked after the odds fetch, and `cryptography` raised to 48.0.1.

Post-deploy verification: `/health` reports sha `87cae2e7` and migration `015`,
`/health/ready` agrees at `015` with `db: ok`, RLS is on all 18 public tables with
zero grants to `anon`/`authenticated`/`PUBLIC`, and the CORS preflight from the
stable origin returns 200 with credentials while a foreign origin is refused. Three
of the shipped behaviours were confirmed live on production by read-only request
rather than inferred from the sha: `Cache-Control: no-store` is present, a 311-character
`X-Correlation-ID` comes back as a fresh 36-character UUID, and a well-formed UUID
still round-trips.

The 2026-08-21 shipment carries Batch 46 (the FotMob adapter, shipping **dark** —
`FOOTBALL_DATA_PROVIDER` is still `none`) and the pinned dependency closure. It
applies no migration, so head stays `015` and `88c4885c` remains a bootable
rollback target. It is the **first shipment whose dependency set is fully
pinned**: `apps/api/requirements.txt` is now a generated universal lock over 75
packages, so this image can be rebuilt byte-for-byte.

Notable by contrast with the previous one: build to `SUCCESS` took **90 seconds**,
against 91 minutes the day before. Railway's deploy pause had lifted, and the
changed `requirements.txt` did not cost a slow pip layer. Post-deploy checks:
`/health` reports `16a64eff` at `015`, `/health/ready` agrees with `db: ok`,
`/config` is auth-gated at 403, the SPA root and a deep link serve the same asset
with identical headers, and an `OPTIONS` preflight returns the exact stable web
origin with credentials enabled. Inside the container the pinned
`cryptography 46.0.3`, `pillow 12.3.0` and `pywebpush` all import, the FotMob
adapter loads and is selectable, and the live slate returns 137 fixtures with 115
priced and 489 selections. A 314-line log review found zero secret-shaped matches
and zero errors.

The 2026-08-21 shipment of `1272dde` carries Batch 47 (a new league's rounds
populate immediately from the shared fixture pool instead of waiting for the
06:00 sweep) and Batch 48 (the pick screen serves stale cached odds rather than
a 500 when the provider refuses, and stops retrying a `429`). Neither batch
touches the schema, so head stays `015` and `4b79e0a0` (see rollback baselines
above) remains a bootable target. Vercel had already auto-deployed this commit
before the API shipped, so section 4 was a no-op — confirmed by reading
`githubCommitSha` from the Vercel API rather than inferring it from timing.
Post-deploy checks: `/health` reports `1272dde` at `015`, `/health/ready`
agrees with `db: ok`, the stable web root and a deep link return `200` with
identical SPA asset and headers, and an `OPTIONS` preflight from the exact
stable origin returns `200` with credentials enabled while a foreign origin is
rejected with `400`. Startup logged a clean Alembic run, `Scheduler started`,
and `Application startup complete`; a 33-line bounded log review found zero
error/traceback and zero secret-shaped matches.

The third 2026-08-20 shipment carries Batches 43–45 at `33191ba2` and **applies
no migration** — head stays `015`, so `/ship-prod` step 1.7's forward-recovery-
plan gate did not apply, and by the rule below this shipment *restores* a
bootable rollback target rather than emptying the row. Its baselines were Railway
`5e6e522e-…` and Vercel `dpl_HTJAyWKLcyfjAUi21PgJpZFUvVqf`. Section 4 was skipped
by design for the third time running: the GitHub auto-deploy already held the
stable alias, confirmed by reading `githubCommitSha` from the Vercel API rather
than inferring it from timing.

**This shipment is the one that got stuck, and the cause was Railway, not the
build.** The deployment was uploaded at 15:39, built by 15:47:25, and its
container started cleanly at 15:47:35 — but the `HEALTHCHECK` deployment event
sat at `completedAt: null` for **83 minutes**, past its own
`healthcheckTimeout = 300`, before completing at 17:10:21. The container was
demonstrably alive throughout: its 10-minute `run_connection_warmup` job reached
the database at 15:48:05 and 15:58:05 with no errors, restarts or `SIGTERM`. What
named the cause was attempting a retry, which the CLI refused outright:

```
{"code":"UPLOAD_FAILED","error":"Deploys have been paused due to an upstream issue"}
```

Three things to carry forward from that.

1. **A hung `HEALTHCHECK` event with a healthy container means look at the
   platform, not the image.** `railway api` on `deploymentEvents` gives the
   per-step breakdown (`SNAPSHOT_CODE`, `BUILD_IMAGE`, `CREATE_CONTAINER`,
   `HEALTHCHECK`) with `createdAt`/`completedAt`, which localises a stall in one
   query. `deployment list` shows only `DEPLOYING` and cannot.
2. **A paused deploy leaves two containers running, both with
   `SCHEDULER_ENABLED=true`** — against the "exactly one scheduler" invariant L3
   and L4 both rest on. Nothing double-fired here, because the only job to reach
   its trigger in the window was the 10-minute warmup, and the hourly
   open/lock sweeps are idempotent status transitions. A longer stall reaching
   the 11:00 pick reminders *would* have double-notified every member. The state
   resolved itself when `88c4885c` promoted and `5e6e522e` went `REMOVED`.
3. **The build was slow for a legitimate reason**, unrelated to the stall:
   Batch 44 adds `pillow` to `apps/api/requirements.txt`, which invalidated the
   pip layer, so `BUILD_IMAGE` took 4m50s against the usual ~2m. Expect that once
   per dependency change, not per shipment.

The second 2026-08-20 Railway entry, `5e6e522e-…`, is **not a shipment**. It is
the redeploy Railway mints when a variable changes: `FOOTBALL_DATA_PROVIDER` was
set from `apifootball` to `none` by owner decision that afternoon. Same commit,
same image, same migration head — only the configuration differs. It is recorded
here because **it, not `d0660dac-…`, is the rollback baseline the next
`/ship-prod` must capture**; rolling back to `d0660dac-…` would silently restore
`apifootball` along with the code.

The reason for the change: api-football's **Free** plan (active to 2027-07-24)
does not carry the current season. The season is derived from today, so the
2026-08-20 sweep asked for `2026` and every one of the 21 competitions on the
card failed — 18 rejected at `/standings` with *"Free plans do not have access to
this season, try from 2022 to 2024"*, and 3 cups (`england-efl-cup`,
`scotland-league-cup-group-c`, `england-amateur-u21-premier-league-cup-group-g`)
never resolving a competition id. `teams`, `standings`, `matches` and
`team_aliases` were all empty and had never held a row; the long-suspected
team-matching defect was this all along, because `/standings` fails before any
team is stored and `candidates=0` follows from an empty table. Pinning
`FOOTBALL_SEASON` to a supported season was rejected — it would show 2024/25
tables and form against 2026/27 fixtures, and silently wrong data is worse for
members than none.

With the provider `none`, `run_sync_football_data` takes its documented early
return: verified in production after the redeploy, the job logs `football data
sync skipped: no provider configured` and exits `0`. Reversing the decision is
one variable. Note the failed sweep cost **2 requests, not ~40** — api-football
does not charge plan-rejected calls against the daily allowance, so the
scheduler runbook's *"a failed run still spends what it sent"* is pessimistic for
this particular failure mode.

Redaction was confirmed end to end in production the same afternoon, after the
owner rotated the odds-api.io key — and the confirmation the previous session
promised ("production confirms on the next odds call") **would never have
arrived**, because `configure_logging` quiets `httpx` and `httpcore` to
`WARNING`, so a normal odds call emits no request line and therefore no
redaction marker. Zero markers is the correct steady state, not a pending gap.
What was run instead: one live `/leagues` call inside the production container
with the root handler's stream swapped for an in-memory buffer *before* the
request, so nothing could reach stdout either way. With `httpx` deliberately
forced back to `INFO`, the request line was emitted, the URL did carry
`apiKey=`, the raw key appeared **0** times and `<redacted>` appeared **1** time.
That call also proved the rotated key valid in production — 63 UK competitions
returned — which nothing had verified until then.

One verification the platform would not give: Railway's deployment list returns
only `createdAt`, `id`, `meta` and `status` for the newest entry, with no
`serviceInstance` snapshot, so the per-deployment replica/region/sleep metadata
could not be read back directly. It is attested instead by `railway.toml` (which
declares one replica in `europe-west4-drams3a`, sleep disabled, IPv6 egress on,
healthcheck `/api/v1/health/ready`), by `ci-local.sh`'s deployment-config
assertions passing against it, and by a live pre-deploy read of the running
service instance that matched exactly. CPU and memory limits are not declared in
`railway.toml` and read as `limitOverride: null` — plan defaults, not confirmed
as 0.25 vCPU / 500 MB.

The 2026-08-18 shipment carries Batch 31 (settlement cost) and Batch 32
(per-league notification mute, migration `013`) to production in one API
deployment, since neither had shipped before it. The Vercel CLI reported a
client-side `FetchError: … EPIPE` mid-upload; the deployment nonetheless
completed server-side, reached `Ready`, and already held the stable alias by
the time this was investigated — confirmed by fetching the live
`SettingsPage` chunk and finding Batch 32's `Per-league reminders` /
`league_mutes` strings in it, not by trusting the CLI's own exit status.
GitHub's auto-deploy of the same push had not fired after 20+ minutes, which
is why the explicit CLI path (section 4) was used rather than skipped.

The 2026-08-15 shipment closed a nine-day reporting gap rather than a drift.
Investigation that morning confirmed against Railway's GraphQL API that
`7a5862cb` was still current and carried `aae3b51e`, so the API had never fallen
behind; `/health` reported `sha: unknown` only because that image predated the
`/ship-prod` step that stamps `RAILWAY_GIT_COMMIT_SHA`. A blank `sha` is a
reporting gap, not evidence of drift — but it is indistinguishable from one from
the outside, which is why `/health` now also reports the migration head bundled
in the image. Since this shipment `/health` reports the exact commit and
`check-deploy-drift.sh` answers from tier 1: `in sync`, exit 0.

The 2026-08-16 Vercel deployment was **not** minted by `/ship-prod`. It is the
GitHub-linked auto-deploy of the same push, which already held the stable alias
by the time the API shipped; section 4 was skipped by design that day. The
2026-08-18 Vercel deployment, by contrast, *was* minted by `/ship-prod` — the
GitHub auto-deploy did not fire within the workflow's window, so section 4's
explicit CLI path ran instead (see above).

### 2026-08-22 — `82a7a120`, the three-bug fix (no migration)

Source commit `82a7a120`, on `origin/main`, gate green (`scripts/ci-local.sh`,
11 checks, 745 backend tests against real PostgreSQL) with a GitHub Actions
`Quality` run present and successful for the commit. **This shipment carried two
merges, not one:** Batch 64 (`5d2a9645`, the FotMob card cross-check) had merged
but never shipped, so the deployed API was still `a8866f32` from the Batch 63
shipment. Both reached production together.

Railway `5af73dae-58a3-4574-b28b-a70166fe04a3`, `SUCCESS`. Its predecessor —
this shipment's rollback baseline — is `b11eae41-ce5c-462b-a7c8-c1a4072e26a1`,
which was serving `a8866f32` at head `015`. **No Alembic revision**, so head
stays `015` and no forward recovery plan was required; `b11eae41` bundles the
same head and can boot.

Section 4 was skipped by design: the GitHub integration had already built
`82a7a120` as `dpl_CT48uzP7g4LA1VFp4ZhKDbr6eZ6k`, whose `githubCommitSha` was
read from the Vercel API rather than inferred from timing, and which already
held the stable alias. Its predecessor is `dpl_CPg2f2MLDACo7W4Y3xaxor8qcXei`.

Its content: three bugs reported from use. The first was **not a defect** —
every league is on `pick_scope = 'selection'`, where a claim takes one outcome
and the rest of the game stays open. The owner wants one member per game, which
is a settings change; what shipped is the bug that switching would have exposed.
The slate marked *every* selection on a game the caller holds as `mine`, so a
client greys out the whole game and the one member entitled to move between its
markets could not, while the "my pick" banner named whichever selection was
priced first. `_selection_options` now blocks only on a holder who is somebody
else, matching `_claim_conflict`, with the exact holder of a selection
outranking the fixture-level blocker — which matters because a league switched
from `selection` to `fixture` keeps rows written under the old rule. The other
two are web-only: both join paths left the cached `['leagues', 'mine']` list in
place, so a new member landed on "You're not in a league yet"; and Football
Stats ordered competitions differently from the coupon.

Post-deploy verification: `/health` reports sha `82a7a120` and migration `015`,
`/health/ready` agrees at `015` with `db: ok`, the deployment manifest confirms
exactly one replica in `europe-west4-drams3a` with serverless sleep disabled,
IPv6 egress enabled and healthcheck `/api/v1/health/ready` (`limitOverride:
null`, i.e. plan defaults rather than a pinned 0.25 vCPU / 500 MB), RLS is on
all 18 public tables with zero grants to `anon`/`authenticated`/`PUBLIC`, the
deployment log carries 0 genuine errors and 0 secret-leak hits, the stable web
root and a SPA deep link both return 200 with identical bytes and the three
committed headers, the CORS preflight from
`https://the-coupon-production.vercel.app` returns 200 with that exact origin
and credentials enabled, and `/api/docs` still 404s.

> **Log scanning reads `event`, not `message`.** structlog writes its content to
> `event` and leaves `message` empty, so a scan of `message` alone inspects none
> of the application's own lines — it silently passed over `scheduler started`
> and every apscheduler line here before the scan was widened to the whole
> record. Railway also tags uvicorn's and alembic's stderr as `level=error`, so
> six `INFO:` lines present as errors and are not. Scan whole records and
> classify by content, not by level.

> **The 2026-08-22 owner action is still owed** — rotate the production database
> password for `pugujiiojitstkilphrz` and update Railway's `DATABASE_URL`. This
> shipment's RLS recheck was run through an asyncpg client that never renders
> the DSN, so it did not repeat the exposure, but the leaked value is unchanged
> and still live.

### 2026-09-12 — `7dd8f3df`, Batches 119, 118 and 117 (no migration)

Source commit `7dd8f3df`, on `origin/main`, gate green (`scripts/ci-local.sh`, 11
checks) on the exact commit shipped, with a GitHub Actions `Quality` run present
and successful for it (`34673306176`). **Three merges reached production
together** — 119 (`f69b5fe`, API), 118 (`a29662a`, web) and 117 (`bf87f0a`,
both) — and the deployed API had been `4fb18923` since 2026-09-06.

**No Alembic revision**, deliberately. Batch 116 introduces `024` and was
sequenced *after* this shipment for exactly that reason: a migration is
irreversible in this deployment, so keeping head at `023` is what leaves a
rollback available for the three batches that shipped here.

**This shipment ran section 3's IaC step, which the 2026-09-06 one skipped.** The
plan was `0 to add, 2 to change, 0 to destroy` — `build.nixpacksConfigPath`
`null → "nixpacks.toml"`, and `deploy.numReplicas` / `restartPolicyType` /
`sleepApplication` `null → 1 / ON_FAILURE / false` — i.e. writing the values the
running deployment already used onto the service instance, deleting nothing. The
2026-09-06 plan was refused because it wanted to delete two `ODDS_CACHE_*`
variables; those are gone from production now, so the plan came back clean.

The apply minted deployment `387ecc59-02b3-471b-b41b-53636a0e18e1`, which was
polled to `SUCCESS` before any source was uploaded — it rebuilt the *previous*
commit, so `/health` still read `4fb18923` at `023` throughout. That serialization
matters because both images run boot migrations and the scheduler.

Railway `f5113599-b122-45a5-8d0a-4251f8142c02`, `SUCCESS`. **Its predecessor —
this shipment's rollback baseline — is `387ecc59-02b3-471b-b41b-53636a0e18e1`,
not the `aadbc897-7e8b-415c-aab3-0138cf4ec2a1` captured during preflight.** The
IaC apply superseded `aadbc897` and marked it `REMOVED` between the capture and
the upload; `387ecc59` is the image that was actually live immediately before,
it bundles head `023`, and the database is stamped `023`, so it can boot. Recorded
rather than glossed: a baseline captured at step 8 of the preflight is stale the
moment section 3's own IaC step deploys, and this is the first shipment where
those two steps both ran.

Section 4 was skipped by design: the GitHub integration had already built
`7dd8f3df` as `dpl_HyYfUea9iFWuoZnHbSKq9i2CniyU`, confirmed by running
`vercel inspect` against the stable alias rather than inferring from timing, and
it already held `https://the-coupon-production.vercel.app`. Its predecessor is
`dpl_3ksKh47MDm7rjDB3VanSZWGLKKVQ`.

Its content: Batch 119 is the fix for a week in which **no scheduled job created a
round at all** — discovery cost `2 windows x 2 dates x 67 competitions = 268`
requests against a 100/hour plan, took a `429` partway through every morning, and
rolled back everything it had already bought. Batch 118 rewrote the invite message
and the landing surface. Batch 117 names the round the home card is asking about
and puts the coupon at the top of the coupon page.

Post-deploy verification: `/health` reports sha `7dd8f3df` and migration `023`,
`/health/ready` agrees at `023` with `db: ok`, the deployment manifest confirms
exactly one replica in `europe-west4-drams3a` with serverless sleep disabled,
IPv6 egress enabled, `limitOverride` 0.25 vCPU / 500 MB and healthcheck
`/api/v1/health/ready`, the bounded deployment log carries 0 genuine errors, 0
`5xx` and 0 secret-pattern hits across 47 records, the stable web root and a SPA
deep link both return 200 with identical bytes and all three committed headers,
the CORS preflight from `https://the-coupon-production.vercel.app` returns 200
with that exact origin and credentials enabled, `/api/docs` still 404s, and
`check-deploy-drift.sh` reports `in sync`.

**The live pricing check was run before and after**, against the same ten fixtures
of 2-1 Hibs's 12 September round — one `/odds/multi` request each time, 7 of 10
priced, no `429` and no `400 One or more eventIds not found` either side. The
round itself was read-only throughout: gameweek 6, 179 fixtures, created
2026-09-11 22:28:36 by hand, and `open` by the time the shipment finished because
its 02:00 UTC pick-opening had passed.

> **The 2026-08-22 owner action is still owed** — rotate the production database
> password for `pugujiiojitstkilphrz` and update Railway's `DATABASE_URL`. Every
> database read in this shipment went through an asyncpg client that never renders
> the DSN, so it did not repeat the exposure, but the leaked value is unchanged
> and still live.

### Current rollback baselines

Updated after the 2026-08-21 shipment of `1272dde` (Batches 47–48, no
migration).

| Stack | Roll back to |
| --- | --- |
| Railway `api` | `4b79e0a0-293f-4afd-a220-e00b346998d0`, the predecessor of the live `854a24ec`. **Available** — it bundles head `015`, the same head the database is stamped at, so it can boot. Stable until the next `/ship-prod`. |
| Vercel web | *The immediate predecessor of whatever is live* — read it, do not trust an id written here. As of 2026-08-21 11:41 that is `dpl_CyJqDtkZti7JA67KHYFu2HV6zG5v`, behind the live `dpl_FfGCr4FcbFaGnzaEzN33D6qAHFVE` — which is itself the docs commit recording this shipment, and will be superseded by the next push. Read the pair; do not trust these two ids. — and the commit recording this paragraph will already have superseded both. |

`4b79e0a0`, not the previously-recorded `8201bfac`, was the deployment actually
live immediately before this shipment. Between the 08-21 `16a64eff` shipment
recorded above and this one, Railway shows two further deployments at the same
commit and head (`da7acc90` at 08:20:34 and `a137f792` at 08:23:05, both
`reason: redeploy`, both now `REMOVED`) culminating in `4b79e0a0` at 08:28:04.
Same image, same commit, same migration head throughout — nothing shipped
between them — but the cause of the redeploys is not established from the
Railway API available here. Recorded rather than glossed, per the standing
rule that a written id is a snapshot, not a durable fact: read the live pair
before trusting either.

**The two rows age differently, and the Vercel one cannot be pinned.** The API
deploys only by CLI, so its baseline moves only when `/ship-prod` runs. The web
project is GitHub-connected and mints a production deployment on *every* push to
`main` — including doc-only and test-only commits that change no bundle. So the
Vercel id above is a snapshot with a timestamp, not a durable fact: the id this
section carried before (`dpl_3hX34stqNHZQQ7jeaqv9RNEek5re`) was two deployments
stale by the time anyone read it. Read the current pair before rolling back:

```bash
vercel ls the-coupon-production --prod --scope team_MVQMOaFtYHlwO5QVzSOZQ0Ud
```

Vercel marks only the two most recent production deployments
`isRollbackCandidate: true`, so in practice the target is always the immediate
predecessor and there is nothing to look up beyond those two.

**The API rollback is available, and the prediction pattern has now run twice.**
It goes absent whenever a migrating shipment lands, because rollback needs a
*second* deployment at the live head. It went absent at `013`, was restored by
Batch 35, went absent again when `014`/`015` shipped on 2026-08-20 leaving
`d0660dac` as the only image at head `015`, and the 2026-08-20 shipment of
Batches 43–45 restored it: that shipment applied no migration, so `5e6e522e`
(and `88c4885c` behind it) are further images at head `015`. **The next shipment
that migrates empties this row again**, and the one after that restores it.

The reason is the boot sequence, not the schema. `nixpacks.toml` starts with
`alembic upgrade head && uvicorn ...`, and an image ships only the migration
scripts that existed when it was built. Started against a database stamped `015`,
a pre-`014` image cannot resolve the revision at all — it fails with
`Can't locate revision identified by '015'`, the `&&` chain stops, uvicorn never
starts, and the healthcheck fails. **This holds regardless of what is in the
tables**, so it is not something a data fix can unlock. Do not attempt a Railway
rollback to `1765f0aa`, `492037b0`, `c5426392`, `f54fa403`, or anything older;
they will fail their healthcheck rather than serve. `5e6e522e` is safe for
exactly one reason — it bundles `015`.

One caveat this shipment added: `5e6e522e` is the **config-only** redeploy that
carries `FOOTBALL_DATA_PROVIDER=none`, so rolling back to it preserves the owner's
2026-08-20 decision. That is the right target for exactly that reason — see the
entry above about why `d0660dac` is not.

Where rollback is unavailable, recovery is forward-only per the approved plan for
`013` above: the feature is already off by default (`notification_muted = false`
everywhere), so there is no opt-in to clear; ship a corrected image at head `013`
or higher.

Note also that a `REMOVED` Railway deployment may have had its image pruned, and
`canRedeploy: true` is reported even for deployments that could not possibly
restore — it is not evidence of anything.

**Vercel rollback is unaffected and remains available.** The web app degrades
independently of the API, and the API is never behind it — `/ship-prod` deploys
the API from a commit `main` already carries — so an older bundle still finds
every field and endpoint it expects. Verified 2026-08-16; the mechanics of
picking the target are in the baselines table above.

Rollback reverts application deployments only. Under the 2026-07-30 backup
deferral there is no database restore path at all, so rollback must never assume
a recoverable database and never downgrades it. A migration incompatible with
the previous application requires a separately reviewed forward recovery plan,
written before the migration ships rather than after it fails — as was done for
`007`–`011` before the 2026-08-06 shipment, and for `012` before the 2026-08-16
one.

### Pre-migration snapshot, 2026-08-06

Because there is no backup, a targeted logical snapshot of the four tables `009`
rewrites (`leagues`, `gameweeks`, `fixtures`, `picks` — 134 rows) was taken
immediately before the shipment and kept outside the repository at
`~/the-coupon-snapshots/`. Note that `pg_dump` was unusable here: production runs
PostgreSQL 17.6, no SSL-capable `pg_dump` is installed on the operator's machine,
and the copy bundled with `pgserver` is both older and compiled without SSL. The
snapshot was taken over `asyncpg` instead.

### Forward recovery plan — migration `012`, Batch 27

**Status: reviewed and approved by the owner, 2026-08-16. Cleared to ship.**

Required by `/ship-prod` step 1.7 before `012` may be deployed. Production is at
head `011` (deployment `6fe96f0e`); this shipment moves it to `012`.

**No pre-migration snapshot is needed.** Unlike `009`, `012` rewrites no data: it
adds two nullable columns, one `CHECK`, and one enum value. Every existing row is
left byte-for-byte as it was, and `NULL` on both new columns is exactly the
pre-batch behaviour, which is why the migration carries no backfill.

**API rollback is unavailable the moment `012` applies, and not for a data
reason.** `nixpacks.toml` boots with
`alembic upgrade head && uvicorn ...`, and every pre-`012` image ships migration
scripts `001`–`011` only. Started against a database stamped `012`, that image's
Alembic cannot resolve the revision at all — it fails with `Can't locate revision
identified by '012'`, the `&&` chain stops, uvicorn never starts, and the
healthcheck fails. This is the fix-forward-only state the rollback baseline
section already predicted for the first shipment past `011`. It holds regardless
of what is in the tables, so **do not attempt a Railway rollback to a pre-`012`
deployment after this ships.** Vercel rollback is unaffected and stays available;
the web app degrades independently.

Recovery is therefore forward-only, in increasing order of cost:

1. **Disable the feature without deploying.** The whole batch is inert while no
   league opts in, so returning to pre-batch behaviour needs no code:

   ```sql
   UPDATE leagues   SET pick_open_offset_minutes = NULL;
   UPDATE gameweeks SET status = 'open' WHERE status = 'scheduled';
   ```

   The second statement is the same mapping `012`'s own downgrade applies, and
   the pre-batch reading of such a round: it exists, so it is claimable. The
   consequence is that members may claim earlier than an admin announced —
   degraded, not broken. Order matters: clearing the offsets first stops
   `sync_slate` writing new `scheduled` rows behind the second statement.

2. **Deploy a corrected image at head `012` or higher.** The normal path for an
   application defect. `012` stays applied.

3. **Never run `alembic downgrade` against production.** `012`'s downgrade
   rebuilds `gameweek_status` to drop `'scheduled'`, because PostgreSQL has no
   `DROP VALUE`. It is written for local and staging use and is not part of any
   production procedure.

**Data compatibility, for completeness.** Were the boot-migration problem solved
by other means, `012` is otherwise backward-compatible with the `011`
application: it ignores both new columns, and the `CHECK` exempts `NULL` on a
column it never writes. The single incompatibility is `gameweek_status` gaining
`'scheduled'`, which the `011` app's `StrEnum` cannot deserialise — but only rows
the *new* app writes can ever hold it, and only after an admin sets
`pick_open_offset_minutes` and a round is then discovered ahead of its opening.
Step 1 above clears exactly those rows.

### Forward recovery plan — migration `013`, Batch 32

**Status: reviewed and approved by the owner, 2026-08-18. Cleared to ship.**

Required by `/ship-prod` step 1.7 before `013` may be deployed. Production is at
head `012` (deployment `f54fa403`); this shipment moves it to `013`.

**No pre-migration snapshot is needed.** `013` adds one column,
`league_memberships.notification_muted` (boolean, `NOT NULL`, `server_default
false`). Every existing row is written `false` on the same additive terms as
`012`'s two nullable columns — no backfill, no data rewritten.

**API rollback is unavailable the moment `013` applies, and not for a data
reason** — the same boot-sequence fact recorded for `012`. `nixpacks.toml` boots
with `alembic upgrade head && uvicorn ...`, and every pre-`013` image ships
migration scripts `001`–`012` only. Started against a database stamped `013`,
that image's Alembic cannot resolve the revision at all — it fails with `Can't
locate revision identified by '013'`, the `&&` chain stops, uvicorn never
starts, and the healthcheck fails. This holds regardless of table contents, so
**do not attempt a Railway rollback to a pre-`013` deployment after this
ships.** Vercel rollback is unaffected and stays available.

Recovery is therefore forward-only, in increasing order of cost:

1. **Disable the feature without deploying.** The behavior is already fully off
   by default — `notification_muted` is `false` on every existing row, and
   nothing in this batch flips it except an explicit member action. If a row
   is muted incorrectly:

   ```sql
   UPDATE league_memberships SET notification_muted = false;
   ```

   Safe and reversible at the data level; it does not touch any other column.

2. **Deploy a corrected image at head `013` or higher.** The normal path for an
   application defect. `013` stays applied.

3. **Never run `alembic downgrade` against production.** `013`'s downgrade
   drops the column outright, which destroys any state written to it since —
   unlike `012`'s enum-remap downgrade, this one is not merely unused, it is
   actively destructive. It is written for local and staging use only.

**Data compatibility, for completeness.** Were the boot-migration problem
solved by other means, `013` is otherwise fully backward-compatible with the
`012` application: the old app never references the new column, reads or
writes it nowhere, so existing behavior is unaffected either way.

### Forward recovery plan — migrations `014` and `015`, Batches 41 and 42

**Status: reviewed and approved by the owner, 2026-08-20. Cleared to ship.**

Required before `014` and `015` may be deployed. Production is at head `013`
(confirmed directly, 2026-08-20); this shipment moves it to `015` — the first
two-revision shipment since `007`–`011`.

**No pre-migration snapshot is needed, and the database is small enough to say
so with confidence.** Measured 2026-08-20: 4 `gameweeks`, 2 `leagues`, 1
`profiles`, 1 `picks`.

* `015` adds one nullable column, `profiles.avatar_url` (varchar(500)), with no
  backfill — the same additive terms as `012` and `013`.
* `014` adds one nullable column, `gameweeks.number` (integer), **and unlike any
  migration before it, writes data**. That difference is worth naming rather
  than glossing: the `UPDATE` sets a column that did not exist a statement
  earlier, so it cannot destroy or overwrite anything. It touches 4 rows. No
  other column is read or written.

**API rollback is unavailable the moment `014` applies, and not for a data
reason** — the same boot-sequence fact recorded for `012` and `013`.
`nixpacks.toml` boots with `alembic upgrade head && uvicorn ...`, and every
pre-`014` image ships migration scripts `001`–`013` only. Started against a
database stamped `015`, that image's Alembic cannot resolve the revision at all,
the `&&` chain stops, uvicorn never starts, and the healthcheck fails. **Do not
attempt a Railway rollback to a pre-`014` deployment after this ships.** Vercel
rollback is unaffected and stays available.

Recovery is therefore forward-only, in increasing order of cost:

1. **Disable either feature without deploying.** Both are inert at the data
   level, and nulling the new column is a complete revert to pre-batch
   behaviour rather than a partial one.

   ```sql
   -- Batch 41: every surface falls back to the round's date, which is exactly
   -- what it showed before. `roundName` treats a missing number as "label by date".
   UPDATE gameweeks SET number = NULL;

   -- Batch 42: currently a no-op, because no avatar can be written — the upload
   -- endpoint fails closed with no storage backend configured.
   UPDATE profiles SET avatar_url = NULL;
   ```

   Neither statement touches another column, and neither affects locking,
   settlement or scoring: nothing in those paths reads either column.

2. **Deploy a corrected image at head `015` or higher.** The normal path for an
   application defect. Both revisions stay applied.

3. **Never run `alembic downgrade` against production.** Both downgrades drop
   their column outright. `015`'s is destructive in principle only (there are no
   avatar URLs to lose yet). `014`'s loses the numbering — recoverable in that
   the numbers are a pure function of `league_id` and `starts_on` and the
   migration's own backfill re-derives them, but a member who was told
   "Gameweek 3" would still see it change if rounds were deleted in between.
   Both downgrades are written for local and staging use only.

**Data compatibility, for completeness.** Were the boot-migration problem solved
by other means, both revisions are fully backward-compatible with the `013`
application: it references neither column, reads or writes them nowhere, so
existing behaviour is unaffected either way.

**One post-deploy check specific to `014`.** Confirm the backfill actually ran,
because a nullable column silently staying null looks identical to a feature
nobody has used yet:

```sql
SELECT count(*) AS unnumbered FROM gameweeks WHERE number IS NULL;  -- expect 0
```

### 2026-08-22 — `82a7a120` rows added retrospectively

The narrative for that shipment is the section above and was written at the
time; its **table rows were never added**, which is why the table appeared to
end at `b9e78fa` while production had moved on twice. Added here from the
section's own recorded IDs rather than re-derived. Nothing about the shipment
changed — only the index caught up with it.

The lesson is about this file, not that deploy: `/ship-prod` §1.8 reads the
rollback baselines from the platforms, so a stale table costs nothing at deploy
time and everything to a reader trying to work out what is live.

### 2026-08-24 — `df8304f`, the post-launch member-report set (**migration `016`**)

Source commit `df8304f`, on `origin/main`, gate green (`scripts/ci-local.sh`,
11 checks, 827 backend tests against real PostgreSQL) with a GitHub Actions
`Quality` run present and successful for the commit.

**Seven batches in one shipment** — 65, 66, 67, 69, 70, 71 and 72, the whole
post-launch set built from member reports on 2026-08-23. Batch 68 was held back
because it needed odds only the owner could evidence.

Railway `e2cbbf2d-0626-4fdb-b2c2-c348d97165d8`, `SUCCESS`. Its predecessor —
this shipment's rollback baseline — was
`5af73dae-58a3-4574-b28b-a70166fe04a3`, serving `82a7a120` at head `015`.

**This is the first shipment since `015` to carry an Alembic revision**, so
§1.7's forward-recovery-plan gate applied. The plan is
`docs/runbooks/migration-016-recovery.md`, written and shipped in the same
commit. Revision `016` drops `NOT NULL` from `profiles.pin_hash`: a
catalogue-only change that moves no data, and **forward-compatible with the
previous image**, because pre-Batch-66 code reads the column and never writes
`NULL`. That is the load-bearing property — `5af73dae` remains a bootable
rollback target and a rollback needs no `alembic downgrade`, unlike the `014`
case recorded above.

Section 4 was skipped by design, for the ninth time running: the GitHub
integration had already built `df8304f` as
`dpl_52QhjHArVNNyof4mFksBJuyFXVyz`, whose `githubCommitSha` was read from the
Vercel API rather than inferred from timing, and which already held the stable
alias.

Post-deploy verification: `/health` reports sha `df8304f` and migration `016`,
`/health/ready` agrees at `016` with `db: ok`, the boot log shows
`Running upgrade 015 -> 016` with no errors, and a 38-line bounded log review
found zero error or traceback lines and zero secret-shaped matches across
connection-string, JWT, bcrypt, private-key, long-token and key-assignment
patterns. `016` was confirmed in the database directly: `alembic_version` at
`016`, `profiles.pin_hash` `is_nullable = YES`, 13 active profiles and **0**
holding `NULL` — nobody stranded mid-reset. The stable web root and a deep link
return `200` with a byte-identical SPA asset and the committed security headers,
and an `OPTIONS` preflight from the exact stable origin returns `200` with
credentials enabled while a foreign origin is refused `400`. The new surface was
probed unauthenticated: every `/api/v1/admin/*` route answers `403` rather than
`404`, and `/auth/pin/set` answers `409` — shipped and gated.

**One trap fired during preflight and is worth recording.** A bare
`vercel list --prod` returned **the-coupon-staging**, silently, exactly as
§4 warns: `.vercel/project.json` points at staging. It was caught because the
output named the project, and redone with `VERCEL_ORG_ID` / `VERCEL_PROJECT_ID`
set. Nothing was acted on from the wrong reading.

### Forward recovery plan — migration `017`, Batch 83

**Status: approved by the owner, 2026-08-27. Cleared to ship.**

Required by `/ship-prod` step 1.7 before `017` may be deployed. Production is at
head `016` (deployment `a8ab5234`, serving `f41a383a`); this shipment moves it to `017`.

**No pre-migration snapshot is needed. `017` rewrites no data at all.** It drops
`uq_profiles_display_name` and creates `uq_profiles_display_name_lower`, a unique
index on `lower(display_name)`. Every row is left byte-for-byte as it was, no
column is added or removed, and no value is recomputed.

**This is the first migration here that can refuse to run, and that refusal is the
designed behaviour rather than a fault.** `017` begins by querying for profiles whose
names collide case-insensitively and raises a `RuntimeError` naming them if any exist,
because it cannot decide which of two real members is the survivor.

**Whether production holds such a pair was NOT verified before shipping.** It could
not be from the workstation: `db.pugujiiojitstkilphrz.supabase.co` publishes AAAA
records only and this Mac has no IPv6 route, and the project's REST API answers `402`
under the egress quota noted on 2026-08-25. The runtime check is what stands in for
that verification, which is why it names the rows rather than letting Postgres emit a
bare duplicate-key line into a container log.

**If the check fires, production is unaffected.** `nixpacks.toml` boots with
`alembic upgrade head && uvicorn ...`, so the abort stops the chain, uvicorn never
starts, the healthcheck never passes, and Railway keeps serving `a8ab5234` at head
`016`. The database is untouched — the check runs before any DDL. Recovery:

1. Read the deployment logs. The error names each colliding lowered name, how many
   profiles hold it, and their ids in `created_at` order.
2. Reach the database through `railway ssh` into the **running** (pre-`017`) container
   — the only path from here that can resolve the host — and rename all but one of
   each group. `profiles.display_name` has exactly three writers in the whole
   application (`routers/auth.py`'s registration, `src/seeds.py`, and Batch 74's
   `backfill_names_and_numbers.py`), so a hand-written `UPDATE` conflicts with nothing.
3. Redeploy. Nothing needs rebuilding; the same image now migrates cleanly.

**API rollback is unavailable the moment `017` applies**, on the same terms as `012`,
`013` and `014`/`015`: every pre-`017` image ships revisions `001`–`016` only, so
started against a database stamped `017` its Alembic fails with `Can't locate revision
identified by '017'` before uvicorn is reached. **Do not attempt a Railway rollback to
a pre-`017` deployment after this ships.** Vercel rollback is unaffected.

Recovery once `017` *has* applied is forward-only:

1. **There is no "disable the feature" step, because there is no feature to disable.**
   `017` only refuses a write the application already refuses in `/auth/register`'s
   case-insensitive pre-check. Nothing a member can do today succeeds before this
   migration and fails after it; the index changes what happens when two requests race,
   which is the defect it exists to close.
2. **Deploy a corrected image at head `018` or higher.** The normal path. If `018` ever
   needs to remove this index, it must use `op.drop_index("uq_profiles_display_name_lower")`
   — **not** `op.drop_constraint`, which will not find it. Postgres cannot express
   `UNIQUE (lower(col))` as a table constraint, so it is an index and only an index.
3. **Never run `alembic downgrade` against production.** `017`'s downgrade restores the
   case-sensitive constraint and drops the functional one, which is correct but
   reopens the race; it is written for local and staging use.

**Data compatibility, for completeness.** `017` is fully backward-compatible with the
`016` application were the boot-migration problem solved by other means: that
application writes `display_name` in three places, all of which already avoid
case-variant duplicates by their own logic, so the stricter index rejects nothing they
would legitimately attempt.

**One post-deploy check specific to `017`.** Confirm the index is actually present and
the old constraint is gone — an aborted migration and a successful one both leave a
database that answers queries, so `/health/ready` reporting `017` is the load-bearing
signal, not that the service is up.

### 2026-08-24 — `18dfb9f`, the Batch 68 backfill module (no migration)

Source commit `18dfb9f`, gate green (11 checks, 846 backend tests). Head stays
`016`, so no forward recovery plan was required and `e2cbbf2d` bundles the same
head and can boot.

Railway `5922cf17-1767-4ab8-b225-9c0d2fd6b44f`, `SUCCESS`; rollback baseline
`e2cbbf2d-0626-4fdb-b2c2-c348d97165d8`. Section 4 skipped again —
`dpl_ALgZHtgeDFXGVWD73m3rVH164txg` carried `18dfb9f`, confirmed from the Vercel
API. Post-deploy: `/health` reports `18dfb9f` at `016`, `/health/ready` agrees
with `db: ok`.

**This shipment exists to run something, not to change behaviour.** It carries
`apps/api/src/backfill_august_2026.py`, whose only purpose is one execution
against production; no route, job or read path changed. It is recorded as a
shipment because the container it produced is the one the backfill ran inside.

The backfill was then applied at **21:27 UTC**: 26 picks across three rounds of
`2-1-hibs`, two rounds created and one added to. Verified in the database — 36
settled picks, **0** mismatches against `round(odds × 10)`, no round left
pending — and hand-tallied against both bet365 slips, 24 legs, every line
agreeing. Details and the evidence attribution are in
`docs/backfills/2026-08-rounds.md`.

**Running a module inside the container needs the container's own environment,
and `railway ssh` does not give it to you.** The plain `python` is the Nix one
without the app's dependencies, and even `/opt/venv/bin/python` fails —
`greenlet` cannot load `libstdc++.so.6` — because `LD_LIBRARY_PATH` is set for
pid 1 and not for an ssh shell. Take it from `/proc/1/environ`, and **never
print that file**: it holds `DATABASE_URL`, both JWT secrets and the VAPID
private key. The working form is:

```bash
cd /app && export LD_LIBRARY_PATH=$(tr "\0" "\n" < /proc/1/environ \
  | grep "^LD_LIBRARY_PATH=" | cut -d= -f2-) \
  && PYTHONPATH=/app/apps/api /opt/venv/bin/python -m <module>
```

### The current rollback baselines

For the next `/ship-prod`, and to be confirmed live rather than trusted from
here (§1.8):

| Stack | Baseline | Commit | Head |
| --- | --- | --- | --- |
| Railway `api` | `a5728aa4-8ac2-4a69-8d56-aaed9b1b9e7d` | `18dfb9f` | `016` |
| Vercel web | `dpl_4omNbVGwXhBM8hRZAQ2cESTbND86` | `af50d22` | — |

The Vercel entry is a **docs-only** auto-deploy from the Batch 68 close-out. It
is the baseline anyway, because it is what currently holds the stable alias —
the same reason `5e6e522e-…` is recorded above rather than the shipment before
it.

**Every image from `e2cbbf2d` onward is bootable against head `016`, and so is
`5af73dae` before it** — see the migration-016 recovery plan. The rollback
target is not emptied by this shipment.

### 2026-08-25 — two config-only redeploys, avatar storage on and back off

**No commit shipped.** `18dfb9f` and head `016` throughout; only
`AVATAR_STORAGE` moved, which is why the Railway baseline above is now
`a5728aa4` rather than `5922cf17` — a config-only redeploy is still the
deployment a rollback lands on, per the avatar runbook.

| Deployment | Set to | Result |
| --- | --- | --- |
| `a5728aa4-8ac2-4a69-8d56-aaed9b1b9e7d` | `AVATAR_STORAGE=supabase` | `SUCCESS` 11:48 UTC |
| `691128d6` (live) | `AVATAR_STORAGE=none` | `SUCCESS` 11:52 UTC |

The flag worked and the feature still cannot: in the container `avatar_storage()`
returned `SupabaseAvatarStorage` with `enabled = True`, but the Supabase project
answers **402 `exceed_egress_quota`** on a read-only `GET /storage/v1/bucket`
with the service key, so every upload would have raised `AvatarStorageError` and
surfaced as a 502. Reverted the same day rather than leave a control mounted that
fails on every press. Detail and the ordering rule — clear the restriction, *then*
set the flag — are in `docs/runbooks/avatar-storage.md`.

**The restriction is on the project that also hosts the production database**
(`db.pugujiiojitstkilphrz.supabase.co`). Direct Postgres was unaffected at the
time — queries ran and `/health/ready` reported `db: ok` — but a project-level
egress restriction is a database risk before it is an avatar one, and it is
recorded here rather than only in the feature's runbook for that reason.

## Gate state

The three production stacks are provisioned, isolated, configured, deployed,
and healthy. Production Supabase has never been attached to MCP. Backup and
restore evidence is not part of this gate, under the owner's 2026-07-30
deferral recorded in `docs/launch/L0_PROJECT_IDENTITY.md`.

Closed on 2026-07-31: the Supabase production project exists, is migrated to
`004`, is locked down, has clean advisors, and its direct connection string is
sealed into Railway.

Closed on 2026-08-01: every one of the seventeen production variable names is
sealed, and a local dry-run proves the sealed Betfair material satisfies the
production configuration validator.

Closed on 2026-08-03: both stacks are deployed and healthy, the stable alias is
confirmed, readiness reports the database reachable over the sealed direct
endpoint, migration head is `004`, TLS and CORS behave correctly, deep links
resolve through the SPA shell, and a bounded log review found no secret
material.

Closed on 2026-08-03: the administrator bootstrap ran and is idempotent, the
production counts match, and login works end to end against the deployed API.

Closed on 2026-08-04: the Betfair probe ran at the owner's explicit direction.
Certificate login, keep-alive, slate retrieval, and Match Odds pricing all
pass, and the defect the probe exposed is fixed and covered by tests.

The gate is blocked on three remaining items:

1. **`BOTH_TEAMS_TO_SCORE` pricing.** Betfair listed no such market for the
   2026-08-08 slate. Re-probe closer to a target Saturday and confirm the
   market appears and is priced.
2. **Railway log attestation.** Only testable once `SCHEDULER_ENABLED` is
   restored to `true` and a scheduled refresh has contacted Betfair from the
   deployed service. The owner performs the scheduler restoration.
3. **Sufficient selections for the first live gameweek**, per the launch-timing
   constraint recorded above. Six selections cannot seat fifteen members.

One follow-up is not gate-blocking but must not be forgotten: the administrator
PIN is currently a known value and must be changed at first login.

> **Superseded, 2026-08-15.** Everything in this section that turns on Betfair
> is dated. Batch 7 replaced the Exchange with `odds-api.io` behind the
> `OddsProvider` port, and production has run `ODDS_PROVIDER=oddsapi` with
> `ODDS_API_KEY` sealed since 2026-08-04. In particular:
>
> - The warning that production runs the broken `BFIdentityResponse`
>   certificate-login code no longer applies. That code is not on the request
>   path for any provider production uses, and the 2026-08-06 shipment
>   (`aae3b51e`) carries the fix regardless.
> - Blocker 1 (`BOTH_TEAMS_TO_SCORE` pricing) and blocker 2 (log attestation via
>   a scheduled Betfair call) were both written against the Exchange. Re-state
>   them against `odds-api.io` before treating either as a gate.
>
> `SCHEDULER_ENABLED` has been `true` since 2026-08-04. Read **Shipment
> history** for what is actually deployed.

The second 2026-08-22 shipment is an unplanned hotfix, not a batch, and applies
**no migration** — head stays `015`, so `3de32d48-66f3-4df8-a1a4-548dbbf40e36`
remains usable as a rollback target. Rollback baselines were Railway
`3de32d48-66f3-4df8-a1a4-548dbbf40e36` and Vercel
`dpl_2wZLwfKo5tUostnfggM8JhanGvoH`. Section 4 was skipped by design for the
fifth time running: Vercel's GitHub integration had already built `b9e78fa` and
the stable alias resolved to `dpl_3hnnyDkhAzoasUgiodL7sRL3H1yN`, whose
`githubCommitSha` was read from the Vercel API rather than inferred from timing.
The commit touches only `apps/api`, so the web bundle is unchanged in substance.

Its content: `odds-api.io` publishes Bet365 under two bookmaker keys — `Bet365`
carrying the full book, and `Bet365 (no latency)` carrying only `ML` — and
`_bookmaker_markets` matched on exact then case-folded equality, so an event
served under the decorated key returned no markets and the pick screen showed
"Not priced yet" on a fixture that was priced the whole time. Measured against
the live card that morning: of 137 fixtures, 121 priced before the fix and 124
after, and all three recovered were Scottish Premiership — Falkirk v Hearts,
Rangers v St Mirren, and St Johnstone v Celtic, which were unpickable until
this shipped. The remaining 13 are dropped from `/odds/multi` by the provider
altogether and are genuine non-coverage rather than a matching failure.

Post-deploy verification: `/health` reports sha `b9e78fa` and migration `015`,
`/health/ready` agrees at `015` with `db: ok`, RLS is on all 18 public tables
with zero grants to `anon`/`authenticated`/`PUBLIC`, the deployment log carries
0 errors and 0 secret-leak hits, the stable web root and a SPA deep link both
return 200 with identical bytes, and the CORS preflight from
`https://the-coupon-production.vercel.app` returns 200 with that exact origin
and credentials enabled.

The third 2026-08-22 shipment is Batch 63, public self-serve registration, and
applies **no migration** — head stays `015`, so
`b96c15f4-2fdf-4f26-81ba-75b694af3765` remains usable as a rollback target.
Rollback baselines were Railway `b96c15f4-2fdf-4f26-81ba-75b694af3765` and Vercel
`dpl_6hXprLejKeChzHJf7vufuyfi7sD8`. New Railway deployment
`b11eae41-ce5c-462b-a7c8-c1a4072e26a1`, message `ship production a8866f3`.
Section 4 was skipped by design for the sixth time running: Vercel's GitHub
integration had already built `a8866f32` and the stable alias resolved to
`dpl_CFjitb9QW5hBf1FinfzuzMq157xk`, whose `githubCommitSha` was read from the
Vercel API rather than inferred from timing.

Its content: the product had no account-creation path at all, so sharing the
app's URL sent the recipient to a sign-in form they could never satisfy.
`POST /api/v1/auth/register` is now unauthenticated and returns the same token
pair login returns. This reverses part of L0's private-provisioning posture on
the owner's decision, recorded as ADR 0008 and amended into L0. Because the
endpoint is an unauthenticated write that creates a row, its controls are the
feature: `5/hour` on the proxy-aware client address, `PUBLIC_SIGNUP_ENABLED` as a
kill switch needing no deploy, and case-insensitive uniqueness that includes
soft-deleted rows.

Post-deploy verification: `/health` reports sha `a8866f32` and migration `015`,
`/health/ready` agrees at `015` with `db: ok`, RLS is on all 18 public tables
with zero grants to `anon`/`authenticated`/`PUBLIC`, the deployment log carries 0
real errors and 0 secret-leak hits, the stable web root and a SPA deep link both
return 200 with identical bytes and the three committed headers, and the CORS
preflight from `https://the-coupon-production.vercel.app` returns 200 with that
exact origin and credentials enabled. `POST /auth/register` answers 422 on a
deliberately invalid body where an absent route answers 404, confirming the
endpoint is live without creating an account.

> **Owner action owed — rotate the production database password.** During this
> shipment's RLS recheck, `psql` was handed `$DATABASE_URL` directly; it cannot
> parse the `postgresql+asyncpg://` dialect prefix the variable carries, and its
> error message echoed the **entire DSN, password included**, into an agent
> session transcript. The value is unchanged and still live. Rotate the Supabase
> database password for `pugujiiojitstkilphrz` and update Railway's
> `DATABASE_URL`. Recorded here rather than fixed because rotation needs the
> Supabase dashboard, exactly as the Batch 36 provider-key exposure was.
> The check itself was re-run through a client that never renders the DSN.

**The phase was closed on 2026-08-04.** `docs/LAUNCH_PLAN.md` is the canonical
record and carries the tick. This line previously read that the phase remained
unchecked pending `/launch-verify L4` and `/launch-closeout L4`, which was true
when written and went stale at close-out. Corrected rather than deleted because
`/ship-prod` §1.2 requires L4 to be checked and a reader confirming that gate
lands here.

`apps/api/src/config.py` fails closed in production on empty `bf_app_key`,
`bf_user`, `bf_pass`, `bf_cert_file`, or `bf_key_file`. The successful
deployment above is therefore also evidence that all five are correctly sealed
and that the certificate pair materializes at its fixed runtime paths.

The 2026-08-26 shipment carries **Batches 61, 73, 74, 75 and 76** and applies **no
migration** — head stays `016`, which keeps
`691128d6-619f-4b8c-949c-af3667c6e50b` usable as a rollback target rather than merely
recorded as one. Section 4 was skipped by design for the fifth time running: Vercel's
GitHub integration had already built `a7573e32` and the stable alias resolved to
`dpl_6co4m3VtCnLMz1JPJY5GYdXUiezH`, confirmed by reading `meta.githubCommitSha` from the
Vercel API rather than inferred from timing.

**Its preflight found this table stale, exactly as the warning above predicts.** The
record named `5922cf17-1767-4ab8-b225-9c0d2fd6b44f` as current, but that deployment is
`REMOVED`: two redeploys on 2026-08-25 — `a5728aa4` and then `691128d6`, both of `18dfb9f`
with no new commit — were never written down. Both are backfilled above. The baseline used
for this shipment was read from the platform, not from here.

Content: the FastAPI 0.141 / starlette 1.6 / pydantic 2.13 upgrade, a round badge that
reads the clock rather than `status`, the 2-1 Hibs renumber-and-rename backfill (applied
separately at 06:13 UTC, before this deployment), the removal of the nightly `pg_dump`, and
three new notification triggers with the per-league mute gate underneath them.

Post-deploy verification: `/health` reports sha `a7573e32` and migration `016`,
`/health/ready` agrees at `016` with `db: ok`, RLS **and FORCE RLS** are on all 18 public
tables with zero grants to `anon`/`authenticated`/`PUBLIC`, and the CORS preflight from the
stable origin returns 200 with credentials while `https://evil.example` gets 400 and no
`Access-Control-Allow-Origin`. The web root and a SPA deep link both return 200 and serve a
byte-identical asset, carrying all three committed headers. The boot log shows
`scheduler started`, **no `daily_backup` job** (Batch 75) and `pick_reminders` present
(Batch 76); its six `level=error` records are all uvicorn/alembic stderr reading `INFO:`,
the documented Railway misclassification, and a content scan found zero real errors and no
credential, connection-string, token or PIN leakage.

**A new interaction this runbook predates.** Section 3 notes that a stalled deployment runs
two containers, both with `SCHEDULER_ENABLED=true`, and that the *daily 11:00* pick
reminders would double-notify. Batch 76 moved reminders to **hourly at `:15`**, which
widens that window from once a day to once an hour — though it also narrows the blast
radius, since the job now only matches rounds locking in about three hours. This shipment
was unaffected: it reached `SUCCESS` in ~90 seconds and no league had a round in the
reminder window.

### 2026-08-27 — `3cb8b4f1`, Group A of the 2026-08-26 review (Batches 82–85)

Source commit `3cb8b4f1`, gate green (11 checks) and a GitHub `Quality` run confirmed to
**exist** for the commit rather than merely not to have failed. Head moves `016` → **`017`**,
so `a8ab5234-06c2-41d3-8358-405d95910d15` — the recorded rollback baseline — **is now
unusable**: a pre-`017` image ships revisions `001`–`016` only and its Alembic cannot
resolve `017`, so it would fail before uvicorn. Recovery is forward-only, per the plan
above. Vercel rollback is unaffected.

Railway `caeb17c2-732c-4195-9322-e7b84e7db3d8`, `SUCCESS`. Section 4 was skipped by design
again: `dpl_AA5mjrASLwSikRYYxuYHtC1Xajcm` already held the stable alias and its
`githubCommitSha` reads `3cb8b4f1c562211118ce1c1a5a18e43104611e45`, read from the Vercel
API rather than inferred from timing.

Content is the API half of the 2026-08-26 review's Group A: an authenticated SSRF closed
at `POST /push/subscribe` (the review's only HIGH), the display-name uniqueness backstop
made case-insensitive, a league window refused when it would land on the clock-change hour,
and the fourth notification trigger brought under the per-league mute.

**`017` was shipped without its precondition verified, deliberately and with a stated
fallback.** Whether two production profiles already collided case-insensitively could not
be checked beforehand — `db.pugujiiojitstkilphrz.supabase.co` publishes AAAA records only
and the workstation has no IPv6 route, and the project's REST API answers `402` under the
egress quota. The migration's own pre-flight check was the mitigation. **It passed: the
upgrade ran, so no collision existed.** Confirmed afterwards from inside the container —
`uq_profiles_display_name_lower` present, `uq_profiles_display_name` gone, and the
collision query returns 0.

Post-deploy verification: `/health` reports sha `3cb8b4f1` and migration `017`,
`/health/ready` agrees at `017` with `db: ok`; RLS is on all 18 public tables with **zero**
grants to `anon`/`authenticated`/`PUBLIC`; the web root and a deep link serve one identical
SPA asset (matching SHA-256) carrying all three committed headers; a preflight from the
stable origin returns 200 with the exact origin and credentials enabled while a foreign
origin is refused with 400; `/api/docs` 404s; and two bounded log snapshots showed a clean
`Running upgrade 016 -> 017`, uvicorn and the scheduler up, zero failure-shaped lines and
zero matches across six secret-leakage patterns.

**The 0.25 vCPU / 500 MB limits were again not verified** — the same dead end recorded on
2026-08-26. `railway.toml` does not declare them and the GraphQL schema reachable from the
CLI rejects `cpuLimit`/`memoryLimit` on `serviceInstance`. Everything `railway.toml` *does*
declare verified against the deployment manifest: one replica in `europe-west4-drams3a`,
`sleepApplication: false`, `ipv6EgressEnabled: true`, healthcheck `/api/v1/health/ready`
with a 300s timeout.

**Batch 82's validation was not probed in production.** Exercising `/push/subscribe` needs
an authenticated account and writes a row, which is outside what may be run against
production here; it is covered by 17 gate tests instead.

### 2026-08-28 — `359c08f1`, Group C of the 2026-08-26 review (Batches 89–90), plus Group B

Source commit `359c08f1`, on `origin/main`, gate green (`scripts/ci-local.sh`, 11 checks)
re-run on the shipping commit itself, with a GitHub `Quality` run confirmed to **exist** for
the commit and to have concluded `success`. **No Alembic revision** — head stays `017`, so
no forward recovery plan was required and, unlike the previous shipment, the recorded
rollback baseline is genuinely bootable: `caeb17c2-732c-4195-9322-e7b84e7db3d8` bundles the
same head.

Railway `9cc1ef2a-a108-4066-84c1-a1626a1b0c71`, `SUCCESS`. Its predecessor — this
shipment's rollback baseline — is `caeb17c2-732c-4195-9322-e7b84e7db3d8`, which was serving
`3cb8b4f1` at head `017`.

Section 4 was skipped by design. Vercel's GitHub integration had already built `359c08f1`
as `dpl_9sYVZMb9X945VjpLgsHtSKXpKSGs`, which already held the stable alias; confirmed by
filtering production deployments on `githubCommitSha` through the CLI rather than inferring
it from timing. Its predecessor is the Vercel rollback baseline.

**This shipment carried more than its own group.** Batches 86, 87 and 88 (Group B, web-only)
had reached members through Vercel days earlier but had never been part of a Railway
shipment, because none of them touched the API. Only Batch 89 moves the deployed image.

Content: **Batch 89** closes OPS-10/CORR-03 — `POST /leagues/{slug}/picks` now charges a
shared `50/hour;100/day` bucket keyed on the league, alongside the existing per-member
`10/hour`, and answers `429 PICKS_BUSY` when a league's share is gone. Fifty is both what
the hour leaves after the measured peak browsing hour and `max_members`'s own ceiling, so a
full league can still take one pick each. The bucket bounds a league and not the
installation; that residual is asserted in `test_request_budget.py`. **Batch 90** is the
client half and is web-only: pick submission now distinguishes a request that never left
the device (queued, flushed on reconnect) from one that left unanswered (unconfirmed, never
re-sent — reconciled by reading the round's pick back).

**The API/web gap this group was cut to avoid was real but never member-visible.** Batch
90's `PICKS_BUSY` copy went live on its close-out push while the deployed API could not yet
send that code, so the mapping was unreachable rather than wrong. The reverse ordering —
89 shipping first — would have shown members a raw error code.

Post-deploy verification: `/health` reports sha `359c08f1` and migration `017`,
`/health/ready` agrees at `017` with `db: ok`; the deployment manifest confirms one replica
in `europe-west4-drams3a`, `sleepApplication: false`, `ipv6EgressEnabled: true`, healthcheck
`/api/v1/health/ready` at 300s (`limitOverride: null` again — the 0.25 vCPU / 500 MB dead
end recorded on 2026-08-26 and 2026-08-27 is unchanged); RLS is on all 18 public tables with
**zero** grants to `anon`/`authenticated`/`PUBLIC` and the database reports head `017`; the
web root and a SPA deep link both return 200 with an identical asset (matching SHA-256) and
all three committed headers; a preflight from the stable origin returns 200 with that exact
origin and credentials enabled while a foreign origin is refused with 400; `/api/docs`
404s; and two bounded log snapshots (38 then 48 records, whole-record scans) show uvicorn
and the scheduler up, zero failure-shaped lines and zero matches across five
secret-leakage patterns.

> **`railway ssh` cannot run the app's own SQLAlchemy engine**, so the RLS recheck could not
> reuse it: greenlet fails to load in that shell (`libstdc++.so.6: cannot open shared object
> file`) even though the running process is fine. Raw `asyncpg` then failed three times with
> `CantChangeRuntimeParamError: parameter "ssl" cannot be changed now` — Railway's
> `DATABASE_URL` carries `?ssl=require`, and raw asyncpg forwards unknown query parameters as
> *server settings* while SQLAlchemy's dialect translates them. Strip the query string and
> pass `ssl=` as a real argument. The DSN was never rendered at any point.

> **`railway api` has no `deployment(id:)` field.** Polling with one silently returned an
> empty status for ten minutes while the deployment was in fact progressing normally to
> `SUCCESS`. Poll with `deployment list --limit N --json` and read the row, as section 3
> already says; a query that returns nothing looks exactly like a stalled deploy.

**The 2026-08-22 owner action is still owed** — rotate the production database password for
`pugujiiojitstkilphrz` and update Railway's `DATABASE_URL`. This shipment's RLS recheck ran
inside the container through a client that never renders the DSN, so it did not repeat the
exposure.

### Forward recovery plan — migration `020`, Batch 93

**Status: approved by the owner, 2026-08-30. Cleared to ship.**

Required by `/ship-prod` step 1.7 before `020` may be deployed. Production is at head `019`
(deployment `7ed1dc1e-7a44-46ab-9325-d58a25679133`, `SUCCESS`, serving `bc8c8191`); this
shipment moves it to `020` and carries Batches 93 and 94.

**No pre-migration snapshot is needed. `020` rewrites no data at all.** It is one statement
— `ALTER TYPE action_type ADD VALUE IF NOT EXISTS 'display_name_changed'` — which defines a
value and nothing more. No table is touched, no column added or removed, no row rewritten,
no value recomputed. It is the same shape as `019` (Batch 101) and as `012`'s `'scheduled'`.

**It cannot refuse to run.** Unlike `017` there is no precondition it checks and no state of
the data that makes it fail. `ADD VALUE IF NOT EXISTS` is also idempotent, so a retried boot
is harmless.

**API rollback is unavailable the moment `020` applies**, on the same terms as `012`, `013`,
`014`/`015`, `017` and `019`: every pre-`020` image ships revisions `001`–`019` only, so
started against a database stamped `020` its Alembic fails with `Can't locate revision
identified by '020'` before uvicorn is reached. **Do not attempt a Railway rollback to a
pre-`020` deployment after this ships.** Vercel rollback is unaffected. The recorded
baseline `7ed1dc1e` is therefore a record, not a usable target.

Recovery once `020` *has* applied is forward-only:

1. **Deploy a corrected image at head `020` or higher.** The normal path.
2. **Disabling Batch 93's behaviour needs no migration.** The notice is sent by a
   `lifespan` hook (`src/main.py::_send_pending_rename_notices`) calling
   `services/rename_notice.send_rename_notices`. Removing that one `await` stops it
   entirely; the enum value and any rows already written stay valid and inert. (Batch 318 removed
   the notice, its routes and this hook, once all three members had been told.)
3. **Never run `alembic downgrade` against production**, and this migration's downgrade is
   more costly than `019`'s. It rebuilds the type without the value and maps any
   `display_name_changed` row to `player_pin_reset`. Two consequences, both specific:
   those rows are Batch 93's **idempotency markers**, so rewriting them lets the next boot
   notify those members a second time; and Batch 94's new league Activity screen would then
   show them a "PIN reset" that never happened, for a member whose PIN was never reset.
   The downgrade is written for local and staging use.

**Forward-compatibility hazard, stated because it is the one real trap here.** The `019`
application's Python `ActionType` has no `display_name_changed` member, and `AuditLog`
maps the column through `Enum(ActionType, ...)`. If a `019` image were ever run against a
`020` database *after* the first marker row is written, the site-admin dashboard — which
reads `audit_log` globally and unfiltered — would fail to coerce that row. This only
matters on a rollback that is already ruled out above, but it means the rollback is not
merely blocked by Alembic: it would also be wrong.

**Data compatibility otherwise.** `020` is fully backward-compatible with the `019`
application until a row using the new value exists. Nothing in the `019` image writes one.

**Post-deploy checks specific to this shipment**, beyond the standard `/health` and
`/health/ready` agreement at `020`:

1. **Batch 93's boot task is the first thing this deployment does that is new and
   observable.** Read the bounded log snapshot for `rename notice delivered` (with a
   `pushes` count) or `rename notice undelivered, will retry next boot`, one line per member
   found. Three "undelivered" lines is a **correct** result if those members have no active
   push subscription — it means the marker was deliberately not written and the next boot
   will try again. No lines at all means the three profiles were not found by name, which
   would be a genuine defect and should be investigated before the next deploy.
2. **Batch 94's route must answer.** Its page reached members on the close-out push and has
   been calling `GET /api/v1/leagues/{slug}/audit-log` against an image that does not serve
   it. Confirm the route exists after the ship (a `401`/`403` from an unauthenticated probe
   is the correct answer; a `404` means it did not ship).

### 2026-08-30 — `f2d3efd9`, Group E of the 2026-08-26 review (Batches 91, 93, 94)

Source commit `f2d3efd9`, on `origin/main`, gate green (`scripts/ci-local.sh`, 11 checks)
re-run on the shipping commit itself, with a GitHub `Quality` run confirmed to **exist** for
that commit and to have concluded `success`. **Alembic revision `020`**, so the forward
recovery plan above was required and was approved before deploying.

Railway `f28224cd-ef2e-47d1-8112-33c14974fb53`, `SUCCESS`. Its predecessor —
`7ed1dc1e-7a44-46ab-9325-d58a25679133`, which was serving `bc8c8191` at head `019` — is
recorded as this shipment's baseline but **is not a usable rollback target**: a pre-`020`
image cannot boot against a database stamped `020`. Recovery is forward-only, per the plan.

Section 4 was skipped by design. Vercel's GitHub integration had already built `f2d3efd9`
as `dpl_FFbkoGNsPfiWDGnhjCLfgkKszznG`, which already held the stable alias; confirmed by
filtering production deployments on `githubCommitSha` through the CLI
(`vercel list --prod --meta githubCommitSha=<sha>`) rather than inferring it from timing.
Its predecessor `dpl_Hy1TwvdAgtcbvE46xkoAvHTUjvdR` is the Vercel rollback baseline, which is
unaffected by the migration.

Content: **Batch 91** makes a new league invite-only unless its creator says otherwise, and
explains each option at the point of choice — web-only, and live since 2026-08-30 on its own
close-out push. **Batch 93** tells the three members Batch 74 renamed that their sign-in name
changed, once, from a `lifespan` hook whose idempotency marker is an `audit_log` row
(`display_name_changed`, migration `020`). **Batch 94** gives a league admin the audit trail
of their own league — `GET /api/v1/leagues/{slug}/audit-log` behind `LeagueAdminDep`, plus
the Activity page.

**Batch 94's asymmetry was real and member-visible, which is why this shipment was not
deferred.** Its page reached members on the close-out push and called a route the deployed
image did not serve, so the Activity item 404'd for every league admin between close-out and
this ship. The sequencing document cut Group E specifically so that gap would not span a
boundary; running 94 last and shipping immediately is what kept it to minutes.

Post-deploy verification: `/health` reports sha `f2d3efd9` and migration `020`,
`/health/ready` agrees at `020` with `db: ok`; the deployment manifest confirms one replica
in `europe-west4-drams3a`, `sleepApplication: false`, `ipv6EgressEnabled: true`, healthcheck
`/api/v1/health/ready` at 300s; RLS is enabled **and forced** on all **19** public tables
(18 until migration `018` added `rate_limit_counters`) with **zero** grants to
`anon`/`authenticated`/`PUBLIC`, and the database reports head `020`; the web root and the
new `/leagues/:slug/admin/audit-log` deep link both return 200 with an identical asset
(matching SHA-256 `957b699e…`) and all four committed headers; a preflight from the stable
origin returns 200 with that exact origin and credentials enabled while a foreign origin is
refused with 400; `/api/docs` 404s; and a bounded log snapshot (45 records, whole-record
scans) shows uvicorn and the scheduler up, zero failure-shaped lines and zero matches across
five secret-leakage patterns.

**Two checks specific to this shipment, both passed.**

1. **Batch 94's route answers.** An unauthenticated `GET /api/v1/leagues/test/audit-log`
   returns `401` where it returned `404` before the ship, while a genuinely absent route on
   the same prefix still returns `404` — so the `401` is the route existing, not a blanket
   auth wall.
2. **Batch 93's boot task ran, and its partial result is the correct one.** The log shows
   **three** members located, **two delivered**, **one undelivered**; the database holds
   exactly **two** `display_name_changed` markers. The unreached member has no marker on
   purpose — they have no active push subscription, have therefore not been told, and the
   next boot will try again. Three located rules out the "no lines at all" defect the plan
   named. **Do not treat the missing third marker as a fault**; treat a marker count that
   stops changing while that member acquires a subscription as one.

> **`railway ssh`'s default `python` is the nix interpreter, not the app's.** `python3`
> resolves to `/nix/var/nix/profiles/default/bin/python3`, which has no `asyncpg`, so the
> RLS recheck fails with `ModuleNotFoundError` that looks like a missing dependency in the
> image. The application's environment is **`/opt/venv/bin/python`** (`/app` is the working
> directory, `/opt/venv` the venv). Use it, and keep stripping the `DATABASE_URL` query
> string and passing `ssl="require"` as a real argument, per the 2026-08-28 note. The DSN
> was never rendered at any point.

> **Railway now warns that Config as Code is deprecated.** `railway.json` / `railway.toml`
> are superseded by `.railway/railway.ts`, and the CLI states existing files keep working
> until **2026-12-01**. `railway.toml` is asserted by the deployment-config gate, so
> migrating it is a batch of its own and was deliberately not folded into this shipment.

### 2026-08-30 — `56348276`, Group F of the 2026-08-26 review (Batch 96)

Source commit `56348276`, on `origin/main`, gate green (`scripts/ci-local.sh`, 11 checks)
re-run on the shipping commit itself, with a GitHub `Quality` run confirmed to **exist** for
that commit and to have concluded `success`
(`https://github.com/CraigR973/the-coupon/actions/runs/33306219944`).

**No Alembic revision.** The repository's sole head is `020`, production was already at
`020`, and `git diff f2d3efd9..HEAD -- migrations/` is empty — so preflight step 1.7's
forward-recovery-plan requirement did not apply and no owner approval was sought. The boot
log confirms it: `alembic upgrade head` printed its context lines and **no `Running upgrade`
line at all**, which is what a no-op migration pass looks like.

**This is the shipment that restores a usable API rollback baseline.** Since Group C every
shipment has applied a migration, leaving the recorded baseline unbootable — a pre-`N` image
cannot locate revision `N` before uvicorn is reached. This one applies none, so its baseline
`f28224cd-ef2e-47d1-8112-33c14974fb53` (serving `f2d3efd9` at head `020`) runs against the
same `020` database the new image does and **is a genuine rollback target**.

Railway `7ec86030-9877-434f-beab-f4e942d7c14e`, `SUCCESS`, message `ship production 5634827`.
Rollback baseline `f28224cd-ef2e-47d1-8112-33c14974fb53`, as above.

Section 4 was skipped by design. Vercel's GitHub integration had already built `56348276` as
`dpl_CgBotjod5ae1Cdy8A2y9GsucqHvc`, which already held the stable alias; confirmed by
filtering production deployments on `githubCommitSha` through the CLI
(`vercel list --prod --meta githubCommitSha=<sha>`) rather than inferring it from timing.
Its predecessor `dpl_FMgyZzio1yiHCcyBnc3tDtyeuZkd` (carrying `14b7785c`, confirmed the same
way) is the Vercel rollback baseline.

Content: **Batch 96** gives standings a season boundary and an archive. `standings_by_league`
aggregated every settled pick a league had ever played while calling the result a "Season
table"; it is now bounded by `season_bounds` over `season_for` — the definition round
numbering already uses — with `season` defaulting to the one being played and any other
season read through the same ranking rule. `GET /leagues/{slug}/seasons` is the archive index
and `?season=` on the standings route reads a past table. The web half shipped on the
close-out push at 11:20 and the API followed at 11:29.

**The asymmetry window was benign, and that was by design rather than by luck.** For nine
minutes the leaderboard was drawing a season-bounded screen against an unbounded API. Nothing
broke: `/seasons` 404'd, the season strip hides itself on an empty seasons list, and the
standings request carried no `season` parameter, which the old image ignored. Members saw
exactly the screen they saw before. That is the opposite of Batch 94's gap, where the page
called a route the image did not serve and 404'd in front of every league admin.

Post-deploy verification: `/health` reports sha `56348276` and migration `020`,
`/health/ready` agrees at `020` with `db: ok`; the deployment manifest confirms one replica
in `europe-west4-drams3a`, `sleepApplication: false`, `ipv6EgressEnabled: true`, healthcheck
`/api/v1/health/ready` at 300s, restart `ON_FAILURE` ×3; RLS is enabled **and forced** on all
**19** public tables with **zero** grants to `anon`/`authenticated`/`PUBLIC`, and the database
reports head `020`; the web root and the `/leagues/:slug/leaderboard?season=2025` deep link
both return 200 with an identical asset (matching SHA-256 `10b8896b…`) and the committed
security/cache headers; a preflight from the stable origin returns 200 with that exact origin
and credentials enabled while a foreign origin is refused with 400; and two bounded log
snapshots (49 then 53 records, whole-record scans) show uvicorn and the scheduler up, zero
tracebacks, zero 5xx served, and zero matches across six secret-leakage patterns.

**One check specific to this shipment, passed.** An unauthenticated
`GET /api/v1/leagues/test/seasons` returns `401` where it would have returned `404` before
the ship, while a genuinely absent route on the same prefix (`/leagues/test/not-a-route`)
still returns `404` — so the `401` is the new route existing, not a blanket auth wall.

> **Railway's log stream tags stderr as `level: "error"`.** Six lines in this deployment's
> snapshot matched an error-level filter and every one of them was an `INFO` message —
> alembic's `Context impl PostgresqlImpl`, uvicorn's `Application startup complete`, and so
> on — because uvicorn and alembic both log to stderr. Read the message body before treating
> an error-level count as a finding; a raw count is not a signal here.

> **The service's CPU and memory caps are not queryable through the `ServiceInstance` GraphQL
> type.** `cpuLimit`, `memoryLimitGb` and `multiRegionConfig` are all rejected as unknown
> fields on that type, so the 0.25 vCPU / 500 MB caps were **not** independently re-confirmed
> this shipment. The replica count, region, sleep, IPv6 egress and healthcheck all *are* in
> the deployment manifest and were checked there.

### 2026-09-04 — `9e91b60`, Batch 104 (Railway config → IaC) + web Batches 92/97/98/103

Source commit `9e91b60` (`9e91b604e2041b3f2a46cddf9af1003442cba716`), on `origin/main`,
gate green — `scripts/ci-local.sh` re-run on the shipping commit, 11/11 checks including the
deployment-config assertions in their **new** `.railway/railway.ts` form — with a GitHub
`Quality` run confirmed to **exist** for the commit and to have concluded `success`
(`https://github.com/CraigR973/the-coupon/actions/runs/33860528054`).

**No Alembic revision.** The repository's sole head is `020`, production was already at
`020`, and `git diff 5634827..HEAD -- migrations/versions` is empty — so preflight step 1.7's
forward-recovery-plan requirement did not apply. The boot log confirms it: `alembic upgrade
head` printed only its context lines and **no `Running upgrade` line**. Of the five batches
carried, only **Batch 104** owes a `/ship-prod`; 92, 97, 98 and 103 are web-only and were
already live from their close-out pushes.

**This is the first Railway IaC apply against production.** `railway config plan` under
Node 22 (`.railway/railway.ts`, exact IDs supplied as `RAILWAY_PROJECT_ID` /
`RAILWAY_ENVIRONMENT_ID` / `RAILWAY_SERVICE_ID`) returned **`0 to add, 2 to change, 0 to
destroy`**, `"destructive": false`, both changes `"severity": "safe"`, `"kind":
"resource.update"`, touching only `service.api`:

- `build.builder` `RAILPACK` → `NIXPACKS`, `build.nixpacksConfigPath` `null` → `nixpacks.toml`;
- `deploy`: `healthcheckPath` → `/api/v1/health/ready`, `healthcheckTimeout` → `300`,
  `ipv6EgressEnabled` `false` → `true`, `limitOverride.containers` `null` → `cpu 0.25` /
  `memoryBytes 500_000_000`, `numReplicas` → `1`, `restartPolicyType` → `ON_FAILURE`,
  `restartPolicyMaxRetries` → `3`, `sleepApplication` → `false`, `multiRegionConfig`
  `{ ams: { numReplicas: 1 } }` → `{ "europe-west4-drams3a": { numReplicas: 1 } }`.

Every one of those aligns the persistent service-settings layer with the invariants the
running deployment already used through `railway.toml` at deploy time — the `before` values
(`ams`, `ipv6EgressEnabled: false`) were the dormant service-override layer, never what the
container ran. **No variable change appeared in the plan**: every `preserve()` entry —
including the eight `BF_*` names that are not set in production — produced no diff, so
nothing was deleted. Applied with `railway config apply --plan <pinned> --yes`, no
`--confirm-destructive`, and the plan file removed afterward. `railwayConfigFile` was `null`
before and after — no legacy Config File setting competes with the IaC graph.

The apply minted redeploy `85495b74-1190-4669-a902-3201731a72f4` (rebuilding the prior
source `56348276`); polled to `SUCCESS` before the source upload, and `/health` stayed green
at `56348276` / `020` throughout. It is now `REMOVED`.

`RAILWAY_GIT_COMMIT_SHA` was then stamped to `9e91b604…` with `--skip-deploys`, the worktree
re-checked clean, and `railway up` ran with every selector explicit: deployment
`e95ff966-f7ee-4587-999f-5470063ef108`, `SUCCESS`, message `ship production 9e91b60`,
`imageDigest sha256:62212ba6f492cd68a5d4ac362f112aa31dc1cdd92dc906955a4b6b5bd0bd18ce`. The
`deploymentEvents` breakdown shows `SNAPSHOT_CODE`, `BUILD_IMAGE`, `CREATE_CONTAINER`,
`HEALTHCHECK` (completed, not null), `CONFIGURE_NETWORK` and `DRAIN_INSTANCES` all with a
real `completedAt` — a clean promotion, no stall.

**Railway rollback baseline: `7ec86030-9877-434f-beab-f4e942d7c14e`** — the deployment live
immediately before this shipment, serving `56348276` at head `020`. This shipment applies no
migration, so that image boots against the same `020` database and **is a genuine target**.

Section 4 was skipped by design. Vercel's GitHub integration had already built `9e91b60` as
`dpl_HT3cQUVrofBAZB8Q1RG7q2XcYPAc` (immutable
`the-coupon-production-5t8ihoowf-craigr973s-projects.vercel.app`), which already held the
stable alias `https://the-coupon-production.vercel.app` — confirmed with
`vercel list --prod --meta githubCommitSha=<sha>` rather than inferred from timing. Its
predecessor `dpl_B5WD8nwNzAjhKeMyV92doWgoiVFq` is the **Vercel rollback baseline**.

Post-deploy verification: `/health` reports sha `9e91b604…` and migration `020`,
`/health/ready` agrees at `020` with `db: ok`. The deployment manifest
(`deployment.meta.serviceManifest`) confirms `numReplicas: 1`, `multiRegionConfig:
{ "europe-west4-drams3a": { numReplicas: 1 } }`, `sleepApplication: false`,
`ipv6EgressEnabled: true`, `healthcheckPath: /api/v1/health/ready` at `300`,
`restartPolicyType: ON_FAILURE` ×3, **and `limitOverride.containers` `cpu 0.25` /
`memoryBytes 500000000` — the 0.25 vCPU / 500 MB caps are independently confirmed from the
manifest this shipment, because the IaC `limitOverride` now bakes them in** (previous
shipments could only attest them via `railway.toml`). An in-container RLS recheck over an
asyncpg session (`/opt/venv/bin/python`, `DATABASE_URL` query string stripped, `ssl="require"`
passed as an argument, DSN never rendered): PostgreSQL 17.6, `alembic_version` `020`, RLS
enabled **and forced** on **19/19** public tables, **zero** table grants to
`anon`/`authenticated`/`PUBLIC`, no schema `USAGE`/`CREATE` for `anon`/`authenticated`, zero
sequence usage grants. `/api/docs` 404, `/api/v1/config` 401. The web root and the
`/leagues/the-coupon/leaderboard` and `/settings` deep links all return 200 with a
byte-identical SPA asset (SHA-256 `df14b4e9…`, `/assets/index-0b3QNWzJ.js`) and the committed
security/cache headers; `/sw.js` retains `cache-control: public, max-age=0, must-revalidate`
and `x-content-type-options: nosniff`. A CORS preflight from
`https://the-coupon-production.vercel.app` returns 200 with that exact
`access-control-allow-origin` and `access-control-allow-credentials: true`; a foreign origin
is refused with 400. Bounded Railway log snapshots (39 then 48 records, whole-record scans)
show the alembic no-op, `Application startup complete`, `Uvicorn running`, zero
content-classified errors or 5xx served, and zero matches across the DSN / JWT / `apiKey=` /
PEM / bearer / labelled-PIN leak patterns. The Vercel build log for the promoted deployment
is a clean `vite build` with an 81-entry PWA precache and `Deployment completed`.

Backup/restore-point identity: **none** — production has no managed backup, no PITR and no
durable dump, under the owner's 2026-07-30 deferral. Rollback reverts application
deployments only.

### Forward recovery plan — migration `021`, Batch 107

**Status: approved by the owner, 2026-09-04. Cleared to ship.**

Required by `/ship-prod` step 1.7 before `021` may be deployed. Production is at head `020`
(deployment `e95ff966-f7ee-4587-999f-5470063ef108`, `SUCCESS`, serving `9e91b604`); this
shipment moves it to `021` and carries Batch 107 — the Group L checkpoint.

**No pre-migration snapshot is needed. `021` rewrites nothing.** It is one `CREATE TABLE`
for a table that does not exist (`gameweek_completions`), plus the standard Supabase RLS
lockdown block that `003`/`004`/`009`/`011`/`018` apply to every new table. No existing table
is touched, no column is added or dropped, no row is rewritten, no value recomputed, no enum
altered. It is the same shape as `018` (Batch 99's `rate_limit_counters`) and strictly
smaller than it — one table rather than one table plus an index.

**It cannot refuse to run.** Unlike `017` there is no precondition it checks and no state of
the data that can make it fail. The only failure modes available to a bare `CREATE TABLE`
are a name collision and a missing function in a `server_default`, and neither exists here:
no migration in `001`–`020` creates a `gameweek_completions`, and `gen_random_uuid()` has
been the `_UUID_PK` default since `011` shipped on 2026-08-06 against this same PostgreSQL
17.6 instance, where it is a built-in rather than a `pgcrypto` extension.

**The rollout window is safe in both directions, which is not true of every migration here.**
The new container runs `alembic upgrade head` while the old one is still serving. The old
image never reads, writes or joins `gameweek_completions` — it does not know the table
exists — so creating it underneath a running `020` container changes nothing that container
does.

**API rollback is unavailable the moment `021` applies**, on the same terms as `012`, `013`,
`014`/`015`, `017`, `019` and `020`: every pre-`021` image ships revisions `001`–`020` only,
so started against a database stamped `021` its Alembic fails with `Can't locate revision
identified by '021'` before uvicorn is reached, the `&&` chain in `nixpacks.toml` stops, and
the healthcheck fails. **Do not attempt a Railway rollback to `e95ff966`, `7ec86030`, or
anything older after this ships.** The recorded baseline is a record, not a usable target.
Vercel rollback is unaffected.

**The block is Alembic's revision resolution and nothing else — there is no data hazard
behind it.** This is the one place `021` differs from `020`, and the difference is worth
stating because `020`'s plan had to warn the opposite way. A `020` image running against a
`021` database would find every table and column it expects, with no unknown enum value in
any row it reads; `gameweek_completions` is simply invisible to it. If a future release ever
makes pre-`021` images bootable again, running one is *correct*, not merely permitted.

Recovery once `021` *has* applied is forward-only:

1. **Deploy a corrected image at head `021` or higher.** The normal path.
2. **Disabling Batch 107's behaviour needs no migration.** The event is recorded and
   delivered entirely from the post-commit block of `routers/picks.py::submit_pick`; removing
   its `record_completion` and `announce_all_picked` calls stops both the durable write and
   the push, and leaves the table inert. The reworded pick alert
   (`services/notification_triggers.py`) and the three progress fields on the submit response
   are likewise pure application code with no schema dependency.
3. **Emptying the table is safe, and is the only data-level lever there is.**
   `DELETE FROM gameweek_completions` — globally or for one `gameweek_id` — makes those
   rounds eligible to be announced again, and that is its *entire* effect. Nothing else in
   the schema references the table: no pick, score, standing, membership or audit row points
   at it, and no query joins it. Deleting from it cannot damage game state.
   The inverse lever is equally cheap: inserting a row with `delivered_at` set suppresses an
   announcement for a round without changing anything else.
4. **Never run `alembic downgrade` against production.** This downgrade is clean in schema
   terms — it drops one table with no dependants — but it re-arms every round the product has
   already announced: with the record gone, the next pick changed on a completed round would
   send "all picks are in" a second time. The downgrade exists for local and staging.

**Post-deploy checks specific to this shipment**, beyond the standard `/health` and
`/health/ready` agreement at `021`:

1. **Confirm the table landed with its guard rails**, in the same in-container RLS session the
   shipment already runs: `gameweek_completions` present, `uq_gameweek_completions_gameweek`
   present, RLS **enabled and forced**, and zero `anon`/`authenticated`/`PUBLIC` grants. The
   table count in that check moves from 19 to 20, and a table that appears *without* forced
   RLS would mean the migration's `DO $$` lockdown block did not see the `auth` schema.
2. **Nothing web-facing consumes this yet, and that is the point of the checkpoint.**
   Batch 108 is the consumer and has not been built. The deployed bundle ignores the three
   new response fields because TypeScript interfaces are structural, so the only
   member-visible change from this shipment is the reworded pick push — which reaches phones
   on the first pick made in any league after the deploy.
3. **`alembic upgrade head` must print exactly one `Running upgrade 020 -> 021` line** in the
   bounded boot-log snapshot. More than one, or none, means the database was not where this
   plan assumes.

### 2026-09-04 — `3366b38`, Batch 107 (pick progress + the all-picked event, **migration `021`**)

Source commit `3366b38` (`3366b38f8d9efa046fdb1a4ab1c4964d1a85dacf`), on `origin/main`. The
Group L checkpoint: Batch 107 is API/data only, and Batch 108 must not reach Vercel until
this shipment serves the fields it consumes.

**Gate coverage, stated precisely because two docs commits sit between the two runs.**
`scripts/ci-local.sh` passed 11/11 against the tree at `e998541` **plus** the appended
forward-recovery-plan text — that is, a tree identical to the shipping commit except for the
one status line `3366b38` flips in this document. The GitHub `Quality` run then ran the full
CI on `3366b38` itself and concluded `success`
(`https://github.com/CraigR973/the-coupon/actions/runs/33878500523`), confirmed to **exist**
for that exact commit rather than merely not to have failed.

**Alembic revision `021`**, so preflight step 1.7 applied. The forward recovery plan above
was written first (`fbed2e5`) and approved by the owner in its own commit (`3366b38`) before
anything was deployed, matching the `017` and `020` pattern.

`railway config plan` under Node 22 returned **`0 to add, 2 to change, 0 to destroy`**,
`"destructive": false`, both changes `"kind": "resource.update"` / `"severity": "safe"`,
`declared: ["service.api"]`, `diagnostics: []` — and the change set contains no occurrence of
`variable`, `delete`, `destroy` or `remove`, so nothing was dropped. The two changes
re-assert what the running deployment already used: `build.nixpacksConfigPath`
`null → "nixpacks.toml"`, and `deploy.numReplicas` `null → 1`, `deploy.restartPolicyType`
`null → "ON_FAILURE"`, `deploy.sleepApplication` `null → false`. **Those fields read back as
`null` at the service-instance layer between applies** — a direct `serviceInstance` query
before the plan showed `numReplicas: null`, `region: null` — which is why the same safe
diff reappears each shipment; it is the dormant override layer, not what the container ran.
`railwayConfigFile` was `null` before and after.

Applied with `railway config apply --plan <pinned> --yes`, no `--confirm-destructive`, plan
file removed afterwards. The apply minted redeploy
`ea78e1e4-1c82-4988-a7d8-c9fa14cc41a9` (rebuilding the prior source `9e91b604`), polled to
`SUCCESS` **before** the source upload; `/health` stayed green at `9e91b604` / `020`
throughout, so the config layer moved without moving what was running.

`RAILWAY_GIT_COMMIT_SHA` was then stamped to `3366b38f…` with `--skip-deploys`, the worktree
re-checked clean immediately before the upload, and `railway up` ran with every selector
explicit: deployment `1e33a63b-ebb4-463d-9134-7e5e00866339`, `SUCCESS`, message
`ship production 3366b38`, `imageDigest
sha256:61d0f4dd2bfcd2c87c289978e169ca0c14de00faccace84088f4398c9ea9e888`. The
`deploymentEvents` breakdown shows `SNAPSHOT_CODE`, `BUILD_IMAGE`, `CREATE_CONTAINER`,
`HEALTHCHECK`, `CONFIGURE_NETWORK` and `DRAIN_INSTANCES` all with a real `completedAt` — a
clean promotion in about four minutes, no stall.

**Railway rollback baseline: `e95ff966-f7ee-4587-999f-5470063ef108`** — the deployment live
immediately before this shipment, serving `9e91b604` at head `020`. It is recorded as the
baseline and **is not a usable target**: this shipment migrates, so a pre-`021` image cannot
resolve revision `021` and fails before uvicorn. Recovery is forward-only per the plan above,
which is unusually cheap here — the table has no dependants and disabling Batch 107 needs no
migration.

Section 4 was skipped by design. Vercel's GitHub integration had already built `3366b38f` as
`dpl_BupSmeQJQK8jvg5dqTcsx6mDoumL` (immutable
`the-coupon-production-315uaf5db-craigr973s-projects.vercel.app`), and it already held the
stable alias `https://the-coupon-production.vercel.app` — confirmed by reading
`githubCommitSha` from the Vercel API and by `vercel inspect` on the alias, not inferred from
timing. Its predecessor `dpl_9jAgm3TsMHo8QAKBxoWZ3PShjZVg` (`fbed2e52`) is the **Vercel
rollback baseline**.

Post-deploy verification: `/health` reports sha `3366b38f…` and migration `021`,
`/health/ready` agrees at `021` with `db: ok` — the two agreeing is what says the boot-time
`alembic upgrade head` completed. The deployment manifest confirms `numReplicas: 1`,
`multiRegionConfig: { "europe-west4-drams3a": { numReplicas: 1 } }`, `sleepApplication:
false`, `ipv6EgressEnabled: true`, `healthcheckPath: /api/v1/health/ready` at `300`,
`restartPolicyType: ON_FAILURE` ×3, `limitOverride.containers` `cpu 0.25` /
`memoryBytes 500000000`, `builder: NIXPACKS` with `nixpacksConfigPath: /nixpacks.toml`.

An in-container recheck over an asyncpg session (`/opt/venv/bin/python` via `railway ssh`,
`DATABASE_URL` query string stripped, `ssl="require"` passed as an argument, DSN never
rendered): PostgreSQL 17.6, `alembic_version` `021`, RLS enabled **and forced** on **20/20**
public tables — **19/19 last shipment; the new table is the twentieth and it arrived
locked**, which is the migration's `DO $$` Supabase block having seen the `auth` schema.
`gameweek_completions` present with `uq_gameweek_completions_gameweek` and **0 rows**;
**zero** table grants to `anon`/`authenticated`/`PUBLIC`, no schema `USAGE`/`CREATE` for
either role, zero sequence usage grants. `/api/docs` 404, `/openapi.json` 404,
`/api/v1/config` 401.

The web root and the `/leagues/the-coupon/leaderboard` and `/settings` deep links all return
200 with a byte-identical SPA asset (SHA-256 `462d65b0…`), bundle
`/assets/index-Bc_jdQY6.js` served `public, max-age=31536000, immutable`, and all three
committed global headers present (`x-content-type-options`, `referrer-policy`,
`permissions-policy`) alongside HSTS; `/sw.js` retains `public, max-age=0, must-revalidate`
and `nosniff`. A CORS preflight from `https://the-coupon-production.vercel.app` returns 200
with that exact `access-control-allow-origin` and `access-control-allow-credentials: true`;
a foreign origin is refused with 400.

Bounded Railway log snapshots (40 then 47 records, whole-record scans, structured events read
from the record rather than the rendered message) show **exactly one**
`Running upgrade 020 -> 021` line, `api starting`, `Scheduler started`,
`Application startup complete`, `Uvicorn running`, zero 5xx served, zero error-classified
lines, and **zero** matches across the DSN, Supabase-ref, JWT, PEM, `api_key=`, bearer and
labelled-PIN patterns. Batch 93's boot task still logs `rename notice undelivered, will retry
next boot` followed by `rename notices processed`, which remains the **correct** result for
members with no active push subscription. The Vercel build log for the promoted deployment is
a clean `vite build` with a 79-entry PWA precache and `Deployment completed`.

**What could not be probed from outside, stated rather than glossed.** The new pick-response
fields (`picked_count`, `member_count`, `all_picked`) and the reworded push copy sit behind an
authenticated mutation that spends the odds provider's rate-limited quota, and production
serves no OpenAPI document, so neither was exercised against production. They are attested by
the gate and by `/health` reporting the shipped image head, not by a live probe — and
deliberately so: submitting a pick against production is a destructive probe this workflow
forbids.

**Member-visible effect.** The reworded pick alert reaches phones on the first pick made in
any league after this deploy; the all-picked event fires the first time a league's round
fills. Batch 108 is not built, so nothing in the deployed bundle reads the new response
fields yet — TypeScript interfaces are structural, so the extra keys are simply ignored.

Backup/restore-point identity: **none** — production has no managed backup, no PITR and no
durable dump, under the owner's 2026-07-30 deferral. Rollback reverts application deployments
only, and for this shipment the API half of that is unavailable.

`scripts/check-deploy-drift.sh` reports **in sync**: `origin/main` and the deployed API both
at `3366b38f`, migration `021`.

### Forward recovery plan — migration `022`, Batch 110

**Status: approved by the owner, 2026-09-04. Cleared to ship.**

Required by `/ship-prod` step 1.7 before `022` may be deployed. Production is measured at
head `021` serving `3366b38f`; this shipment moves it to `022` and carries Batch 110 — the
Group M checkpoint.

**This one alters an existing table, which `021` did not.** `022` is three statements
against `matches`: `ADD COLUMN state VARCHAR(16) NOT NULL DEFAULT 'scheduled'`, one
`UPDATE ... SET state = 'finished' WHERE finished`, and one `CREATE INDEX`. That is a
larger claim on a live table than any migration since `017`, so the size of it was measured
rather than assumed, read-only from the running container on 2026-09-04:

| measured | value |
| --- | --- |
| `alembic_version` | `021` |
| PostgreSQL | 17.6 |
| `matches` | **755 rows, all `finished`**, 464 kB including indexes |
| `matches` where `NOT finished` | 0 |
| pooled competitions (`fixtures`) | 23 |
| whole database | 13 MB |

**Nothing here can be slow, and nothing here can fail.** On PostgreSQL 11 and above an
`ADD COLUMN` with a *constant* default is metadata-only — the row values are never
rewritten, so table size is irrelevant to it and the `ACCESS EXCLUSIVE` lock is held for
the length of a catalogue update. The `UPDATE` rewrites 755 rows and the `CREATE INDEX`
builds over the same 755; both are milliseconds against a 464 kB table, inside a
`healthcheckTimeout` of 300 seconds. There is no type change, no constraint that existing
data could violate, and no `NOT NULL` added without a default — which is the only shape of
`ADD COLUMN` that can refuse to run.

**The rollout window is safe, and the server default is what makes it safe.** The new
container runs `alembic upgrade head` while the `021` container is still serving. That
older image has no `state` in its `Match` model: SQLAlchemy emits explicit column lists, so
its `SELECT`s cannot see a column added underneath them, and its `INSERT`s omit `state`
entirely — which succeeds only because the column carries `DEFAULT 'scheduled'`. A
`NOT NULL` column without one would have made every write from the still-serving old image
fail for the length of the rollout. The default is load-bearing, not decoration.

**API rollback is unavailable the moment `022` applies**, on the same terms as `012`
onwards: every pre-`022` image ships revisions `001`–`021` only, so against a database
stamped `022` its Alembic fails with `Can't locate revision identified by '022'` before
uvicorn is reached, the `&&` chain in `nixpacks.toml` stops, and the healthcheck fails.
**Do not attempt a Railway rollback to `3366b38f` or anything older after this ships.** The
recorded baseline is a record, not a usable target. Vercel rollback is unaffected.

**Unlike `021`, there is a real data hazard behind that block, and it is worth naming.**
`021` created a table the old image could not see, so an old image on a new database was
merely permitted. Here it would be actively wrong: a `021` image writes `finished` and knows
nothing of `state`, so every match it transitioned — a fixture kicking off, a match reaching
full time — would keep whatever `state` it was last written with while `finished` moved
underneath it. The column would drift silently and only a full re-sweep would repair it. If
a future release ever makes pre-`022` images bootable against this database, running one is
**not** safe, and this paragraph is the reason.

**One backfill fidelity caveat, currently moot.** The `UPDATE` maps the only two states the
old column could express: `finished` becomes `finished`, everything else becomes
`scheduled`. A match *in play* at the instant the migration runs would therefore be recorded
as `scheduled` rather than `live`. It self-corrects on the next live-scores sweep, and today
the measured count of unfinished rows is 0 — but the shipment should still avoid a Saturday
afternoon, which is the general rule here anyway.

Recovery once `022` *has* applied is forward-only:

1. **Deploy a corrected image at head `022` or higher.** The normal path.
2. **Disabling Batch 110's behaviour needs no migration.** Two independent levers, either
   safe alone: delete the `teams/{team_id}/season` route from `routers/football.py`, and/or
   revert `sync_competition` to call `fetch_results` with its window instead of
   `fetch_season_matches`. The column and index go inert; nothing else reads `state`.
3. **`DELETE FROM matches WHERE NOT finished` returns the table to its pre-Batch-110
   contents, and that is its entire effect.** Nothing in the schema references `matches` —
   there is no foreign key pointing at it anywhere — and every read older than this batch
   (`recent_results`, `team_form`, `fixture_context`, settled scorelines) already gates on
   `finished`. It also removes any in-play row, which the next live-scores sweep rewrites
   within the hour. It cannot damage a pick, a score or a standing.
4. **Never run `alembic downgrade` against production.** This downgrade *is* schema-clean —
   one index and one column, no dependants — and unlike most here it would even restore
   pre-`022` bootability. It is still forbidden: the running image is at `022` and would
   re-apply it on the next boot, and the information it discards (which unplayed matches
   were postponed rather than cancelled) is recoverable only by a full provider sweep.

**What this shipment does to the size of things**, since Supabase production is a Free plan
whose egress quota has a standing unattributed consumer (FEAT-A09, which has already caused
one 402):

* The immediate step is small. The daily sweep's window was already
  `football_results_lookback_days = 30`, and the 2026-27 season is about a month old, so
  "the last 30 days" and "the whole season" are currently almost the same set of matches.
* The growth is gradual and bounded by the season. At 23 pooled competitions the table
  should reach roughly 10,000–14,000 rows by May — about 9 MB at the measured 615 bytes a
  row, against a 13 MB database today. **Storage is not the concern.**
* The recurring cost is the sweep's own read. `sync_results` selects existing rows for every
  match id it is about to write, so that read grows with the season: a few hundred kilobytes
  a day now, of the order of 3–4 MB a day by May. Worth watching against the quota rather
  than worth blocking on, and lever 2 above reverses it without a migration.

**Post-deploy checks specific to this shipment**, beyond the standard `/health` and
`/health/ready` agreement at `022`:

1. **`alembic upgrade head` must print exactly one `Running upgrade 021 -> 022` line** in
   the bounded boot-log snapshot. More than one, or none, means the database was not where
   this plan assumes.
2. **Confirm the column and index landed, and that the table's guard rails did not move.**
   In the same in-container session the shipment already runs: `matches.state` present as
   `character varying(16)`, `NOT NULL`, default `'scheduled'`; index
   `ix_matches_competition_season_state` present; **no row with a null or empty `state`**;
   and `matches` still RLS **enabled and forced** with zero `anon`/`authenticated`/`PUBLIC`
   grants. The table count does not change — `022` creates no table — so an unchanged count
   is the expected result here, not a warning sign.
3. **Confirm the backfill agrees with the old column**: zero rows where
   `finished AND state <> 'finished'`. Against the measured 755-row table every row should
   read `finished` immediately after the migration, before any sweep has run.
4. **Exercise the new route once**, signed in: a 200 with a `matches` array for a stored
   club, and a 404 for a random UUID. It is the only new surface, and nothing web-facing
   consumes it yet — Batch 111 is the consumer and has not been built, which is the whole
   point of stopping the group here.

### Forward recovery plan — migration `024`, Batch 116

**Status: approved by the owner, 2026-09-12. Cleared to ship.**

**Two corrections taken at approval time, because the plan aged between writing and
shipping.** It says below that only item 1 of Batch 116 is built and its row is unchecked;
item 2 was resolved the same day — to *no code change*, once the owner's screenshot showed
the title was already the league's name and the second line was the platform's own
attribution — and the row is struck (`7967e4d`). Approving therefore ships the whole of
Batch 116, not half of it. And the shipment carries **Batch 112** as well (`282db2a`,
retiring stranded rounds and removing the per-league ad-hoc endpoint), which merged after
this plan was written. The migration is unchanged; the payload around it is larger than the
paragraphs below describe.

**Measurements re-confirmed against production at 13:53 UTC on 2026-09-12**, as the plan
asks. Head `023`; the four columns `024` adds collide with nothing; `gameweek_completions`
RLS enabled and forced with zero `anon`/`authenticated`/`PUBLIC` grants. Two figures moved
since 05:13 and neither changes the migration's shape: `gameweek_completions` is **2 rows**
rather than 1, and there are **12 pending picks across 14 locked rounds** — today's round,
waiting for the evening settlement sweep.

Written 2026-09-12, after Batch 116 merged to `main` and **before** anything shipped.
Batch 116's API half is on `main` and is *not* in production: the deployed image is
`7dd8f3df` at head `023`. Required by `/ship-prod` step 1.7 before `024` may be deployed.
Re-confirm every measurement below before deploying, as the `023` plan was.

Note also that **only item 1 of Batch 116 is built**. Item 2 — the product's name arriving
twice in the tray — is blocked on the owner supplying a screenshot of the actual
notification, per the row's own instruction, so the BUILD_PLAN row is unchecked. Approving
this plan approves shipping item 1; item 2 is a separate decision.

**`024` is the same shape `023` was, one table along**: four `ADD COLUMN ... NULL`
statements against `gameweek_completions`, no default, no backfill, no index, no
constraint, no type change. Two of the four reuse the existing `pick_market` and
`pick_outcome` enum types rather than creating new ones, so the migration adds no type to
the database either. Measured read-only from production on 2026-09-12 at 05:13 UTC:

| measured | value |
| --- | --- |
| `alembic_version` | `023` |
| PostgreSQL | 17.6 |
| `gameweek_completions` | **1 row**, 40 kB including indexes |
| `gameweek_completions` columns / indexes | 9 / 2 |
| undelivered completions (`delivered_at IS NULL`) | **0** |
| existing `market` / `outcome` / `fixture_home` / `fixture_away` columns | **none** — `024` collides with nothing |
| `pick_market` values | `MATCH_ODDS`, `BOTH_TEAMS_TO_SCORE` — both reused, none added |
| `pick_outcome` values | `HOME`, `DRAW`, `AWAY`, `YES`, `NO` — as above |
| `picks` | 63 rows, **0 pending** |
| rounds locked and unsettled | 0 |
| whole database | 17 MB |
| `gameweek_completions` RLS | **enabled and forced**, zero `anon`/`authenticated`/`PUBLIC` grants |

**Nothing here can be slow and nothing here can fail.** A nullable `ADD COLUMN` with no
default has been metadata-only since PostgreSQL 11, so the one row is irrelevant to it and
the `ACCESS EXCLUSIVE` lock is a catalogue update. There is no `UPDATE`, no `CREATE INDEX`,
no type change and no `NOT NULL` — the only shape of `ADD COLUMN` existing data can refuse.
This is a **smaller** claim than `023`, which touched a 1,003-row table; this one touches a
table with a single row in it.

**The rollout window is safe, and nullability is what makes it safe.** The new container
runs `alembic upgrade head` while the `023` container is still serving. That older image's
`GameweekCompletion` model has none of the four columns: SQLAlchemy emits explicit column
lists, so its `SELECT`s cannot see columns added underneath them, and the one `INSERT` it
makes — `record_completion`, `ON CONFLICT DO NOTHING` — omits all four, which succeeds
precisely because they are nullable. A `NOT NULL` column without a default would have made
every completion written during the rollout fail.

**Pick a window, and today's is not obviously it.** At the time of measuring, 2-1 Hibs's
round is `open` with **0 of 12 picks in** and locks at **2026-09-12 13:30 UTC**. The
completion path is exercised by the *last* member to pick, so the window this migration is
least welcome in is the hour before that lock — not because the migration is risky, but
because a rollout that straddles the twelfth pick is the one moment `gameweek_completions`
is written at all. Ship it well clear of a lock, as `023` was.

**There is no backfill, deliberately.** The one existing row has no fixture to carry and no
honest way to find one: the round it belongs to may since have settled and the member who
completed it may since have moved their pick, so joining back through `picks` would describe
something other than the transition — which is the single thing this table exists to avoid.
`_completion_body` falls back to `selection` for a row with `market IS NULL`, which produces
exactly the alert that row would have produced before this batch.

**API rollback is unavailable the moment `024` applies**, on the same terms as every
migrating shipment since `012`: every pre-`024` image ships revisions `001`–`023` only, so
against a database stamped `024` its Alembic fails with
`Can't locate revision identified by '024'` before uvicorn is reached, the `&&` chain in
`nixpacks.toml` stops, and the healthcheck fails. **Do not attempt a Railway rollback to
`f5113599-b122-45a5-8d0a-4251f8142c02`, `387ecc59`, or anything older once this ships.**
Those recorded baselines become records rather than usable targets. Vercel rollback is
unaffected. This is the whole reason Batch 116 was sequenced *after* the 2026-09-12
shipment of Batches 119, 118 and 117 — keeping head at `023` is what left those three a
rollback.

**There is no data hazard behind that block**, on the same reading as `023` and unlike
`022`. A `023` image on a `024` database would never read or write the four columns; the one
alert they feed would fall back to `selection` and read exactly as it did before this batch.
Nothing derives a pick, a price, a score or a standing from them. If a future release ever
makes pre-`024` images bootable against this database, running one is **safe**.

Recovery once `024` *has* applied is forward-only:

1. **Deploy a corrected image at head `024` or higher.** The normal path.
2. **Making the alert read as it did before needs no migration and no deploy** beyond one:
   `_completion_body`'s fallback branch *is* the pre-Batch-116 body, so
   `UPDATE gameweek_completions SET market = NULL, outcome = NULL, fixture_home = NULL,
   fixture_away = NULL` returns every completion alert to its old wording immediately. The
   ordinary pick alert is composed in the request path and needs a code change; there is no
   variable for it, deliberately, because it holds no state.
3. **That `UPDATE` is the whole of its effect.** The four columns have no foreign key, no
   index, no constraint and no dependant; `selection`, `odds`, `member_count`,
   `final_picker_name` and `delivered_at` are untouched, so the retry machinery and the
   "already announced" flag keep working exactly as they do now. It cannot damage a pick, a
   price, a score, a standing or a delivery.
4. **Never run `alembic downgrade` against production.** This downgrade is schema-clean —
   four columns, no dependants — and is exercised on every `scripts/ci-local.sh` run; it
   would even restore pre-`024` bootability. It is still forbidden: the running image is at
   `024` and would re-apply it on the next boot, and what it discards is the only record of
   which fixture a completion was about.

**Size.** Four nullable columns on a one-row table add nothing measurable to a 17 MB
database, and no index. Supabase production is a Free plan with a standing unattributed
egress consumer (FEAT-A09, which has already caused one 402); this shipment does not move
that number.

### Forward recovery plan — migration `023`, Batch 114

**Status: approved by the owner, 2026-09-06. Cleared to ship.**

Written 2026-09-05 and approved the following day, so every measurement below was
**re-confirmed unchanged before deploying**: head still `022`, `fixtures` still 1,003 rows,
largest round still 264, still no `odds*` column. The window was also checked rather than
assumed — the next lock was 2026-09-11 10:30Z, nearly five days out, with **zero pending
picks** and nothing in play, which is as far from `022`'s "avoid a Saturday afternoon" as
this deployment gets.

Required by `/ship-prod` step 1.7 before `023` may be deployed. Production is measured at
head `022` serving `daa4bd5c`; this shipment moves it to `023` and carries Batch 114 — the
fix for the live quota outage that refused members a pick at 08:06 UTC this morning.

**`023` is the smallest shape a migration can have on a live table**: two
`ADD COLUMN ... NULL` statements against `fixtures`, no default, no backfill, no index, no
constraint. Measured read-only from the running container on 2026-09-05:

| measured | value |
| --- | --- |
| `alembic_version` | `022` |
| PostgreSQL | 17.6 |
| `fixtures` | **1,003 rows**, 344 kB including indexes |
| `fixtures` columns / indexes | 9 / 3 |
| existing `odds*` columns on `fixtures` | **none** — `023` collides with nothing |
| `gameweek_fixtures` | 2,907 rows |
| **largest round** | **264 fixtures** (2026-09-11, `mccann-s-defenders`, open) |
| open rounds | 2, carrying 265 distinct fixtures |
| whole database | 16 MB |
| `fixtures` RLS | **enabled and forced**, zero `anon`/`authenticated`/`PUBLIC` grants |

**Nothing here can be slow and nothing here can fail.** A nullable `ADD COLUMN` with no
default has been metadata-only since PostgreSQL 11 — no row is rewritten, so the 1,003 rows
and 344 kB are irrelevant to it, and the `ACCESS EXCLUSIVE` lock is held for a catalogue
update. There is no `UPDATE`, no `CREATE INDEX`, no type change and no `NOT NULL`, which is
the only shape of `ADD COLUMN` that existing data can refuse. This is a strictly smaller
claim than `022`, which rewrote 755 rows and built an index.

**The rollout window is safe, and nullability is what makes it safe.** The new container
runs `alembic upgrade head` while the `022` container is still serving. That older image has
no `odds_unpriced_since_utc` or `odds_checked_at_utc` in its `Fixture` model: SQLAlchemy
emits explicit column lists, so its `SELECT`s cannot see columns added underneath them, and
its `INSERT`s omit both — which succeeds precisely because they are nullable. A `NOT NULL`
column without a default would have failed every fixture write from the still-serving old
image for the length of the rollout, which is the daily discovery job's whole output.

**There is no backfill, deliberately, and that is a correctness choice rather than a
shortcut.** Every row starts `NULL` — unmarked, shown on the card, asked about — which is
exactly the behaviour that shipped before this batch. The marker is a thing the deployment
*learns* from a sweep that actually reached the provider; the first card load after the
migration teaches it. A backfill would have to guess which fixtures a bookmaker prices, and
guessing wrong hides a fixture members can legitimately pick.

**API rollback is unavailable the moment `023` applies**, on the same terms as `012`
onwards: every pre-`023` image ships revisions `001`–`022` only, so against a database
stamped `023` its Alembic fails with `Can't locate revision identified by '023'` before
uvicorn is reached, the `&&` chain in `nixpacks.toml` stops, and the healthcheck fails. **Do
not attempt a Railway rollback to `daa4bd5c` or anything older after this ships.** The
recorded baseline is a record, not a usable target. Vercel rollback is unaffected.

**Unlike `022`, there is no data hazard behind that block.** A `022` image on a `023`
database would simply never read or write the two columns; they would sit at whatever the
last `023` sweep left, going stale but never wrong, and nothing derives a pick, a price, a
score or a standing from them. The only cost of running one would be that the card stops
filtering and the request saving is lost — that is, the state production is in today. If a
future release ever makes pre-`023` images bootable against this database, running one is
**safe**, which is the opposite of `022`'s answer and worth recording as such.

Recovery once `023` *has* applied is forward-only:

1. **Deploy a corrected image at head `023` or higher.** The normal path.
2. **Disabling Batch 114's filter needs no migration and no deploy.** Set
   `ODDS_UNPRICED_RECHECK_SECONDS=0` on the Railway service: every marked fixture then falls
   due for re-check on every sweep, so `askable` returns the whole card and the request
   saving disappears — the pre-batch behaviour, reached by one variable. The filter itself is
   `pickable`, which reads the stored marker; to take that out as well,
   `UPDATE fixtures SET odds_unpriced_since_utc = NULL` restores every row to the card
   immediately and costs nothing else, because nothing derives from the column.
3. **`UPDATE fixtures SET odds_unpriced_since_utc = NULL, odds_checked_at_utc = NULL`
   returns the table to its pre-Batch-114 contents, and that is its entire effect.** The two
   columns have no foreign key, no index, no constraint and no dependant; every read that
   predates this batch ignores them. It cannot damage a pick, a price, a score or a standing.
   The deployment re-learns the markers on the next sweeps at the usual cost.
4. **Never run `alembic downgrade` against production.** This downgrade *is* schema-clean —
   two columns, no dependants — and would even restore pre-`023` bootability. It is still
   forbidden: the running image is at `023` and would re-apply it on the next boot, and the
   information it discards (which fixtures the bookmaker has been observed not to price) is
   recoverable only by re-spending the provider requests this batch exists to save.

**What this shipment does to the size of things**, since Supabase production is a Free plan
whose egress quota has a standing unattributed consumer (FEAT-A09, which has already caused
one 402):

* **Storage is not the concern.** Two nullable timestamps on 1,003 rows is at most ~16 kB of
  actual storage, and nullable columns added at the end of a row cost nothing until written.
* **The recurring write is small and bounded by the marker, not by the card.** Only fixtures
  whose marker is set, cleared or re-confirmed are written; a fixture that was priced and
  still is writes nothing. On the measured 264-fixture round that is at most a few hundred
  row updates per re-check window, not per card load.
* **The read is unchanged.** The two columns ride along on a `SELECT` the card already made.
* **The net effect on the odds provider is a large reduction**, which is the point: a sweep
  stops paying for the fixtures the bookmaker prices nothing on.

**Post-deploy checks specific to this shipment**, beyond the standard `/health` and
`/health/ready` agreement at `023`:

1. **`alembic upgrade head` must print exactly one `Running upgrade 022 -> 023` line** in the
   bounded boot-log snapshot. More than one, or none, means the database was not where this
   plan assumes.
2. **Confirm both columns landed and the table's guard rails did not move.** In the same
   in-container session: `fixtures.odds_unpriced_since_utc` and `fixtures.odds_checked_at_utc`
   both present as `timestamp without time zone`, both **nullable**, both defaulting to
   `NULL`; `fixtures` still RLS **enabled and forced** with zero `anon`/`authenticated`/`PUBLIC`
   grants; column count 9 → 11; index count unchanged. The table count does not change —
   `023` creates no table.

   *(Corrected after the fact: this line first said "index count unchanged at 3". The index
   count is **2** — the primary key and `uq_fixtures_provider_event`. The figure was written
   without having been measured, because the pre-deploy query batch that would have taken it
   failed against the pooler and was replaced by one that omitted it. The property being
   asserted is unaffected and did hold: `023` contains no `create_index`, and the count is 2
   before and after.)*
3. **Confirm every row starts unmarked**: zero rows with a non-null
   `odds_unpriced_since_utc` immediately after the migration, before any card has been loaded.
   A non-zero count would mean a backfill ran that this plan says does not exist.
4. **Watch the first sweep actually learn.** After one authenticated card load of an open
   round, `odds_unpriced_since_utc` should be non-null for the fixtures Bet365 prices nothing
   on and null for the rest, with `odds_checked_at_utc` set on exactly those rows. This is the
   one check that cannot be made before shipping, because the marker is the thing the
   deployment learns.
5. **Then re-measure the budget constants.** See the note below: the round production holds
   has already outgrown the figure Batch 114 recorded.

#### The measurement Batch 114 recorded is already stale

Batch 114 sized its budget on the round measured during the outage — **202 fixtures, 103 of
them `england-fa-cup` qualifying ties that Bet365 priced none of** — and recorded it as
`OBSERVED_LARGEST_ROUND` / `OBSERVED_UNPRICED` in `apps/api/tests/test_request_budget.py`.
Preflight for this shipment measured the live database and found the largest round is now
**264 fixtures**, on 2026-09-11 for `mccann-s-defenders`.

That is the new Postgres-backed tripwire
(`test_the_budget_covers_the_largest_round_the_database_holds`) doing exactly what it was
written for, and it is worth being precise about what it does and does not mean:

* **It does not block this shipment, and it does not make the fix wrong.** The filter is
  strictly better at any round size — the bigger the unpriced tail, the more it saves. A
  264-fixture round unfiltered is 27 requests a sweep and 54/hour at the near tier, which is
  the state production is in *right now*; every part of this batch reduces that.
* **It does mean the recorded certification is understated.** The suite currently certifies
  the arithmetic for 202/99. It passes on the gate because CI runs against a scratch database
  with no rounds in it, so the tripwire skips.
* **The honest number cannot be taken before shipping.** `OBSERVED_UNPRICED` for the 264-
  fixture round is knowable only from the marker this migration creates, or by spending ~27
  live provider requests probing prices on a match day — which is the budget this batch
  exists to protect.
* **The composition has already changed, and it vindicates the design.** The 264-fixture
  round holds **zero** FA Cup fixtures; its long tail is 40 `england-amateur-fa-trophy` plus
  a spread of `england-amateur-*` divisions. Batch 114's scope boundary says narrowing
  `leagues.competitions` is the wrong mechanism and the deployment learning *per fixture* is
  the right one. A per-competition filter tuned to `england-fa-cup` a day ago would already
  be catching nothing.

**Owner action recorded here rather than assumed:** after this ships and the first sweeps
have written markers, re-measure both constants against production and re-run
`test_request_budget.py`, then fix whatever it turns red. That is a follow-up batch, not a
condition on this deployment.

## Shipment — 2026-09-06, `4fb18923` (Batch 114, migration `023`)

The live-defect fix. Source commit `4fb189233f2e068b98425769d8068dbccf75fa0b`, carrying
Batch 114 (`cc863124`), its close-out, and the approved `023` recovery plan. Taken **before**
Batches 112 and 113 on the batch's own instruction, being the fix for an outage that had
already refused members a pick.

`ci-local.sh` PASS (11 checks) from the clean checkout at `9ce972f3`, whose delta to the
shipped commit is **docs-only** (162 added lines in this file, verified with
`git diff --name-only`); a green GitHub Actions run exists for `9ce972f3` itself; `git diff
--check` clean; repository at a sole Alembic head of `023`.

Preflight confirmed by read-only inspection, never from cached CLI state: project
`the-coupon-production`, environment `production` and service `api` each the sole entry under
the recorded IDs; `railwayConfigFile` **null**; 13 of 13 required Railway variables present by
name alone; zero `BF_*`; Vercel production carrying `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY`
encrypted and production-scoped. Window checked rather than assumed: next lock 2026-09-11
10:30Z, **zero pending picks**, nothing in play.

**IaC was deliberately not applied, and that is the notable operational fact of this
shipment.** `config plan` reported `0 to add, 2 to change, **2 to destroy**` — the two changes
being the familiar never-converging fields, the two destructions being
`ODDS_CACHE_NEAR_TTL_SECONDS` and `ODDS_CACHE_PICK_TTL_SECONDS`, which `.railway/railway.ts`
does not declare because they were set by hand at 09:02 UTC on 2026-09-05 to mitigate the
outage. `/ship-prod` says stop on a destructive plan and never pass `--confirm-destructive`,
so the plan was reviewed, **not applied**, and the pinned file removed. Skipping it changes
nothing about what deploys: those four fields are real on the deployment manifest regardless,
which the post-deploy manifest below confirms.

**The ordering hazard, and why the variables were retired second.** Applying the plan — or
deleting the variables first by any route — would have minted a redeploy of the *old*
`daa4bd5c` image on the repository defaults, which is precisely the configuration that
exhausted the plan that morning, with none of Batch 114 present to compensate. `railway
variable delete` has **no `--skip-deploys` flag**, so a delete-then-upload sequence could not
be made safe. The order taken was upload first, then delete: every intermediate state carried
the full fix and merely looser TTLs.

`RAILWAY_GIT_COMMIT_SHA` stamped to `4fb18923…` with `--skip-deploys`, worktree re-checked
clean immediately before the upload, `railway up` with every selector explicit: deployment
**`45bca567-03bb-48a8-b1da-e2e8f9ff13a1`**, `SUCCESS` in about two minutes, message `ship
production 4fb1892`, `imageDigest
sha256:6317d41170930cdeb1d81127c14f09ddf2023294c59b211581d103097b6f9857`.

Then both overrides were deleted. **The delete minted no redeploy**, so the serving container
kept its env snapshot and still read `3600`/`3600` — confirmed by grepping `/proc/1/environ`
for the key names and by reading `settings` in-container. One `railway redeploy` was therefore
required: deployment **`aadbc897-7e8b-415c-aab3-0138cf4ec2a1`**, `SUCCESS`. After it the
running container reads `near_ttl 1800`, `pick_ttl 60` — the repository defaults — with **zero
`ODDS_CACHE_*` keys in the process environment. The deployment and `config.py` no longer
disagree.** Batch 114's other settings read as shipped: `unpriced 21600`, `recheck 21600`,
`cooldown 300`, `hourly 100`, `daily 500`, `reserve 50`, `refresh 9,11`.

Section 4 skipped by design: Vercel's GitHub integration had already built `4fb18923` as
`dpl_6Qvw3kDe8epXjinnGq3n4gQ4MTgs`, holding the stable alias — confirmed by reading
`meta.githubCommitSha` from the Vercel API, not inferred from timing. Predecessor
`dpl_Fr58pqvagXwrEdgiDTUUKpRfYf4e` (`9ce972f3`) is the **Vercel rollback baseline**. The
Railway rollback baseline recorded before this shipment, `09a91247-…`, is already `REMOVED`,
and a pre-`023` image is forbidden as a target anyway — see the recovery plan.

Post-deploy: `/health` reports sha `4fb18923…` and migration `023`; `/health/ready` agrees at
`023` with `db: ok`. The manifest confirms `numReplicas: 1`, `multiRegionConfig: {
"europe-west4-drams3a": { numReplicas: 1 } }`, `sleepApplication: false`, `ipv6EgressEnabled:
true`, `healthcheckPath /api/v1/health/ready` at `300`, `restartPolicyType ON_FAILURE` ×3,
`limitOverride.containers` `cpu 0.25` / `memoryBytes 500000000`, `builder NIXPACKS` with
`nixpacksConfigPath /nixpacks.toml`.

The migrating boot printed **exactly one** `Running upgrade 022 -> 023` line; the redeploy
printed none, which is the correct answer for a container booting against a database already
at head. Both boots logged `api starting` and `scheduler started` with **all eleven jobs
registered**. Across 40 and 45 log lines: zero structlog warnings, zero genuine errors, zero
5xx, zero hits on all five leakage patterns. (Railway tags stderr as `level: error`, so every
uvicorn `INFO` line carries that tag; the count above excludes them. A first pass at this
analysis read only the `message` field and so scanned empty strings for the 29 structlog
lines, which put `event` there instead — the figures here are from re-parsing the whole line.)

The plan's schema checks all held: both columns present as `timestamp without time zone`,
**nullable**, defaulting to `NULL`; `fixtures` column count 9 → 11; RLS **enabled and forced**
with zero `anon`/`authenticated`/`PUBLIC` grants; table count unchanged at 20; and **zero rows
marked or checked**, which is the evidence that no backfill ran.

Combined smoke: the stable web root, `/football?date=2026-05-02` and
`/leagues/2-1-hibs/round` all return 200 and serve a byte-identical SPA shell (sha256
`481cc728…`, 3,844 bytes), retaining `strict-transport-security`, `nosniff`,
`referrer-policy`, `permissions-policy` and `cache-control`. CORS preflight from the exact
recorded origin returns 200 with the matching `access-control-allow-origin` and
`access-control-allow-credentials: true` on both the card and the pick-submit route; both
still answer 401 unauthenticated, as does the admin dashboard. Readiness and migration head
rechecked after the frontend promotion and still agree at `023`.

Backup/restore-point identity: **none** — production has no managed backup, no PITR and no
durable dump, under the owner's 2026-07-30 deferral.

`scripts/check-deploy-drift.sh` reports **in sync**: `origin/main` and the deployed API both
at `4fb18923`, migration `023`.

**Two things remain open, and neither is a defect in this shipment.**

1. **The marker has not been observed writing yet.** Post-deploy check 4 needs an
   authenticated member to open a pick screen — the marker is written by the card sweep, and
   there is no way to trigger one from here without a member's credentials. `fixtures` reads
   zero marked and zero checked, which is the correct starting state. Confirm on the next
   card load.
2. **The budget constants are understated.** The largest round in production is **264
   fixtures** against the `OBSERVED_LARGEST_ROUND = 202` Batch 114 recorded, and its long tail
   is `england-amateur-*` rather than the FA Cup. See the note in the recovery plan above: the
   honest re-measurement needs the marker this migration creates, so it is a follow-up batch.

## Shipment — 2026-09-04, `2a1f74da` (Batch 110, migration `022`)

The Group M checkpoint. Source commit `2a1f74da32cf02b3db518cb373092e1582d74098`, carrying
Batch 110 (`3887a5a`) plus its close-out and the approved `022` recovery plan. `ci-local.sh`
PASS (11 checks) from the clean checkout; a GitHub Actions run exists for the commit and its
identical-code predecessor `ca5c8869` is green; `git diff --check` clean; repository at a
sole Alembic head of `022`.

Preflight confirmed by read-only inspection, never from cached CLI state: project
`the-coupon-production`, environment `production` and service `api` are each the sole entry
under the recorded IDs; `railwayConfigFile` **null**, so nothing competes with
`.railway/railway.ts`; all 13 required Railway variables present by name only; Vercel
production carries `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY` encrypted and production-scoped.
Pre-deploy baseline `/health` `3366b38f` / `021`, `/health/ready` `db: ok` / `021`.

**IaC applied before the upload, and it minted nothing.** `config plan` reported
`0 to add, 2 to change, 0 to destroy`, touching only the existing `api` service:
`build.nixpacksConfigPath` null → `nixpacks.toml`, and `deploy.numReplicas` null → 1,
`deploy.restartPolicyType` null → `ON_FAILURE`, `deploy.sleepApplication` null → false —
Railway normalising stored nulls to the values already declared. Applied from the pinned
plan with `--yes`, without `--confirm-destructive` or any value-revealing flag, and the plan
file removed afterwards. Unlike the `021` shipment **no redeploy was minted**, so there was
nothing to poll: `1e33a63b` stayed live at `3366b38f` / `021` throughout.

`RAILWAY_GIT_COMMIT_SHA` was then stamped to `2a1f74da…` with `--skip-deploys`, the worktree
re-checked clean immediately before the upload, and `railway up` ran with every selector
explicit: deployment **`2f866d18-0726-493d-8516-b24076451364`**, `SUCCESS`, message
`ship production 2a1f74d`, `imageDigest
sha256:d410525af19e5f5122b6408571fb145554e305ac94c48893b4238b0528e52210`. Build to healthy in
about three minutes, no stall.

**Railway rollback baseline: `1e33a63b-ebb4-463d-9134-7e5e00866339`** — serving `3366b38f`
at head `021`. Recorded, and **not a usable target**: this shipment migrates, so a pre-`022`
image cannot resolve revision `022` and fails before uvicorn. Recovery is forward-only per
the approved plan, whose cheapest levers need no migration at all.

Section 4 was skipped by design. Vercel's GitHub integration had already built `2a1f74da` as
`dpl_DTatDKgcSanJzqFoqPCiDuDgzVtY` (immutable
`the-coupon-production-hblcm5pks-craigr973s-projects.vercel.app`), and it already held the
stable alias `https://the-coupon-production.vercel.app` — confirmed by reading
`githubCommitSha` from the Vercel API and by `vercel inspect` on the alias, not inferred from
timing. Its predecessor `dpl_3jSd44Kx6mm2xeJo6Yd4cqcwYE6H` (`ca5c8869`) is the **Vercel
rollback baseline**. Worth noting for future shipments: a bare `vercel list` in this
repository read **staging**, exactly as this document warns.

Post-deploy verification: `/health` reports sha `2a1f74da…` and migration `022`,
`/health/ready` agrees at `022` with `db: ok`. The deployment manifest confirms
`numReplicas: 1`, `multiRegionConfig: { "europe-west4-drams3a": { numReplicas: 1 } }`,
`sleepApplication: false`, `ipv6EgressEnabled: true`, `healthcheckPath /api/v1/health/ready`
at `300`, `restartPolicyType ON_FAILURE` ×3, `limitOverride.containers` `cpu 0.25` /
`memoryBytes 500000000`, `builder NIXPACKS` with `nixpacksConfigPath /nixpacks.toml`.

**Every check the `022` plan asked for passed**, run in-container over the app's own session:

* `Running upgrade 021 -> 022` appears **exactly once** in the boot log.
* `matches.state` is `character varying(16)`, `NOT NULL`, default `'scheduled'`; index
  `ix_matches_competition_season_state` present; **zero** rows with a null or empty state.
* The backfill agrees with the old column exactly: **755 of 755** rows read `finished`, and
  **zero** rows are `finished` while `state <> 'finished'`. The measured table was unchanged
  in size by the migration, as predicted — `ADD COLUMN` with a constant default rewrites
  nothing.
* `matches` remains RLS **enabled and forced** with **zero** `anon`/`authenticated`/`PUBLIC`
  grants. The public table count stays at **20**: `022` creates no table, so an unchanged
  count is the expected result here rather than a warning sign.
* The new route answers: 200 with a complete, chronological season for a stored club
  (Banks O'Dee, `scotland-highland-league`, 2026), 404 for an unknown club id, 422 without a
  competition, and 401 unauthenticated from the public origin — while a neighbouring
  nonexistent path returns 404, which is what distinguishes "deployed and gated" from
  "missing". Every row currently reads `finished`; the season's unplayed fixtures arrive with
  the first 06:30 sweep after this deploy.

Combined smoke: the stable web root and the non-mutating deep link `/football?date=2026-05-02`
both return 200 and serve a byte-identical SPA shell (entry `/assets/index-DPLMGYVa.js`),
retaining `strict-transport-security`, `x-content-type-options: nosniff`, `referrer-policy`,
`permissions-policy` and `cache-control: public, max-age=0, must-revalidate`. A CORS preflight
from the exact recorded origin returns 200 with
`access-control-allow-origin: https://the-coupon-production.vercel.app`,
`access-control-allow-credentials: true` and `vary: Origin`, on both an existing route and the
new one. API readiness and migration head were rechecked afterwards and still agree at `022`.

Bounded log snapshot after the smoke: 51 lines, **zero** genuine errors, zero warnings, zero
5xx, and zero hits across all five leakage patterns (DSN, JWT, private key, api key, PIN).
Seven entries carry Railway's `level: error` tag and every one of them is an `INFO` line from
alembic or uvicorn — Railway tags stderr as error, which is worth knowing before it is read as
a fault. The scheduler started with all eleven jobs registered, and `run_connection_warmup`
and `run_live_scores` both executed successfully with the FotMob session established.

Backup/restore-point identity: **none** — production has no managed backup, no PITR and no
durable dump, under the owner's 2026-07-30 deferral. Rollback reverts application deployments
only, and for this shipment the API half of that is unavailable.

`scripts/check-deploy-drift.sh` reports **in sync**: `origin/main` and the deployed API both
at `2a1f74da`, migration `022`.

## Shipment — 2026-09-04, `daa4bd5c` (Batch 111; no API change, no migration)

**The first deliberately empty shipment, and it is recorded because the emptiness is the
point.** Preflight found nothing API-facing outstanding: the three commits between the
deployed image and `origin/main` touch only `apps/web/**`, `docs/**`, `STATUS.md` and
`session-log.md` — verified by `git diff --name-only 2a1f74da..HEAD` filtered against
`apps/api/`, `migrations/`, `nixpacks.toml` and `.railway/`, which matched nothing, not
merely by trusting `check-deploy-drift.sh`'s own verdict of *"Nothing to ship — redeploying
would rebuild the same service."* Batch 111 is web-only and had already reached members
through Vercel's auto-deploy. The owner was told the deploy would rebuild an identical
service and chose to ship anyway; this section records what that costs and what it does not.

**No migration, and therefore — for the first time since Batch 107 — a usable rollback.**
The repository's sole Alembic head is `022` and production was already at `022`, so step
1.7's forward-recovery-plan gate does not apply. More usefully, the new image ships exactly
the revisions `001`–`022` the database is at, so the previous deployment can boot against it.
**Railway rollback baseline `2f866d18-0726-493d-8516-b24076451364` is a real target here**,
not the record-only baseline the `021` and `022` shipments had to write down.

Preflight otherwise as before and all read-only: project `the-coupon-production`,
environment `production`, service `api` each the sole entry under the recorded IDs;
`railwayConfigFile` **null**; 13 of 13 required Railway variables present by name alone;
Vercel production carrying `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY` encrypted and
production-scoped. `ci-local.sh` PASS (11 checks), a green GitHub Actions run exists for
`daa4bd5c` itself, and `git diff --check` is clean.

IaC: `config plan` again reported `0 to add, 2 to change, 0 to destroy` against the `api`
service only — the same four fields (`build.nixpacksConfigPath`, `deploy.numReplicas`,
`deploy.restartPolicyType`, `deploy.sleepApplication`) that the `022` shipment also applied.
**Railway does not persist these back to `serviceInstance`**, which reads `null` for
`numReplicas` and `region` before and after; the values are real on the *deployment*
manifest. So this plan is idempotent but never converges, and an identical plan on the next
shipment is expected rather than a sign that the last apply failed. Applied from the pinned
plan with `--yes`, no `--confirm-destructive`, plan file removed. No redeploy was minted, so
there was nothing to poll and `2f866d18` stayed live and healthy throughout.

`RAILWAY_GIT_COMMIT_SHA` stamped to `daa4bd5c…` with `--skip-deploys`, worktree re-checked
clean immediately before the upload, `railway up` with every selector explicit: deployment
**`0e271014-5dd6-4af6-9bd4-e7e04dc4d333`**, `SUCCESS` in about ninety seconds, message
`ship production daa4bd5`, `imageDigest
sha256:21e94cc5dc8fd3a8af8de061f601e1e04adc172a99017d1725e14115bf46bc77`. **The digest
differs from the `022` shipment's even though the API is byte-identical**, because
`railway up` uploads the whole working directory and Batch 111 changed `apps/web`. A
different digest here does not mean different API behaviour.

Section 4 skipped by design: Vercel's GitHub integration had already built `daa4bd5c` as
`dpl_256t84JoKjbBMAcXqSKhrY3pNxnS`, holding the stable alias — confirmed by reading
`meta.githubCommitSha` from the Vercel API and by `vercel inspect` on the alias, not inferred
from timing. Predecessor `dpl_CnpDDNWTDoUEctVEZR3mauNBmz9L` (`a0dc8a22`) is the **Vercel
rollback baseline**.

Post-deploy: `/health` reports sha `daa4bd5c…` and migration `022`; `/health/ready` agrees at
`022` with `db: ok`. The deployment manifest confirms `numReplicas: 1`,
`multiRegionConfig: { "europe-west4-drams3a": { numReplicas: 1 } }`, `sleepApplication:
false`, `ipv6EgressEnabled: true`, `healthcheckPath /api/v1/health/ready` at `300`,
`restartPolicyType ON_FAILURE` ×3, `limitOverride.containers` `cpu 0.25` /
`memoryBytes 500000000`, `builder NIXPACKS` with `nixpacksConfigPath /nixpacks.toml`.

**The boot log contains no `Running upgrade` line at all**, which is the specific thing worth
checking on a non-migrating shipment: one would have meant the database was not where
preflight thought. The scheduler started with all eleven jobs registered and
`run_connection_warmup` executed successfully against the database. Across 44 log lines:
zero genuine errors, zero warnings, zero 5xx, zero hits on all five leakage patterns. Six
entries carry Railway's `level: error` tag and every one is an `INFO` line from uvicorn —
Railway tags stderr as error.

Combined smoke: the stable web root, `/football?date=2026-05-02` (Batch 109) and
`/football/teams/t-arsenal?competition=…&season=…` (Batch 111) all return 200 and serve a
byte-identical SPA shell, retaining `strict-transport-security`, `nosniff`,
`referrer-policy`, `permissions-policy` and `cache-control`. CORS preflight from the exact
recorded origin returns 200 with the matching `access-control-allow-origin` and
`access-control-allow-credentials: true` on both an existing route and Batch 110's team-season
route, which still answers 401 unauthenticated. Readiness and migration head rechecked
afterwards and still agree at `022`.

Backup/restore-point identity: **none** — production has no managed backup, no PITR and no
durable dump, under the owner's 2026-07-30 deferral.

`scripts/check-deploy-drift.sh` reports **in sync**: `origin/main` and the deployed API both
at `daa4bd5c`, migration `022`.

## Shipment — 2026-09-12, `b95d81dd` (Batches 112 and 116, migration `024`)

Source commit `b95d81dd6bdcf8f4a78aad247e6f1fb912d47983`, carrying Batch 112 (`282db2a`,
retiring stranded rounds and removing the per-league ad-hoc endpoint), Batch 116
(`b7afab2` + `7967e4d`, a pick alert that names its fixture, and item 2 resolved to no code
change), their close-outs, and the approved `024` recovery plan. `ci-local.sh` PASS (11
checks) from the clean checkout; a GitHub Actions run exists for the shipped commit itself
and is green; `git diff --check` clean; repository at a sole Alembic head of `024`.

**Shipped after the day's lock, deliberately.** 2-1 Hibs locked at 13:30 UTC and preflight
began at 13:49, so no round was taking picks during the deploy. The twelve picks that round
carries were `pending` throughout and are untouched — settlement runs at 18:00/20:00/22:00
London and needs only that the service is healthy, which it is.

Preflight confirmed by read-only inspection, never from cached CLI state: project
`the-coupon-production`, environment `production` and service `api` each the sole entry
under the recorded IDs; `railwayConfigFile` **null**; 13 of 13 required Railway variables
present by name alone, with **zero** `ODDS_CACHE_*` keys — the temporary override retired
on 2026-09-06 has stayed retired. **A `vercel list` run without the production project
pinned returned the *staging* project's deployments**, exactly the trap section 4 documents;
the production listing was re-taken through the API with `projectId` explicit, and the
rollback baseline below comes from that.

Rollback baselines: Railway **`f5113599-b122-45a5-8d0a-4251f8142c02`** (`7dd8f3d`, head
`023`) and Vercel **`dpl_FPZhDSWGZQTzKm3uV8ne6cCTub8U`** (`8447dd6`). **The Railway one
stopped being usable the moment `024` applied** — every pre-`024` image ships revisions up
to `023` only and fails to boot against a migrated database. It is a record, not a target.

IaC: `config plan` reported `0 to add, 2 to change, 0 to destroy` against the `api` service
only — the same four fields (`build.nixpacksConfigPath`, `deploy.numReplicas`,
`deploy.restartPolicyType`, `deploy.sleepApplication`) the `022`, `023` and `daa4bd5c`
shipments also applied, `destructive: false`. Applied from the pinned plan with `--yes`, no
`--confirm-destructive`, plan file removed. **Unlike the last shipment this apply minted a
redeploy** — `acd0b32e-2e14-4813-85a7-a712f54d6a7f`, a redeploy of the then-current
`7dd8f3d` image — which was polled to `SUCCESS` before any source was uploaded, as the
workflow requires so that two images never run boot migrations at once.

`RAILWAY_GIT_COMMIT_SHA` stamped to `b95d81dd…` with `--skip-deploys`, worktree re-checked
clean immediately before the upload, `railway up` with every selector explicit: deployment
**`9f158e05-c60f-4442-a422-1faa92687104`**, `SUCCESS` in about seventy seconds, message
`ship production b95d81d — Batches 112 and 116, migration 024`, `imageDigest
sha256:b66dfd0fa6b407df68987dc28c5371472285d3147eea3c3f173cc722c402674b`.

Section 4 skipped by design: Vercel's GitHub integration had already built `b95d81dd` as
`dpl_Buq9PZGxhD29wCAaKjC935PDkHJf`, holding the stable alias — confirmed by reading
`meta.githubCommitSha` from the Vercel API, not inferred from timing.

Post-deploy: `/health` reports sha `b95d81dd…` and migration `024`; `/health/ready` agrees
at `024` with `db: ok`. The deployment manifest confirms `numReplicas: 1`,
`multiRegionConfig: { "europe-west4-drams3a": { numReplicas: 1 } }`, `sleepApplication:
false`, `ipv6EgressEnabled: true`, `healthcheckPath /api/v1/health/ready` at `300`,
`restartPolicyType ON_FAILURE` ×3, `limitOverride.containers` `cpu 0.25` /
`memoryBytes 500000000`, `builder NIXPACKS` with `nixpacksConfigPath /nixpacks.toml`.

**The boot log contains exactly one `Running upgrade 023 -> 024` line**, which is the
recovery plan's first post-deploy check. Across 95 lines: zero errors, zero tracebacks,
zero 5xx, and zero hits on all five leakage patterns. The scheduler started with its jobs
registered.

The plan's remaining checks, read back in-container: head `024`; all four columns present
on `gameweek_completions` as nullable with no default (`market` and `outcome` on the reused
`pick_market` / `pick_outcome` types — **no enum type was added**); column count 9 → 13 with
the index count unchanged at 2; **2 rows, 0 of them populated**, so nothing was backfilled;
RLS still **enabled and forced** with zero `anon`/`authenticated`/`PUBLIC` grants; and the
twelve pending picks still pending.

Combined smoke: the stable web root, `/football` and
`/leagues/2-1-hibs/predictions` all return 200 and serve a byte-identical SPA shell,
retaining `strict-transport-security`, `nosniff`, `referrer-policy`, `permissions-policy`
and `cache-control`. CORS preflight from the exact recorded origin returns 200 with the
matching `access-control-allow-origin` and `access-control-allow-credentials: true`.
**Batch 112's removal verified live**: `POST /api/v1/leagues/{slug}/gameweeks` answers
`405` while `GET` on the same path still answers `401` — the method is gone, the collection
is not. Readiness and migration head rechecked afterwards and still agree at `024`.

Backup/restore-point identity: **none** — production has no managed backup, no PITR and no
durable dump, under the owner's 2026-07-30 deferral.

`scripts/check-deploy-drift.sh` reports **in sync**: `origin/main` and the deployed API both
at `b95d81dd`, migration `024`.

### Forward recovery plan — migration `025`, Batch 113

**Status: approved by the owner, 2026-09-22. Cleared to ship.**

Required by `/ship-prod` step 1.7 before `025` may be deployed. Batch 113's API half has
been on `main` since 13 September and is **not** in production: the deployed image is
`b95d81dd` at head `024`, while its web half has been live on Vercel since the same day
and currently calls an admin Calendar route the deployed image answers `404`. That gap is
the reason to ship, and it is nine days old.

Re-confirm every measurement below before deploying, as the `023` and `024` plans were.

**`025` is the smallest shape a migration can be: one new empty table.** It issues a
single `CREATE TABLE season_calendars` (five columns, integer primary key, an empty-array
default) followed by a conditional `DO` block that enables and forces row-level security
on **that new table only**, revokes `anon`/`authenticated` privileges on it and adds a
restrictive deny policy. It alters no existing table, adds no column to one, creates no
index on existing data, changes no type, adds no constraint to existing rows, and performs
no backfill. Measured read-only from production on 2026-09-22:

| measured | value |
| --- | --- |
| `alembic_version` | `024` |
| PostgreSQL | 17.6 |
| `season_calendars` already present | **no** — `025` collides with nothing |
| `auth` schema present | **yes** — so the RLS hardening block does execute |
| live leagues | **1** (`2-1-hibs`, 12 members); five others soft-deleted |
| profiles | 13 |
| rounds | 24, all in season 2026 — earliest `2026-08-08`, latest `2026-10-03` |
| rounds settled / locked-unsettled / open | 9 / 13 / **0** |
| picks | 87, **0 pending** |
| distinct league windows | 1 |
| next lock | **none — no round is open** |
| whole database | 17 MB |

**Nothing here can be slow and nothing here can fail on existing data.** Creating a table
that does not yet exist is a catalogue insert; it takes no lock on any table a member
reads or writes, because it touches no such table. The RLS statements apply to the table
being created in the same transaction. There is no `UPDATE`, no `CREATE INDEX`, no type
change and no `NOT NULL` against existing rows — the shapes that can refuse or block.
This is a **smaller** claim than `024`, which added four columns to an existing table.

**The rollout window is safe in both directions, and emptiness is what makes it safe.**
The new container runs `alembic upgrade head` while the `024` container is still serving.
That older image has no `SeasonCalendar` model and never names `season_calendars`, so a
table appearing underneath it is invisible: SQLAlchemy emits explicit column lists and the
old image issues no statement against the new table at all. In the other direction the new
image finds the table **empty**, which is the designed state — `calendar_for` returns
`None` and the public label falls back to the round's existing per-league ordinal, exactly
as the web half has been doing against the `024` API since 13 September. **Shipping the
schema therefore renames nothing.** No member sees any label change from this deployment.

**The one interaction that could have renamed rounds is already guarded, and it is worth
stating explicitly because it is the failure this plan exists to rule out.** After the
ship, the daily discovery job calls `ensure_calendar_for_new_season` whenever it creates a
round. Had that function anchored season 2026 from whichever round discovery happened to
sync next — an October date — every historic August and September round would have
clamped to week `1`, performing the owner's backfill through the scheduler and renaming
rounds members have already played. It does not: the function counts existing rounds in
the season first and returns without writing when any exist, with the reasoning recorded
in its own docstring. Production has 24 rounds in season 2026, so **discovery cannot
anchor it**. Verified in the code being shipped, not assumed.

**Forward recovery, which is the whole point of this document, because there is no way
back.** Production has no backup, no PITR and no durable dump under the owner's
2026-07-30 deferral, and a pre-`025` image cannot resolve revision `025`, so the previous
Railway deployment stops being a rollback target the moment this lands. What that costs is
unusually small here:

- **If the migration itself fails**, the boot sequence fails before uvicorn, Railway's
  health check never passes, and the `024` container keeps serving. Production is
  unaffected and there is nothing to recover — fix forward and redeploy.
- **If the new image misbehaves after booting**, the recovery is to ship a corrected image
  forward. The table is empty and read-only in practice until the backfill runs, so
  disabling the feature needs no migration: nothing depends on `season_calendars`
  containing anything.
- **`downgrade()` drops the table**, which is lossless only while it is empty — as it will
  be for the whole of this shipment. After the backfill it would discard the anchor and
  any declared extra weeks; those are re-derivable from the rounds by re-running the
  backfill, but a downgrade is still not the intended path and is not authorised here.
- **The backfill is not part of this shipment.** `python -m src.backfill_season_calendar
  --dry-run` reports every public label that would move; `--apply` writes the calendar.
  Both remain a separate, explicit owner action after this ship, per the Batch 113 row and
  the owner's 2026-09-05 decision. Nothing in this deployment runs them.

**The window is as good as it gets, and that is unusual enough to say.** At the time of
measuring, **no round is open and no lock is pending** — `2-1-hibs` has nothing taking
picks. The moment a migration of this shape is least welcome is a rollout straddling a
lock or a member's submission, and right now neither exists. Ship well clear of the next
round opening rather than waiting for a quieter moment that will not come.

**Two things measured here that the 2026-09-13 review got slightly wrong**, recorded so
the next reader does not trust the stale figure: production has **one** live league, not
five — the other five rows are soft-deleted — so the review's "5 leagues, largest 12
members" data shape was five *rows* rather than five live leagues, and every
per-league-scaled measurement in it is correspondingly conservative. And **13 rounds sit
`locked` and unsettled, all holding zero picks**: empty rounds that locked and had nothing
to settle. They are harmless to scoring and to this migration, but they are the residue
the review's stray-round finding (CORR-09) describes, visible in production data.

Backup/restore-point identity: **none**, as above.

### 2026-09-23 — six shipments in one overnight run, ending at `42e79d8b` (no migration)

Recorded in one entry rather than six because they share every material fact: **migration
head stayed `025` throughout**, no shipment introduced an Alembic revision, so none needed
a forward recovery plan and every predecessor remained a bootable rollback target. Each ran
the same non-destructive Railway IaC plan first (`0 to add, 2 to change, 0 to destroy`,
re-asserting the four fields Railway nulls out after a deploy), polled its redeploy to
`SUCCESS`, stamped `RAILWAY_GIT_COMMIT_SHA`, then uploaded. Vercel section 4 was a **no-op
every time** — the GitHub auto-deploy already held the stable alias, confirmed by reading
`githubCommitSha` from the Vercel API rather than inferring it from timing.

The per-shipment deployment IDs are in the table above. The detailed per-shipment records —
preflight results, smoke output, redacted log findings — are in the owner's run log,
`~/coupon-overnight-2026-09-23.md`, which is the fuller account.

**Current state after the last of them:** Railway `adc3c65e-8bca-4ae5-8a66-0ac270af089a`
serving `42e79d8b`, Vercel `dpl_D8ssU6XvfEaDZFvbFpsFLccFSths` on the stable alias,
`check-deploy-drift.sh` **in sync**.

**Rollback baselines for the next shipment:** Railway
`1d73c835-17d5-434a-b6d7-091d562668a1` (serving `ec5d9223`, bootable at head `025`) and
Vercel `dpl_HXQdPeck9knZx9dz1ytqLMh6Gdo3` (`1e1df7a4`). Backup/restore-point identity:
**none**, under the owner's 2026-07-30 deferral.

**Database audit at the last shipment**, read-only and without exposing any value: RLS
enabled on **21 of 21** public tables, **no** table grants to `anon`, `authenticated` or
`PUBLIC`, no schema-usage rows for those roles, PostgreSQL 17.6. No downgrade was run and
production Supabase was not attached to MCP.

**One gap worth knowing before the next shipment.** Production returns `404` for
`/openapi.json`, so a shipped schema change cannot be observed from outside without
authenticating. The evidence that a given commit is running is the `sha` field on
`/api/v1/health` plus the gate at that commit — not a schema probe.

### 2026-09-24 — `8d898b4f` refused by Railway at `SNAPSHOT_CODE`; nothing shipped

Recorded because a *failed* shipment is the one that leaves misleading state behind, and
this one is a clean example of the failure mode `/ship-prod` guards against.

The shipment carried Batches 144, 145, 146 and 128, **including migration `026`**, with the
owner's written approval of `docs/runbooks/migration-026-recovery.md` that morning.
Preflight passed in full: clean `main` at `8d898b4f`, a green `Quality` CI run for that
commit, the local gate green (1,300 backend / 1,180 frontend), every Railway selector
confirmed by read-only GraphQL with `railwayConfigFile` null, all thirteen required
variables present, Vercel production carrying both encrypted values, and
`check-migration-recovery.sh` passing on the new plan.

The IaC step succeeded — redeploy `29f319d7-85ee-4136-8066-c7b1f1879ca7`, `SUCCESS`, serving
the *previous* commit `42e79d8b` as it should. `railway up` then returned a transport error,
and the deployment it created, `74baee41-fb1d-4eec-898c-7a6a5cc65caa`, went `FAILED` with
`configErrors: ["Failed to create code snapshot. Please review your last commit, or try
again."]`.

**It failed at `SNAPSHOT_CODE`, which is the upload — the only deployment event recorded.**
No image was built, no container started, and `alembic upgrade head` never ran. The
decisive evidence is `/api/v1/health/ready`, which reports the head the **database** is at:
`025`. **Migration `026` did not apply**, and production never left `29f319d7`.

**There was nothing to roll back.** The single mutation was `RAILWAY_GIT_COMMIT_SHA`, which
is stamped *before* the upload and therefore claimed `8d898b4f` while `42e79d8b` was
serving. It was set back immediately and verified by reading the variable, not inferred:
`check-deploy-drift.sh` reports `DRIFTED — 5 of 19`, which is the truth. Had it been left,
drift would have reported `in sync` against a commit production was not running — the
2026-08-20 failure this step exists to prevent.

| | |
| --- | --- |
| Failed deployment | `74baee41-fb1d-4eec-898c-7a6a5cc65caa` (`FAILED`, `SNAPSHOT_CODE`) |
| Restored / still live | `29f319d7-85ee-4136-8066-c7b1f1879ca7` (`SUCCESS`, `42e79d8b`, migration `025`) |
| Vercel | untouched; `dpl_F89j4NNt5iuPT1ewkZ6unwB8w8Pg` holds the stable alias |
| Vercel rollback baseline | `dpl_CwNapM8ziQNfvsMQRbMXn4dY2gqh` |
| Database | `025`, unchanged |

**Two things for whoever retries this.** The rollback baseline is now `29f319d7`, not
`adc3c65e` — the IaC redeploy superseded it and Railway has marked the older one `REMOVED`.
And **the Vercel CLI token in this environment has expired** (`invalidToken` from the REST
API), so the web half was confirmed by fetching the live stylesheet and checking it carries
Batch 164's rules and not the removed font, rather than by reading `githubCommitSha`. That
is a stronger check of what is actually served, but the token needs renewing before a
shipment that has to move Vercel itself.

### 2026-09-24 — `13431987`, Phase 7 (Batches 144, 145, 146, 128) — **migration `026`**

The retry of the shipment refused an hour earlier at `SNAPSHOT_CODE`. Nothing was changed
between the two attempts except one docs commit recording the first; the tree, the CI run
and the gate were green for both, which is the evidence that the first failure was Railway's
and not the repository's.

Railway `673b9f15-4c81-492d-a498-290fc306de90` (IaC redeploy, `SUCCESS`, still serving the
previous commit) is this shipment's **rollback baseline** — with the caveat that `026` has
now been applied, so restoring it needs the plan in
`docs/runbooks/migration-026-recovery.md` rather than a plain redeploy. Its predecessors
`29f319d7-…` and `adc3c65e-…` are superseded.

Railway `8701d8c3-7102-4fa5-a108-515bd762937e`, `SUCCESS`. The deployment log records
`Running upgrade 025 -> 026` completing before uvicorn bound, and `/api/v1/health/ready`
— which reports the head the **database** is at, not the image's — returns `026`. The two
agree, which is what proves the boot-time migration finished.

Vercel was a no-op; the GitHub auto-deploy already held the stable alias.

Post-deploy verification: `/health` `200` reporting `sha 13431987` and `migration 026`;
`/health/ready` `200`, `db: ok`, `026`. Web root and `/leagues/discover` both `200` and
byte-identical, carrying CSP, `X-Frame-Options: DENY`, HSTS, nosniff, referrer and
permissions policies. CORS preflight `200` from the stable origin with credentials, and a
foreign origin refused `400` with no `Access-Control-Allow-Origin`. Manifest: one replica in
`europe-west4-drams3a`, sleep off, IPv6 egress on, 0.25 vCPU / 500 MB, healthcheck
`/api/v1/health/ready` at 300s, restart policy `ON_FAILURE`. Bounded log snapshot: 44 lines,
zero errors, clean on all five leak patterns.

**One preflight check could not be completed and is recorded rather than glossed.** Step 3's
direct database session — the RLS and `anon`/`authenticated`/`PUBLIC` grant recheck, and
confirming Batch 146's two indexes exist — needs `db.pugujiiojitstkilphrz.supabase.co`,
which resolves **IPv6-only**. The machine running this shipment lost its IPv6 stack during
the window (`ping6` could not reach even a literal address), which is the same fault behind
the first attempt's upload failure. It was verified in full at the 2026-09-23 shipment — 21
of 21 public tables with RLS, no grants to those three roles — and migration `026` creates
two indexes and touches neither RLS nor grants, so the expected answer is unchanged. That is
a reason it is probably fine, not evidence that it is. **Re-run
`scripts/check-migration-recovery.sh`'s sibling audit from a host with IPv6 before the next
shipment.**

Backup/restore-point identity: **none**, under the owner's 2026-07-30 deferral.

**Also outstanding:** the Vercel CLI's REST token in that environment is expired
(`invalidToken`), so the web half was confirmed by fetching the live stylesheet and checking
it carries Batch 164's rules and not the removed font, rather than by reading
`githubCommitSha`. Renew with `vercel login` before a shipment that has to move Vercel.


### 2026-09-26 — `b3836f97`, Batches 155, 153, 142, 95, 134 and 136 (no migration)

Scheduled by the owner on 2026-09-25, because Batch 136 changes API and web together: its
Settings → Your data card calls `/api/v1/me/export` and `/api/v1/me/delete`, which only this
shipment serves. The gate ran green on the exact commit (11 checks, 1,335 backend and 1,187
frontend tests, 0 skipped) **before** `main` was pushed, and the API upload followed the push
within minutes, so the web half was ahead of its routes for only the IaC redeploy and the
build — about ten minutes. GitHub Actions run `36237604539` exists for the commit and passed
all four jobs.

Preflight: Railway targets confirmed by name under the recorded IDs (`the-coupon-production`
/ `production` / `api`), `railwayConfigFile` **null**, 13 of 13 required variables present by
name, no `BACKUP_*` variables (Batch 95's backup therefore stays off); Vercel production holds
encrypted production-scoped `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY`;
`scripts/check-migration-recovery.sh` **PASS — this shipment applies no migration
(production at 026)**. IaC `config plan` reported the usual `0 to add, 2 to change, 0 to
destroy` against the `api` service only, the same four fields; applied, which started
redeploy `6d3633bf-4a89-4b9e-bbc8-f59fbcfa946c` of the previous image, polled to `SUCCESS`
before the upload.

Railway `6d3633bf-4a89-4b9e-bbc8-f59fbcfa946c` (IaC redeploy of `13431987`) is this
shipment's **rollback baseline**, and it is a plain one: nothing was migrated, so the previous
image boots against the database as it stands. Vercel's baseline is
`dpl_ucKjQQDxtqEY1daxAm63WkjEi7dy` (`f60b1a03`).

Railway `f75f5de9-0df6-4523-916d-21f6cb660830`, `SUCCESS`. `/health` `200`, `sha b3836f97`,
`migration 026`; `/health/ready` `200`, `db: ok`, `026`. The three new routes answer `401`
unauthenticated (`GET /me/export`, `POST /me/delete`, `POST /admin/picks/{id}/correct`)
against `404` for an unknown one. Manifest: one replica in `europe-west4-drams3a`, sleep off,
restart `ON_FAILURE`, healthcheck `/api/v1/health/ready` at 300s, 0.25 vCPU / 500 MB, IPv6
egress on, `NIXPACKS` with `/nixpacks.toml`. Bounded log snapshot: 50 lines, zero errors,
clean on all five leak patterns; alembic, uvicorn and the scheduler all started.

Vercel was a no-op: the GitHub auto-deploy `dpl_2FzrjD2DpWJwuQRRbbURkGoffKBJ` held the stable
alias, `READY`, `githubCommitSha b3836f97` — read from the API this time, the CLI token having
been renewed by the owner on 2026-09-25.

Post-deploy smoke: web root, `/leagues/discover` and `/settings` all `200` on one SPA asset,
carrying CSP, `X-Frame-Options: DENY`, HSTS, nosniff, referrer and permissions policies. CORS
preflight `200` from the stable origin with credentials; a foreign origin refused `400` with
no `Access-Control-Allow-Origin`. `scripts/check-deploy-drift.sh`: **in sync**.

**The direct-database recheck owed since Phase 7 is done**, over `railway ssh` in a read-only
transaction: 21 of 21 public tables have RLS enabled and forced, zero table grants to `anon`,
`authenticated` or `PUBLIC`, neither role has `USAGE` on `public`, both of migration `026`'s
indexes (`ix_gameweeks_starts_on`, `ix_picks_gameweek_id`) exist, head `026`.

Backup/restore-point identity: **none yet** — Batch 95's weekly off-site archive shipped
switched off and waits for the owner to provision R2 (`docs/runbooks/backup-restore.md`).

The Vercel CLI now keeps a short-lived access token beside a refresh token in `auth.json`:
the raw token answers `403` once it has aged, while any `vercel` command refreshes it. Run
one (`vercel whoami`) before reading the token for a REST call.

### 2026-09-26 — `fccbfa90`, Batch 135 (no migration)

Scheduled by the owner at about 17:10 BST so that it would be live before the 18:00 settle
sweep: production's Gameweek 8 had locked at 14:30 with 12 picks, all pending, so it was
due to settle tonight — on the old image, telling nobody. API only. The gate ran green on
the exact commit from a clean checkout (11 checks, 1,342 backend and 1,187 frontend tests,
0 skipped), and GitHub Actions run `36254265849` exists for the commit and passed.

Preflight: Railway targets confirmed by name under the recorded IDs (`the-coupon-production`
/ `production` / `api`), `railwayConfigFile` **null**, 13 of 13 required variables present by
name, no `BACKUP_*` variables; Vercel production holds encrypted production-scoped
`VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY`; `scripts/check-migration-recovery.sh` **PASS —
this shipment applies no migration (production at 026)**. IaC `config plan` reported the
usual `0 to add, 2 to change, 0 to destroy` against the `api` service only, the same four
fields; applied, which started redeploy `cf8b924e-8952-41b6-97c6-dbfce02412c3` of the previous
image, polled to `SUCCESS` before the upload. `config apply` printed no deployment id this
time; the redeploy appears in `deployment list` with reason `redeploy`.

Railway `cf8b924e-8952-41b6-97c6-dbfce02412c3` (IaC redeploy of `f75f5de9`) is this
shipment's **rollback baseline**, and a plain one: nothing was migrated. Vercel's baseline is
`dpl_JQv72Dzik7xHBUyzSsyqtATt377g` (`fccbfa90`); the web app did not change.

Railway `dbe274e8-b15a-4c06-a4a2-3de5997cad92`, `SUCCESS` at 17:28 BST. `/health` `200`,
`sha fccbfa90`, `migration 026`; `/health/ready` `200`, `db: ok`, `026`. Manifest: one
replica in `europe-west4-drams3a`, sleep off, restart `ON_FAILURE`, healthcheck
`/api/v1/health/ready` at 300s, 0.25 vCPU / 500 MB, IPv6 egress on, `NIXPACKS` with
`/nixpacks.toml`. Bounded log snapshot: 46 lines, zero errors, clean on all five leak
patterns; alembic, uvicorn and the scheduler all started.

Vercel was a no-op: the GitHub auto-deploy `dpl_JQv72Dzik7xHBUyzSsyqtATt377g` held the stable
alias, `READY`, `githubCommitSha fccbfa90`.

Post-deploy smoke: web root, `/leagues/discover` and `/settings` all `200` on one SPA asset,
carrying CSP, `X-Frame-Options`, HSTS, nosniff, referrer and permissions policies. CORS
preflight `200` from the stable origin with credentials; a foreign origin refused `400` with
no `Access-Control-Allow-Origin`. `scripts/check-deploy-drift.sh`: **in sync**. Read-only
database recheck over `railway ssh`: 21 of 21 public tables with RLS enabled and forced, zero
table grants to `anon`, `authenticated` or `PUBLIC`, no `USAGE`, head `026`.

Backup/restore-point identity: **none yet** — Batch 95's backup is still switched off.

### 2026-09-27 — `c671ccf9`, Batch 148 (no migration)

Scheduled by the owner at close-out, which the safety guard required: Batch 148 is API +
web, so the close-out push released its web half — a dialog telling a renamed member their
sign-in name changed — before the API could serve it. The dialog renders nothing until
`/api/v1/me/rename-notice` exists. The gate ran green on the exact commit from a clean
checkout (11 checks, 1,349 backend and 1,197 frontend tests, 0 skipped), and GitHub Actions
run `36304350112` exists for the commit and passed.

Preflight: Railway targets confirmed by name under the recorded IDs (`the-coupon-production`
/ `production` / `api`), `railwayConfigFile` **null**, 13 of 13 required variables present by
name, no `BACKUP_*` variables; Vercel production holds encrypted production-scoped
`VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY`; `scripts/check-migration-recovery.sh` **PASS —
this shipment applies no migration (production at 026)**. IaC `config plan` reported the
usual `0 to add, 2 to change, 0 to destroy` against the `api` service only, the same four
fields; applied, which started redeploy `d295c44a-ea26-4575-9bb7-469f2e6d8cf1` of the previous
image, polled to `SUCCESS` before the upload. `config apply` again printed no deployment id.

Railway `d295c44a-ea26-4575-9bb7-469f2e6d8cf1` (IaC redeploy of `dbe274e8`) is this
shipment's **rollback baseline**, and a plain one: nothing was migrated. Vercel production
was already `dpl_8dMZXBdnSJuxUerq8aDaCzATVzhs` (`c671ccf9`), the close-out push, which
carries the dialog; the last build without it is `dpl_8mU9qpVZ6pqZQXErPHHH8Rp9uqpe`
(`5b74d65a`). Rolling the API back alone is enough to hide the dialog.

Railway `07af30bc-5395-4f88-a75a-3f0957921928`, `SUCCESS` at 09:42 BST, 80 seconds after the
upload. `/health` `200`, `sha c671ccf9`, `migration 026`; `/health/ready` `200`, `db: ok`,
`026`. An unauthenticated `GET /api/v1/me/rename-notice` answers `401`, where an unknown path
answers `404`, so the route is live. Manifest: one replica in `europe-west4-drams3a`, sleep
off, restart `ON_FAILURE`, healthcheck `/api/v1/health/ready` at 300s, 0.25 vCPU / 500 MB,
IPv6 egress on, `NIXPACKS` with `/nixpacks.toml`. Bounded log snapshot: 44 lines, zero
errors, clean on all five leak patterns; alembic, uvicorn, the scheduler and the boot-time
rename-notice task all ran. A rescan after the smoke read 49 lines with the same result.

Vercel was a no-op: the GitHub auto-deploy `dpl_8dMZXBdnSJuxUerq8aDaCzATVzhs` held the stable
alias, `READY`, `githubCommitSha c671ccf9`.

Post-deploy smoke: web root, `/leagues/discover` and `/settings` all `200` on one SPA asset,
carrying CSP, `X-Frame-Options`, HSTS, nosniff, referrer and permissions policies. CORS
preflight `200` from the stable origin with credentials; a foreign origin refused `400` with
no `Access-Control-Allow-Origin`. `scripts/check-deploy-drift.sh`: **in sync**. Read-only
database recheck through `railway run` and a direct asyncpg connection: 21 of 21 public
tables with RLS enabled and forced, zero table grants to `anon`, `authenticated` or `PUBLIC`,
no `USAGE`, head `026`.

**Recorded an hour late.** The shipping session hit its spend limit after these checks and
before writing this record. A second session wrote it at about 10:45 BST from that
session's transcript, after its own read-only recheck: `/health` still `c671ccf9` at `026`,
drift **in sync**, the stable alias still on `dpl_8dMZXBdnSJuxUerq8aDaCzATVzhs`, and run
`36304350112` `success` on `c671ccf9`.

Backup/restore-point identity: **none yet** — Batch 95's backup is still switched off.

### 2026-09-27 — `b08a47f3`, Batch 115 and its measurement fix (no migration)

API only. Batch 115 replaced the request-budget suite's typed round size with the largest
stored production round and lengthened only the browse cache tiers; its prerequisite fix
remeasured the production fixture pool at 36 competitions, 23 after the unchanged product
trim. The exact clean commit passed the local gate (11 checks, 1,350 backend and 1,197
frontend tests, 0 skipped), and GitHub Actions run `36314373806` exists for the commit and
passed.

Preflight: Supabase `pugujiiojitstkilphrz` was `ACTIVE_HEALTHY` in London; Railway targets
matched the recorded project, environment, service and domain, `railwayConfigFile` was
null, and all 13 required variables were present by name with no `BACKUP_*` variables.
Vercel production held encrypted production-scoped `VITE_API_URL` and
`VITE_VAPID_PUBLIC_KEY`. `scripts/check-migration-recovery.sh` passed: production and the
repository were both at `026`, so this shipment applied no migration.

The pinned IaC plan reported 0 to add, 2 to change and 0 to destroy against the existing
`api` service only. Applying it started redeploy
`e77dde8f-9bf3-4c6c-9080-addf52504307` of `c671ccf9`; it reached `SUCCESS` before the source
upload and is this shipment's plain rollback baseline. Nothing migrated, so that image
boots against the database as it stands.

Railway `86f9ba84-b72d-4791-80ab-c3730ccd9032`, `SUCCESS`. `/health` returned `200`, SHA
`b08a47f3` and migration `026`; `/health/ready` returned `200`, `db: ok` and `026`.
Manifest: one replica in `europe-west4-drams3a`, sleep off, restart `ON_FAILURE`, healthcheck
`/api/v1/health/ready` at 300 seconds, 0.25 vCPU / 500 MB and IPv6 egress on. The final
bounded Railway snapshot held 49 lines with zero startup or migration errors and no hit on
the five credential/member-data leak patterns. Railway labels six normal Alembic/Uvicorn
stderr lines as error-level; all six classified to those two startup components.

Vercel was a no-op: GitHub had already deployed `b08a47f3` as
`dpl_3robg45FXRnNWsmETNvrs1dagtL6`, `READY`, and the stable alias pointed to it. Its static
deployment produced no runtime log lines.

Post-deploy smoke: web root, `/leagues/discover` and `/settings` all returned `200` with one
SPA asset and retained CSP, `X-Frame-Options: DENY`, HSTS, nosniff, referrer, permissions
and cache headers. Exact-origin CORS returned `200` with credentials; a foreign origin was
refused with `400` and no `Access-Control-Allow-Origin`. Readiness remained green after the
web check, and `scripts/check-deploy-drift.sh` reported **in sync**. A read-only production
transaction found RLS enabled and forced on 21 of 21 public tables, no table grants or
effective privileges for `anon`, `authenticated` or `PUBLIC`, no schema grants, and head
`026`.

Backup/restore-point identity: **none yet** — Batch 95's backup is still switched off.

### 2026-10-01 — `e287ae29`, Group AG (no migration)

Group AG shipped the release-gate trust anchor, the seeded coupon journey, exact-SHA CI
waiting and durable split-shipment acknowledgements. Its application image differs because
the Railway build contains the changed backend tests; runtime API code and schema did not
change. The exact clean commit passed the local gate (12 checks, 1,350 backend and 1,215
frontend tests, seeded journey 1, 0 skipped), and exact-SHA GitHub Actions run `36889941120`
passed all three jobs. The original push run `36887835511` still had one duplicate
prod-bundle job stuck in GitHub's Chromium installation while the replacement run passed.

Preflight: Supabase `pugujiiojitstkilphrz` was `ACTIVE_HEALTHY` in London; Railway targets
matched the recorded project, environment, service and domain, `railwayConfigFile` was null,
and all 13 required variables were present by name. Vercel production held encrypted,
production-scoped `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY`. The migration-recovery check
passed with production and the repository both at `026`, so this shipment applied no
migration.

The pinned IaC plan reported 0 to add, 2 to change and 0 to destroy against the existing
`api` service only: it restored `/nixpacks.toml` as the Nixpacks config path and one replica.
Applying it started redeploy `5f000b0e-c9f0-4da6-b00f-60c2a19b9db8` of the previous image;
it reached `SUCCESS` before the source upload and is this shipment's plain rollback baseline.
Railway later marked that superseded deployment `REMOVED`; no migration prevents a plain
image redeploy against the database as it stands.

Railway `920e285c-00ef-4482-b09d-3d839aef4169`, `SUCCESS`. `/health` returned `200`, SHA
`e287ae29` and migration `026`; `/health/ready` returned `200`, `db: ok` and `026`.
Manifest: one replica in `europe-west4-drams3a`, sleep off, restart `ON_FAILURE`, healthcheck
`/api/v1/health/ready` at 300 seconds, 0.25 vCPU / 500 MB, IPv6 egress on, and Nixpacks with
`/nixpacks.toml`. The final bounded Railway snapshot held 82 lines: the scheduler's two
expected start messages, one application-start completion, one Uvicorn listener, zero
startup or migration failures and zero hits on the five credential/member-data leak
patterns. Railway classified six normal Alembic/Uvicorn stderr lines as error-level.

Vercel was a no-op: GitHub had already deployed `e287ae29` as
`dpl_D3qN6ATuXAvAWc3Kb6WGEaENw8yk`, `READY`, and the stable alias pointed to it. Its static
deployment produced no runtime log lines.

Post-deploy smoke: web root and `/leagues/discover` both returned `200` from one SPA asset
and retained CSP, `X-Frame-Options`, HSTS, nosniff, referrer, permissions and cache headers.
Exact-origin CORS returned `200` with credentials; a foreign origin was refused with `400`
and no `Access-Control-Allow-Origin`. Readiness remained green, and
`scripts/check-deploy-drift.sh` reported **in sync**. A read-only production transaction
found RLS enabled and forced on 21 of 21 public tables, no table grants or effective
privileges for `anon`, `authenticated` or `PUBLIC`, no schema grants, and head `026`.

Two verification helpers failed safely and changed nothing: the first web-asset extractor
used the wrong path expression, and the direct Supabase hostname did not resolve from the
local machine. The corrected extractor passed; the database audit used the exact project's
London session-pooler route in memory and then passed unchanged.

Backup/restore-point identity: **none yet** — Batch 95's backup is still switched off.

### 2026-10-03 — `9be47cef`, Group AC (no migration)

Group AC shipped the 2026-09-28 review's security batches: the login source allowance read
before the PIN and charged before the account (180), the league-scoped PIN reset retired with
push and in-app notices on reset and on PIN set (179), per-league display names removed so every
surface renders the global name (181), and input bounds with a per-environment CSP (182). The
exact clean commit passed the local gate (12 checks, 1,363 backend and 1,266 frontend tests,
seeded journey 1, 0 skipped), and exact-SHA GitHub Actions run `37148769864` passed all three
jobs.

Preflight: Supabase `pugujiiojitstkilphrz` was `ACTIVE_HEALTHY` in London (`eu-west-2`); Railway
targets matched the recorded project, environment, service and domain, `railwayConfigFile` was
null, and all 13 required variables were present by name. Vercel production held encrypted,
production-scoped `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY`. The migration-recovery check
passed with production and the repository both at `026`, so this shipment applied no migration.

The pinned IaC plan reported 0 to add, 2 to change and 0 to destroy against the existing `api`
service only: the Nixpacks config path, one replica, the restart policy and sleep, each from
null. Applying it started redeploy `4ee4a962-3a91-449d-b5de-11ca66bdc9f9` of the previous image;
it reached `SUCCESS` before the source upload and is this shipment's plain rollback baseline.
Railway then marked it `REMOVED`; nothing migrated, so a plain image redeploy boots against the
database as it stands.

Railway `dec590b7-865d-4c3a-8c63-4f8e6072bec9`, `SUCCESS`. `/health` returned `200`, SHA
`9be47cef` and migration `026`; `/health/ready` returned `200`, `db: ok` and `026`. Manifest:
one replica in `europe-west4-drams3a`, sleep off, restart `ON_FAILURE`, healthcheck
`/api/v1/health/ready` at 300 seconds, 0.25 vCPU / 500 MB, IPv6 egress on, and Nixpacks with
`/nixpacks.toml`. Unauthenticated probes proved the new code rather than the new stamp: the
retired league-reset and per-league-name routes answered `404`, and `/api/v1/me/pin-events`
answered `401`. Two bounded Railway snapshots (44 and 48 lines) held zero startup or migration
failures and zero hits on five credential/member-data leak patterns; Railway labelled six normal
Alembic/Uvicorn stderr lines as error-level. The scheduler logged both start messages,
registered its 14 jobs and completed the connection warm-up against the database.

Vercel was a no-op: GitHub had already deployed `9be47cef` as
`dpl_DLAdDUL51W8RUS6Xuw83Si9vMZH1`, `READY`, and the stable alias pointed to it. It serves Batch
182's production-only CSP: `connect-src` names the production API alone and `img-src` the
project's own storage host.

Post-deploy smoke: web root and `/leagues/discover` both returned `200` from one SPA asset and
retained CSP, `X-Frame-Options`, HSTS, nosniff, referrer, permissions and cache headers.
Exact-origin CORS returned `200` with credentials; a foreign origin was refused with `400` and
no `Access-Control-Allow-Origin`. Readiness remained green, and `scripts/check-deploy-drift.sh`
reported **in sync**. A read-only production transaction found RLS enabled and forced on 21 of
21 public tables, no table grants or effective privileges for `anon`, `authenticated` or
`PUBLIC`, no schema grants, and head `026`. It ran over the exact project's London session
pooler, in memory: the direct DSN was refused locally with `CantChangeRuntimeParamError`, before
and after the deploy.

Backup/restore-point identity: **none yet** — Batch 95's backup is still switched off.

Owner follow-up carried by this shipment (Batch 181): clear the per-league names nothing reads
any more, `python -m src.clear_league_name_overrides --dry-run` and then `--apply`.

### 2026-10-04 — `bb09760b`, Group AD's first checkpoint (no migration)

Group AD's first shipment carried Batch 183's high-precision combined-odds arithmetic (the
accumulator no longer raises past 10^26 at the 50-member stress shape), Batch 188's
live-league-only season-calendar reads, and the test-only rate-limit window fix `88c0f75`. It
unblocks the owner's season-calendar backfill. The exact clean commit passed the local gate
(12 checks, 1,370 backend and 1,270 frontend tests, seeded journey 1, 0 skipped), and
exact-SHA GitHub Actions run `37233222755` had passed for `bb09760b`. Shipped by the agent under
the owner's standing instruction of 2026-10-04T21:43:04Z.

Preflight: Supabase `pugujiiojitstkilphrz` was `ACTIVE_HEALTHY` in London (`eu-west-2`); Railway
targets matched the recorded project, environment, service and domain, `railwayConfigFile` was
null, and all 13 required variables were present by name. Vercel production held encrypted,
production-scoped `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY`. The migration-recovery check
passed with production and the repository both at `026`, so this shipment applied no migration.

The pinned IaC plan reported 0 to add, 2 to change and 0 to destroy against the existing `api`
service only: the Nixpacks config path, one replica, the restart policy and sleep, each from
null. Applying it started redeploy `dfc17de3-9a7e-4b1a-9a3c-911a8539db77` of the previous image;
it reached `SUCCESS` before the source upload and is this shipment's plain rollback baseline.

Railway `2fb09b79-5b70-461a-97f1-4ecc3afc5895`, `SUCCESS`. `/health` returned `200`, SHA
`bb09760b` and migration `026`; `/health/ready` returned `200`, `db: ok` and `026`. Manifest:
one replica in `europe-west4-drams3a`, sleep off, restart `ON_FAILURE`, healthcheck
`/api/v1/health/ready` at 300 seconds, 0.25 vCPU / 500 MB, IPv6 egress on, and Nixpacks with
`/nixpacks.toml`. The bounded Railway snapshot (41 lines) held zero startup or migration
failures and zero hits on five credential/member-data leak patterns; Railway labelled six normal
Alembic/Uvicorn stderr lines as error-level. The scheduler logged both start messages,
registered its 14 jobs and ran the connection warm-up.

Vercel was a no-op: GitHub had already deployed `bb09760b` as
`dpl_HSQysSgYpBR6hSiXpaHnvVGpfHUw`, `READY`, and the stable alias pointed to it.

Post-deploy smoke: web root and `/leagues/discover` both returned `200` from one SPA asset and
retained CSP, `X-Frame-Options`, HSTS, nosniff, referrer, permissions and cache headers.
Exact-origin CORS returned `200` with credentials; a foreign origin was refused with `400` and
no `Access-Control-Allow-Origin`. Readiness remained green, and `scripts/check-deploy-drift.sh`
reported **in sync**. A read-only production transaction over the exact project's London session
pooler, built in memory, found RLS enabled and forced on 21 of 21 public tables, no table grants
or effective privileges for `anon`, `authenticated` or `PUBLIC`, no schema grants, and head
`026`.

Backup/restore-point identity: **none yet** — Batch 95's backup is still switched off.

Owner follow-up carried by this shipment (Batch 188): the season-calendar backfill may now run —
`python -m src.backfill_season_calendar --dry-run`, review, then a separately authorised
`--apply`.

### 2026-10-05 — `546db3f`, Group AD's closing checkpoint (no migration)

Group AD's closing shipment carried Batch 184's non-scoring-round refusal and operator void,
Batch 185's roster-exit pick release and completion, Batch 186's shared void-leg pricing, Batch
187's fixture-wide result correction and empty-round settlement, and the join-code default fix
`f0710b0`. The exact clean commit passed the local gate (12 checks, 1,395 backend and 1,281
frontend tests, seeded journey 1, 0 skipped); its verified tree was
`a839d6834171002a0dc3ed38b7b1c09e234f6364`, so `/ship-prod` reused that proof rather than
repeating the gate. Exact-SHA GitHub Actions run `37308471050` passed all three jobs for
`546db3f`. Shipped by the agent under the owner's standing instruction of
`2026-10-05T11:57:48Z`.

Preflight: Supabase `pugujiiojitstkilphrz` was `ACTIVE_HEALTHY` in London (`eu-west-2`);
Railway targets matched the recorded project, environment, service and domain,
`railwayConfigFile` was null, and all 13 required variables were present by name. The
non-secret runtime checks confirmed production, `oddsapi` / Bet365 and the scheduler enabled.
Vercel production held encrypted, production-scoped `VITE_API_URL` and
`VITE_VAPID_PUBLIC_KEY`; its stable alias was already `READY` at `546db3f`.
`check-migration-recovery.sh` exited 0 with production and the repository both at `026`, so this
shipment applied no migration.

The pinned IaC plan reported 0 to add, 2 safe changes and 0 to destroy against the existing
`api` service only: the Nixpacks config path, one replica, restart policy and sleep fields that
Railway leaves null at the service-instance layer. Applying it created redeploy
`b52f0a9c-78dc-4eec-a52b-f765be3e6865` of the previous image; it reached `SUCCESS` before the
source upload and is this shipment's plain rollback baseline.

Railway `9d341cd1-ce34-49f5-8d79-4f9ddd942a71`, `SUCCESS`. `/health` returned `200`, SHA
`546db3f` and migration `026`; `/health/ready` returned `200`, `db: ok` and `026`. Manifest:
one replica in `europe-west4-drams3a`, sleep off, restart `ON_FAILURE`, healthcheck
`/api/v1/health/ready` at 300 seconds, 0.25 vCPU / 500 MB, IPv6 egress on, and Nixpacks with
`/nixpacks.toml`. The final bounded Railway snapshot held 57 lines, zero startup or migration
failures and zero credential/member-data leak hits; its six error-level lines were two normal
Alembic and four normal Uvicorn startup lines. The scheduler started its 13 jobs and completed
two connection warm-ups. The protected Batch 187 settled-fixtures route returned `401` without
a session, proving the new route is live rather than the old `404`.

Vercel was a no-op: GitHub had already deployed `546db3f` as
`dpl_BMP3eppfrqFGwL4t6i6dL2ZdxNer`, `READY`, and the stable alias pointed to it. Its static
deployment produced no runtime log lines.

Post-deploy smoke: web root and `/leagues/discover` both returned `200` from one SPA asset and
retained CSP, `X-Frame-Options`, HSTS, nosniff, referrer, permissions and cache headers.
Exact-origin CORS returned `200` with credentials; a foreign origin was refused with `400` and
no `Access-Control-Allow-Origin`. Readiness remained green, and `scripts/check-deploy-drift.sh`
reported **in sync**. A read-only production transaction over the exact project's London session
pooler, built in memory after the direct IPv6 hostname did not resolve locally, found RLS enabled
and forced on 21 of 21 public tables, no table grants or effective privileges for `anon`,
`authenticated` or `PUBLIC`, no schema grants, and head `026`.

Backup/restore-point identity: **none yet** — Batch 95's backup is still switched off.

### 2026-10-07 — `c530469`, Group AE (no migration)

Group AE's shipment carried Batch 189's correctly priced discovery and refresh budgets, Batch
190's upstream-only installation pick budget, Batch 191's connection-free bounded notification
fan-outs, Batch 192's flat slate-name reads, and Batch 193's staggered, recoverable scheduler
jobs. The exact clean implementation tree passed the local gate (12 checks, 1,419 backend and
1,291 frontend tests, seeded journey 1, 0 skipped), and close-out reused that proof for the
documentation-only tree `c530469`. Exact-SHA GitHub Actions runs `37600493093` for the
implementation and `37601908073` for the shipped tree passed all three jobs. Shipped by the
agent under the owner's explicit `/ship-prod` instruction of `2026-10-07T13:20:10Z`.

Preflight: Supabase `pugujiiojitstkilphrz` was `ACTIVE_HEALTHY` in London (`eu-west-2`);
Railway targets matched the recorded project, environment, service and domain,
`railwayConfigFile` was null, and all 13 required variables were present by name. Vercel held
the two required encrypted production variables, and its stable alias was already `READY` at
`c530469`. The migration-recovery check passed with production and the repository both at `026`,
so this shipment applied no migration.

The pinned IaC plan reported 0 to add, 2 safe changes and 0 to destroy against the existing
`api` service only: the Nixpacks config path, one replica, restart policy and sleep fields that
Railway leaves null at the service-instance layer. Applying it created redeploy
`98fed46d-c15f-445d-98ac-b36aa004b57b` of the previous image; it reached `SUCCESS` before the
source upload and is this shipment's plain rollback baseline.

Railway `3219c196-8b5e-40b8-8558-d313d901faf6`, `SUCCESS`. `/health` returned `200`, SHA
`c530469` and migration `026`; `/health/ready` returned `200`, `db: ok` and `026`. Manifest:
one replica in `europe-west4-drams3a`, sleep off, restart `ON_FAILURE`, healthcheck
`/api/v1/health/ready` at 300 seconds, 0.25 vCPU / 500 MB, IPv6 egress on, and Nixpacks with
`/nixpacks.toml`. The final bounded Railway snapshot held 44 lines, zero startup or migration
failures and zero credential/member-data leak hits; its six error-level lines were normal
Alembic/Uvicorn stderr. The scheduler logged both start messages, registered its 13 jobs and
completed a connection warm-up.

Vercel was a no-op for the release: GitHub had already deployed `c530469` as
`dpl_9inCkfDwnT7hFwHfKPVFhR72okGC`, `READY`, and the stable alias pointed to it.

Post-deploy smoke: web root and `/leagues/discover` both returned `200` from one SPA asset and
retained CSP, `X-Frame-Options`, HSTS, nosniff, referrer, permissions and cache headers.
Exact-origin CORS returned `200` with credentials; a foreign origin was refused with `400` and
no `Access-Control-Allow-Origin`. Readiness remained green, and `scripts/check-deploy-drift.sh`
reported **in sync**. A read-only production transaction over the exact project's London session
pooler, built in memory, found RLS enabled and forced on 21 of 21 public tables, no table grants
or effective privileges for `anon`, `authenticated` or `PUBLIC`, no schema grants, and head
`026`.

Verification-only corrections caused no production mutation: the first JSON inspection found
that `jq` was absent and was repeated with Node; the first health probe omitted `/api/v1`; the
local curl lacked header write-out variables and the response headers were parsed instead; and
the first read-only RLS query treated PostgreSQL's `PUBLIC` pseudo-role as a login role before
the corrected metadata/effective-access query passed.

Backup/restore-point identity: **none yet** — Batch 95's backup is still switched off.

### 2026-10-10 — `a2557bd`, Group AF's second checkpoint (migration `027`)

Batch 194's member notification inbox, category mutes and 30-day retention shipped under
the owner's explicit `/ship-prod`. The clean `main` tree reused the complete 12-check local
gate stamp (1,443 backend tests, 1,320 frontend tests, one seeded browser journey, zero
skips); exact-SHA GitHub Actions run `38083434377` passed all three jobs for `a2557bd`.

Preflight confirmed Supabase `pugujiiojitstkilphrz` `ACTIVE_HEALTHY` in London; the exact
Railway project, production environment, `api` service and stable domain; null
`railwayConfigFile`; all 13 required Railway variable names; and both encrypted,
production-scoped Vercel variable names. The previous API image was `a729f839` at `026`
on Railway deployment `2721fbe2-b114-4d84-ab5d-874afa211b51`. The migration recovery
check accepted the written forward plan for `027`.

The pinned Railway IaC plan had 0 additions, 2 safe updates to the existing `api` service
and 0 deletions. Its redeploy of the previous image,
`aca5be0c-8b65-4a1e-8cc7-e7ab55933ae6`, reached `SUCCESS` before the source upload.
The source deployment `6edcd515-97b3-4b5b-83b3-1208c6a5365a` reached `SUCCESS` with
one replica in `europe-west4-drams3a`, sleep off, IPv6 egress, 0.25 vCPU / 500 MB,
Nixpacks `/nixpacks.toml` and the 300-second `/api/v1/health/ready` check. `/health`
reported source `a2557bd` and bundled head `027`; `/health/ready` reported database `ok`
and applied head `027`.

A direct read-only production transaction found RLS enabled and forced on 22 of 22 public
tables, including `member_notifications`, with no `anon`, `authenticated` or `PUBLIC`
table or `public` schema grants. The audit used encrypted TLS `require`; local full
certificate verification needs the project's Supabase CA and was not claimed. A final
bounded Railway sample held 49 lines with zero failure-term or credential-pattern
matches; seven error-level startup lines were normal Alembic and Uvicorn output.

Vercel was a no-op: GitHub had already deployed `a2557bd` as
`dpl_FJWfWy2XaW1KsDDLX4oryzEXn6pP`, `READY` at the stable alias. The web root and
`/leagues/discover` both returned `200` from the same SPA asset with matching security
and cache headers. Exact-origin CORS returned `200` with credentials, a foreign origin
was refused with `400`, and an unauthenticated inbox read returned `401` rather than
the old route's `404`. Vercel had zero error log entries in the one-hour bounded read;
API readiness and deployed-API drift remained green after the combined smoke.

Backup/restore-point identity: **none yet**. Migration `027` makes the previous API image
an invalid normal rollback target because its Alembic boot check cannot resolve that
revision. Use the forward plan in `docs/runbooks/migration-027-recovery.md`; no downgrade
or version-row edit was authorised or run.

### 2026-10-13 — `9731776`, Batch 205 (migration `028`)

Batch 205's pay-to-pick ledger, weekly dues and paid-up check shipped under the owner's
`/ship-prod` authorisation for this stage (13 Oct), resumed at `2026-10-13T17:41Z` on the
owner's "try again". The clean `main` tree reused close-out's complete local gate stamp for
tree `b8f064d5` (1,468 backend tests, 1,320 frontend tests, one seeded browser journey, zero
skips; the shipped tree differs from it only in the three close-out documents). Exact-SHA
GitHub Actions runs `38411741160` (`e5a8c11`) and `38413445984` (`9731776`) passed all three
jobs.

**Batch 203 was already live, unrecorded.** Railway's deployment list shows the IaC redeploy
`6fd40488-3a8f-47c5-b230-5ccc451ff844` at `2026-10-11T10:28:03Z` and the source deployment
`de1b8aa8-9f0b-482d-bccb-5aeb6eb01928` (`deploy`) at `10:30:06Z`, and production health reported
`5882b0f` — Batch 203's close-out — at `027`. No record of that shipment existed in this file,
`STATUS.md` or `session-log.md`; it is recorded here from Railway's own list. A plan file left at
the literal path `/tmp/the-coupon-production-iac.XXXXXX.json`, dated 11 Oct, fits the same run.

Preflight confirmed Supabase `pugujiiojitstkilphrz` (`the-coupon-production`) `ACTIVE_HEALTHY` in
`eu-west-2`; the exact Railway project, `production` environment, `api` service and stable domain;
null `railwayConfigFile`; all 13 required Railway variable names; and both encrypted,
production-scoped Vercel variable names. The migration recovery check accepted the written
forward plan for `028`. Rollback baselines: Railway `de1b8aa8` (`5882b0f`, `027`) and Vercel
`dpl_4MajjZVrE3bxJRm4BjqDGgYAQVpS` (already serving `9731776`).

The pinned Railway IaC plan had 0 additions, 2 safe updates to the existing `api` service and 0
deletions — the same null-to-explicit build and deploy fields as the last three shipments. Its
redeploy of the previous image, `21a47356-332a-4324-ac6b-fbc43f509484`, reached `SUCCESS` before the
source upload. The source deployment `dd90b1c5-a0cb-4ab4-80d6-7eee53dfd9d0` reached `SUCCESS` with one
replica in `europe-west4-drams3a`, sleep off, restart `ON_FAILURE`, IPv6 egress, 0.25 vCPU /
500 MB, Nixpacks `/nixpacks.toml` and the 300-second `/api/v1/health/ready` check. `/health`
reported source `9731776` and bundled head `028`; `/health/ready` reported database `ok` and
applied head `028`.

The first bounded Railway snapshot held 42 lines with zero failure-term and zero credential-pattern
matches; its seven error-level lines were normal Alembic and Uvicorn INFO output, including
`Running upgrade 027 -> 028`, and the scheduler and connection warm-up started. A direct read-only
production transaction (TLS `require`; the certificate was not verified locally) found head `028`,
RLS enabled and forced on 24 of 24 public tables — `ledger_entries` and `payer_mappings` each with
their `deny_anon_authenticated` policy — and no `anon`, `authenticated` or `PUBLIC` table grants,
effective privileges or `public` schema grants.

Vercel was a no-op: GitHub had already deployed `9731776` as `dpl_4MajjZVrE3bxJRm4BjqDGgYAQVpS`,
`READY` at the stable alias. The web root and `/leagues/discover` both returned `200` from the same
SPA asset with CSP, `X-Frame-Options`, HSTS, nosniff, referrer, permissions and cache headers.
Exact-origin CORS returned `200` with credentials; a foreign origin was refused with `400` and no
`Access-Control-Allow-Origin`. Unauthenticated calls to the new `GET /leagues/{slug}/payments` and
`POST /leagues/{slug}/adult-confirmation` returned `401` rather than `404`. After the smoke,
readiness stayed green, `scripts/check-deploy-drift.sh` reported **in sync**, a second Railway
sample held 49 clean lines, and Vercel showed zero error and zero 5xx log entries in the hour.

Verification-only correction, with no production effect: the documented
`mktemp /tmp/the-coupon-production-iac.XXXXXX.json` does not randomise on macOS (BSD `mktemp`
needs the X's last) and failed against the 11 Oct leftover; the plan was written to a trailing-X
template instead and removed after `config apply`. The leftover file was left untouched.

Backup/restore-point identity: **none yet**. Migration `028` makes the previous API image an invalid
normal rollback target, because its Alembic boot check cannot resolve that revision. Use the forward
plan in `docs/runbooks/migration-028-recovery.md`; no downgrade or version-row edit was authorised
or run. Nothing writes the new tables until a site admin sets a league's fee.

### 2026-10-14 — `335e986`, Batch 209 (no migration)

Owner-scheduled shipment (Craig Robinson, 2026-10-13T21:42:35Z) of Batch 209: the payment link for
every member of a league with a fee, with no 18+ step (ADR 0009 amended 13 Oct), and greyed pick
cards while a member owes. Source `335e986`, Batch 209's close-out; implementation `b53ddf9`.
Exact-SHA CI green for both (`38543602917`, `38544667146`); the close-out gate stamp (tree
`e0e5323`, 12 checks, backend 1,469, frontend 1,385, journey 1, zero skips) was reused.

Preflight confirmed Supabase `pugujiiojitstkilphrz` (`the-coupon-production`) `ACTIVE_HEALTHY` in
`eu-west-2`; the exact Railway project, `production` environment, `api` service and stable domain;
null `railwayConfigFile`; all 13 required Railway variable names; and both encrypted,
production-scoped Vercel variable names. The migration recovery check passed with no migration to
apply (production at `028`). Rollback baselines: Railway `dd90b1c5` (`9731776`, `028`), then the IaC
redeploy below; Vercel `dpl_Htt7sVS3rBjKiswTNPrN4eshKpwH` (already serving `335e986`).

The pinned Railway IaC plan had 0 additions, 2 safe updates to the existing `api` service and 0
deletions — the same null-to-explicit build and deploy fields as the last four shipments. Its
redeploy of the previous image, `fd56c2dd-82a7-427d-9b63-51df4773f49b`, reached `SUCCESS` before
the source upload and is this shipment's plain rollback baseline. The source deployment
`290bafda-feab-4e80-a14c-2130c82d0649` reached `SUCCESS` with one replica in
`europe-west4-drams3a`, sleep off, restart `ON_FAILURE`, IPv6 egress, 0.25 vCPU / 500 MB, Nixpacks
`/nixpacks.toml` and the 300-second `/api/v1/health/ready` check. `/health` reported source
`335e986` and bundled head `028`; `/health/ready` reported database `ok` and applied head `028`.

The first bounded Railway snapshot held 43 lines and the second 51, each with zero failure-term and
zero credential-pattern matches; Uvicorn and the scheduler started. A direct read-only production
transaction through the project's London session pooler (`aws-1-eu-west-2`; `aws-0` refused the
connection, nothing ran there; TLS required, certificate not verified locally) found head `028`, RLS
enabled and forced on 24 of 24 public tables, no `anon`, `authenticated` or `PUBLIC` table grants
or effective privileges, and no `public` schema CREATE grants to them.

Vercel was a no-op: GitHub had already deployed `335e986` as `dpl_Htt7sVS3rBjKiswTNPrN4eshKpwH`,
`READY` at the stable alias. The web root and `/leagues/discover` both returned `200` from the same
SPA asset with CSP, `X-Frame-Options`, HSTS, nosniff and cache headers. Exact-origin CORS returned
`200` with credentials; a foreign origin was refused with `400`. The unused
`POST /leagues/{slug}/adult-confirmation` still answers `401` unauthenticated, as kept. After the
smoke, readiness stayed green and `scripts/check-deploy-drift.sh` reported **in sync**. The Vercel
log query returned no entries for the deployment.

Backup/restore-point identity: **none yet**. No migration was applied, so `fd56c2dd` (the previous
image at `028`) remains a valid normal rollback target. No production data was read or written
beyond the catalogue audit.

### 2026-10-16 — `5dd1fbe`, Batches 207 and 208 (migration `029`; first payments deployment)

Owner instruction in chat (Craig Robinson, 2026-10-16): ship both services. Source `5dd1fbe`
(Batch 211's open row on top of Batch 208's close-out `865679e`; implementations `71a0c5a` and
`22bc3cb`; production's payments switch-on `8b26336`). Exact-SHA CI green for `5dd1fbe`
(`38908989565`) and `22bc3cb` (`38881024764`); the close-out gate stamp (tree `f3b73a6`, 12
checks, backend 1,537, frontend 1,385, journey 1, zero skips) was reused, the current tree
differing only in close-out documents.

Preflight confirmed Supabase `pugujiiojitstkilphrz` `ACTIVE_HEALTHY` in `eu-west-2`; the exact
Railway project, `production` environment, `api` and `payments` services and both stable
domains; null `railwayConfigFile` on both; all 13 required `api` variable names with no
`MONZO_*`; all eight `payments` names (the four `MONZO_*` sealed) with none of the API's
credentials, `RAILWAY_GIT_COMMIT_SHA` having been added as `unknown` at the owner's request
earlier the same day; and both encrypted production-scoped Vercel names. The migration
recovery check passed for `029`. Rollback baselines: Railway `290bafda` (`335e986`, `028`), then
the IaC redeploy below; Vercel `dpl_2GfEf6tDNtxQT5GZWJiRs1BVBpSq` (already serving `5dd1fbe`).

The pinned Railway IaC plan had 0 additions, 4 updates and 0 deletions: the same
null-to-explicit `api` fields as earlier shipments, and `payments`' declared build and deploy
settings. No variable changed. It redeployed the API's previous image as
`9c36aa7b-ffd7-4638-a401-df656a73ae03` (`SUCCESS`, `335e986` / `028`); `payments`, with no
source, got no deployment. The first two source uploads timed out on a ~13 KB/s uplink and left
`9bc63825` and `0771c393` `FAILED` at `SNAPSHOT_CODE`, never running; the API stamp was set back
to `335e986` until the retry, which uploaded at ~500 KB/s.

API `dbd3af60-6de8-4101-9cb0-d2aafccdadb4` reached `SUCCESS` with one replica in
`europe-west4-drams3a`, sleep off, restart `ON_FAILURE`, IPv6 egress, 0.25 vCPU / 500 MB,
Nixpacks `/nixpacks.toml` and the 300-second `/api/v1/health/ready` check. `/health` reported
`5dd1fbe` and bundled head `029`; `/health/ready` reported database `ok` at `029`. Its bounded
log (42 lines) had zero failure-term and zero credential-pattern matches and showed
`028 -> 029`, Uvicorn and the scheduler starting. A read-only transaction through the London
session pooler (`aws-1-eu-west-2`, TLS required, certificate not verified locally) found head
`029`, RLS enabled and forced on 25 of 25 public tables, no `anon`, `authenticated` or `PUBLIC`
table grants or effective privileges, no `public` schema CREATE for them, `monzo_connections`
present with 0 rows, and no league with a `monzo_link_id`.

Payments `15e4dde8-f8cf-4565-b48e-17dfd7e9a4c0` reached `SUCCESS` with start
`python -m src.payments_service`, `/health/ready`, one replica in `europe-west4-drams3a`, sleep
off, IPv6 egress and 0.25 vCPU / 500 MB. `/health` reported `"service": "payments"`, `5dd1fbe`
and `029`; `/health/ready` reported database `ok` at `029`. Its boot agreed `029`; its log (10
lines) had zero credential-pattern matches. **It logged "monzo reading is off: the service is
not configured", and `/monzo/oauth/start` answers `503`.** The four sealed `MONZO_*` values cannot
be read back; the encryption key was never reached, so the client id, client secret or webhook
path secret failed the service's own check. Nothing reads Monzo until that is fixed.

Vercel was a no-op: GitHub had already deployed `5dd1fbe` as
`dpl_2GfEf6tDNtxQT5GZWJiRs1BVBpSq` at the stable alias. The web root and `/leagues/discover`
both returned `200` from the same SPA asset with CSP, `X-Frame-Options`, HSTS, nosniff and cache
headers. Exact-origin CORS returned `200` with credentials; a foreign origin was refused with
`400`. `scripts/check-deploy-drift.sh` reported **in sync** for both services.

Backup/restore-point identity: **none yet**. Migration `029` makes `9c36aa7b` and `290bafda` (the
`028` images) unable to boot; use `docs/runbooks/migration-029-recovery.md` to fix forward. No
production data was read or written beyond the catalogue audit and counts.

### 2026-10-16 — `bf7ecbd`, the payments settings-diagnostics fix (no migration)

Owner-approved in chat (Craig Robinson, 2026-10-16). After the owner re-sealed
`MONZO_WEBHOOK_PATH_SECRET`, payments' automatic redeploy `36c3f180` still reported Monzo reading
off with no reason. `bf7ecbd` makes the boot log name each refused `MONZO_*` variable and the rule it
breaks, never a value. Exact-SHA CI green (`38956648372`); its own complete gate stamped tree
`623ff83` (12 checks, backend 1,543, frontend 1,385, journey 1, zero skips), identical to the
shipped tree.

Preflight repeated: the same project, environment, services, domains and null `railwayConfigFile`;
all required variable names on both services, kept apart; Supabase `ACTIVE_HEALTHY`; no migration
to apply (production at `029`). The pinned IaC plan had 0 additions, 4 updates (the recurring
null-to-explicit fields on both services) and 0 deletions; its redeploys of the running images,
API `f93ba511` and payments `e687f673` (`5dd1fbe` / `029`), reached `SUCCESS` and are this
shipment's rollback baselines. Upload speed was ~2.7 MB/s.

API `53772eca-860d-4152-adc5-657bc22ecbc6` and payments `2ffbb4a0-f862-49e5-8952-28f243f62ff1`
reached `SUCCESS`; both `/health` endpoints report `bf7ecbd` and `029`, and both readiness checks
report database `ok` at `029`. Bounded logs: API 41 lines, payments 12, zero credential-pattern
matches; payments' one error line is the new diagnosis, **`MONZO_CLIENT_ID is empty;
MONZO_CLIENT_SECRET is empty`**. The read-only audit again found head `029`, RLS forced on 25 of 25
tables, no public-role grants, and `monzo_connections` empty. Vercel was a no-op (GitHub deployed
`bf7ecbd` as `dpl_64iJSK2UHF6y4VxgiQtN19L9iCXY`); the web root and a deep link returned `200`,
exact-origin CORS `200` with credentials, a foreign origin `400`. Drift: **in sync** for both.

Backup/restore-point identity: **none yet**. No migration was applied, so `f93ba511` and `e687f673`
remain valid rollback targets.

### 2026-10-17 — `bca0aaa`, the payments service writes no access log (no migration)

Owner-approved in chat (Craig Robinson, 2026-10-16). The first production connect had printed
Monzo's one-time authorisation code and state in a Uvicorn access-log line (both already spent).
`bca0aaa` runs the payments service with `access_log=False`. Exact-SHA CI green (`38974528306`);
its own complete gate stamped tree `928647d` (12 checks, backend 1,544, frontend 1,385, journey 1,
zero skips), identical to the shipped tree.

Preflight repeated with the same result as the last shipment: exact targets, null
`railwayConfigFile`, all required variable names on both services and kept apart, both Vercel
production names, Supabase `ACTIVE_HEALTHY`, no migration to apply (production at `029`). The
pinned IaC plan had 0 additions, the 4 recurring null-to-explicit updates and 0 deletions; its
redeploys of the running images, API `8f2812f7` and payments `1419b3cf` (`bf7ecbd` / `029`),
reached `SUCCESS` and were the rollback baselines.

API `27165f16-72ce-4d3f-a87e-6da2faf50b2a` and payments `7be9498d-ea12-4ef8-99fb-93b6d8d41731`
reached `SUCCESS`; both report `bca0aaa` and `029`, and both readiness checks database `ok` at
`029`. Bounded logs: API 41 lines and payments 6, with zero failure-term, credential-pattern and
access-log lines, and nothing refused. The read-only audit found head `029`, RLS forced on 25 of 25
tables, no public-role grants, one `monzo_connections` row, `connected`, last read 23:59 UTC with no
error: the connection survived the redeploy. Vercel was a no-op (GitHub deployed `bca0aaa`); the
web root and a deep link returned `200`, exact-origin CORS `200` with credentials, a foreign origin
`400`. Drift: **in sync** for both.

Backup/restore-point identity: **none yet**. No migration was applied, so `8f2812f7` and `1419b3cf`
remain valid rollback targets.

### 2026-10-17 — `88d8541`, Batch 212: members see the prize fund's targets and who has paid (no migration)

Owner-scheduled in chat (Craig Robinson, 2026-10-17T09:48:36Z) before close-out. Implementation
`06a32f6`, exact-SHA CI green (`39022638761`); close-out `88d8541`, exact-SHA CI green
(`39023375199`). The complete gate stamped tree `82dda50` (12 checks, backend 1,548, frontend
1,408, journey 1, zero skips); the shipped tree differs only in the three close-out documents.

Preflight: exact targets, null `railwayConfigFile` on both services, all required variable names
on both and kept apart, both Vercel production names encrypted, Supabase `ACTIVE_HEALTHY`, no
migration to apply (production at `029`). The pinned IaC plan had 0 additions, the 4 recurring
null-to-explicit updates and 0 deletions; its redeploys of the running images, API `d352f6eb` and
payments `1acf1785` (`bca0aaa` / `029`), reached `SUCCESS` and were the rollback baselines.

API `2966c35b-6eb3-4191-a57c-98ce88c5dc8e` and payments `f8be2071-1a85-4644-bc59-9317a97d6587`
reached `SUCCESS`: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress, 0.25 vCPU and
500 MB. Both report `88d8541` and `029`, and both readiness checks database `ok` at `029`. Bounded
logs: API 500 lines and payments 7, zero failure-term and credential-pattern lines, and no
access-log line on payments. The catalogue-only audit found head `029`, RLS forced on 25 of 25
tables and no public-role grants. Vercel was a no-op (GitHub deployed `88d8541`,
`dpl_CkfiroiTsqZ8Cg2ff4kAJuQ7Ardh` holds the alias); the web root and a deep link returned `200`
on the same bundle, exact-origin CORS `200` with credentials, a foreign origin `400`, and the new
`/money` route `401` without a session. Drift: **in sync** for both.

Backup/restore-point identity: **none yet**. No migration was applied, so `d352f6eb` and
`1acf1785` remain valid rollback targets; the web's is `dpl_8JDQVTectLaQEjrA4frPC83FaxPw`
(`83c2663`, before Batch 212's web half).

### 2026-10-18 — `0a7457b`, Batch 213: payment notices (migration `030`)

Owner-scheduled in chat (Craig Robinson, 2026-10-18T12:05:00Z) before close-out, and run on the
owner's `/ship-prod` the same day. Implementation `8797aa7`, exact-SHA CI green (`39125542792`);
close-out `0a7457b`, exact-SHA CI green (`39126181385`). The complete gate stamped tree `410c9b4`
(12 checks, backend 1,556, frontend 1,411, journey 1, zero skips); the shipped tree differs only in
the three close-out documents.

Preflight: exact targets, null `railwayConfigFile` on both services, all required variable names
on both and kept apart, both Vercel production names encrypted. Supabase `pugujiiojitstkilphrz`
listed in London; the CLI in use shows no status column, so the database was proved by the API's
readiness instead (`ok` before and after). The migration recovery check passed for `030`
(`docs/runbooks/migration-030-recovery.md`). The pinned IaC plan had 0 additions, the 4 recurring
null-to-explicit updates and 0 deletions; its redeploys of the running images, API `03ad7d4e` and
payments `36e19a56` (`88d8541` / `029`), reached `SUCCESS` and were the rollback baselines.

API `0ac1f12c-eb0b-45ba-bcee-40dffeff791b` reached `SUCCESS` and applied `029 -> 030` on boot; then
payments `ae129cb8-423c-4bbd-8e28-a3a6b7f737a1` reached `SUCCESS`. Both: one replica in
`europe-west4-drams3a`, no sleep, IPv6 egress, 0.25 vCPU and 500 MB; both report `0a7457b` and
`030`, and both readiness checks database `ok` at `030`. Bounded logs: API 45 lines and payments 6.
The API's 7 failure-term hits were Railway labelling stderr startup lines (Alembic, uvicorn) as
`error`, and its 1 credential-pattern hit was the job name `run_prune_refresh_tokens`; payments had
none, and no access-log line. The catalogue-only audit found head `030`, RLS forced on 26 of 26
tables (`notification_sends` included), no public-role grants and the three new mute columns.
Vercel was a no-op (GitHub deployed `0a7457b`, `dpl_28fvGgLaB5DREt5fd7eSpF49MUhR`); the web root and
`/settings` returned `200` on the same bundle, exact-origin CORS `200` with credentials, a foreign
origin `400`. The new `payment_notices` job first ran at 12:57 UTC and executed successfully with
nothing to send. Drift: **in sync** for both.

Backup/restore-point identity: **none yet**. Migration `030` retires `03ad7d4e`, `36e19a56` and
every earlier image as rollback targets; forward recovery is `docs/runbooks/migration-030-recovery.md`.
The web's rollback target is `dpl_3cdY7qgCCKUrZb8pucb2ByK9kTs5` (`a41af46`, before Batch 213's web
half).

### 2026-10-25 — `06d6070`, Batch 214: the owner's top-ups and Monzo's approval date (migration `031`)

Owner-scheduled in chat (Craig Robinson, 2026-10-25T09:25:36Z) before close-out, to run straight
after it. Implementation `d4880b1`, exact-SHA CI green (`40180631545`); close-out `06d6070`,
exact-SHA CI green (`40181555208`). The complete gate stamped tree `ca02675` (12 checks, backend
1,586, frontend 1,414, journey 1, zero skips); the shipped tree differs only in the three close-out
documents.

Preflight: exact targets, null `railwayConfigFile` on both services, all required variable names
on both and kept apart, both Vercel production names encrypted. The migration recovery check
passed for `031` (`docs/runbooks/migration-031-recovery.md`). The pinned IaC plan had 0 additions,
the 4 recurring null-to-explicit updates and 0 deletions; unlike 18 Oct, applying it started no
redeploy, so the rollback baselines were the running API `0ac1f12c` and payments `ae129cb8`
(`0a7457b` / `030`).

API `10e37f4a-4728-4edb-8fc4-99ecab8f43e8` reached `SUCCESS` and applied `030 -> 031` on boot; then
payments `fabe2608-645e-4b60-9034-0f4c8f46c61b` reached `SUCCESS` after nine minutes deploying.
Both: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress, 0.25 vCPU and 500 MB; both
report `06d6070` and `031`, and both readiness checks database `ok` at `031`. Bounded logs: API 49
lines with no failure term, its 1 credential-pattern hit the job name `run_prune_refresh_tokens`;
payments 33 lines with none and no access-log line. The catalogue-only audit found head `031`, RLS
forced on 27 of 27 tables (`monzo_pots` included), no public-role grants, and the live connection's
`approved_at` backfilled to 2026-10-16 21:32:44 UTC (approval lapses about 14 Jan 2027). Vercel was
a no-op (GitHub deployed `06d6070`, `dpl_EkyjbgVewksk5DfjC9RsERRnofga`); the web root and
`/leagues/2-1-hibs/admin/payments` returned `200` on the same bundle with the security headers,
exact-origin CORS `200` with credentials, a foreign origin `400`. Drift: **in sync** for both.

The payments service's first read learned 2-1 Hibs' pot from its link payments'
`metadata.collection_pot_id` and logged the real pot-move shapes: Monzo files every link payment
into the pot with its own `uk_retail_pot` debit (`trigger=collection_pot`, contributor fields), and
names the pot there by a `pot_…` id, not the `collectionpot_…` one. So no top-up was matched, as
designed for an unrecognised shape; Batch 216 is the fix.

Backup/restore-point identity: **none yet**. Migration `031` retires `0ac1f12c`, `ae129cb8` and
every earlier image as rollback targets; forward recovery is `docs/runbooks/migration-031-recovery.md`.
The web's rollback target is `dpl_5Uqmnr1Wb1fkbehKmFBGw6bseFos` (`02f96cc`, before Batch 214's web
half).

### 2026-10-25 — `b7a4d72`, Batch 216: the pot's other name, learned from Monzo's filings (no migration)

Owner-scheduled in chat (Craig Robinson, 2026-10-25T13:30:20Z) for straight after close-out.
Implementation `bbedccf`, exact-SHA CI green (`40204248583`); close-out `b7a4d72`, exact-SHA CI
green (`40205212259`). The complete gate stamped tree `d671994` (12 checks, backend 1,595,
frontend 1,414, journey 1, zero skips); the shipped tree differs only in the three close-out
documents. The migration recovery check found nothing to apply (production at `031`).

The pinned IaC plan was the same 0 / 4 / 0 as the morning's, and again started no redeploy, so
the baselines were API `10e37f4a` and payments `fabe2608` (`06d6070` / `031`). API
`f1dc894d-8393-4d95-aee9-90f68e9b03e4` reached `SUCCESS`; then payments
`d2ba459a-ecfe-483e-bb25-7ba55c0a6bc1`. Both report `b7a4d72` and `031`, readiness `ok`; drift in
sync for both. Bounded logs: API 46 lines with no failure term (its one credential-pattern hit the
job name `run_prune_refresh_tokens`); payments 8 lines with none and no access-log line. RLS
forced on 27 of 27 tables, no public-role grants. Vercel was a no-op
(`dpl_D62zHzMT6B9ukGdrPjBjMRYrGZBp`, `b7a4d72`); the web root and the payments deep link `200`,
exact-origin CORS `200` with credentials, a foreign origin `400`.

The payments service's first read learned 2-1 Hibs' pot's `pot_…` id and its `acc_…` ledger from a
link payment's filing (`joined_by=payer`), recognised the owner's two earlier moves as top-ups
into it made before it was known (`before_pot_known=2`, not counted), and re-read the 23 link
payments as duplicates. No entry was written.

Backup/restore-point identity: **none yet**. No migration was applied, so `10e37f4a` and
`fabe2608` remain valid rollback targets; this shipment changed no web code.

### 2026-10-31 — `b7a4d72`, the odds bookmaker switched to Betfair Sportsbook (no code change, no migration)

The owner approved this in chat (Craig Robinson, 2026-10-31, shortly before 10:36 UTC).
odds-api.io had moved Bet365 onto paid plans at 19:00 UTC on 26 Oct, and from the 31 Oct
round's 03:00 opening every pick was refused with `pick refused: odds unavailable` (503).
A direct probe through `railway run` read the 403 body: `Bet365 is only available on our
paid plans`. `/v3/bookmakers/selected` showed `Betfair Sportsbook` as the key's only book.

At 10:36 UTC `ODDS_API_BOOKMAKER` on the API service changed from `Bet365` to
`Betfair Sportsbook`. That redeployed the same image as API
`205b3765-b52e-443f-8923-15e0e371834c`, which reached `SUCCESS` (created 10:36:27 UTC) and
replaced `f1dc894d`.
- Health reports `b7a4d72` / `031` and readiness `ok`. Drift is in sync: one docs-only commit behind.
- The payments service was not touched.
- The boot log registered the scheduler and its 14 jobs, with no failure term.
- Before the switch, the app's own parser priced 78 of the card's 85 fixtures with Betfair Sportsbook, none in the Highland League.
- After it, `/v3/odds` for a refused fixture (`72204322`) answered `200` with that book's prices.
- A member's `POST /api/v1/leagues/2-1-hibs/picks` then returned `201 Created` on the new deployment.
- The probes spent about 13 of that hour's 100 requests.

The restart then caused a second, shorter lockout. At 11:05:43 `/odds/multi` answered `429`, and
the app held off for its 300-second cooldown. Every pick until about 11:10:43 was refused
(14 attempts, `OddsProviderRateLimited`). The provider's hour, which reset at 11:08:14, had been
spent four ways:
- the old process, before the switch;
- the probes above;
- the new process's cold sweep of the card, plus its picks;
- the 11:05 slate refresh, which walks 21 leagues.

The new process could not see the first two. Its budget counter is a sliding window of its own
requests and starts empty on every boot, so the 50-request pick reserve never engaged. Picks
saved again from 11:13. By then the counter covered every request the provider still counted,
which keeps it on the safe side until the next restart. **Do not restart the API or probe
odds-api.io in the hours before a lock.**

Rollback means setting `ODDS_API_BOOKMAKER=Bet365` again. That only works on a paid
odds-api.io plan; on the free key it brings the outage back.
Backup/restore-point identity: **none yet**. No migration was applied, and this changed no web code.

Later that day the owner chose to stay on Betfair Sportsbook rather than buy a paid plan
(ADR 0002's 31 Oct amendment). No variable changed.

### 2026-10-31 — the 24 Oct round settled by hand (no code change, no deploy)

The owner approved this in chat (Craig Robinson, 2026-10-31, shortly before 17:26 UTC):
void the abandoned Scottish Cup tie, Cumbernauld Colts v Banks O'Dee (24 Oct, event
`75364002`, abandoned at 3-2 and replayed on 31 Oct). odds-api.io answers 404 for that
event, so its one pick stayed pending and the 24 Oct round could not settle by itself.

- **What ran:** the body of `POST /admin/results/{gameweek_id}/settle` with one "Not played" result, using `voided_settlement`, `settle_gameweek`, the same `manual_settlement` audit row with the owner as actor, then `announce_round_settled`. It would have refused unless the round was unsettled with exactly one pending pick, on that tie.
- **Where it ran:** from the owner's Mac under `railway run`, with `DATABASE_URL` pointed at the session pooler, because the direct host is IPv6-only. Two `railway ssh` attempts at 17:26 and 17:30 never reached the container (`Connection closed` / `reset by 66.33.22.3 port 22`) and ran nothing.
- **Result at 17:33:42 UTC:** the tie's pick (away, 2.45) is `void` with 0 points. The round is `settled` with 4 won, 6 lost and 1 void. The audit row reads `manual_settlement` with `picks_resolved` 1, and 12 member notifications were created.

Rollback: a pick's result can be corrected through the admin correction path (Batch 187),
which audits it. Backup/restore-point identity: **none yet**.

### 2026-11-07 — `0d00825`, Batch 217 (no migration)

The owner instructed it in chat (Craig Robinson, "Ship 217 now", shortly before 17:57 UTC),
having scheduled it at 17:26 UTC for that evening, after the 7 Nov lock. It also carries
Batch 218, whose web half was already live; the API half of 218 is nothing.

Timing: after the 14:30 lock, and between the 18:05 and 20:05 settlement sweeps. The 18:05
sweep settled nothing (the 7 Nov round still had 12 pending picks), and no round locks within
three hours, so the 19:15 pick reminders had nothing to send during the overlap. The next lock
is `yer-leagues-a-joke` on Fri 13 Nov, 17:30 UTC.

Preflight: Railway targets matched the recorded project, environment, both services and both
domains, `railwayConfigFile` was null on both, and every required variable was present by name
on each service, with no `MONZO_*` name on `api` and none of the API's credentials on
`payments`. `DATABASE_URL` names `pugujiiojitstkilphrz` on both. Vercel held the two encrypted
production variables, and its stable alias was already `READY` at `0d00825`
(`dpl_4hZoKDKWB4qSPHXKeJ2aH8JmgCQK`), so the web step was a no-op. The migration-recovery
check passed with production and the repository both at `031`.

Source: `scripts/ci-local.sh` on clean `main`. Attempt 1 failed only the prod-bundle deep-link
smoke, `Port 4173 is already in use`: another project's e2e preview held the port. Attempt 2
passed all 12 checks (1,632 backend, 1,418 frontend, journey 1, no skips) and stamped tree
`24a0eae`. Exact-SHA GitHub Actions runs `42396353125` (`2fa77bd`) and `42397218255`
(`0d00825`) passed.

The pinned IaC plan reported 0 to add, 4 to change and 0 to destroy: the same null-to-default
fields as before (Nixpacks config path, one replica, restart policy, sleep), now on `api` and
`payments`. Applying it created redeploys of the previous images, API
`3a4a68bc-3551-4a38-8483-cba7615cef04` and payments `8999e0e9-ff84-4cfc-b851-f12b4f2f9019`.
Both reached `SUCCESS` before the upload and are this shipment's rollback baselines.

- **API** `1da6cb79-5e98-4b11-bfe9-67e3e9f1cc4e`, `SUCCESS` at 19:04:50. `/health` `200`, SHA `0d00825`, migration `031`; `/health/ready` `200`, `db: ok`, `031`. Manifest: one replica in `europe-west4-drams3a`, sleep off, restart `ON_FAILURE`, healthcheck `/api/v1/health/ready` at 300 seconds, IPv6 egress on, Nixpacks, 0.25 vCPU / 500 MB. Boot log: 48 lines through 19:07:39, the scheduler with its 14 jobs, no failure term, no leak pattern, five `200`s.
- **Payments** `2be8c8ea-7bdd-425b-8d59-8a5958b1511b`, `SUCCESS` at 19:07:19. `/health` `200` (`service: payments`, `0d00825`, `031`); `/health/ready` `200`, `db: ok`, `031`. Boot log clean.
- **Drift:** in sync for both services.
- **Smoke:** the web root and `/leagues/2-1-hibs/standings` answered `200` with the same SPA asset and the committed security headers; an `OPTIONS` preflight from the stable origin answered `200` with that origin and credentials allowed.
- **Database:** RLS forced on 27 of 27 tables; no table grants and no schema usage for `anon`, `authenticated` or `PUBLIC`; head `031`.

The restarts at 19:01 and 19:04 emptied the odds budget counter, clear of any lock.
Backup/restore-point identity: **none yet**. No migration was applied, so `3a4a68bc` and
`8999e0e9` remain valid rollback targets.



### 2026-11-09 — `c18e81e`, Batch 215: recover refused webhook reads (no migration)

The owner instructed `proceed` in chat after the completed batch and its recommendation to
run `/ship-prod`. No production bank probe or webhook registration change was part of this
shipment. Source: clean `main`, exact reviewed commit
`c18e81ecf4c758132b5c0a139efe8a4e2694018e`, present on `origin/main`.

Preflight re-read the exact Railway project/environment/services/domains, null
`railwayConfigFile` on both, required variable names and credential separation, and the
Supabase production project (`pugujiiojitstkilphrz`, London, `ACTIVE_HEALTHY`). Vercel's
project and alias matched the production target. The connector's environment endpoint was
unavailable; the explicitly scoped CLI confirmed encrypted production `VITE_API_URL` and
`VITE_VAPID_PUBLIC_KEY`, without values. Its stable alias was already `READY` at `c18e81e`
(`dpl_9wDdY5D1AhJaDD59qjRNUL9nBGyX`), so the web deployment step was a no-op.

The migration recovery check passed: both production and the repository were at `031`,
with no migration to apply. The guard reused the complete local gate stamp for tree
`3f5f8f166793e7212e476151c03d9a4c2b9decb7` (12 checks, 1,650 backend, 1,418 frontend,
journey 1, zero skips); only the three close-out documents differed. Exact-SHA Quality
runs `42709866012` (`68f0a19`) and `42711742354` (`c18e81e`) were successful. No local gate
was repeated at shipment. A read-only database transaction established the next locks:
13 Nov 17:30 UTC (`yer-leagues-a-joke`) and 14 Nov 14:30 UTC (`2-1-hibs`). Shipment was
23:08–23:16 UTC, clear of those locks and the 18:05/20:05/22:05 settlement sweeps.

The reviewed pinned IaC plan (SHA-256
`5cd849778161b52a4a2accea44a87b0f051255d73387d9f3d2787e3fe7f16063`) had 0 additions,
4 changes and 0 deletions: existing `api` and `payments` Nixpacks path, replica, restart
and sleep defaults only. No resources or variables were deleted. Applying it redeployed
both old images, API `574829bd-6f4d-4e28-99e7-fceeb5b823fd` and payments
`46be6c9f-f916-44cf-af82-610e808a9ac9`; both reached `SUCCESS` and reported
`0d00825` / `031` before either source upload. These are the healthy rollback baselines;
the temporary pinned plan was removed after apply.

- API `8e7bde40-0910-4dab-9709-c6382ffbb13a`: `SUCCESS`; health `200`, `c18e81e`,
  migration `031`; readiness `200`, database `ok`, `031`.
- Payments `4066c2fb-77a1-4fd2-b3e7-ba72af3bad3c`: uploaded only after API readiness;
  `SUCCESS`; health `200`, `service: payments`, `c18e81e`, `031`; readiness `200`, `ok`, `031`.
- Both manifests: exactly one active deployment and one replica in `europe-west4-drams3a`,
  no sleep, IPv6 egress on, Nixpacks, `ON_FAILURE` with three retries, 300-second readiness
  timeout, 0.25 vCPU / 500 MB, correct service-specific health path; no legacy config file.
- Bounded final log samples: API 52 lines and payments 6, startup complete and no failure,
  credential or real-name assignment pattern. Vercel's explicitly scoped 30-minute scan
  returned zero records. No raw log, variable value, token, DSN or member name was recorded.
- Combined smoke: web root and `/leagues/2-1-hibs/standings` `200`, the same
  `/assets/index-Bp7Or0RB.js`, all committed security headers, immutable asset cache and
  revalidating service worker cache; exact-origin `OPTIONS` `200` with credentials; final
  API/payments readiness `200`. Drift is in sync for both. The catalogue-only audit found
  RLS enabled/forced on 27/27 public tables and zero effective or explicit public-role
  table/schema grants.

Backup/restore-point identity: **none yet**, under the existing owner deferral. No
migration applied, so the healthy post-IaC API and payments images remain valid rollback
targets. Vercel's unchanged healthy deployment is `dpl_9wDdY5D1AhJaDD59qjRNUL9nBGyX`.

The webhook repair is deployed. A natural payment must still demonstrate recovery and
one ledger entry; none occurred in the bounded startup sample, and no bank probe,
synthetic webhook, manual bank refresh or manufactured payment was used to claim it.



### 2026-11-22 — `874d89c`, Batches 219–228: two games per week, shipped with the format off (migration `032`)

Shipped in the owner's staged plan, each stage approved in chat: the recovery point (19–21
Nov); API and payments ("lets do stage 2 now", 08:38:32 UTC); the Railway keep-list fix
("Yes, fix it first"); the web ("Approve Stage 3 now", a same-day exception to the planned
24-hour wait). Source: `fix/two-game-owner-review` at
`874d89cea18e151fc090f06ee7ded840ab18928c`, uploaded from the clean worktree
`.claude/worktrees/two-game-release` as a one-off exception to the main-only rule, so the web
could not reach `main` before its API. `main` was fast-forwarded to the same commit after
both services were verified.

Recovery point, the first since L4: Batch 95's weekly off-site backup was switched on to
Backblaze B2 (EU) on 21 Nov. A run by hand at 10:03 UTC wrote
`production/the-coupon-20261122T100332Z.dump`, 840,154 bytes, SHA-256
`c99307e513f9c89c62dae38aea2bbb522e8a95ad189ccda61c9c61d4b1f0a8ac`. The owner downloaded it
and it restored into a local PostgreSQL 17.11 in 1.2 s with all 27 tables' counts equal to
production's (17,974 rows). The database is owned by `postgres`, which the in-place restore
needs.

Preflight re-read the exact targets, null `railwayConfigFile` on both services, the required
variable names (API 13 of 13, payments 7 of 7, no cross-service names, `TWO_GAMES_ENABLED`
absent) and Vercel's encrypted `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY`, without values.
The worktree's migration recovery check passed for `032`. Next locks: 27 Nov 17:30 UTC
(`yer-leagues-a-joke`) and 28 Nov 14:30 UTC (`2-1-hibs`). Checks before upload: Quality run
`45005204745` green for `874d89c`; local gate 12 of 12 (2,074 backend, 1,505 frontend,
journey 1, zero skips, tree `c901669074d17480707b628900dee5feebf5c751`); the two-game browser
stories 30 of 30; the gate on the new API with `eed94e1`'s web 12 of 12 (1,418 frontend,
journey 1).

The IaC plan for the previous candidate, `921f576`, deleted six variables
(`BACKUP_S3_ACCESS_KEY_ID`, `BACKUP_S3_BUCKET`, `BACKUP_S3_ENDPOINT`, `BACKUP_S3_REGION`,
`BACKUP_S3_SECRET_ACCESS_KEY`, `BACKUP_STORAGE`) because they were missing from
`PRESERVED_VARIABLE_NAMES`. It was not applied. `874d89c` preserves them. Its pinned plan
had 0 additions, 4 changes (`nixpacksConfigPath` and `numReplicas` on both services,
reported as null whatever is applied) and 0 deletions. Applying it at 10:09:41 UTC
redeployed both old images, API `5c9fc1fc-9c1c-4ba7-b09c-2859281991bc` and payments
`487a9f38-604c-44ab-87ed-2ef2c2f18939`, both `SUCCESS` at `c18e81e` / `031`: the last
deployments before `032`.

- API `04a8e1d4-c748-4bba-ba21-e26e26020e20`: `FAILED` at build, nothing ran. Without
  `--path-as-root` the worktree arrived as a subdirectory and nixpacks could not find
  `apps/api/requirements.txt`. The version stamp was set back to `c18e81e` at once.
- API `1299d40b-5253-482e-8d5f-5a455e342008`, uploaded with `--path-as-root`: `SUCCESS`
  10:17:01 UTC; health `200`, `874d89c`, `032`; readiness `200`, `ok`, `032`. The boot log
  ran 031→032 once, with no failure or credential pattern, none of the three two-game jobs and
  no backup "misconfigured" line, so the sealed backup secret reached the new image.
- Payments `94dc89ad-1ab9-492e-adb5-69962b85aebd`, uploaded after API readiness: `SUCCESS`
  10:19:28 UTC; health `200`, `service: payments`, `874d89c`, `032`; readiness `200`, `ok`,
  `032`. In between, its old image answered `503` with `expected: 031`, as designed.
- Manifest: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress, Nixpacks,
  `ON_FAILURE` with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB.
- Read-only audit inside the API container: `032`; RLS enabled and forced on 42 of 42 public
  tables; no table grant and no executable function for anon, authenticated or PUBLIC; fence
  triggers on 9 tables; 37 rounds, all `legacy`; the 15 new tables empty; legacy rows 17,974,
  unchanged.
- Web: `main` pushed 11:04:05 UTC (`eed94e1..874d89c`); Vercel production
  `dpl_7ywVtuKRTotGgXTX2sfirGxu57Ur` `READY` 11:05:04 on the stable alias. Smoke: `/`,
  `/standings` and `/results` `200` with `/assets/index-38EoXdmB.js` and every committed
  header; exact-origin `OPTIONS /api/v1/me/games` `200` with credentials; unauthenticated
  `/me/games` `401`. Quality run `45015479879` green for the `main` push.
- Close-out `70ce371` pushed 11:25:55 UTC; Quality run `45017293172` green; Vercel rebuilt
  it as `dpl_3ZMkHdB3Nr4u5tEWAzd7TjFwmdSz` with the same bundle. Drift is in sync for both
  services.

Backup/restore-point identity: `production/the-coupon-20261122T100332Z.dump` (above). There is
no image rollback past `032`. While no two-game row exists,
`docs/runbooks/migration-032-undo.sql` returns the database to `031` keeping every legacy
write, after which both services go back to `5c9fc1fc` / `487a9f38`; otherwise fix forward,
with the archive as the last resort. The web rolls back to `dpl_6Exr2WUZb6RRpb6xTBC2h5sdPXQc`
(`eed94e1`), which served the new API all morning.

The owner's phone checks: after the API and payments shipment, "All look normal"; after the
web, "All look right" (Home, the current round, standings, a profile and results).

Still to observe: the first legacy settlement on `032` (Yer Leagues A Joke round 3, due in
the 22 Nov evening sweeps), the 27–28 Nov locks and settlements, and the next natural
payment matched by the new payments image. Activation is Batch 231 plus a separate owner
decision.

### 2026-11-23 — `eaf8ca7`, Batch 231: two-game activation and suspension tooling, shipped with the format off (no migration)

Approved in chat: the owner's go 1 (22 Nov, 21:00:56 UTC) covered Batch 231's close-out and its
`/ship-prod` with the format off, booked for Tue 24 Nov 13:20; at 22:45:47 UTC the owner moved
it to that night ("we can do the shipment to, I don't see what we need to wait on"). Source:
clean `main` at `eaf8ca7511629acc381906e4539b4c609504c7c0` (Batch 231's implementation
`97c9555` plus its close-out documents), uploaded from the shared checkout.

Preflight re-read the exact targets, null `railwayConfigFile`, sleep off and the readiness
checks on both services; the required variable names (API 13 of 13, payments 7 of 7, no
cross-service names, `TWO_GAMES_ENABLED` absent, the six `BACKUP_*` present) and Vercel's
encrypted `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY`, without values. The migration recovery
check passed: no migration, production at `032`. Checks before upload: Quality runs
`45081223347` (`97c9555`) and `45082642388` (`eaf8ca7`) green; local gate 12 of 12 (2,087
backend, 1,505 frontend, journey 1, zero skips, tree
`0670224535a17b0e8b6a68927f344d3607e87efa`), reused through the stamp guard because the
close-out changed only its three documents; the two-game browser stories 30 of 30. Next
lock: 27 Nov 17:30 UTC (`yer-leagues-a-joke`).

The pinned IaC plan had 0 additions, the usual 4 changes and 0 deletions. Applying it at
00:20:26 UTC redeployed both `874d89c` images: API `fe1a286e-c952-45c0-85d6-4cfbcf50caf8` and
payments `6b56c9ee-7222-439c-af86-d1fa14af32e4`, both `SUCCESS` by 00:21:52 UTC at `032`.

- API `bcf945c9-3e56-4220-96bc-24670355ee3d`, uploaded 00:22:45 UTC: `SUCCESS` 00:23:59;
  health `200`, `eaf8ca7`, `032`; readiness `200`, `ok`, `032`. The boot log ran no migration
  step (already at head) and had no failure or credential pattern, no backup "misconfigured"
  line and none of the three two-game jobs.
- Payments `3d3fcc6e-0974-46b8-8de1-b26519e66a92`, uploaded after API readiness at 00:25:18
  UTC: `SUCCESS` 00:26:34; health `200`, `service: payments`, `eaf8ca7`, `032`; readiness
  `200`, `ok`, `032`.
- Manifest: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress, Nixpacks,
  `ON_FAILURE` with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB.
- Read-only audit inside the API container: `032`; RLS enabled and forced on 42 of 42 public
  tables; no table grant and no executable function for anon, authenticated or PUBLIC; fence
  triggers on 9 tables; 37 rounds, all `legacy`; the 15 new tables empty; legacy rows 17,975.
- Web: no deployment needed. Vercel built both pushes from `main`; production
  `dpl_X7fVXS2eXLSHYAm1Xi5HKptJzJf7` (`eaf8ca7`) serves the 22 Nov bundle. Smoke: `/`,
  `/standings` and `/results` `200` with `/assets/index-38EoXdmB.js` and every committed
  header; exact-origin `OPTIONS /api/v1/me/games` `200` with credentials; unauthenticated
  `/me/games` `401`. Drift is in sync for both services.

Backup/restore-point identity: `production/the-coupon-20261122T100332Z.dump` (22 Nov); the
weekly run at 04:00 London on 23 Nov follows the shipment. No migration, so an image rollback
is clean (API `fe1a286e`, payments `6b56c9ee`), and while every two-game table is empty
`docs/runbooks/migration-032-undo.sql` still applies. The web rolls back to
`dpl_14GPgxbQrHYLuaLRvDtpsuSi5FS1` (`97c9555`), the same bundle.

Still to observe: the first legacy settlement on `032` — Yer Leagues A Joke round 3 at Mon 23
Nov 22:05 UTC, because its window closes Mon 21:00; the 22 Nov sweeps had nothing to settle
and logged no error. `TWO_GAMES_ENABLED`, Batch 228's activation checkpoint and activation
remain owner steps.

### 2026-11-23 — `2115540`, the erasure-test fix, shipped behaviour-neutral (no migration)

Approved in chat: the owner's "Yes, all four" (23 Nov, 12:24:19 UTC) accepted the morning
report's decisions, the first being "Push the erasure-test fix now, and ship it at 13:20".
The change pins one test's clock (`apps/api/tests/test_weekly_fees_lifecycle.py`); it reaches
the image only because tests live under `apps/api`, so the running code is unchanged. Source:
clean `main` at `211554015d13dd1691a9c099d2a6f23dfdf92e36`, uploaded from the shared checkout.

Preflight re-read the exact targets, a clean `main` equal to `origin/main`, and the API's
health (`eaf8ca7`, `032`). Checks before upload: Quality run `45174343097` (`2115540`) green on
all three jobs; local gate 12 of 12 (2,087 backend, 1,505 frontend, journey 1, zero skips,
tree `eea4b20b0845c4a1e1a140dc9a81161fdbd4c48a`), reused through the fix worktree's own stamp
guard, which verified the identical tree. Drift before: both services one commit behind that
reaches the image. Next lock: 27 Nov 17:30 UTC (`yer-leagues-a-joke`).

The pinned IaC plan had 0 additions, the usual 4 changes and 0 deletions. Applying it at
13:19:31 UTC redeployed both `eaf8ca7` images: API `95dad76c-be55-425f-836b-5f4a40aaf6cd` and
payments `07fdefcc-d186-4622-9bde-c5d4e58d3313`, both `SUCCESS` by 13:20:58 UTC and ready at
`032`.

- API `add870dc-ff36-499d-b568-62b1dde11ad8`, uploaded 13:21:35 UTC: `SUCCESS` 13:22:52;
  health `200`, `2115540`, `032`; readiness `200`, `ok`, `032`. The boot log ran no migration
  step and had no failure or credential pattern, no backup "misconfigured" line and none of
  the two-game jobs.
- Payments `92a2821c-9006-4a84-89fe-8cdefa10a8e8`, uploaded after API readiness at 13:23:56
  UTC: `SUCCESS` 13:25:36; health `200`, `service: payments`, `2115540`, `032`; readiness
  `200`, `ok`, `032`.
- Manifest: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress, Nixpacks,
  `ON_FAILURE` with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB.
- Variable names after the ship: API 13 of 13 and payments 7 of 7, no cross-service names,
  `TWO_GAMES_ENABLED` absent on both, the six `BACKUP_*` present.
- Read-only audit, run locally under `railway run --no-local` through the London session
  pooler because `railway ssh` was refused at the key exchange: `032`; RLS enabled and forced
  on 42 of 42 public tables; no table grant and no executable function for anon,
  authenticated or PUBLIC; fence triggers on 9 tables; 37 rounds, all `legacy`; the 15 new
  tables empty; legacy rows 17,964.
- Web: no deployment needed. Vercel built `2115540`; production
  `dpl_6ahQxw34aWiXgSLzbXQQZXVhkJVm` holds the stable alias and serves the 22 Nov bundle.
  Smoke: `/`, `/standings` and `/results` `200` with `/assets/index-38EoXdmB.js` and every
  committed header; exact-origin `OPTIONS /api/v1/me/games` `200` with credentials;
  unauthenticated `/me/games` `401`. Drift is in sync for both services.

Backup/restore-point identity: `production/the-coupon-20261123T040000Z.dump` (the weekly run,
04:00 UTC on 23 Nov, 912,932 bytes). No migration, so an image rollback is clean (API
`95dad76c`, payments `07fdefcc`), and while every two-game table is empty
`docs/runbooks/migration-032-undo.sql` still applies. The web rolls back to
`dpl_cVww3okEQriZZP99J5eLhiZfegjA` (`52a41ca`), the same bundle.

Still to observe: the first legacy settlement on `032` — Yer Leagues A Joke round 3 at 22:05
UTC today. Then, by the owner's decision 2, a fresh backup and `TWO_GAMES_ENABLED` on both
services tonight.

### 2026-11-23 — `TWO_GAMES_ENABLED=true` on both services, no rollout row (variable change)

Approved in chat: the owner's go 1 (22 Nov) covered the flag with no rollout row and legacy
verified afterwards; on 23 Nov the owner moved it from that night to the afternoon ("Yes, do
it now", after being told round 3 has no picks and nothing else blocked it). No code change:
both services keep `2115540` / `032`.

A fresh off-site backup ran inside the API container first:
`production/the-coupon-20261123T135112Z.dump`, 912,317 bytes, 13:51:14 UTC, the table counts
identical before and after (17,964 rows, 42 tables). An earlier post-shipment backup,
`production/the-coupon-20261123T133511Z.dump` (912,316 bytes), ran at 13:35.

- API: `TWO_GAMES_ENABLED=true` set at 14:03:17 UTC; redeploy
  `fd64e4a4-9614-4a4b-a603-c454caa0a257` `SUCCESS` 14:04:40; health `200`, `2115540`, `032`;
  readiness `200`, `ok`, `032`. The boot log added `run_weekly_dues`,
  `run_two_game_discovery` and `run_two_game_settlement`; their runs at 14:05:24 and
  14:06:24 succeeded and wrote nothing. No warning, error or credential pattern.
- Payments: set at 14:06:45 UTC after the API's jobs had run cleanly; redeploy
  `d2faa3eb-0e01-4b62-8c23-f948bc20c6dd` `SUCCESS` 14:07:48; health `200`,
  `service: payments`, `2115540`, `032`; readiness `200`, `ok`, `032`; boot log clean.
- Variable names after: API 13 of 13 and payments 7 of 7, no cross-service names,
  `TWO_GAMES_ENABLED=true` on both. Drift in sync.
- Read-only audit at 14:08 UTC (locally through the London session pooler): identical to
  the 13:30 audit — RLS forced 42 of 42, no public-role grants, 9 fence triggers, 37 rounds
  all `legacy`, the 15 two-game tables empty, no rollout row.

Recovery: the lossless 032 undo stops applying with the first row in a two-game table; after
that, a forward fix or the 13:51 backup. `TWO_GAMES_ENABLED` is not an emergency stop
(`docs/runbooks/two-game-activation.md`). Still to observe: round 3's settlement at 22:05 UTC
and Tuesday morning's legacy jobs under the shared request budget.

### 2026-11-23 — 2-1 Hibs activated for two games a week from Sat 28 Nov (no restart)

Approved in chat: the owner moved activation from Thursday's checkpoint to 23 Nov ("if you
say earlier is better, lets do it now", 15:39 UTC) and answered the go-2 checkpoint "Yes,
after restore". No code or variable change: both services keep `2115540` / `032`, and the
action restarts nothing.

Restore check of `production/the-coupon-20261123T135112Z.dump` (downloaded by the owner),
17:07 UTC on local PostgreSQL 17.11: 912,317 bytes, SHA-256
`46e32e6d224c5a463e56fc29761732f01db57daaf636a74a34ab3e9e06677c27`, dumped from 17.6;
restored with the runbook's filtered list (3 `supabase_admin` default-ACL entries left out)
into an empty database; `032`, 42 of 42 tables and 17,964 rows identical to production at
13:51; RLS forced 42 of 42, no public-role grants; the `2115540` API ready on it.

- Activation at 17:08:50 UTC (`python -m src.two_game_rollout activate --league 2-1-hibs
  --first-week 2026-11-28 --retire-untouched-legacy --open-at-activation --apply`, from this
  Mac through the London pooler), after a fresh preview identical to the approved one except
  the activation instant. Retired rounds 17 and 18 (untouched, 0 picks).
- 17:09:29: four games (group and fantasy for 28 Nov and 5 Dec), calendar `ready`, 12 dues of
  £1 for 28 Nov with ledger entries, the fantasy game open with 12 "game opened" notices.
- 17:17:28: the 28 Nov group card holds 95 fixtures and the fantasy card 125, coverage
  `complete`, after the census ran at the background spacing (360 s). Prices arrive one
  ten-fixture batch per 6 minutes; none was shown yet at 17:21.
- The discovery-silence alarm fired from 17:09:45 (one admin push) until the first card was
  complete, and has been healthy since 17:17:29: a known false alarm of the switch-over.

Recovery: forward-only (`docs/runbooks/migration-032-recovery.md`) or the 13:51 backup above.
Emergency stop: `python -m src.two_game_rollout suspend --league 2-1-hibs --actor <id>
--reason "…" --apply`, never the flag (`docs/runbooks/two-game-activation.md`).

### 2026-11-24 — `65cc0c9`, Batch 237: two-game jobs stop holding up the server (no migration)

Approved in chat: the owner's "Yes, ship it" (24 Nov), for Batch 237 once its close-out CI was
green. Source: clean `main` at `65cc0c931ea34b734c15832150cb6dd3b1c18fff`, uploaded from the
shared checkout.

The first preflight stopped before any change: the pinned IaC plan would have deleted
`TWO_GAMES_ENABLED` on `api` and `payments` (2 to destroy), because the flag was set by hand on
23 Nov and never preserved. `65cc0c9` preserves it on both services and in the deployment-config
assertion (local gate 12 of 12, tree `751eb929c4230976c367aff5338ed39c3f476028`; Quality run
`45418815202` green). The re-pinned plan had 0 additions, the usual 4 changes and 0 deletions.

- IaC applied 15:05:59 UTC; it redeployed both `2115540` images (API `15056d65`, payments
  `f149228d`), both `SUCCESS` by 15:07:17.
- API `77d0cf36-dcdb-4b69-aa80-2becaf60f223`, uploaded 15:07:36: `SUCCESS` 15:09:08; health
  `200`, `65cc0c9`, `032`; readiness `200`, `ok`, `032`. Boot log: no traceback and no
  credential pattern; alembic found nothing to apply.
- Payments `a07f7352-1ebd-4e6f-852d-894ecb139bcc`, uploaded 15:09:52 after API readiness:
  `SUCCESS` 15:11:34; health `200`, `service: payments`, `65cc0c9`, `032`; readiness `ok`.
- Manifest: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress, Nixpacks, `ON_FAILURE`
  with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB.
- Variable names after: API 13 of 13 and payments 7 of 7, no cross-service names,
  `TWO_GAMES_ENABLED` present on both. Drift in sync for both services.
- Read-only audit through the London session pooler: `032`; RLS forced on 42 of 42 public
  tables; no public-role table grant or schema usage; 2-1 Hibs' rollout enabled with its four
  games; no picks yet.
- Web: no deployment needed. Vercel built `65cc0c9`; `dpl_DFvgifK35nB4kAoP1tMWPnFistnw` holds
  the stable alias with the unchanged bundle `index-BzwO-OuL.js`. Smoke: `/`, `/standings`,
  `/results` `200` with that asset and the CSP header; exact-origin `OPTIONS /api/v1/me/games`
  `200` with credentials; unauthenticated `/me/games` `401`.
- First minutes in production (15:10–15:13 UTC): discovery passes 2.2–2.7 s (were 80–89 s),
  settlement 1.2–1.6 s (were 80–89 s), weekly dues 3.8–4.3 s (were cut off by the 10 s pool
  timeout); no QueuePool error and no skipped run.

Rollback: API `15056d65`, payments `f149228d` (both `2115540`, `032`); no migration, so an image
rollback is clean. Backup/restore point: the 23 Nov 13:51 UTC backup
(`production/the-coupon-20261123T135112Z.dump`). Still to observe: game-read times under member
traffic and the first real fantasy PUT.

### 2026-11-24 — `85fa1ae`, Batch 234: club form, competition names and removing a pick (no migration)

Approved in chat: the owner's "Yes, ship 234" (24 Nov). Source: clean `main` at
`85fa1aee0b5a90355e20deb67d8c9936cbaa9f57`, uploaded from the shared checkout. Checks before
upload: Quality run `45441533509` (`85fa1ae`) green; local gate 12 of 12 (2,103 backend, 1,564
frontend, journey 1, zero skips, tree `044f1a1d3d9209f580929f094aa34d269e39001b`), reused through
the 234 worktree's stamp guard (the tree differs only in close-out documents); migration
recovery PASS (no migration, `032`). The pinned IaC plan had 0 additions, the usual 4 changes and
0 deletions.

- IaC applied 17:10:12 UTC; it redeployed both `65cc0c9` images (API `c8b65e93`, payments
  `3d5cbf89`), both `SUCCESS` by 17:11:40.
- API `45ae5d94-9dc9-487a-b2da-14fae3598a7b`, uploaded 17:11:58: `SUCCESS` 17:13:46; health
  `200`, `85fa1ae`, `032`; readiness `ok`. Boot log: no traceback, no credential pattern.
- Payments `b994b98f-987d-4be9-8f04-6a5c3cadf3a9`, uploaded 17:14:13: `SUCCESS` 17:15:34;
  health `200`, `service: payments`, `85fa1ae`, `032`; readiness `ok`. Drift in sync for both.
- Manifest unchanged: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress, `ON_FAILURE`
  with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB.
- Variable names: API 13 of 13 and payments 7 of 7, no cross-service names, `TWO_GAMES_ENABLED`
  on both. Read-only audit: `032`, RLS forced on 42 of 42, no public-role grants, 2-1 Hibs'
  rollout and four games intact, no picks yet.
- Web: no deployment needed; `dpl_77unJpaDaYd5uzGcc9ZAcN97kLNQ` (`85fa1ae`) holds the alias with
  238's bundle `index-DruX7guA.js`. Smoke: `/`, `/standings`, `/results` `200` with that asset and
  the CSP header; an exact-origin preflight for `DELETE` `200` with credentials; unauthenticated
  `/me/games` `401`.
- 17:13–19:22 UTC: settlement passes median 1.2 s (max 1.8), weekly dues 3.9 s (4.9), discovery
  12.0 s (13.7) now that its background allowance has rolled over (20 price/census units since
  17:09); no QueuePool error or traceback. No member request in that window.

Rollback: API `c8b65e93`, payments `3d5cbf89` (both `65cc0c9`, `032`); no migration, so an image
rollback is clean. Still to observe: game-read times under member traffic and the first real
fantasy PUT (none yet since activation).

### 2026-11-24 — `7205e84`, Batch 240: the weekly dues pass takes the league lock only when it has work (no migration)

Approved in chat: the owner's "Build it now", then "when it is done, we should ship" (24 Nov).
Source: clean `main` at `7205e8481d9e4f194f96783fbac2a7e2211643d0`, uploaded from the shared
checkout. Checks before upload: Quality runs `45506949491` (`abce089`) and `45509028440`
(`7205e84`) green; local gate 12 of 12 (2,106 backend, 1,584 frontend, journey 1, zero skips,
tree `79c2a66a5856a42bf2ba323ac657569f166aa608`), reused through the 240 worktree's stamp guard
(the tree differs only in close-out documents); migration recovery PASS (no migration, `032`).
The pinned IaC plan had 0 additions, the usual 4 changes and 0 deletions, and was not
destructive.

- IaC applied 23:33:09 UTC; it redeployed both `85fa1ae` images (API `c9d4221a`, payments
  `9523f008`), both `SUCCESS` by 23:34:23.
- API `07b1640b-86cc-459d-bf17-b319d1e1b6bb`, uploaded 23:34:50: `SUCCESS` 23:36:21; health
  `200`, `7205e84`, `032`; readiness `ok`. Boot log: no traceback, no credential pattern (the six
  error-level lines are alembic and uvicorn writing INFO to stderr).
- Payments `733c3ae4-af8e-42d1-8edf-590982dd5190`, uploaded 23:36:39: `SUCCESS` 23:38:16;
  health `200`, `service: payments`, `7205e84`, `032`; readiness `ok`. Drift in sync for both.
- Manifest unchanged: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress, `ON_FAILURE`
  with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB.
- Variable names: API 13 of 13 and payments 7 of 7, no cross-service names, `TWO_GAMES_ENABLED`
  on both. Read-only audit before and after: `032`, RLS forced on 42 of 42, no public-role
  grants, 2-1 Hibs' rollout and four games intact, 12 weekly obligations, no picks yet.
- Web: no deployment needed; `dpl_3Qjj4Fx4QKNPrmiuUCPMzhLMAAto` (`7205e84`) holds the alias with
  239's bundle `index-D8PvoxrC.js`. Smoke: `/`, `/standings`, `/results` `200` with that asset and
  the CSP header; an exact-origin preflight for `DELETE` `200` with credentials; unauthenticated
  `/me/games` `401`.
- 23:37–23:39 UTC: weekly dues passes 0.34 s, 0.24 s and 0.23 s (were a median 3.9 s, max 4.9),
  each "weekly fee catch-up" with 0 obligations; no QueuePool error or traceback.

Rollback: API `c9d4221a`, payments `9523f008` (both `85fa1ae`, `032`); no migration, so an image
rollback is clean. Still to observe: Monday 30 Nov's catch-up writing the 5 Dec dues (12 expected),
and the first real fantasy PUT (none yet since activation).

### 2026-11-26 — `a4728c3`, Batch 252: a test pins Fantasy privacy before lock (tests only, no migration)

Approved in chat: the owner chose "Merge now and release" (26 Nov), so the drift check, which
counts every commit under `apps/api`, would not block web fixes before Saturday. Source: clean
`main` at `a4728c3d3428ec32e589d5635e3ba7839c8a32f7`, uploaded from the shared checkout. Checks
before upload: Quality run `45867434479` (`a4728c3`) green; local gate 12 of 12 (2,107 backend,
1,631 frontend, journey 1, zero skips, tree `da4f0963dbd11aa1a790a8cb1d155a6801951382`), reused
through the 252 worktree's stamp guard (identical tree); migration recovery PASS (no migration,
`032`). The pinned IaC plan had 0 additions, the usual 4 changes and 0 deletions, and was not
destructive.

- IaC applied 17:37:45 UTC; it redeployed both `7205e84` images (API `6cfb34af`, payments
  `5e1b860b`), both `SUCCESS` by 17:39:13.
- API `c5feaaa2-0436-4bec-aee8-4dfab07302a3`, uploaded 17:39:28: `SUCCESS` by 17:41:02; health
  `200`, `a4728c3`, `032`; readiness `ok`. Boot log: no traceback, no credential pattern (the six
  error-level lines are alembic and uvicorn writing INFO to stderr).
- Payments `56365aee-8c79-4f79-8a18-91c1a371951e`, uploaded 17:41:18: `SUCCESS` by 17:42:25;
  health `200`, `service: payments`, `a4728c3`, `032`; readiness `ok`. Drift in sync for both.
- Manifest unchanged: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress, `ON_FAILURE`
  with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB.
- Variable names: API 13 of 13 and payments 7 of 7, no cross-service names, `TWO_GAMES_ENABLED`
  on both. Read-only audit before and after: `032`, RLS forced on 42 of 42, no public-role
  grants, one rollout, four games, 6 Fantasy picks, 0 Group picks, 12 weekly obligations.
- Web: no deployment needed; `the-coupon-production-hxd7c03no` (`a4728c3`) holds the alias with
  Batch 251's bundle `index-Cv5lh-FH.js`. Smoke: `/`, `/standings`, `/results` `200` with that
  asset and the CSP header; an exact-origin preflight for `DELETE` `200` with credentials;
  unauthenticated `/me/games` `401`.

Rollback: API `07b1640b`, payments `733c3ae4` (both `7205e84`, `032`); no migration, so an image
rollback is clean.

### 2026-11-27 — `d6826d9`, Batch 255: Fantasy's four European top flights (no migration)

Approved in chat: the owner asked to "implement and enable this overnight from now" (26 Nov),
which schedules this shipment. Source: clean `main` at `d6826d9a9e2be2470fd9edc6327e6d645dcfae69`
(Batch 255's close-out of `6cd8996`), uploaded from the shared checkout. Checks before upload:
Quality runs `45914252964` (`6cd8996`) and `45915733016` (`d6826d9`) green; local gate 12 of 12
(2,117 backend, 1,631 frontend, journey 1, zero skips, tree
`c91f669a417712e09193b31f6629d0c2882f4174`), reused through the 255 worktree's stamp guard (the
tree differs only in the three close-out documents); migration recovery PASS (no migration,
`032`). The pinned IaC plan had 0 additions, the usual 4 changes and 0 deletions, and was not
destructive.

- IaC applied 00:30:06 UTC; it redeployed both `a4728c3` images (API `d81dc885`, payments
  `b9365385`), both `SUCCESS` by 00:31:05.
- API `07c6ee55-743c-488d-9a58-bc369dca614b`, uploaded 00:31:36: `SUCCESS` by 00:32:51; health
  `200`, `d6826d9`, `032`; readiness `ok`. Boot log: 51 lines, no traceback, no credential
  pattern (the six error-level lines are alembic and uvicorn writing INFO to stderr); the
  scheduler started.
- Payments `4c8e213a-05b2-4d1a-aebb-04421620f78c`, uploaded 00:33:52: `SUCCESS` by 00:35:08;
  health `200`, `service: payments`, `d6826d9`, `032`; readiness `ok`. Drift in sync for both.
- Manifest unchanged: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress, `ON_FAILURE`
  with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB.
- Variable names: API 13 of 13 and payments 7 of 7, no cross-service names, `TWO_GAMES_ENABLED`
  on both; Vercel's `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY` production-scoped and encrypted.
  Read-only audit before and after: `032`, RLS forced on 42 of 42, no public-role grants, one
  rollout, four games, 12 Fantasy picks, 0 Group picks, 12 weekly obligations, and no European
  fixture anywhere yet: the 28 Nov census is next due at 05:17 UTC.
- Web: no deployment needed; `the-coupon-production-q13s7o4cu` (`d6826d9`) holds the alias with
  Batch 251's bundle `index-Cv5lh-FH.js`. Smoke: `/` and `/standings` `200` with that asset and
  the CSP header; an exact-origin preflight `200` with credentials; unauthenticated `/me/games`
  `401`.

Rollback: API `c5feaaa2`, payments `56365aee` (both `a4728c3`, `032`); no migration, so an image
rollback is clean. The old census drops the four leagues, but European fixtures already on a
Fantasy card may stay linked under the old code.

### 2026-11-27 — `3b8eb2c`, Batch 257: a due census first and an even background lane (no migration)

Approved in chat: the owner answered "Yes, today" (about 09:30 UTC) to building Batch 257 and
releasing it by 18:00 UTC, rolling back to the previous image if a read-only check after the
release fails; that schedules this shipment. Source: clean `main` at
`3b8eb2cff6609b659073d6837c03a2f7150f4907` (Batch 257's close-out of `f46a1d6`), uploaded from
the shared checkout. Checks before upload: Quality runs `45987064510` (`f46a1d6`) and
`45989081824` (`3b8eb2c`) green; local gate 12 of 12 (2,125 backend, 1,634 frontend, journey 1,
zero skips, tree `7796165cbc08c072bbd037e2c14117976d1dde34`), reused through the 257 worktree's
stamp guard (the tree differs only in the three close-out documents); migration recovery PASS
(no migration, `032`). Before the plan, the weekend-check session removed
`TWO_GAME_NEGATIVE_RECHECK_SECONDS=21600`, a stopgap set at 09:29:58 on the owner's decision
(deleted 11:17:00, then redeployed as `8cc568d5` by 11:28:39); the plan would otherwise have
deleted it. The pinned IaC plan had 0 additions, the usual 4 changes and 0 deletions, and was
not destructive.

- IaC applied 11:32:27 UTC; it redeployed both `d6826d9` images (API `c33cb07d`, payments
  `ab14fd2d`), both `SUCCESS` by 11:33:32.
- API `4a76d9af-6e6c-4528-a352-a8991c277642`, uploaded 11:33:45: `SUCCESS` by 11:35:13; health
  `200`, `3b8eb2c`, `032`; readiness `ok`. Boot log: 51 lines, no traceback, no credential
  pattern (the six error-level lines are alembic and uvicorn writing INFO to stderr); the
  scheduler started.
- Payments `d410bbe1-0ef0-424e-be8c-1f20bbebd7eb`, uploaded 11:36:12: `SUCCESS` by 11:37:31;
  health `200`, `service: payments`, `3b8eb2c`, `032`; readiness `ok`. Drift in sync for both.
- Manifest unchanged: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress, `ON_FAILURE`
  with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB.
- Variable names: API 13 of 13 and payments 7 of 7, no cross-service names, `TWO_GAMES_ENABLED`
  on both and no `TWO_GAME_NEGATIVE_RECHECK_SECONDS`; Vercel's `VITE_API_URL` and
  `VITE_VAPID_PUBLIC_KEY` production-scoped and encrypted. Read-only audit after: `032`, RLS
  forced on 42 of 42, no public-role grants, one rollout, four games, 18 Fantasy picks, 0 Group
  picks, 12 weekly obligations, 10 European fixtures in the pool and none on a card yet (the
  background lane is at its daily ceiling until about 17:11).
- Web: no deployment needed; `dpl_4581Z7WuYqoG6e6PAjgdNshsZvAd` (created 11:16 UTC, after the
  `3b8eb2c` push) holds the alias with Batch 256's bundle `index-ZWl4hMPd.js`. Smoke: `/` and
  `/standings` `200` with that asset and the CSP header; an exact-origin preflight `200` with
  credentials; unauthenticated `/me/games` `401`.
- First check on the new code (11:38 UTC): no background call and no refusal row since the
  release, where the old code wrote about three refusals a minute at the ceiling; the six
  censuses still wait for 17:11:06 with their attempt counts unchanged.

Rollback: API `8cc568d5` and payments `4c8e213a` (both `d6826d9`, `032`, neither carrying the
21600 stopgap); no migration, so an image rollback is clean. The old code would restamp the
queue and starve the censuses again.

### 2026-12-02 — `2a41828`, Batches 253, 254 and 260: stuck results, the first read after full time, and notices with amounts (no migration)

Approved in chat: the owner answered "Yes, all three" (1 Dec, 19:16:27 UTC) to building the notices
fix and releasing it with the two waiting API batches by Thu 3 Dec, 18:00 UTC; that schedules this
shipment. Source: clean `main` at `2a418281a73d309d7623caf7e6c23c32ffa5d043` (Batch 260's close-out
of `03e325d`), uploaded from the shared checkout. Checks before upload: Quality runs `46922420612`
(`03e325d`) and `46924281655` (`2a41828`) green; local gate 12 of 12 (2,152 backend, 1,635 frontend,
journey 1, zero skips, tree `cf916968b14b9d5453f7349d08f433efbd783b19`), reused through the 260
worktree's stamp guard (the tree differs only in the three close-out documents); the 30 two-game
browser stories passed; migration recovery PASS (no migration, `032`). The pinned IaC plan had 0
additions, the usual 4 changes and 0 deletions, and was not destructive.

- IaC applied 16:37 UTC; it redeployed both `079aea3` images (API `cd08d3b9`, payments `b27ffa8d`),
  both `SUCCESS` by 16:38:37.
- The API was stamped `2a41828`, but its first upload hung and failed after about two hours when
  this Mac lost its network ("No route to host", 18:37). Production kept serving `079aea3`; the
  running container kept its own stamp, so `/health` never misreported.
- API `e9dee1fb-aa41-44d3-9589-9d74cad0b254`, uploaded 22:25:38: `SUCCESS` by 22:26:49; health
  `200`, `2a41828`, `032`; readiness `ok`. Boot log: 76 lines, no traceback, no app error, no
  credential pattern; the scheduler started and ran four two-game passes.
- Payments `700aa1d4-e30d-4338-9670-0a9abbe1a60a`, uploaded 22:27:20: `SUCCESS` by 22:28:36; health
  `200`, `service: payments`, `2a41828`, `032`; readiness `ok`. Drift in sync for both.
- Manifest unchanged: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress, `ON_FAILURE`
  with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB.
- Variable names: API 38 and payments 21, every required name present, no `MONZO_*` on the API and
  no API credential on payments; Vercel's `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY`
  production-scoped and encrypted. Read-only audit after: `032`, RLS forced on 42 of 42, no
  anon/authenticated/public table privilege or schema usage.
- Web: no deployment needed; the alias serves bundle `index-DztlmR0J.js` (Batch 259). Smoke: `/` and
  `/standings` `200` with that asset and 6 of 6 security headers; an exact-origin preflight `200`
  with credentials.
- First check on the new code (read-only, 22:3x UTC): for the 5 Dec and 12 Dec weeks, the notices'
  reader gave all 12 members the pick gate's figure in 7 reads (5 Dec: 1 paid up, 10 owe £1, 1 owes
  £2).

Rollback: API `cd08d3b9` and payments `b27ffa8d` (both `079aea3`, `032`); no migration, so an image
rollback is clean. It would bring back the fixed "£1 is owed" sentence, reads from kick-off and no
way to settle a stuck two-game result.

### 2026-12-04 — `be5ab93`, Batch 261: the first result read at kick-off + 125 minutes (no migration)

Approved in chat: the owner answered "Yes, before Saturday" (4 Dec, 18:39:09 UTC) to building Batch
261 and releasing it before Sat 5 Dec, and approved its 14 changed test lines ("Approve all 14
(Recommended)"); that schedules this shipment. Source: clean `main` at
`be5ab93d0901c65c290ed83f4df8b5d53b96a7c6` (Batch 261's close-out of `ec7ca05`), uploaded from the
shared checkout. Checks before upload: Quality runs `47407043953` (`ec7ca05`) and `47409572236`
(`be5ab93`) green; local gate 12 of 12 on the first attempt (2,152 backend, 1,635 frontend, journey
1, zero skips, tree `fb1af2df0b6df3e0e33ef63c72a24f75442ea0c2`), reused through the 261 worktree's
stamp guard; the 30 two-game browser stories passed; migration recovery PASS (no migration, `032`).
The pinned IaC plan had 0 additions, the usual 4 changes and 0 deletions, and was not destructive.

- IaC applied 19:55 UTC; it redeployed both `2a41828` images (API `dadb4014`, payments `8c945d02`),
  both `SUCCESS` by 19:56:51.
- API `64a4d4a8-f49b-48cf-a9ae-c3907cd71b1c`, uploaded 19:57:15: `SUCCESS` by 19:58:25; health
  `200`, `be5ab93`, `032`; readiness `ok`.
- Payments: stamped `be5ab93` (the stamp took about 40 minutes on a slow network), then the upload
  failed at 21:09 with "Network is down"; payments kept serving `2a41828` and its own stamp. Retry
  `11270413-4bd2-498d-9652-3082a5b02dfa`, uploaded 21:10:35: `SUCCESS` by 21:12:15; health `200`,
  `service: payments`, `be5ab93`, `032`; readiness `ok`. Drift in sync for both.
- Manifest unchanged: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress, `ON_FAILURE`
  with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB. Variable names as on 2 Dec;
  Vercel's two production variables present and encrypted.
- Logs since the API release: no traceback from settlement, notices or payments; 110 tracebacks,
  all `FootballDataAPIError` from FotMob, which has answered the app's league reads with 401 since
  14:41 UTC that day (before this release; the app alerted admins six times by 20:44).
- Web: no deployment needed; bundle `index-DztlmR0J.js`. Smoke: `/` and `/standings` `200` with 6 of
  6 security headers; an exact-origin preflight `200` with credentials.
- Not run: the read-only RLS and grants audit. This Mac's network intercepted SSH to Railway and
  the Supabase pooler that evening (connections accepted locally, then timed out). No schema
  changed; the 2 Dec audit found RLS forced on 42 of 42 and no public-role privilege.

Rollback: API `dadb4014` and payments `8c945d02` (both `2a41828`, `032`); no migration, so an image
rollback is clean. It would bring back the first read at 105 minutes.


### 2026-12-09 — `be5ab93`, football data switched off: `FOOTBALL_DATA_PROVIDER=none` (variable change, no migration)

Approved in chat: the owner answered "Yes, switch it off" (9 Dec), after being shown that the
football-provider alert had pushed 113 times since 2 Dec. No code change. The payments service was
not touched.

- Why: FotMob has answered the app's league reads with `401` since 3 Dec (the 4 Dec entry above saw
  it from 14:41 UTC). On 9 Dec it verified 0 of 313 fixtures before lock, and the 06:30 sync carried
  0 of 21 competitions. Batch 101's alert has a one-hour cooldown and no end to an outage, so from
  2 Dec 18:55 to 9 Dec 09:04 UTC it pushed the one site admin 113 times, nights included: 66 "Football
  data source refused" and 47 "Fixtures went unchecked before lock".
- Before: API `64a4d4a8` healthy on `be5ab93` / `032`. The next locks were Fri 11 Dec 17:30 UTC
  (legacy) and Sat 12 Dec 12:00 UTC (two-game), so the restart's empty odds-budget counter could not
  cost a lock.
- Change: `railway variable set FOOTBALL_DATA_PROVIDER=none` with the production selectors, from
  09:49 UTC; the CLI returned after about 3.5 minutes. Redeploy
  `66a1a287-ecf8-4c64-b431-b2b0289a3dc4`, created 09:52:59, `SUCCESS` by 09:54:10; health `200`,
  `be5ab93`, `032`. PID 1's environment reads `FOOTBALL_DATA_PROVIDER=none` (a one-variable grep over
  `railway ssh`).
- After: the boot log is clean; uvicorn's and alembic's stderr is tagged `error` as usual. From boot
  to 10:05:55 UTC, 12 two-game discovery passes ran with no FotMob request and no `fotmob trouble`
  line. An hour after the restart, at 10:55 UTC, five working discovery passes had run with no
  FotMob request, and no `football_provider_degraded` row had been written since 09:04, although
  the alert's cooldown had expired at 10:04. Before the switch, 5 of the morning's 13 working
  discovery passes called FotMob, and the alert had fired at 06:30, 08:00 and 09:04.
- What stops: club form and tables (they keep what was stored before the block), live scores, and the
  void cross-check before lock, whose fallback is Batch 253's stuck-result alert and Admin → Results.
  Prices and settlement come from odds-api.io and are unaffected.

Rollback baseline: as with `5e6e522e` on 20 Aug, this config-only redeploy, not `64a4d4a8`, is the
baseline the next `/ship-prod` must capture. A Railway rollback to `64a4d4a8` or `dadb4014` restores
`fotmob`, and the hourly pushes with it. `FOOTBALL_DATA_PROVIDER` is in `.railway/railway.ts`'s
preserved list, so an IaC apply keeps `none`. To turn FotMob back on, set the variable to `fotmob`
(ADR 0007's 9 Dec amendment).

### 2026-12-14 — `77f2168`, Batch 266: test-only, shipped behaviour-neutral (no migration)

Approved in chat: the owner answered "Ship now" (13 Dec, 23:27:01 UTC) to the behaviour-neutral
`/ship-prod` that Batch 266 owed by path (it changed only a test under `apps/api`). Source: clean
`main` at `77f2168def3f8465bc3a6769086553ad1ac06873` (Batch 266's close-out of `ad30d14`), uploaded
with `--path-as-root` from a clean detached worktree at that commit, because the shared checkout
holds uncommitted docs. Checks before upload: Quality runs `49172842158` (`ad30d14`) and
`49174758645` (`77f2168`) green; local gate 12 of 12 on that worktree at the first attempt (2,152
backend, 1,639 frontend, journey 1, zero skips, tree `19a2c55fa617699f861d5e0fb52cf9efa16d1dd9`),
confirmed by its stamp guard; migration recovery PASS (no migration, `032`). The pinned IaC plan
had 0 additions, the usual 4 changes and 0 deletions, and was not destructive.

- IaC applied 23:53 UTC on 13 Dec; it redeployed both `be5ab93` images (API `2f0058e5`, payments
  `dc2be10c`), both `SUCCESS` by 23:54:48.
- The API was stamped `77f2168` at 23:54:58; this session then paused at a usage limit, and the
  upload followed 57 minutes later. Production kept serving `be5ab93` and the running container
  kept its own stamp, so `/health` never misreported.
- API `59acec2d-871f-409b-8c49-52dfd9fb4ea1`, uploaded 00:52:06 on 14 Dec: `SUCCESS` by 00:53:34;
  health `200`, `77f2168`, `032`; readiness `ok`. Boot log: no traceback, no app error, no
  credential pattern; the scheduler started.
- Payments `d2f4ccad-0a1b-43d7-8c75-56b7172a3811`, uploaded 00:55:39: `SUCCESS` by 00:57:04; health
  `200`, `service: payments`, `77f2168`, `032`; readiness `ok`; boot log clean. Drift in sync for
  both.
- Manifest unchanged: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress, `ON_FAILURE`
  with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB. Every required variable
  name present on both services, no `MONZO_*` on the API and no API credential on payments;
  Vercel's `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY` production-scoped and encrypted.
- Read-only audit after, inside the API container: `032`, RLS forced on 42 of 42, no
  anon/authenticated/public table privilege or schema usage. `railway ssh` starts without the app's
  `LD_LIBRARY_PATH`, so SQLAlchemy's async driver could not load `libstdc++` at first; the audit
  took that one variable from the app's own process.
- Web: no deployment needed; `77f2168`'s own deployment (`the-coupon-production-m62x5uew7`, 22:48
  UTC on 13 Dec) holds the alias and serves bundle `index-BgsR73fq.js` (Batch 264). Smoke: `/` and
  `/standings` `200` with that asset and 6 of 6 security headers, cache headers as committed; an
  exact-origin preflight `200` with credentials.

Rollback: API `2f0058e5` and payments `dc2be10c` (both `be5ab93`, `032`); no migration, so an image
rollback is clean, and it would change no behaviour.

### 2026-12-16 — `7b564ac`, Release 1: Batches 241, 268, 269 and 270 (no migration)

Approved in chat: the owner answered "ship now" (16 Dec, 14:37:55 UTC) to Release 1, the one
`/ship-prod` that Batches 241 and 268 (test-only), 269 (the football data alert pushes once per
outage) and 270 (Fantasy picks open at the lock, and one member's every week) owed. Source: clean
`main` at `7b564ac66c10f1c66e9219feb27f4f845a7d116e` (Batch 270's close-out of `6ab7f49`), uploaded
from the shared checkout, which was clean. Checks before upload: Quality runs `49764335322`
(`6ab7f49`) and `49821362687` (`7b564ac`) green; local gate 12 of 12 on `main` at the first attempt
(2,172 backend, 1,654 frontend, journey 1, zero skips, tree
`4a45238dd60ee757e40db893f37fb0cf823398a0`), confirmed by its stamp guard; migration recovery PASS
(no migration, `032`). The pinned IaC plan had 0 additions, the usual 4 changes and 0 deletions,
and was not destructive.

- IaC applied 15:05:54 UTC; it redeployed both `77f2168` images (API `741c4644`, payments
  `348f8fa7`), both `SUCCESS` by 15:07:35.
- API stamped `7b564ac` at 15:07:52. API `b1a18624-1ce8-42dc-8120-f40e25e500e3`, uploaded 15:08:04:
  `SUCCESS` by 15:09:38; health `200`, `7b564ac`, `032`; readiness `ok`. Boot log: no traceback, no
  app error, no credential pattern; the scheduler started.
- Payments stamped at 15:09:59. Payments `006b3a53-f832-489c-911f-5c151d1fb7bb`, uploaded 15:10:11:
  `SUCCESS` by 15:11:25; health `200`, `service: payments`, `7b564ac`, `032`; readiness `ok`; boot
  log clean. Drift in sync for both.
- API manifest unchanged: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress,
  `ON_FAILURE` with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB. Every required
  variable name present on both services, no `MONZO_*` on the API and no API credential on
  payments; Vercel's `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY` production-scoped and encrypted.
- Read-only audit after, inside the API container: `032`, RLS forced on 42 of 42, no
  anon/authenticated/public table privilege or schema usage.
- Batch 270's member read answers `401` without sign-in, where an unknown route answers `404`.
- Web: no deployment needed; `7b564ac`'s own deployment (`the-coupon-production-lei6w1oyt`, 14:35
  UTC) holds the alias and serves bundle `index-Dnw74JaL.js` (Batch 267). Smoke: `/` and
  `/standings` `200` with that asset and 6 of 6 security headers; an exact-origin preflight `200`
  with credentials.

Rollback: API `741c4644-d821-4de3-980e-c304d28b9d41` and payments
`348f8fa7-0177-4d04-a6ed-c8c26640ca0e` (both `77f2168`, `032`, taken after 9 Dec, so football data
stays `none`); no migration, so an image rollback is clean. It would undo 269's once-per-outage
alert and 270's reads.

### 2026-12-19 — `ddf87d0`, Batch 276 (no migration)

Approved in chat: the owner answered "Yes, ship tonight" (18 Dec, 17:16:34 UTC) to "Shall I build
the card fix and ship it to production tonight, before tomorrow's 12:00 lock?". Batch 276: the
cards show a club's division position and form only while its table was read within 7 days, and
never a cup's table. Source: clean `main` at `ddf87d08be9feec99f6b610b203aaeefc9ae0f7f` (Batch
276's close-out of `21b1e8f`), uploaded from the shared checkout, which was clean. Checks before
upload: Quality runs `50414888394` (`21b1e8f`) and `50417286157` (`ddf87d0`) green; local gate 12
of 12 at the first attempt (2,176 backend, 1,670 frontend, journey 1, zero skips, tree
`8a8a54f3add19c8aa97a7ab09139a1f1a0ca940c`), confirmed by its stamp guard for the close-out tree;
migration recovery PASS (no migration, `032`). The pinned IaC plan had 0 additions, the usual 4
changes and 0 deletions, and was not destructive.

- IaC applied 00:36:15 UTC; it redeployed both `7b564ac` images (API `51959370`, payments
  `ca4cbb1d`), both `SUCCESS` by 00:38:00.
- API stamped `ddf87d0`, then `15c19fc9-9060-4d9a-9a51-f67e4d37d65e` uploaded 00:38:11: `SUCCESS`
  by 00:39:40; health `200`, `ddf87d0`, `032`; readiness `ok`. Boot log: no traceback, no app
  error, no credential pattern; the scheduler started.
- Payments stamped, then `1f10cccd-46bc-4cf0-a4ca-d0d23e19df7b` uploaded 00:39:51: `SUCCESS` by
  00:41:19; health `200`, `service: payments`, `ddf87d0`, `032`; readiness `ok`; boot log clean.
  Drift in sync for both.
- API manifest unchanged: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress,
  `ON_FAILURE` with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB. Every required
  variable name present on both services, no `MONZO_*` on the API and no API credential on
  payments; Vercel's `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY` production-scoped and encrypted.
- Read-only audit after, inside the API container: `032`, RLS forced on 42 of 42, no
  anon/authenticated/public table privilege or schema usage.
- Read-only check after, inside the API container with the deployed code: the four upcoming 2-1
  Hibs cards (Fantasy and Group, 19 and 26 Dec) carry no club context on any of their 924 club
  slots, because every stored table was last read on 2 Dec.
- Web: no deployment needed; `ddf87d0`'s own deployment (`the-coupon-production-l0eklm98p`, 00:21
  UTC) holds the alias and serves bundle `index-D759oEDC.js` (Batch 272). Smoke: `/` and
  `/standings` `200` with that asset and 6 of 6 security headers; an exact-origin preflight `200`
  with credentials.

Rollback: API `51959370-e27e-4e6b-afce-475156b95d44` and payments
`ca4cbb1d-f95b-45ca-bc67-9efcf61bde0f` (both `7b564ac`, `032`, taken after 9 Dec, so football data
stays `none`); no migration, so an image rollback is clean. It would put the 2 Dec positions and
29 Nov form back on the cards.

### 2026-12-20 — `3fc9c80`, Batches 273 and 277, and football data switched on (no migration)

Approved in chat: the owner answered "I am good with all of this apart from removing the 27 points"
(20 Dec, 15:07:46 UTC) to a message ending "Shall I release Batches 273 and 277 to production now
(website, API and payments service), then switch football results to odds-api.io and league tables
to Wikipedia?". Batch 273: each club's last five from odds-api.io's past results. Batch 277: league
tables from Wikipedia, taken only when they agree with our results. Source: clean `main` at
`3fc9c807e2d0e840c0e3cb85d54c43893fed1c1f` (Batch 277's close-out of `00387da`), uploaded
from the shared checkout, which was clean. Checks before upload: Quality runs `50531285404`
(`82c0a73`), `50641792929` (`00387da`) and `50643232178` (`3fc9c80`) green; local gate 12 of 12
(2,364 backend, 1,673 frontend, journey 1, zero skips, tree
`c5a54baf3804e4c72c73ace52732a66bd6b7d3aa`), confirmed by its stamp guard for the close-out tree;
migration recovery PASS (no migration, `032`).
`FOOTBALL_TABLES_PROVIDER=none` was created on the API without a deploy at 15:11:34 UTC, before the
IaC plan that preserves it. The pinned plan had 0 additions, the usual 4 changes and 0 deletions,
and was not destructive.

- IaC applied 15:36:59 UTC; it redeployed both `ddf87d0` images (API `78d36e34`, payments
  `9d5a9a8f`), both `SUCCESS` by 15:38:13.
- API stamped `3fc9c80`, then `11625c44-2495-4759-8038-e6002fea8915` uploaded 15:38:17: `SUCCESS`
  by 15:39:41; health `200`, `3fc9c80`, `032`; readiness `ok`. Boot log: no traceback, no app
  error, no credential pattern; the scheduler started.
- Payments stamped, then `e4522a85-c99c-4efc-9da0-64ac307f9a43` uploaded 15:39:43: `SUCCESS` by
  15:41:07; health `200`, `service: payments`, `3fc9c80`, `032`; readiness `ok`; boot log clean.
  Drift in sync for both.
- Switch-on: `FOOTBALL_DATA_PROVIDER=oddsapi` and `FOOTBALL_TABLES_PROVIDER=wikipedia` set at
  15:41:32 to 15:41:47 UTC, then the same image restarted as
  `68f5df86-74e1-4275-9f19-3fd018a633a0`: `SUCCESS` by 15:42:58. Boot log clean, readiness `ok`.
- First read, by hand inside the API container (15:43:03 UTC), with the coroutine the 06:30 job
  runs: 94 s and 52 odds requests. 1,284 results in 26 of 30 competitions and 18 of 18 tables taken,
  with one score put right (Auchinleck Talbot 0-0 Albion Rovers; the page had 1-0). Three women's
  competitions arrive with no club ids, so they show nothing.
- Read-only check after, inside the API container with the deployed code: on the 26 Dec cards all
  98 Group fixtures show both clubs' position and form. All 139 Fantasy fixtures show form and 124
  positions; the other 15 are Cymru North and South, which have no table. Tables screen:
  18 tables, all read on 20 Dec and credited.
- One fault found by comparing every stored match with the copy taken on 19 Dec: the source lists
  Cove Rangers v East Kilbride (15 Dec) under two ids, and the second listing was written over
  those clubs' fixture of 1 May 2027 (`matches`, provider id `5794688`). The match counts twice in
  both clubs' last five, and from 24 Dec the League One table would be refused for days at a time.
  Batch 279 fixes the cause. The fixture is put back after that ships, not before: the daily read
  covers 30 days and would write over it again.
- API manifest unchanged: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress,
  `ON_FAILURE` with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB. Every required
  variable name present on both services, no `MONZO_*` on the API and no API credential on
  payments; Vercel's `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY` production-scoped and encrypted.
- Read-only audit after, inside the API container: `032`, RLS forced on 42 of 42, no
  anon/authenticated/public table privilege or schema usage.
- Web: no deployment needed by hand; the push deployed `00387da` at 15:09 UTC. `3fc9c80`'s own
  deployment (`the-coupon-production-py7irzdtd`) held the alias at 15:58 and served bundle
  `index-b0579W2L.js`, whose Football chunk equals the batch's build. Smoke: `/` and `/standings`
  `200` with that asset and 6 of 6 security headers; an exact-origin preflight `200` with credentials.

Rollback: to turn the football data off, set both settings to `none` and redeploy; the code can
stay. To take the code back as well, API `78d36e34-38ca-41c2-afc9-653dbfbb5111` and payments
`9d5a9a8f-b47f-4e13-8216-7e1201963b58` (both `ddf87d0`, `032`, taken after 9 Dec, so football data
stays `none`); no migration, so an image rollback is clean. Cards would again show no position or
form. Never set `oddsapi` on an image from before Batch 273: it does not know the value.

### 2026-12-22 — `7979862`, Batches 278 and 279, and one fixture put back (no migration)

Approved in chat: the owner answered "Yes, ship now" (22 Dec, 09:03:28 UTC) to a message ending "Ship
Batches 278 and 279 to production now (API and payments to 7979862, then put back the Cove Rangers v
East Kilbride fixture of 1 May)?". Batch 278: a cup tie settles on its score after 90 minutes. Batch
279: a match the odds source lists twice counts once. Source: clean `main` at
`79798625a9346643b0989391ce570bc3b863f4b2` (Batch 279's close-out of `7c8afaf`), uploaded from the
shared checkout, which was clean. Checks before upload: Quality runs `50648263510` (`0fb4144`),
`50651189049` (`7c8afaf`) and `50652684382` (`7979862`) green; local gate 12 of 12 (2,386 backend,
1,673 frontend, journey 1, zero skips, tree `2625d6f89ebc04a7811b8de494505b60a1c178ec`), confirmed
by its stamp guard for the close-out tree (only `STATUS.md`, `docs/BUILD_PLAN.md` and
`session-log.md` differ); migration recovery PASS (no migration, `032`). The pinned IaC plan had 0
additions, the usual 4 changes and 0 deletions, and was not destructive.

- IaC applied 09:04:06 UTC; it redeployed both `3fc9c80` images (API `b46828fa`, payments
  `f832ee67`), both `SUCCESS` by 09:05:23.
- API stamped `7979862` at about 09:05 UTC. The upload failed six times between 09:05 and 09:44
  UTC on this Mac's connection (about 60 KB/s up for a 40 MB archive): five timed out or were
  reset in the code snapshot step and the sixth lost its network address after 27 minutes, each
  leaving a `FAILED` deployment that never built (`9f98c13a`, `bace89bb`, `f18d931d`, `7db2c450`,
  `09deb43d`, `e99b0199`), while production kept serving `3fc9c80`. With
  `RAILWAY_HTTP_TIMEOUT=1500` the seventh, `6f02bcbc-a2ad-40ec-8984-60413cd6d797`, uploaded by
  09:59:50: `SUCCESS` by 10:00:22; health
  `200`, `7979862`, `032`; readiness `ok`. Boot log: no traceback, no app error, no credential
  pattern; the scheduler started.
- Payments stamped, then `9bc2f8b0-f7a6-4e9c-abf7-8694c41215f9` uploaded at the first attempt by
  10:00:48: `SUCCESS` by 10:01:42; health `200`, `service: payments`, `7979862`, `032`; readiness
  `ok`; boot log clean. Drift in sync for both. Both football settings unchanged (`oddsapi`,
  `wikipedia`).
- The fixture: read-only first, two rows as expected (`5794569` and `5794688`, both 15 Dec 1-2).
  At 10:02 UTC the guarded one-row update set `5794688` back to 1 May 2027 14:00 UTC, scheduled,
  no score. After it, the 26 Dec and 2 Jan cards show Cove Rangers 5th, LWDLW, and East Kilbride
  3rd, WDWWW, as expected; each club's stored results hold the 15 Dec match once.
- API manifest unchanged: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress,
  `ON_FAILURE` with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB. Every required
  variable name present on both services, no `MONZO_*` on the API and no API credential on
  payments; Vercel's `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY` production-scoped and encrypted.
- Read-only audit after, inside the API container: `032`, RLS forced on 42 of 42, no
  anon/authenticated/public table privilege or schema usage.
- Web: no deployment needed by hand; API-only. Smoke: `/` and `/standings` `200` with bundle
  `index-b0579W2L.js` and 6 of 6 security headers; an exact-origin preflight `200` with credentials.

Rollback: API `b46828fa-b7b7-4116-8a82-3f832ff8c7ce` and payments
`f832ee67-3792-4d04-9e30-f79398516441` (both `3fc9c80`, `032`, football data on); no migration, so
an image rollback is clean. Cup ties would again settle on the score after extra time, and the next
daily read would write over the 1 May fixture again while the 15 Dec match is in its 30 days.

### 2026-12-22 — `5b2e267`, Batch 281, and 32 clubs stored twice joined (no migration)

Approved in chat: the owner answered "Yes, ship and join" (22 Dec, about 12:14 UTC) to a message
ending "Shall I ship Batch 281 to production with /ship-prod today, then join the 30 Lowland club
pairs and the 2 Welsh pairs (Rhyl 1879 and Bangor 1876) in production's stored data?". Batch 281: a
club's new odds-api.io id joins a stored club of the same exact name in the same country, and two
records of one club become one. Source: clean `main` at `5b2e267ece9298d51e3cf579926e6e7ef68e5290`
(Batch 281's close-out of `f687a7a`), uploaded from the shared checkout, which was clean. Checks
before upload: Quality runs `51034127930` (`f687a7a`) and `51037716737` (`5b2e267`) green; local
gate 12 of 12 (2,415 backend, 1,673 frontend, journey 1, zero skips, tree
`782d1d02dab0eb2d0c86daa0985303e89119fe10`), confirmed by the batch-281 worktree's stamp guard for
the close-out tree (only `STATUS.md`, `docs/BUILD_PLAN.md` and `session-log.md` differ); migration
recovery PASS (no migration, `032`). The pinned IaC plan had 0 additions, the usual 4 changes and 0
deletions, and was not destructive.

- IaC applied 12:16:20 UTC; it redeployed both `7979862` images (API `2a6b894b`, payments
  `ffc0e2e7`), both `SUCCESS` by 12:17:54.
- API stamped `5b2e267`, then `bc68175f-c6e6-48a4-a877-964c5ffdedd3` uploaded at the first attempt
  in 16 s (with `RAILWAY_HTTP_TIMEOUT=1500`): `SUCCESS` by 12:19:43; health `200`, `5b2e267`,
  `032`; readiness `ok`. Boot log: no traceback, no app error, no credential pattern; the scheduler
  started.
- Payments stamped, then `8075d106-5ad5-4de0-837d-7405f101dd03` uploaded at the first attempt:
  `SUCCESS` by 12:21:27; health `200`, `service: payments`, `5b2e267`, `032`; readiness `ok`; boot
  log clean. Drift in sync for both.
- API manifest unchanged: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress,
  `ON_FAILURE` with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB. Every required
  variable name present on both services, no `MONZO_*` on the API and no API credential on
  payments; Vercel's `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY` production-scoped and encrypted.
- Read-only audit after, inside the API container: `032`, RLS forced on 42 of 42, no
  anon/authenticated/public table privilege or schema usage.
- Web: no deployment needed by hand; API-only. GitHub's Vercel deployment for `5b2e267` succeeded
  at 10:46 UTC. Smoke: `/` and `/standings` `200` with bundle `index-b0579W2L.js` and 6 of 6
  security headers; an exact-origin preflight `200` with credentials.
- The joins, through `python -m src.join_doubled_clubs` in the API container. Dry runs first: the
  30 Lowland pairs and the 2 Cymru North pairs, each with its match and table-line counts, were
  identical to the rehearsal on the copy of 21 Dec 23:36 UTC (rows to change: 60 teams, 79 names,
  36 table lines, 184 matches and 1 table note; then 4 teams, 10 names and 27 matches). `--apply`
  at 12:23:47 UTC joined the 30; `--apply --pair 1914729 oa:4914 --pair 1503255 oa:934387` at
  12:24:13 joined the 2. Each printed its `ROWS` copy of every affected row first; both are kept,
  owner-only, in `.local/release-281/` (`prod-apply.txt`, `prod-apply-wales.txt`). A dry run after
  finds no club stored twice.
- After: Lowland clubs short a match on the four open cards (26 Dec and 2 Jan, both games) 0, from
  13, 12, 12 and 12. A Scottish Cup card for 16 Jan shows Brechin City 3rd WDWLL, Johnstone Burgh
  8th WWWLL, Cumbernauld Colts 13th DDWLW and Clydebank 1st WLWWW (none had a position or form
  before). Rhyl 1879's last five ends on 14 Nov, not the 19 Sep cup tie. Lowland table 33 lines,
  33 East/West sections, all on a line's club. Teams 649 to 617, matches 9,577 unchanged, no match
  points at a missing club.

Rollback: API `2a6b894b-3ead-4cb4-8bd4-edbd555a938b` and payments
`ffc0e2e7-70b1-4021-986c-10a712d78a7e` (both `7979862`, `032`); no migration, so an image rollback is
clean. An image rollback does not undo the joins: `.local/batch-281/undo.py` puts back every row
from a `ROWS` copy (the Welsh one first, then the 30), rehearsed exactly on the copy.

### 2026-12-22 — `959ec6f`, Batch 274 (no migration)

Approved in chat: the owner answered "Yes, ship it" (22 Dec, about 23:16 UTC) to a message ending
"Shall I run /ship-prod for Batch 274 now? It deploys the API and payments (no migration, about 5
minutes), and nothing members see changes." Batch 274: `GET /api/v1/football/results/week` returns one
Monday-to-Sunday London week, named by its Saturday, and the season's weeks that have results.
Source: clean `main` at `959ec6f7861af1c3715bf6119c082d9bd237bb18` (Batch 274's close-out of
`18fc003`), uploaded from the shared checkout, which was clean. Checks before upload: Quality runs
`51187296935` (`18fc003`) and `51190174101` (`959ec6f`) green; local gate 12 of 12 (2,477 backend,
1,681 frontend, journey 1, zero skips, tree `87b276f48783addca9f5bff10bed166c5f1f6e85`), confirmed by
the batch-274 worktree's stamp guard for the close-out tree (only `STATUS.md`, `docs/BUILD_PLAN.md`
and `session-log.md` differ; the shared checkout's own stamp is older and refused, as expected);
migration recovery PASS (no migration, `032`). The pinned IaC plan had 0 additions, the usual 4
changes and 0 deletions, and was not destructive.

- IaC applied about 23:18 UTC; it redeployed both `5b2e267` images (API `a2268b2e`, payments
  `ec55fce7`), both `SUCCESS` by 23:19:55.
- API stamped `959ec6f`, then `1931c873-a09f-48ad-882b-c0f29481e642` uploaded at the first attempt
  (with `RAILWAY_HTTP_TIMEOUT=1500`): `SUCCESS` by 23:21:30; health `200`, `959ec6f`, `032`;
  readiness `ok`. Boot log: no traceback, no app error, no credential pattern; the scheduler started.
- Payments stamped, then `fb261db8-9b41-4987-b213-d5528cc01bda` uploaded at the first attempt:
  `SUCCESS` by 23:23:07; health `200`, `service: payments`, `959ec6f`, `032`; readiness `ok`; boot
  log clean. Drift in sync for both.
- API manifest unchanged: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress,
  `ON_FAILURE` with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB. Every required
  variable name present on both services, no `MONZO_*` on the API and no API credential on
  payments; Vercel's `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY` production-scoped and encrypted.
- Read-only audit after, inside the API container: `032`, RLS forced on 42 of 42, no
  anon/authenticated/public table privilege or schema usage.
- The new route answers `401` without sign-in (an unknown path beside it answers `404`). Called
  read-only in the container on production data: with nothing asked it opens on the 26 Dec week
  (2 results), 25 weeks from 11 Jul to 26 Dec; the 19 Dec week returns 186 rows in 110 ms; the
  empty 4 Jul week returns no rows with 11 Jul as the next week.
- Web: no deployment needed by hand; API-only, and the bundle is unchanged. Smoke: `/` and
  `/standings` `200` with bundle `index-BM2Fw9DG.js` and 6 of 6 security headers; an exact-origin
  preflight `200` with credentials.

Rollback: API `a2268b2e-ddb1-4b8d-b083-818989a3b913` and payments
`ec55fce7-9477-4c12-94c8-a473554f95f2` (both `5b2e267`, `032`); no migration, so an image rollback is
clean. The only loss would be the new route, which nothing calls yet.

### 2026-12-23 — `587ae33`, Batch 283 (migration `033`) and the reserve switch

Approved in chat: the owner's "4) ship asap" (23 Dec) to the Batch 283 plan, which set
`FANTASY_RESERVE_FROM=2027-01-09` in the same release, then "ok, ship it when the gate's green" (23 Dec).
Batch 283: a 7th Fantasy pick as the reserve, scoring in place of one void starter. Source: clean `main`
at `587ae33ca6879a8daf3d02e5228119c03626bd55` (Batch 283's close-out of `206eabd`), uploaded from the
shared checkout, which was clean. Checks before upload: Quality runs `51426704974` (`206eabd`) and
`51429531205` (`587ae33`) green; local gate 12 of 12 (2,502 backend, 1,750 frontend, journey 1, zero
skips, tree `97bffe7123faf12934752290c280342100ce98fc`), confirmed by the stamp guard for the close-out
tree; migration recovery PASS (`033`, `docs/runbooks/migration-033-recovery.md`).
`FANTASY_RESERVE_FROM=2027-01-09` was created on the API without a deploy at 20:22:27 UTC, before the
IaC plan that preserves it. The pinned plan had 0 additions, the usual 4 changes and 0 deletions, and
was not destructive.

- IaC applied 20:35:36 UTC; it redeployed both `959ec6f` images (API `271a087a`, payments `c1344765`),
  both `SUCCESS` by 20:36:52. The old images ignore the new variable.
- API stamped `587ae33`, then `bbc6b188-5d85-48ca-a3e6-9bc585976d10` uploaded 20:37:01: `SUCCESS` by
  20:38:27; health `200`, `587ae33`, `033`; readiness `ok`, database at `033`. Boot log: three migration
  lines, no traceback, no app error, no credential pattern; the scheduler started. Payments then
  answered readiness `503` expecting `032`, as designed, until it shipped.
- Payments stamped, then `23ded949-a8a1-4a34-809e-ef4c8b04adbd` uploaded 20:38:38: `SUCCESS` by
  20:40:05; health `200`, `service: payments`, `587ae33`, `033`; readiness `ok`; boot log clean. Drift
  in sync for both.
- API manifest unchanged: one replica in `europe-west4-drams3a`, no sleep, IPv6 egress, `ON_FAILURE`
  with three retries, 300-second readiness timeout, 0.25 vCPU / 500 MB. Every required variable name
  present on both services, no `MONZO_*` on the API and no API credential on payments; Vercel's
  `VITE_API_URL` and `VITE_VAPID_PUBLIC_KEY` production-scoped and encrypted.
- Read-only inside the API container: `uq_fantasy_pick_slot` deferrable (initially immediate);
  `ck_fantasy_pick_slot` 1–7; `ck_fantasy_pick_covers` present; `covers_slot` column present; 0 slot-7
  picks of 223. The switch reads `2027-01-09`: the 26 Dec and 2 Jan weeks take no reserve, 9 Jan does.
  42 of 42 public tables force RLS; 0 anon/authenticated/PUBLIC table grants or effective privileges;
  no public CREATE on schema `public`.
- Web unchanged (`index-DRIGWP8K.js`); `/` and `/standings` `200` with 6 of 6 security/cache headers;
  CORS preflight `200` with credentials.

Rollback: an image rollback is no longer possible past `033` (the old images expect `032`). Recovery is
the switch (`FANTASY_RESERVE_FROM=none` and redeploy) and a forward fix; the downgrade is lossless only
while no reserve exists (runbook). Previous deployments: API `1931c873-a09f-48ad-882b-c0f29481e642`,
payments `fb261db8-9b41-4987-b213-d5528cc01bda` (both `959ec6f`, `032`).
