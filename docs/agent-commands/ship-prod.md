---
description: Promote a reviewed main-branch commit to The Coupon's exact production targets.
---

# /ship-prod

Deploy only the targets recorded below. Do not use an ambient CLI project link,
create infrastructure, copy staging values, or substitute another target.

| Platform | Exact production target |
| --- | --- |
| Supabase project | `the-coupon-production` (`pugujiiojitstkilphrz`), London, Free plan — never to be attached to MCP |
| Railway project | `the-coupon-production` (`e030ebe3-e7fc-43c9-9478-4e80cafaa126`) |
| Railway environment | `production` (`8f18cb49-5137-4557-900a-031bcab4ac38`) |
| Railway service | `api` (`d59f4f17-3e7d-4b3b-bf40-30620150fa2f`) |
| Railway API origin | `https://api-production-109b1.up.railway.app` |
| Railway service | `payments` (`f3bbf7ad-823e-4547-878b-a1e6b892d1ec`) — created empty by the owner on 2026-10-14, no source or deployment; switched on in `.railway/railway.ts` by owner decision, 2026-10-15 |
| Railway payments origin | `https://payments-production-0aa1.up.railway.app` — recorded in `PAYMENTS_ORIGINS` in `.railway/railway.ts` by the commit that switched it on (2026-10-15); `scripts/check-deploy-drift.sh` probes it from then on |
| Vercel team | `craigr973's projects` (`team_MVQMOaFtYHlwO5QVzSOZQ0Ud`) |
| Vercel project | `the-coupon-production` (`prj_3h3OSNFDoPAySqTa9nVswUrMs0jJ`) |
| Vercel web origin | intended alias `https://the-coupon-production.vercel.app`; exact alias must be confirmed and recorded after the first L4 deployment |

This workflow is deliberately fail-closed until L4 has a healthy initial
deployment. It must not be used to finish provisioning L4.

**Two services (Batch 207, ADR 0009 option B).** `.railway/railway.ts` declares the
`api` service and a `payments` service that will hold the Monzo token. Payments ships only
when `PAYMENTS_SERVICE_ENABLED["the-coupon-production"]` is `true` at the commit being
shipped **and** its service id is recorded in the table above. While it is switched off,
every step below covers `api` alone and the report says "payments: switched off". If it is
switched on but the id or origin is missing, stop: this workflow never creates a Railway
service. The owner creates it, seals its variables and gives it a public domain first.

Switch it on only once all four `MONZO_*` variables are sealed on `payments`: the plan
`preserve()`s every name in `PAYMENTS_PRESERVED_VARIABLE_NAMES`, and preserving a name that
does not exist yet may fail or be destructive. As of 2026-10-14 `ENVIRONMENT`, `LOG_LEVEL` and
`DATABASE_URL` are set, the last as the Railway reference `${{api.DATABASE_URL}}` (owner
decision: the API's database login, until the owner moves it to its own with
`docs/runbooks/database-logins.md`, Batch 211; from then it is a sealed value of its own).
`RAILWAY_GIT_COMMIT_SHA` must exist too, because the IaC plan runs before the stamp step:
set it to `unknown` with `--skip-deploys` before switching on, and the first shipment's stamp
replaces it.

## 1. Preflight

1. Read `docs/launch/L4_PRODUCTION_INFRASTRUCTURE.md`, `STATUS.md`, and
   `docs/LAUNCH_PLAN.md`.
2. Require L4 to be checked, an exact Supabase project ref and confirmed Vercel
   alias to be present in the L4 record, and healthy Railway and Vercel rollback
   deployment IDs to be recorded. Stop if any item is absent.
3. Require a clean `main` worktree whose commit is present on `origin/main`.
   Stop rather than stashing, discarding, switching, or deploying unreviewed
   changes:

   ```bash
   git -C /Users/craigrobinson/the-coupon status --porcelain
   git -C /Users/craigrobinson/the-coupon symbolic-ref --short HEAD
   git -C /Users/craigrobinson/the-coupon rev-parse HEAD
   git -C /Users/craigrobinson/the-coupon rev-parse origin/main
   ```

