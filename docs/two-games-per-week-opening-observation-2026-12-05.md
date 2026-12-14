# Opening-price observation: expired task retired

5 Dec 2026 · automation `confirm-fantasy-opening-prices`

**Result: the 14 Nov opening-time observation cannot be performed retrospectively.
The stale automation was deleted; no provider request was made.**

The saved instruction targeted 14 Nov at 12:00 Europe/London and fixtures on
21–22 Nov. This heartbeat arrived on 5 Dec at 12:00:11.702 UTC, 21 days after
the observation window. The clock read during the audit was 12:01:04 UTC.
Fetching today's prices for an elapsed weekend would not establish what members
could choose at that November opening. No replacement weekend was substituted.

## Evidence and limits

The required planning/feasibility documents, current git status, retained
feasibility file inventory and current STATUS.md were read. The retained evidence
directory contains the 11 Nov observations; no 14 Nov execution journal was
found there. This is a statement about the inspected local evidence, not proof
that nobody observed prices elsewhere.

| Question | This observation establishes |
| --- | --- |
| Six different priced fixtures at the 14 Nov opening | Unresolved; no opening-time sample was collected. |
| Every eligible fixture/market, including Sunday | Unresolved; no census or price sweep was run. |
| Missing/new/cancelled fixtures versus prior manifest | Not measured; absence of a new sample is not an empty card. |
| Actual provider attempts / retries | 0 / 0. No key was retrieved or quota consumed. |
| Hourly headers, current bookmaker and daily entitlement | Not reverified. Historical account evidence remains dated. |
| Sequential provider sweep duration | Not applicable: no sweep started. Audit time is not sweep time. |

The 30-attempt cap was not exercised. No initial metered catalogue read was
needed once the date mismatch was established; the audit therefore consumed
none of the protected production allowance. It does not claim a measured
remaining quota or infer a daily limit from hourly headers.

There is no live comparison of a five-attempt opening allocation with a complete
observation. The earlier model's four completed batches of twelve, with eight
queued, remains simulation evidence only. The 11 Nov six-choice evidence
(27 priced next-week fixtures) remains a different, earlier sample; it is not
promoted to full opening coverage.

## Current project and preserved decisions

The checkout started clean on `main` at
`5c3b41a923f22ddd61df62dab8646a1c7141ea38`.
[STATUS.md](../STATUS.md) records shipment of Batches 219–228 on 22 Nov and
owner-approved activation on 23 Nov for the 28 Nov week. Those are repository
records, not freshly verified production facts in this audit. Their later
approvals are unchanged; this historical observation gap does not revoke them.

The [live assessment](two-games-per-week-live-feasibility.md) and
[free-tier assessment](two-games-per-week-free-tier-assessment.md) retain their
original current-group results, larger-load refusals, unverified daily allowance
and refresh/result-latency caveats. This audit supplies no new capacity,
sustained-service, payment, notification or implementation-acceptance evidence.

The app confirmed deletion of the obsolete automation. No future check was
scheduled. The local audit record is
[observation-not-run.json](../.local/two-game-feasibility/2026-12-05/observation-not-run.json),
dated by its actual audit day rather than backdated to 14 Nov. Earlier evidence
was not overwritten.

Only this report and dated notes in the plan/live/free-tier assessments were
written. No product code, commit, deployment, setting, subscription, game action,
scheduler job, notification, production query, Monzo or Betfair-account access
was performed. Runtime tests were not run for this documentation-only audit.

Next: use a newly dated, explicitly scoped observation if further opening-time
evidence is needed; do not rerun this expired one-off against historical fixtures.
