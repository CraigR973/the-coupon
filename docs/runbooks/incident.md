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
- **Refunding a member (Batch 300):** the app never reads a refund. Send it from Monzo, then
  record a −£1 adjustment on that member for each £1 returned, with a note saying it was a
  refund. A payment Monzo itself declines after it was recorded is reversed by the app,
  and the site admins are told once ("A payment was reversed").
- **A payment through an old link (Batch 300):** a payment through a league's earlier link
  is not matched by itself; it waits in "Waiting to be matched" and the site admins get the
  usual queued-payment notice. Assign it as any other.

## A called-off match: the Monday 00:00 void rule

Owner rule (decision 3, 24 Dec 2026): "A match not played by the Monday 00:00 that ends its
football week counts as void, and a reserve can come in for it. A late result for a match
played in time still counts." The app applies it on its own (Batch 294); About and the
reserve tile say it to members.

- **+4 h after kick-off**, a match still without a result pushes the site admins "A result
  is missing", and members see "A result is late. The organiser has been told." on Home and
  on both games. Enter the score in Admin → Results if you know it.
- **Monday 00:00 (London)**, each leg still pending on a match that was not played turns
  void, any reserve comes in, the week can go final, and the admins are pushed "A match was
  made void". "Not played" needs evidence: the match was moved to the Monday or later, or
  the odds source's last read since kick-off says a void word or "not started". A match the
  source says was played (live, or finished without a score) stays pending for you to
  enter. A late Sunday match waits for its first result read.
- **A late result** for a match voided only because the source still said "not started" is
  read every 3 h for 7 days. If it comes, and the source says the match kicked off before
  the Monday, the voided legs are re-scored as a correction, members are told, and the
  admins are pushed "A late result came in". A result for a match moved past the Monday
  stays void.
- **Your word wins.** A result or correction you enter in Admin → Results, before or after
  the Monday, stops the late-result reads for that match.
- An unused reserve no longer holds the week open: once every starter has a result and
  none is void, the week goes final without waiting for the reserve's own match.
- If the Monday pass ever fails to run, void by hand from Admin → Results as before.