4. Confirm every project, environment, service, domain, and project ref above
   with read-only platform inspection. Stop on any mismatch. Never infer a
   production target from `.railway`, `.vercel`, MCP, or cached CLI state.
   Production Supabase must never be attached to MCP.
   Query the exact Railway service instance's `railwayConfigFile` field too.
   Require it to be null or empty; a non-empty legacy Config File setting would
   compete with `.railway/railway.ts`, so stop and clear that setting explicitly
   before continuing.
5. Confirm the required Railway variable names without displaying values:
   `DATABASE_URL`, `ENVIRONMENT`, `FRONTEND_ORIGIN`, `JWT_ACCESS_SECRET`,
   `JWT_REFRESH_SECRET`, `LOG_LEVEL`, `ODDS_API_BOOKMAKER`, `ODDS_API_KEY`,
   `ODDS_PROVIDER`, `SCHEDULER_ENABLED`, `VAPID_CONTACT_EMAIL`,
   `VAPID_PRIVATE_KEY`, and `VAPID_PUBLIC_KEY`.

   Under ADR 0002 the odds source is `oddsapi`, so `ODDS_API_KEY` is the
   credential that matters and the `BF_*` set is **not** required — `config.py`
   reads Betfair's certificate pair only when `odds_provider` is `betfair`. The
   eight `BF_*` variables still sealed from L1/L4 are inert; leave them or
   remove them deliberately, but do not treat their presence as a gate.

   Secret-bearing variable commands include raw values; pipe output into a
   key-only in-memory validator and never echo, log, persist, or return raw
   output.

   When payments ships, confirm its own names the same way, with its own service id:
   `DATABASE_URL`, `ENVIRONMENT`, `LOG_LEVEL`, `MONZO_CLIENT_ID`,
   `MONZO_CLIENT_SECRET`, `MONZO_TOKEN_ENCRYPTION_KEY` and
   `MONZO_WEBHOOK_PATH_SECRET`. No `MONZO_*` name may appear on `api`, and none of the
   API's credentials (`JWT_*`, `ODDS_API_KEY`, `VAPID_PRIVATE_KEY`,
   `SUPABASE_SERVICE_KEY`, `BF_*`) may appear on `payments`; option B exists to keep
   them apart.
6. Confirm Vercel production has encrypted production-scoped `VITE_API_URL`
   and `VITE_VAPID_PUBLIC_KEY`. Do not print or download their values.
7. Confirm the current migration revision, and require a written forward
   recovery plan for every revision this shipment would apply. Do not look for a
   backup or restore point: under the owner's 2026-07-30 deferral, production
   has none, and `nixpacks.toml` applies migrations automatically on boot before
   uvicorn binds — so the moment a revision lands, **the previous deployment
   stops being a rollback target**, because that image cannot resolve a revision
   it does not carry.

   Batch 128 made this a check rather than a habit. Run it and obey it:

   ```bash
   /Users/craigrobinson/the-coupon/scripts/check-migration-recovery.sh
   ```

   It reads production's own `/api/v1/health` for the deployed revision, so it
   cannot be satisfied by a stale note about what was shipped last time. Exit 0
   means either nothing is being applied or every applied revision has a plan at
   `docs/runbooks/migration-NNN-recovery.md`. **Exit 1 refuses the shipment and
   exit 2 means the deployed revision could not be established — an unknown
   starting point is not an empty diff, and neither result may be uploaded past.**
   Pass `--deployed <revision>` only when production's revision has been
   established some other way, never to get past a failing check.

   The plan is written by the batch that adds the revision, not at the shipment.
   `docs/runbooks/migrations.md` says what it has to answer.
8. Capture the current healthy Railway and Vercel deployment IDs from the exact
   targets above. These are this shipment's rollback baselines.
9. Use `$ARGUMENTS` as the deployment message when non-empty; otherwise use
   `ship production <short-commit-sha>`.

## 2. Verify the source

Run the CI-equivalent backend, migration, frontend, and deployment-config
checks from the clean checkout. Start database-backed tests from a clean
scratch PostgreSQL schema because the HTTP pick-flow test commits. Stop if any
check fails.

