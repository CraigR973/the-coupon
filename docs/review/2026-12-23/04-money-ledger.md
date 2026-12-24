# Batch 288 — Money, the ledger and member protection (December 2026 full review, pass R4)

**Pass R4** · reviewed SHA `057c19f` (production `587ae33`, migration 033) · lens: financial
controller with a consumer-protection eye · read-only · paid calls: none ($0) · no Monzo call.

## 1. Summary

Grade **B**. The money core is correct and reconciles to the penny. The gaps are all exception
paths (a Monzo lapse, a link change, reversals, top-ups for others), and only the first has a
date.

- **Correct and safe:**
  - Every payment is written once, by its Monzo id. Production holds 120 Monzo payments
    and 0 duplicate ids.
  - Every member owes each week once. 11 weeks (17 Oct–26 Dec) × 12 members = 132 dues,
    with no gap, no duplicate, and no week charged both a legacy round and a weekly fee.
  - The refusal is 402, never 401. It is checked again under the league lock at save. The
    reserve (slot 7) goes through the same save path and the same check.
  - British Summer Time week edges are right in March and October 2027 (`proved`).
- **Honest:**
  - Balances recomputed from rows match production: 10 members owe £1 for 26 Dec, 2 are
    paid ahead, none in credit (`computed`).
  - The paid-up boundary is exact. A balance of exactly £0 is admitted and one 1p short is
    refused, earlier arrears and a −£1 adjustment are both owed (`proved`).
  - "Prize fund so far" is £122 against an expected pot of £242 (section 4).
- **Doing its job:**
  - A payment reaches the ledger in a median of 1 s and 4.6 min at the 90th percentile;
    only the launch morning's queue ran longer (`computed`).
  - 0 payments are waiting to be matched.
- **Failure noticed:**
  - The owner hears of a stale link within 1–1.2 h, and of the approval lapse a week ahead.
  - Members hear of neither (MN288-01). A dropped old-link payment is noticed by nobody
    (MN288-02).
  - The 19:01 UTC error on 23 Dec was `monzo_unavailable`, recovered on the next read, with
    rightly no notice.
- **Cheap to run:** yes. One table and two unique keys carry it. The cost is in hand-built
  repairs (MN288-04).

**Reconciliation (`computed` from 268 ledger rows, re-checked live 24 Dec 00:00 UTC):**

| Item | £ |
|---|---|
| Payments: 120 through Monzo + 6 cash | 330.00 |
| of which the 25 Nov pot transfer | 192.00 |
| Adjustments: six −£2 owed before the app, −£3 owner offsets, −£192 transfer offset, −£1 reversal | −208.00 |
| Dues charged (132 × £1) | −132.00 |
| **Net (10 members × −£1)** | **−10.00** |
| Paid dues this season ("Prize fund so far") | 122.00 |
| Expected league pot: £192 moved 25 Nov + £46 member link payments + £4 owner top-ups since | **242.00** |
| Gap: £108 in the pot before the app + £12 pre-app debts paid (unchanged since 15 Dec) | 120.00 |

Two members paid twice within a minute (member I on 19 Dec, 32 s apart; the owner's two
top-ups on 21 Nov). Pooled credit treated each correctly. Member M paid £2 through the link
twice, so the link does take £2.

## 2. Findings (Highs first)

No defect hurts a member now. No paid member has been refused, and no payment is lost or
doubled: the ledger reconciles exactly (section 1). Every finding below is about an
exception path that has not happened yet. The first falls due on Thu 14 Jan.

### MN288-01 — Med-High — Monzo's approval lapses Thu 14 Jan 21:32 UTC. After that, members who pay are refused with no reason given, and the obvious remedy pays them twice

- **Evidence:**
  - `observed`: approved 16 Oct 21:32:44 UTC, so it lapses 14 Jan 21:32 UTC. The first
    Saturday it would hit is 16 Jan. No approval warning has been sent yet. It goes to site
    admins only, at about 21:32 UTC on 7 Jan.
  - `proved`, driving the real payments reader against the suite's synthetic Monzo in
    scratch Postgres:
    - Once Monzo refuses reads, the read fails with the code `forbidden`. The connection
      stays `connected` and never moves to "needs reconnect", and a payment made in the
      gap is not recorded.
    - After the owner reconnects the same account, that payment is recorded with its
      original time, so nothing is lost.
    - If the owner recorded the member's £1 as cash during the gap, the member now holds
      two £1 credits for one real pound.
  - `implemented`: the paid-up check (402 `PAYMENT_REQUIRED`) reads only the ledger. No
    member-facing screen or push mentions a Monzo outage.
- **What members and the owner experience:**
  - A member pays through the link on Saturday morning. The pay strip still says they owe
    £1, and both games refuse them.
  - The owner gets "Monzo has stopped reading" an hour after the last good read. That is
    the only signal, and it reaches the owner alone.
  - Recording cash unblocks the member but overstates the pot by £1 per member once the
    reconnect reads their link payment. The ledger does not show it, because cash links
    to no week and to no bank payment.
