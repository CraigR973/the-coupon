"""Each morning, settle last week's legs again from the stored results. Batch 295.

Settlement reads one provider endpoint, the live event, and Batch 278 settles on its score
after 90 minutes. Since Batch 273 the app has also stored the same provider's past
results, for every club's last five, and nothing compared the two: a wrong score settled
the leg, the week went final at Monday 00:00, and only a member who knew the real score
would notice (SX289-02, December 2026 review). The review's own comparison found 260 of
260 legs agreeing, so this is a guard, not a fix.

After the 06:30 football read, every Group and Fantasy leg settled won or lost on a match
that kicked off in the last seven days is settled again from the stored result. The match
is found by the name-and-date rule the coupon's scorelines use
(:func:`~src.services.match_link.matches_for`) and scored by the functions settlement
uses. Where any leg disagrees the site admins are pushed once per fixture, to check the
score in Admin → Results. Agreement says nothing.

Some legs it cannot check, and it counts them rather than guess:

* a match that does not resolve to exactly one stored result;
* a tie whose stored status says it went to extra time (``AET``) or penalties (``Pen``).
  Its stored goals include extra time, and both markets settle on the 90 minutes, which the
  stored match does not keep.

It makes no provider request: it reads only the database, and writes only its alert claims.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import cast

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.models.fixture import Fixture
from src.models.league import League
from src.models.pick import PickMarket, PickOutcome
from src.models.two_game import FantasyPick, GroupPick, TwoGameRollout
from src.services.match_link import matches_for
from src.services.odds_provider import EventSettlement, Market, outcomes_from_score
from src.services.result_holds import tell_admins_once
from src.services.scoring import resolve_pick, resolve_status

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

#: How long ago a leg's match may have kicked off and still be checked: the week just played,
#: whichever morning the job runs.
WINDOW = timedelta(days=7)
#: Stored statuses whose goals include extra time (``OAPastScore.status``).
AFTER_EXTRA_TIME = frozenset({"AET", "Pen"})
#: ``notification_sends.kind`` for a fixture whose settled legs disagree with its stored result.
RESULT_DISAGREES = "result_disagrees"


@dataclass
class CrossCheck:
    """What one morning's check saw, counted by fixture unless it says legs."""

    #: Legs settled again from a stored result.
    legs: int = 0
    #: Fixtures whose legs all agree.
    agree: int = 0
    #: Fixtures with at least one leg that disagrees.
    disagree: int = 0
    #: Fixtures with no single stored result to check against.
    unmatched: int = 0
    #: Fixtures skipped because the stored score includes extra time.
    extra_time: int = 0
    #: Fixtures the admins were pushed about by this run.
    told: int = 0


def _settled_again(leg: GroupPick | FantasyPick, settlement: EventSettlement) -> str | None:
    market, outcome = PickMarket(leg.market), PickOutcome(leg.outcome)
    if isinstance(leg, GroupPick):
        verdict = resolve_status(market, outcome, settlement)
        return verdict.value if verdict is not None else None
    priced = resolve_pick(market, outcome, leg.frozen_odds, settlement)
    return priced.status.value if priced is not None else None


async def _settled_legs(
    db: AsyncSession, now: datetime
) -> dict[uuid.UUID, tuple[Fixture, list[GroupPick | FantasyPick]]]:
    """Every won or lost leg on a match from the last :data:`WINDOW`, by fixture."""
    by_fixture: dict[uuid.UUID, tuple[Fixture, list[GroupPick | FantasyPick]]] = {}
    legs: dict[uuid.UUID, list[GroupPick | FantasyPick]] = defaultdict(list)
    for model in (GroupPick, FantasyPick):
        rows = await db.execute(
            select(model, Fixture)
            .join(Fixture, Fixture.id == model.fixture_id)
            .join(League, League.id == model.league_id)
            .join(TwoGameRollout, TwoGameRollout.league_id == model.league_id)
            .where(
                model.status.in_(("won", "lost")),
                Fixture.kickoff_utc >= now - WINDOW,
                Fixture.kickoff_utc <= now,
                League.deleted_at.is_(None),
                TwoGameRollout.enabled.is_(True),
            )
            .order_by(Fixture.kickoff_utc, Fixture.id, model.id)
        )
        for leg, fixture in rows.tuples():
            # The row's first entity is the model this query selected.
            legs[fixture.id].append(cast(GroupPick | FantasyPick, leg))
            by_fixture.setdefault(fixture.id, (fixture, legs[fixture.id]))
    return by_fixture


async def cross_check_results(
    sessions: async_sessionmaker[AsyncSession], now: datetime
) -> CrossCheck:
    """Settle last week's legs again from the stored results; push the admins on any
    disagreement, once per fixture."""
    report = CrossCheck()
    async with sessions() as db, db.begin():
        by_fixture = await _settled_legs(db, now)
        if not by_fixture:
            return report
        stored = await matches_for(db, [fixture for fixture, _ in by_fixture.values()])
        for fixture_id, (fixture, legs) in by_fixture.items():
            match = stored.get(fixture_id)
            if match is None or match.home_goals is None or match.away_goals is None:
                report.unmatched += 1
                continue
            if match.status in AFTER_EXTRA_TIME:
                report.extra_time += 1
                continue
            home_goals, away_goals = match.home_goals, match.away_goals
            settlement = EventSettlement(
                provider_event_id=fixture.provider_event_id,
                status=match.status or "stored",
                settled=True,
                settled_markets=[Market.MATCH_ODDS, Market.BOTH_TEAMS_TO_SCORE],
                outcomes=outcomes_from_score(home_goals, away_goals),
            )
            wrong = 0
            for leg in legs:
                again = _settled_again(leg, settlement)
                if again is None:
                    continue
                report.legs += 1
                wrong += int(again != leg.status)
            if not wrong:
                report.agree += 1
                continue
            report.disagree += 1
            score = f"{home_goals}-{away_goals}"
            log.warning(
                "settled legs disagree with the stored result",
                fixture_id=str(fixture_id),
                legs=wrong,
                stored=score,
            )
            noun = "pick disagrees" if wrong == 1 else "picks disagree"
            # Awaited here, so the body reads this fixture's values, not a later loop's.
            told = await tell_admins_once(
                db,
                kind=RESULT_DISAGREES,
                fixture=fixture,
                now=now,
                title="A result may be wrong",
                body=lambda kickoff: (
                    f"{fixture.home} v {fixture.away}, which kicked off {kickoff}: {wrong} "
                    f"settled {noun} with the stored result, {score}. Check the score in "
                    "Admin → Results."
                ),
            )
            report.told += int(told)
    log.info("results cross-checked", **asdict(report))
    return report