At minimum, run Ruff check and format verification, mypy, the full API test
suite, frontend lint/typecheck/tests/build, the deployment-config assertions in
`.github/workflows/ci.yml`, and `git diff --check`.

`scripts/ci-local.sh` runs exactly that set. Use it rather than trusting a green
tick on GitHub: Actions is not always scheduling runs (a major outage on
2026-08-06 let two pushes to main land with no run created at all), and a
*missing* run reads the same as a passing one unless you look for it. Confirm a
run exists for the commit being shipped — not merely that none failed.

**When close-out has already proved this exact tree, reuse that run** (owner,
2026-10-05). Close-out ends with a complete `scripts/ci-local.sh` run that stamps
the tree it pushes, so a shipment made straight after it would only repeat the same
12 checks on the same tree, about 13 minutes. Ask the guard first:

```bash
/Users/craigrobinson/the-coupon/scripts/check-closeout-safety.sh <last closed batch> --verify-gate-stamp
```

In this mode the batch number only satisfies the usage line; the check is the tree.
If it prints `verified ci-local PASS stamp for tree …`, that run is this section's
proof: record the tree hash in the shipment report and do not rerun. If it refuses
— a shipment-record commit since, another branch gated since, or a stamp from a run
without the browser checks — run `scripts/ci-local.sh` as above. Either way the
exact-SHA run on GitHub is still required.

Do not run the test suite, destructive probes, or rollback rehearsals against
production. The owner performs any required live Betfair probe.

## 3. Deploy the API

**The repository's Railway link points at `the-coupon-staging`**
(`cc2fc994-87c3-4e2e-8d9b-5bcafa496350`, API origin
`https://api-production-0641.up.railway.app`) — the same trap as `.vercel`
below, and easier to miss because the staging origin is also named
`api-production-*`. `railway status`, `logs`, `variables`, `redeploy`, and
`down` all act on **staging** when run from this repository without explicit
selectors. Every command in this section passes `--project`, `--environment`,
and `--service`, which is what makes it safe; never drop them, and never read
the deployed state from a bare `railway status`. For read-only inspection of
production outside this workflow, `railway api` takes the IDs as GraphQL
variables and needs no link at all.

Apply the reviewed Railway IaC before uploading source. `config plan` and
`config apply` do not accept selector flags, so the exact IDs are supplied as
environment variables; these override the repository's staging link. Write a
pinned plan, review its redacted output, and require that it changes only the
existing services the commit declares for production — `api` while payments is switched
off, `api` and `payments` once it is on — without creating or deleting a resource or
deleting a variable. A plan that **creates** `payments` means the owner has not created it
yet, or IaC did not match it by name; stop either way. Never pass
`--show-values`, `--decrypt-variables`, or `--confirm-destructive`. Railway's
TypeScript evaluator requires Node 22 or newer; the verified Node 24.24.0 runtime
satisfies that requirement:

```bash
. /Users/craigrobinson/.nvm/nvm.sh --no-use
nvm use 24 --silent
RAILWAY_IAC_PLAN="$(mktemp /tmp/the-coupon-production-iac.XXXXXX.json)"
RAILWAY_PROJECT_ID=e030ebe3-e7fc-43c9-9478-4e80cafaa126 \
RAILWAY_ENVIRONMENT_ID=8f18cb49-5137-4557-900a-031bcab4ac38 \
RAILWAY_SERVICE_ID=d59f4f17-3e7d-4b3b-bf40-30620150fa2f \
/opt/homebrew/bin/railway \
  config plan --file /Users/craigrobinson/the-coupon/.railway/railway.ts \
  --out "$RAILWAY_IAC_PLAN"
```

Stop on an unexpected or destructive plan. Otherwise apply exactly that pinned
plan, still without `--confirm-destructive`, then remove the temporary plan:

```bash
. /Users/craigrobinson/.nvm/nvm.sh --no-use
nvm use 24 --silent
RAILWAY_PROJECT_ID=e030ebe3-e7fc-43c9-9478-4e80cafaa126 \
RAILWAY_ENVIRONMENT_ID=8f18cb49-5137-4557-900a-031bcab4ac38 \
RAILWAY_SERVICE_ID=d59f4f17-3e7d-4b3b-bf40-30620150fa2f \
/opt/homebrew/bin/railway \
  config apply --plan "$RAILWAY_IAC_PLAN" --yes
rm "$RAILWAY_IAC_PLAN"
```

Capture the deployment ID printed by `config apply`, when present, and poll it
to terminal `SUCCESS` before continuing. A failed IaC deployment stops the
shipment: restore the prior Railway deployment and do not upload source. This
serialization matters because both the old and new image run boot migrations
and the scheduler.

First stamp the commit being shipped so `/api/v1/health` can report what is
actually running. Railway injects `RAILWAY_GIT_COMMIT_SHA` only for
GitHub-connected services, and this one deploys by CLI, so it must be set
explicitly on every shipment or it goes stale and
`scripts/check-deploy-drift.sh` falls back to the weaker migration and probe
tiers:

```bash
PATH="/Users/craigrobinson/.nvm/versions/node/v24.24.0/bin:$PATH" \
/opt/homebrew/bin/railway \
  variables --set "RAILWAY_GIT_COMMIT_SHA=$(git -C /Users/craigrobinson/the-coupon rev-parse HEAD)" \
  --skip-deploys \
  --project e030ebe3-e7fc-43c9-9478-4e80cafaa126 \
  --environment 8f18cb49-5137-4557-900a-031bcab4ac38 \
  --service d59f4f17-3e7d-4b3b-bf40-30620150fa2f
```

**If anything after this point fails to deploy, set the variable back to the
commit that is actually running.** The stamp is applied *before* the upload, so a
failed or abandoned shipment leaves `/api/v1/health` claiming a commit production
is not serving — and `scripts/check-deploy-drift.sh` trusts that field, so it
reports `in sync` when it is not. That happened on 2026-08-20: Railway paused
deploys platform-wide between the stamp and the upload, and the variable claimed
`33191ba` for 36 minutes while `2f708c82` was serving. Reverting is safe with
`--skip-deploys`; a container already created keeps the env snapshot it started
with, so an in-flight deployment still reports its own commit correctly.

Then run Railway from the repository root with every selector explicit.
**`railway up` uploads the working directory, not the git commit** — re-check
`git status --porcelain` immediately before this line, or uncommitted work ships
to production:

**Give the upload time on a slow line.** The archive is about 40 MB, and the CLI gives up
after about 95 s by default: on a ~60 KB/s uplink on 22 Dec it failed six times that way,
each leaving a `FAILED` deployment stuck at `SNAPSHOT_CODE` while production kept serving.
`RAILWAY_HTTP_TIMEOUT=1500` (seconds) lets it wait, so set it on every upload:

```bash
RAILWAY_HTTP_TIMEOUT=1500 \
PATH="/Users/craigrobinson/.nvm/versions/node/v24.24.0/bin:$PATH" \
/opt/homebrew/bin/railway \
  up /Users/craigrobinson/the-coupon \
  --project e030ebe3-e7fc-43c9-9478-4e80cafaa126 \
  --environment 8f18cb49-5137-4557-900a-031bcab4ac38 \
  --service d59f4f17-3e7d-4b3b-bf40-30620150fa2f \
  --detach --json --message "<deployment-message>"
```

Poll for a terminal status with a delay between requests; a tight loop against
the deployment API will rate-limit.

**Record every failed upload.** An upload or build that fails leaves production unchanged,
which is why such failures have gone unrecorded (seven of the last 60 API deployments by
22 Dec, none named in STATUS). For each one, add to the shipment's STATUS line and
`session-log.md` entry: the deployment id, the UTC time, the step it stopped at
(`SNAPSHOT_CODE`, build, health check) and the error the CLI printed. Suspect this Mac's
network before Railway: on 22 Dec the status page was green throughout.

**When a deployment sits in `DEPLOYING` past its `healthcheckTimeout`, ask which
step is stalled before touching anything.** `deployment list` reports only
`DEPLOYING` and cannot localise it; the per-step breakdown can:

```bash
PATH="/Users/craigrobinson/.nvm/versions/node/v24.24.0/bin:$PATH" \
/opt/homebrew/bin/railway \
  api 'query E($id: String!) { deploymentEvents(id: $id, first: 10) { edges { node { step createdAt completedAt } } } }' \
  --variables '{"id":"<deployment-id>"}' --compact
```

A `HEALTHCHECK` event with `completedAt: null` while the container's own logs
show a clean start — uvicorn listening, scheduler up, the 10-minute
`run_connection_warmup` job reaching the database — is a **platform** stall, not
a bad image, and no amount of waiting on the image will fix it. Confirm by
attempting a retry: if deploys are paused, `railway up` refuses with
`{"code":"UPLOAD_FAILED","error":"Deploys have been paused due to an upstream
issue"}`. Production keeps serving the previous deployment throughout, so the
correct response is to wait for the platform, not to roll back — there is nothing
to roll back *to* that differs from what is already live.

While such a stall lasts, **two containers are running and both have
`SCHEDULER_ENABLED=true`**, against the "exactly one scheduler" invariant L3 and
L4 rest on. Since Batch 306 the single-pick game's open, lock, settlement and
reminder sweeps no longer run. The two-game passes run every minute in both
containers while a stall lasts, but each notice is claimed once per recipient
before it is sent (`claim_recipient`, on `uq_notification_sends_kind_subject`), so a
second container cannot send it again. If a stall looks like it will outlast a few
minutes, say so rather than waiting silently.

Capture the new deployment ID. Poll its status with the same explicit project,
environment, and service selectors until it is `SUCCESS`, or stop and roll
back if it reaches a terminal failure:

```bash
PATH="/Users/craigrobinson/.nvm/versions/node/v24.24.0/bin:$PATH" \
/opt/homebrew/bin/railway \
  deployment list \
  --project e030ebe3-e7fc-43c9-9478-4e80cafaa126 \
  --environment 8f18cb49-5137-4557-900a-031bcab4ac38 \
  --service d59f4f17-3e7d-4b3b-bf40-30620150fa2f \
  --limit 5 --json
```

Verify the new deployment metadata still specifies exactly one replica in
`europe-west4-drams3a`, serverless sleep disabled, IPv6 egress enabled,
0.25 vCPU, 500 MB memory, and `/api/v1/health/ready`.

Fetch a bounded log snapshot for the new deployment. Inspect it in memory for
migration/startup errors and for PIN, token, credential, connection-string,
certificate, private-key, or real-name leakage. Report only pass/fail findings
and counts, never raw secret-bearing log lines.

Verify:

```text
GET https://api-production-109b1.up.railway.app/api/v1/health
GET https://api-production-109b1.up.railway.app/api/v1/health/ready
```

Both must return HTTP `200`, and readiness must report database status `ok`.
`/health` must report the `sha` just stamped, and its `migration` — the head
bundled in the image — must equal the repository's sole head. `/health/ready`
reports the head the *database* is at; the two must agree, and a disagreement
means the boot-time `alembic upgrade head` did not complete. Recheck RLS and
effective `anon`/`authenticated`/`PUBLIC` grants with a direct production
database session that does not expose values. Do not use MCP or run a
downgrade.

### 3b. Deploy the payments service

Skip this subsection, and say so in the report, while payments is switched off for
production. Otherwise it runs only after the API above is `SUCCESS` and its `/health/ready`
reports the repository's sole head: the API's boot is the only migration, and
`python -m src.payments_service` refuses to start unless the database is at exactly the head
in its own image. Shipping payments first would leave it crash-looping on the old schema;
leaving it unshipped means its next restart refuses. Ship both from the same commit, every
time either ships.

Stamp, upload and poll exactly as for the API, with the same project and environment and the
payments service id from the table above in place of the API's. The same rule holds for a
failed or abandoned upload: set `RAILWAY_GIT_COMMIT_SHA` on `payments` back to the commit it
is actually serving.

Verify, at the recorded payments origin:

```text
GET <payments origin>/health
GET <payments origin>/health/ready
```