- **Fix and cost:**
  - (a) Owner, recommended, zero code: reconnect midweek between Sun 10 and Wed 13 Jan.
    This resets the 90 days, and the probe showed the counting start and read point
    carry over.
  - (b) A one-line member notice on the pay strip while the link is failing ("Payments
    may take longer to show; the organiser has been told"). Size S.
  - (c) A runbook line: after a gap, reverse with a −£1 adjustment any cash recorded for
    a member whose link payment then arrived.
- **Where it goes:** decision 2 (owner, before 14 Jan). Then a new row after the roadmap's
  first money row for (b) and (c). It is not fast-lane, because it touches money copy.

### MN288-02 — Medium — A payment through any link except the league's current one disappears without trace

- **Evidence:**
  - `proved`: a link payment carrying a valid but unknown `unipaylink_…` id, made after the
    counting start. The read reports nothing recorded, writes no ledger row, queues
    nothing and logs nothing.
  - `implemented`: the reader keeps a link payment only if its link id belongs to a live
    league. Otherwise it moves on without a word.
  - `observed`: the league changed its link on 25 Nov. The old pot's names are still held
    for the league (2 `collectionpot`, 2 `pot`, 2 `acc` refs), so an owner top-up into the
    old pot would still count, while a member's payment through the old link would not.
  - Nothing shows this has happened. The owner looked in the old pot on 25 Nov and found
    nothing.
- **What a member experiences:** someone who reuses a saved old link has paid the owner's
  Monzo, is refused at both games, and receives no "Payment received". The owner sees
  nothing in "Waiting to be matched".
- **Fix and cost:** keep a league's earlier link ids and queue their payments for the owner
  instead of dropping them. Failing that, push the site admins once per unknown link id
  seen after the counting start (count only, no payer). Size S–M.
- **Where it goes:** new row. Its trigger is any future link change.

### MN288-03 — Low — Refunds and reversals never reach the ledger

- **Evidence:**
  - `proved`: a negative transaction carrying the league's link (the owner refunding a
    member) is not a payment, and nothing records it.
  - `proved`: a card payment recorded once and later updated by Monzo with a decline
    reason keeps its credit, because the next read treats the declined update as nothing.
  - Hypothesis: whether Monzo ever marks a listed link card payment declined, or a card
    payer charges back, is unverified.
- **What it means:** credit can outlive the money behind it, and the member can pick on it.
  At £1 a time the sums are tiny, but the ledger stops matching the pot.
- **Fix and cost:**
  - When a read sees a recorded transaction that is now declined or reversed, write a
    reversing adjustment with a note and tell the site admins. Size S.
  - Refunds are owner actions: a runbook line ("record a −£1 adjustment").
- **Where it goes:** fold into MN288-02's row (same read path).

### MN288-04 — Low — Owner top-ups and pot moves are booked as the owner's own payment, and each repair so far was hand-built

- **Evidence:**
  - `observed`, ledger, the owner's entries:
    - four £1 top-ups on 21 Nov, two of them the money of members E and K and one member
      M's, repaired by hand with cash entries for those three and two adjustments on the
      owner (−£2, −£1);
    - the old pot's £192 moved into the new pot on 25 Nov 10:08 UTC, booked as a £192
      owner payment, offset by a −£192 adjustment 2 minutes later.
  - `implemented`: the payer map keys every top-up by whoever moved the money (ADR 0009's
    24 Oct amendment: "the owner never puts anyone else's cash into the pot"). The only
    admin remedy is a new adjustment.
- **What it means:** the rule's premise has failed three times in five weeks. Each repair
  needs the owner and an agent to build a correct pair of entries. The ledger currently
  holds +£192 and −£192 on the owner that mean "pot transfer".
- **Fix and cost:** an admin action on a recorded top-up, "this was member X's" or "this
  was a pot transfer". It writes the paired entries in one transaction, with notes. Size M.
  Settled rule: the premise is cited under "For reconsideration".
- **Where it goes:** new row, low priority.

### MN288-05 — Low — The league's fee setting no longer decides the weekly fee

- **Evidence:**
  - `proved` (the real weekly projection): with the league's fee set to £1, £2 or none,
    each week is billed £1.
  - `implemented`:
    - The weekly due is written as −100p, and a database check pins it at 100p.
    - Two-game activation never checks that a fee is set.
    - The organiser's settings still edit the fee, and the full-season target on the money
      screen multiplies by the setting.
- **What it means:** there is no harm while the setting is £1. If it is ever changed, the
  targets and the bills disagree, and a league without a fee would still bill and refuse
  picks.
- **Fix and cost:** while two games are on, refuse a fee other than £1 (or hide the field),
  and use the weekly fee in the targets. Size XS.
