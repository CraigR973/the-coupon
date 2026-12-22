# ADR 0010 — Past results from odds-api.io, league tables from Wikipedia

Status: **accepted, 2026-12-19** (Craig Robinson). Supersedes ADR 0007's choice of *provider*.
Everything ADR 0003 and ADR 0007 decided about the shape stands: the port, the ingestion
boundary, standings stored as published, and the alias layer. Built in Batches 273 (results) and
277 (tables).

## Context

FotMob has refused the app since early December 2026, and on 18 Dec the refusal was a bot check. Getting
round one is not an option this product takes. Football data was switched off in production on
9 Dec (ADR 0007's amendment), and since Batch 276 the cards hide a club's position and form rather
than show December's as current. So the cards show neither.

TheSportsDB at $9 a month was the named fallback and the owner's choice on 15 Dec. On 18 Dec the
owner decided not to pay for football data.

## What was checked, 18 and 19 Dec 2026

- **odds-api.io, past results.** `GET /v3/historical/events` returns settled matches for one
  league over up to 31 days, on every plan, and shares the key's 100 requests an hour and 500 a
  day. Asked with the production key on 19 Dec: 77 matches in League One, the FA Cup and the Cymru
  Championship North from 28 Nov to 18 Dec, all with a final score and both clubs' ids. League
  One's 40 and the 180 already stored are exactly the 220 scores on Wikipedia. It carries every
  competition on the cards, because it is where the cards come from.
- **Wikipedia, league tables.** Every league FotMob covered, plus the Lowland League: 18 pages and
  templates, read as page source through the API in one request of 2 seconds from the production
  container. Of 1,999 results we held, 1,998 were the same there; the other was vandalism. Half of
  results are in within 12 minutes of full time and 90% within 3 hours; Scotland's four divisions
  follow by the next day and the Cymru Premier within about 4 days.
- **Ruled out.** ESPN answers `403` from Railway. TheSportsDB's free key is for testing and cuts
  tables to five rows. football-data.org's free plan has 6 of the cards' leagues. Highlightly's
  terms ban betting use.

ADR 0007 rejected Wikipedia for the cost of parsing its HTML. That cost is gone when the page
*source* is read: the tables are calls to one shared module with named parameters.

## Decision

- **Results and form** come from odds-api.io's past results: `FOOTBALL_DATA_PROVIDER=oddsapi`.
- **Tables** come from Wikipedia, as published, deductions included:
  `FOOTBALL_TABLES_PROVIDER=wikipedia`. They are read straight after the results, because the
  results are what a table is checked against. With results switched off, so are tables.
- Both are read once a day by the 06:30 sync. No member's request reaches either.

```text
06:30 every day
  1. odds-api.io, past results (about 30 shared requests)
       -> matches ................ last five on the cards
  2. Wikipedia, 18 pages (1 free request)
       -> do they agree with our matches?
            yes, or 3 scores at most put right
              -> standings ....... position on the cards, Tables screen with its credit
            no
              -> the last good table stays; one admin push after 3 days
```

## What follows from using the odds source

- **It spends the allowance members' prices use.** About 30 requests a day of 450, in their own
  budget category with their own caps, paused on Saturdays from 10:00 to 15:00. A refusal of this
  one endpoint must never stop members saving picks, so a `403` here starts no shared hold-off.
  odds-api.io moved Bet365 to its paid plans on 26 Oct without notice, so a refusal is expected
  one day, not hypothetical.
- **It cannot check its own fixtures.** The check before lock exists to give a second opinion on
  this very source. It stays off, as it has been since 9 Dec, and live scores stay off with it.
- **Its ids are not the ones stored.** `teams` and `matches` are keyed by FotMob's ids, and FotMob
  left a row for every league match to May. New results are joined to those rows by club and
  kick-off, or every match would exist twice and count twice in a club's last five. Clubs and
  matches that only this source knows are stored under its ids with an `oa:` prefix. That keeps
  the two id spaces apart without a migration.
- **Now and then it lists a match twice, under two ids.** Cove Rangers v East Kilbride was
  abandoned, then played on 15 Dec, and came twice with one score: the only case in the 1,339
  matches of the first read in production. The second listing was written over the fixture those
  clubs had on 1 May, so the match counted twice in both clubs' last five. Of two results for the
  same clubs, the same way round, within 36 hours, only one is used now: the one already stored,
  otherwise the first listed (Batch 279).
- **It does not give a club one id everywhere.** A Lowland League club has one id in the league and
  another in the Scottish Cup (Brechin City: 10004039451067 and 2378). A read looked a new id up
  only inside its own competition, so on 20 Dec 30 of the 33 Lowland clubs gained a second record
  for the league beside the one FotMob had filed under the cups, and 13 of them showed a last five
  short of a cup match. Since Batch 281 an id never seen before is also looked for in the
  country's other competitions, by its **exact** name only (as `normalise_name` folds it, so
  "Brechin City FC" is "Brechin City"), never between a men's and a women's club (Falkirk and
  Montrose have a women's side the source calls by the same name), and only when exactly one club
  has that name. "England Amateur" counts as England. A close name is never enough across
  competitions: a wrong guess would merge two clubs for good.
- **Two records of one club become one, the older.** The newer one's matches, table lines (with the
  table's section beside each), names and id, as a link, move to the older, which takes the newer
  one's division if its own competition is a cup, and the newer record is deleted. A read does this
  when it recognises a club stored under its own id; before Batch 281 such a read moved only the
  names, which is how Rhyl 1879's and Bangor 1876's league matches before 21 Nov were left on a
  second record. The records stored twice before that are joined by `python -m
  src.join_doubled_clubs`, which prints every row it will change before it writes, on the owner's
  go: a release alone joins none of them. Two records named differently are joined only as pairs
  named by hand (`--pair`).
- **The headline score includes extra time**, never a shoot-out. Football data stores it, as it
  stored FotMob's. Picks settle on the score after 90 minutes instead (ADR 0002, 20 Dec 2026).

## What follows from using Wikipedia

- **Anybody can edit it, so a table is taken only when it agrees with the results we hold.**
  Refusing every page with a fault in it was the first rule, and the history ruled it out: from
  14 Nov to 19 Dec Serie A's page had a wrong score for Juventus 4-0 Venezia on 27 of 36 mornings.
  So the pages that list every score are corrected: our result replaces one that differs, and a
  score for a match that has not kicked off is dropped, then the table is worked out again by the
  page's own rules. More than 3 of those and the page is refused. Where the figures are typed in
  there is no single match to correct, so they must add up, follow their own order and differ from
  ours for no more than 2 clubs. A score the page has a note on is left alone: that is how a match
  the league decided is shown. Either way every club must be known, none may be missing, and no
  result older than 4 days may be.
- **A refused table leaves the last good one, under its own date.** Batch 276's 7-day rule takes
  its positions off the cards if that lasts. The admins get one push after 3 days, once for each
  table until it is renewed.
- **Nothing on a page is shown as written.** Clubs keep the names we store, and the Lowland
  League's two halves are called East and West by us.
- **The credit line is a condition of the licence** (CC BY-SA 4.0). Every table carries it and the
  Tables screen shows it. It is kept with the sections in `provider_snapshots`, so there is no
  migration.
- **Its API asks callers to say who they are.** The app names its own web address, never a person's
  email address.

### What the check cannot see

- A points deduction somebody made up. Our results say nothing about points taken away. The 18
  pages had 3 deductions in five months, each explained on its page and two with a press report.
- A match brought forward whose result we have not read: it looks unplayed, so its score waits
  for ours. The results are read first, so this needs a morning when that read failed.
- Next season there will be no fixtures stored in advance, as FotMob left for this one. A made-up
  score for an unplayed match could show until it is played, and a new season's table appears once
  every club has a result.
- The Lowland League's matches before about 18 Sep 2026, which no source of ours has.
- A club that withdraws stops its league's table, because we still hold its results. The push says
  so.

## Consequences

- No cost and no migration. `fotmob` and `apifootball` stay selectable.
- No table, so no position, for Cymru North, Cymru South and the women's leagues. Their clubs
  still get a last five.
- If odds-api.io moves past results to a paid plan, form goes and the alert says so. If Wikipedia
  changes its table module, positions go after 7 days. Neither touches prices, picks or
  settlement.