Both must return HTTP `200`. `/health` must report `"service": "payments"`, the `sha` just
stamped and the repository's sole head as `migration`; `/health/ready` must report the same
head for the database. A `503` with an `expected` field is the boot rule refusing a
mismatched schema: fix the order, never the check. Then require both services in sync:

```bash
/Users/craigrobinson/the-coupon/scripts/check-deploy-drift.sh
```

It names `API` and `payments` separately and exits `0` only when neither is owed.

## 4. Deploy the web app

**Usually a no-op.** The Vercel project is connected to GitHub and auto-deploys
`main` on every push, so by the time this workflow runs the web app is normally
already serving the target commit. Check first — if production already serves
this commit, skip this section rather than minting a duplicate CLI deployment
and moving the alias off the GitHub-linked one.

**The repository's `.vercel/project.json` points at `the-coupon-staging`**
(`prj_r9VsE4xnCj53S3OiOUH7GSzQsn2c`). Any Vercel command without an explicit
target therefore acts on **staging**, silently — `vercel env ls` has no
`--project` flag and will read the wrong project. `vercel deploy` does accept
`--project`, which is why the command below is safe; for anything else, set
`VERCEL_ORG_ID` and `VERCEL_PROJECT_ID` in the environment instead.

Deploy from the repository root. The Vercel project already has `apps/web` as
its configured root, so passing `apps/web` as the upload root would incorrectly
produce `apps/web/apps/web`.

```bash
PATH="/Users/craigrobinson/.nvm/versions/node/v24.24.0/bin:$PATH" \
vercel deploy /Users/craigrobinson/the-coupon \
  --prod --yes --archive=tgz --format=json \
  --project prj_3h3OSNFDoPAySqTa9nVswUrMs0jJ \
  --scope team_MVQMOaFtYHlwO5QVzSOZQ0Ud
```

Capture the new Vercel deployment ID and immutable URL. Require `READY` and
confirm that the exact stable alias recorded in the L4 infrastructure record
still points to this deployment.

## 5. Smoke the combined deployment

1. Require HTTP `200` from the stable web root and a non-mutating SPA deep
   link.
2. Confirm both routes serve the same SPA asset and retain the committed
   security/cache headers.
3. Send an `OPTIONS` preflight to an API route with the exact recorded stable
   web origin. Require HTTP `200`, `Access-Control-Allow-Origin` equal to that
   origin, and credentials enabled.
4. Recheck API readiness and migration head after the frontend promotion.
5. Inspect bounded Railway and Vercel logs again and report only redacted
   pass/fail findings.
6. Report the source commit, previous and new deployment IDs, stable URLs,
   migration revision, backup/restore-point identity, and smoke results. Do not
   print environment values or update `launch-log.md`; launch logs are updated
   only by an explicit launch close-out workflow.

## 6. Rollback

Rollback never downgrades the database. If a forward migration is incompatible
with the previous application, stop and use a reviewed forward recovery plan.

To restore the previous Vercel production deployment:

```bash
PATH="/Users/craigrobinson/.nvm/versions/node/v24.24.0/bin:$PATH" \
vercel rollback <previous-vercel-deployment-id> --yes \
  --scope team_MVQMOaFtYHlwO5QVzSOZQ0Ud
```

To restore the previous Railway deployment:

```bash
PATH="/Users/craigrobinson/.nvm/versions/node/v24.24.0/bin:$PATH" \
/opt/homebrew/bin/railway \
  api \
  'mutation Rollback($id: String!) { deploymentRollback(id: $id) }' \
  --variables '{"id":"<previous-railway-deployment-id>"}' --compact
```

A failed payments deployment rolls back the same way with its own previous deployment
id; it never needs the API rolled back, because the payments service never migrates. Rolling
the API back past a migration leaves payments refusing to start until both serve the same
head again.

After either rollback, poll the exact target to completion and repeat API
readiness, migration-head, stable web/deep-link, CORS, and bounded redacted-log
checks. Record both the failed and restored deployment IDs in the shipment
report. Restore the database only under the separately reviewed production
recovery procedure; never improvise a destructive restore during rollback.