- **Where it goes:** new row, or fold into R1's legacy clean-up.

### MN288-06 — Low — The rules screen understates what blocks a pick

- **Evidence:** `implemented`.
  - About says "Pay your £1 for the week before you pick in either".
  - The check also requires every earlier unpaid week and any negative adjustment, and dues
    accrue whether a member plays or not.
  - The pushes already say so ("£X is still owed, whether or not you played"; "Pay £X to
    play").
- **Fix and cost:** one sentence on About. Size XS. R6 owns the copy pass.
- **Where it goes:** fold into R6's copy row.

## 3. Follow-through corrections

| Row | Pack or memory says | Corrected to | Evidence |
|---|---|---|---|
| Memory (pay to pick, 1 Dec) | the two-game pushes always say "£1 is owed" | since Batch 260 they carry the member's amount | implemented |
| Memory (pay to pick, 1 Dec) | whether the new link takes £2 is unproven | member M paid £2 through it on 5 Dec and 19 Dec | observed |
| LIVE §4 lead 5 | a Monzo error at 19:01 UTC, recovered | `monzo_unavailable` (unreachable or 5xx), next read fine, no notice by design | observed |
| LIVE §4 ledger | 132 dues | 36 dues showed no round only in the pack's extract, which joined rounds from 1 Nov; production has 0 dues without a round | observed |
| FEAT-B10/B11 | notices land in the inbox | 120 "Payment received" rows; pushes reach at most 8 of 14 profiles, and members get no Monzo-outage notice | observed |

## 4. Queued and parked items, re-verified

| Item | Verdict |
|---|---|
| Prize-fund gap (owner decision 4, 14 Dec) | accurate. The gap is still £120 (£122 vs £242 expected) and still the owner's choice. Any fix must keep "short of target" on dues only |
| "A member's money the owner tops up books as the owner's" (memory) | accurate, and recurring: MN288-04 |
| "Cash recorded for money nobody paid" (memory, 28 Nov) | repaired 1 Dec. Member M is square since; no other cash entry duplicates a Monzo payment in its week (`computed`) |
| 25 Nov new link and pot | old link payments are dropped silently (MN288-02); the old pot still counts top-ups |
| Batch 211 (payments database login) | not re-verified here; R2 owns it. Its timing after re-approval still fits MN288-01's date |

## 5. For reconsideration · Hypotheses · Limitations · Probe log

**For reconsideration (settled, with new evidence):**
- ADR 0009, 24 Oct amendment ("the owner never puts anyone else's cash into the pot"):
  three exceptions so far (MN288-04).
- The four licensing rules hold in code:
  - 100% to the prize: nothing is deducted. The shown fund understates the pot (decision 4).
  - Private while a fee is on: the settings update refuses a fee on a non-private league.
  - Never promoted: fee leagues never appear in the public list.
  - Adults: no in-app step, as the owner decided on 13 Oct. Only the owner's membership
    carries the old confirmation.

**Hypotheses:** chargebacks or late card declines (MN288-03). Two card payers whose names
normalise alike would be credited to one member; the details are withheld in scratch, and
the queue plus an adjustment is the designed remedy.

**Limitations:**
- No Monzo call was made, so the pot balance must come from the owner (decision 1).
- Not driven here:
  - a member's early due when they leave before Monday;
  - two webhook re-reads at once (the suite covers deduplication by Monzo id, and the
    unique key is `observed` holding);
  - the web's pay strip, which R6 walks.

**Probe log:**
- 13 scratch probes against the real reader and fee code (scratch Postgres at migration 033,
  synthetic Monzo). 12 confirmed as written; 1 assertion of mine was wrong (it treated 31 Oct
  2027 as still summer time) and was corrected. About 7 s.
- 3 local scripts over the pack's 268 ledger rows.
- Production, read-only, rolled back, through `railway run` and the London pooler:
  - 24 Dec 00:00 UTC: database time, columns of 3 tables, ledger totals by kind, queue size
    (8 rows);
  - 00:01 UTC: connection health (1 row), pot names counted by prefix (3), payment notices
    by kind (2), double payments within a minute (1).

Total about 15 rows. No token, payer name, note or pot id was selected.

## Decisions for the owner

1. **Read the league pot in your Monzo app.** I expect **£242.00** in the new pot and £0 in
   the old one, if nothing has been taken out. Any other figure: send it, and I will trace
   the difference from the ledger alone. Cost: one minute.
2. **Re-approve Monzo between Sun 10 and Wed 13 Jan** (recommended: Sun 10 Jan, the day after
   the first reserve Saturday). Reconnect from the payments service, then approve in the
   Monzo app. This avoids MN288-01 altogether. Cost: two minutes. Risk if skipped: members
   who pay on Sat 16 Jan are refused.
3. **Rows for MN288-01 (b, c), 02 with 03, 04, 05 and 06** go to the synthesis roadmap.
   Nothing needs the fast lane.
