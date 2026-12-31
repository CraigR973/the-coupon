# Rollback Runbook (production)

Refreshed by Batch 297 (28 Dec 2026). Production runs two Railway services, `api` and
`payments`, built from the same commit, and the web on Vercel. The production project,
environment and service ids are in `docs/agent-commands/ship-prod.md`; staging's are in
`docs/agent-commands/ship-staging.md`.

**First, a rollback may be impossible.** The API migrates on boot, and an image cannot
start against a database at a revision it does not carry. **Production is at migration
`036` (31 Dec 2026), so there is no image rollback past it:** any image older than
`3d6efb0` expects `034` or earlier and will not boot. Recovery is a forward fix, per
`docs/runbooks/migration-035-recovery.md` and `docs/runbooks/migration-036-recovery.md`. The same holds after every later migration:
follow that revision's `docs/runbooks/migration-NNN-recovery.md` and the batch's switch,
if it has one. A database is never rolled backward without that plan and a fresh owner
decision.

## Read the ids before you roll back

Never roll back to an id copied from memory, a log or an old STATUS line. Read them first:

1. `STATUS.md`'s **API deployment** and **Payments** lines name the serving deployment ids
   and the rollback targets recorded at the last `/ship-prod`, with the date.
2. Confirm them against Railway with every selector explicit (the CLI's default link is
   staging). For each service:

   ```bash
   PATH="/Users/craigrobinson/.nvm/versions/node/v24.24.0/bin:$PATH" \
   /opt/homebrew/bin/railway \
     deployment list \
     --project e030ebe3-e7fc-43c9-9478-4e80cafaa126 \
     --environment 8f18cb49-5137-4557-900a-031bcab4ac38 \
     --service <api or payments service id> --json
   ```

   The target must show `SUCCESS` or `REMOVED` with the commit you expect, and that commit's
   newest migration must equal the database's (`/api/v1/health` reports both). A target
   whose image expects an older revision will not boot: stop and follow the migration plan.
3. Run `scripts/check-deploy-drift.sh` to see what each service is serving now.

## Rolling back

Rolling the API back past Batch 303 changes how the site admin signs in. Read
`docs/runbooks/site-admin-pin.md`, "If the API is rolled back past Batch 303", first.

1. Roll the web back in Vercel first when the fault is browser-only; the API is untouched.
2. Roll `api` back in Railway when readiness, the scheduler or the odds integration fails,
   and `payments` with it when the fault is in code both run. Keep one replica each.
3. Recheck `/api/v1/health/ready` on both services, then login, Home, a pick, standings and
   the coupon.
4. Record the bad deployment id, the restored id, the impact window and the follow-up in
   STATUS's deployment lines and the batch's `session-log.md` entry.
