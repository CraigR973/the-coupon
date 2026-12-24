# Incident Runbook

## First Response

1. Identify whether the issue is frontend, API, database, scheduler, odds provider, or
   push notifications.
2. Preserve Railway and Vercel log links before rotating deployments.
3. Do not paste PINs, JWTs, odds-provider keys, certificate material, or player
   private data into issue trackers or logs.

## Triage Checks

- Frontend: open `/login`, `/forgot-pin`, and `/settings`.
- API: check `/api/v1/health` and `/api/v1/health/ready`.
- Database: confirm Supabase status, connection limits, and latest migration.
- Scheduler: confirm one replica and inspect recent scheduler log lines.
- Odds provider: owner confirms live key/quota state; agents do not log in to
  the owner account.

## Recovery

Use `docs/runbooks/rollback.md` for deployment rollback and
`docs/runbooks/backup-restore.md` for database restore rehearsal or recovery.

## Monzo link down or lapsed

The site admins are pushed "Monzo needs connecting again" as soon as Monzo refuses the
saved login, or "Monzo has stopped reading" an hour after the last good read. While either
holds, members of a league read through the
link see "Payments may take longer to show; the organiser has been told" on the week's
payment strip. Monzo's approval lasts 90 days, so a lapse looks like a `connected` link
whose reads are refused (`forbidden`).

- Reconnect from the league's Payments screen: **Connect Monzo again** opens the payments
  service with a link that works once, for ten minutes, then approve in the Monzo app.
  The payments service refuses a start without that link, and keeps only the owner's
  Monzo account in every state. Reconnecting the same account keeps the counting start,
  so payments made in the gap are read and recorded at their real time.
- Do not record cash for a member who paid through the link during the gap: the
  reconnect reads that payment and credits it.
- **Reversing a double credit after a gap:** if cash was recorded for a member whose link
  payment then arrived, record a −£1 adjustment on that member for each such week, with
  a note naming the gap. The pot then matches the money actually received.
