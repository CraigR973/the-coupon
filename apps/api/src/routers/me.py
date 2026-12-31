"""Endpoints scoped to the authenticated user (``/api/v1/me``).

Everything else in the API is read through one league: a slate, a coupon, a table and
a member's record all take a slug. That is right for the things a league owns, and
wrong for the two screens that are about the *member* — home, and their own profile —
because a member in three leagues has three of everything and no single slug is the
answer.

``GET /me/cross-league-summary`` is the read those screens share. It costs the same
number of queries whether the caller is in one league or six — none of them per league.
:func:`cross_league_summary` counts them, so the figure lives in one place.
"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth import CurrentUser, verify_pin
from src.database import get_db
from src.models.fixture import Fixture
from src.models.gameweek import Gameweek, GameweekStatus
from src.models.league import League
from src.models.league_membership import LeagueMembership
from src.models.pick import Pick, PickStatus
from src.models.profile import UserRole
from src.rate_limit import limiter, per_user_key
from src.schemas import UtcDatetime
from src.services.account_erasure import SoleAdminError, erase_account, export_account
from src.services.avatar_storage import AvatarStorage, avatar_storage
from src.services.coupon import accumulator
from src.services.credentials import recent_pin_events
from src.services.football_provider import season_for
from src.services.gameweek import PICKABLE_STATES, current_round_order
from src.services.notification_triggers import settle_completion_after_roster_change
from src.services.rename_notice import (
    NOTICE_TITLE,
    acknowledge_in_app_notice,
    pending_in_app_notice,
)
from src.services.scoring import LONGSHOT_ODDS, FormRound, resolve_season, standings_by_league
from src.services.season_calendar import SeasonLabels
from src.services.two_game_storage import leagues_not_started

router = APIRouter(prefix="/api/v1/me", tags=["me"])

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

Db = Annotated[AsyncSession, Depends(get_db)]


class ProfileOut(BaseModel):
    id: str
    display_name: str
    role: str
    timezone: str
    odds_format: str


@router.get("/profile", response_model=ProfileOut)
async def get_profile(user: CurrentUser) -> ProfileOut:
    """Return the authenticated user's basic profile."""
    return ProfileOut(
        id=str(user.id),
        display_name=user.display_name,
        role=user.role.value,
        timezone=user.timezone,
        odds_format=user.odds_format.value,
    )


class MyPick(BaseModel):
    """The caller's own selection in a league's latest round."""

    fixture_id: str
    home: str
    away: str
    market: str
    outcome: str
    runner_name: str
    odds: float
    status: str
    #: What this pick scored, once the round settled. ``None`` while it is still running,
    #: and on a lost or void pick, which is the difference between nothing and zero.
    #: Batch 79; optional with a default because the web app deploys ahead of the API.
    points_awarded: int | None = None


class CurrentRound(BaseModel):
    """A league's latest round as it concerns the caller — the home card's body.

    ``my_pick`` is ``None`` when they have not claimed a selection yet, which is the
    state the card exists to shout about while the round is still open.
    """

    gameweek_id: str
    starts_on: date
    #: What members call this round — "Gameweek 12". ``None`` on a round discovered
    #: before Batch 41, exactly as on :class:`LastResult`.
    #:
    #: Batch 117, from the owner's live use, and the whole reason that batch has an API
    #: half. Home printed ``Last result · Gameweek 4`` above a live card that named no
    #: round at all — the one thing on the screen a member might still act on, and the
    #: only one they could not identify. ``LastResult`` carried ``number`` and this did
    #: not, so the frontend could not fix it alone: ``roundName`` had nothing to call.
    number: int | None
    season_week: str | None = None
    status: str
    locks_at_utc: UtcDatetime
    # When picks open, or ``null`` when the league announces no opening (Batch 27). The
    # card counts down to whichever of the two instants is next.
    picks_open_at_utc: UtcDatetime | None
    # The whole league's acca for the round, so the card can say what is riding on it.
    leg_count: int
    combined_odds: float
    my_pick: MyPick | None
    #: How many of ``leg_count`` were voided and so left out of ``combined_odds`` (Batch
    #: 186), so the card's fold counts the legs its price is a product of, as the coupon's
    #: does. Optional with a default: the web app deploys ahead of the API.
    void_leg_count: int = 0


class LastResult(BaseModel):
    """The most recently settled round of a league, as it concerns the caller.

    **This is deliberately not read off ``current_round``.** A settled round only stays
    current while nothing else outranks it, and :func:`~src.services.gameweek.current_round_order`
    ranks a round accepting picks above one already started — which, for a league that
    announces no opening, is next week's round from the moment discovery writes it. On
    those leagues home would move on the same day and the member would never see how their
    week went; on a league that *does* announce an opening the identical code works, so the
    feature would appear or not appear according to a settings toggle nobody would connect
    to it. It gets its own query.
    """

    gameweek_id: str
    starts_on: date
    #: What members call the round. ``None`` on a round discovered before Batch 41.
    number: int | None
    season_week: str | None = None
    leg_count: int
    #: How many of those legs landed. ``all_won`` alone cannot tell five of six from none.
    picks_won: int
    combined_odds: float
    #: How many of ``leg_count`` were voided and so left out of ``combined_odds``, as on
    #: the coupon (Batch 186). Optional with a default: the web app deploys ahead.
    void_leg_count: int = 0
    all_won: bool | None
    my_pick: MyPick | None
    #: Places gained over this round — positive up, negative down, ``None`` when the
    #: caller had no row in the table before it. Differenced against the same ranking
    #: rule that produced ``rank``, with this one round excluded; see
    #: :func:`~src.services.scoring.standings_by_league`.
    #:
    #: Also ``None`` when the round being reported is not in the season the table covers
    #: (Batch 96). The last result a league played can be June's while the table is
    #: already August's, and "you moved up two" over a round the table does not count is
    #: not a smaller number — it is a statement about nothing.
    rank_movement: int | None = None


class PerLeagueSummary(BaseModel):
    """One league the caller belongs to, and their record in it."""

    slug: str
    name: str
    member_count: int
    # From the league's own season table, so this can never disagree with the
    # leaderboard. `None` only if the table somehow has no row for a current member.
    rank: int | None
    total_points: int
    picks_played: int
    picks_won: int
    # Batch 70. Optional with defaults for the window where this app is deployed and the
    # API is not; see `Standing` for why the two denominators differ.
    picks_priced: int = 0
    cumulative_odds: float = 0.0
    average_odds: float | None = None
    points_per_pick: float | None = None
    best_return: int | None = None
    longshot_picks: int = 0
    favourite_picks: int = 0
    #: The last five settled rounds, most recent first (Batch 81). Read straight off the
    #: league's own season table, so home and the leaderboard can never draw different
    #: runs for the same member.
    recent_form: list[FormRound] = []
    # `None` when the league has no rounds yet.
    current_round: CurrentRound | None
    # Batch 79, both optional with defaults for the deploy gap.
    #: The week just gone, whether or not it is still the current round.
    last_result: LastResult | None = None
    #: When this league next starts accepting picks, if that instant is still ahead.
    #: `None` when no future round announces an opening — including the ordinary case of
    #: a league that announces none at all, whose next round is claimable on discovery.
    next_opens_at_utc: UtcDatetime | None = None
    #: Created with two games and waiting for its first week to be set (Batch 308).
    not_started: bool = False


class CrossLeagueSummary(BaseModel):
    """The caller's season across every league they play.

    Points and win rate aggregate honestly: every league scores ``round(odds × 10)``
    off the same scale, so a total across three of them is a real number. Rank does
    not aggregate at all. Batch 157 removed the ``avg_rank`` / ``avg_rank_leagues``
    pair the endpoint was ported with: a mean of ranks taken in leagues of different
    sizes is not a figure anybody can act on — third of fifteen and third of three
    are not the same achievement — and the contract said as much while the code
    returned one anyway. The ranks that do mean something are per-league, and live
    on ``PerLeagueSummary``.
    """

    total_points: int
    picks_played: int
    picks_won: int
    win_rate_pct: int | None
    # Batch 70, summed across leagues rather than averaged: every league prices in the
    # same decimal odds, so a cumulative total across three of them is a real number,
    # and the average is that total over the picks that actually ran — not the mean of
    # three per-league means, which would weight a one-pick league like a full season.
    picks_priced: int = 0
    cumulative_odds: float = 0.0
    average_odds: float | None = None
    points_per_pick: float | None = None
    best_return: int | None = None
    longshot_picks: int = 0
    favourite_picks: int = 0
    longshot_odds: float = 3.0
    leagues_count: int
    per_league: list[PerLeagueSummary]


@router.get("/cross-league-summary", response_model=CrossLeagueSummary)
@limiter.limit("120/minute", key_func=per_user_key)
async def cross_league_summary(
    request: Request,
    user: CurrentUser,
    db: Db,
) -> CrossLeagueSummary:
    """The caller's record across all their leagues, plus this week and last in each.

    **Eleven queries, none of them per league**, plus one more when a rank can have
    moved. Adding a sixth league adds rows, not round trips. In order: the caller's
    memberships; member counts; every league's season table at once, which is two —
    the aggregate and the recent-form window; each league's latest round and the picks
    on it; the round labels, which is two and is shared with the read below; each
    league's most recently *settled* round and the picks on that; the next announced
    opening. The twelfth runs only when a settled round falls inside the season the
    table covers: the season table again with those rounds left out, which is where
    rank movement comes from, and without the form window it does not need.

    The count was nine when it was written and drifted to thirteen unremarked. Batch
    144 took two of those back by resolving the labels once for the request rather than
    once per call site, and the figures above are measured rather than counted by eye —
    see ``tests/test_cross_league_summary_cost.py``, which pins the label reads at one
    each however many leagues and rounds are in front of them.
    """
    membership_rows = (
        await db.execute(
            select(League.id, League.slug, League.name)
            .join(LeagueMembership, LeagueMembership.league_id == League.id)
            .where(
                LeagueMembership.player_id == user.id,
                LeagueMembership.deleted_at.is_(None),
                League.deleted_at.is_(None),
            )
            .order_by(League.name)
        )
    ).all()

    if not membership_rows:
        return CrossLeagueSummary(
            total_points=0,
            picks_played=0,
            picks_won=0,
            win_rate_pct=None,
            leagues_count=0,
            per_league=[],
        )

    league_ids = [row.id for row in membership_rows]

    count_rows = (
        await db.execute(
            select(LeagueMembership.league_id, func.count().label("member_count"))
            .where(
                LeagueMembership.league_id.in_(league_ids),
                LeagueMembership.deleted_at.is_(None),
            )
            .group_by(LeagueMembership.league_id)
        )
    ).all()
    member_counts: dict[uuid.UUID, int] = {row.league_id: row.member_count for row in count_rows}

    # wc_2026_predictor reads rank from a stored LeaderboardSnapshot; this codebase has
    # no such table, so rank is computed the same way the leaderboard computes it.
    tables = await standings_by_league(db, league_ids)
    mine = {
        league_id: next((s for s in table if s.player_id == str(user.id)), None)
        for league_id, table in tables.items()
    }

    # One resolver for the whole request (Batch 144). Both helpers label rounds, and
    # the deployment-wide date read behind a label is the same read for both.
    labels = SeasonLabels()
    rounds = await _latest_rounds(db, league_ids, user.id, labels)
    results = await _last_results(db, league_ids, user.id, labels)
    openings = await _next_openings(db, league_ids)
    waiting = await leagues_not_started(db, league_ids)

    # Movement is the table as it stood *before* the round being reported, differenced
    # against the table now. Both come from `standings_by_league`, so the number attached
    # to a rank can never have been produced by different arithmetic to the rank itself.
    # Only rounds inside the season the table covers can move a rank in it. Excluding one
    # from a season it was never joined into would rewind nothing and report a confident
    # zero, which is worse than the `None` the boundary check below leaves in its place.
    this_season = resolve_season(None)
    settled_ids = [
        uuid.UUID(result.gameweek_id)
        for result in results.values()
        if season_for(result.starts_on) == this_season
    ]
    # `with_form=False` is the one place it belongs (Batch 81): this table exists to be
    # subtracted from the one above, never to be drawn, so a run of recent results on it
    # would be a query paid for and thrown away.
    before = (
        await standings_by_league(db, league_ids, settled_ids, with_form=False)
        if settled_ids
        else {}
    )

    per_league: list[PerLeagueSummary] = []
    for row in membership_rows:
        member_count = member_counts.get(row.id, 0)
        standing = mine.get(row.id)
        result = results.get(row.id)
        if (
            result is not None
            and standing is not None
            and season_for(result.starts_on) == this_season
        ):
            was = next((s for s in before.get(row.id, []) if s.player_id == str(user.id)), None)
            # Positive is upward, so a rank that fell from 5 to 3 reads as +2.
            result.rank_movement = was.rank - standing.rank if was is not None else None
        per_league.append(
            PerLeagueSummary(
                slug=row.slug,
                name=row.name,
                member_count=member_count,
                rank=standing.rank if standing else None,
                total_points=standing.total_points if standing else 0,
                picks_played=standing.picks_played if standing else 0,
                picks_won=standing.picks_won if standing else 0,
                picks_priced=standing.picks_priced if standing else 0,
                cumulative_odds=standing.cumulative_odds if standing else 0.0,
                average_odds=standing.average_odds if standing else None,
                points_per_pick=standing.points_per_pick if standing else None,
                best_return=standing.best_return if standing else None,
                longshot_picks=standing.longshot_picks if standing else 0,
                favourite_picks=standing.favourite_picks if standing else 0,
                recent_form=standing.recent_form if standing else [],
                current_round=rounds.get(row.id),
                last_result=result,
                next_opens_at_utc=openings.get(row.id),
                not_started=row.id in waiting,
            )
        )

    picks_played = sum(entry.picks_played for entry in per_league)
    picks_won = sum(entry.picks_won for entry in per_league)
    total_points = sum(entry.total_points for entry in per_league)
    picks_priced = sum(entry.picks_priced for entry in per_league)
    cumulative_odds = sum(entry.cumulative_odds for entry in per_league)
    returns = [entry.best_return for entry in per_league if entry.best_return is not None]

    return CrossLeagueSummary(
        total_points=total_points,
        picks_played=picks_played,
        picks_won=picks_won,
        # Over `picks_priced`, matching `Standing.win_rate_pct` (Batch 131). Summing the
        # leagues' own percentages would weight a one-pick league like a twenty-pick one,
        # so this recomputes from the totals — and it has to use the same denominator the
        # per-league figure does or the profile and the summary disagree.
        win_rate_pct=round(100 * picks_won / picks_priced) if picks_priced else None,
        picks_priced=picks_priced,
        cumulative_odds=round(cumulative_odds, 2),
        average_odds=round(cumulative_odds / picks_priced, 2) if picks_priced else None,
        points_per_pick=round(total_points / picks_played, 2) if picks_played else None,
        best_return=max(returns) if returns else None,
        longshot_picks=sum(entry.longshot_picks for entry in per_league),
        favourite_picks=sum(entry.favourite_picks for entry in per_league),
        longshot_odds=float(LONGSHOT_ODDS),
        leagues_count=len(membership_rows),
        per_league=per_league,
    )


async def _latest_rounds(
    db: AsyncSession, league_ids: list[uuid.UUID], player_id: uuid.UUID, labels: SeasonLabels
) -> dict[uuid.UUID, CurrentRound]:
    """Each league's current round with its coupon and the caller's leg, keyed by league.

    Two queries for the whole set. The first picks one row per league with a window
    function, ordered by :func:`src.services.gameweek.current_round_order` — the same
    rule :func:`~src.services.gameweek.latest_gameweek` applies one league at a time, so
    the home card and the pick screen always agree about which round is current. They
    are one rule spelled twice and must move together; home is where a disagreement
    shows, because it renders every league's card side by side. The second query pulls
    every pick on those rounds, because the coupon's leg count and combined price need
    all of them and the caller's own leg is one of the rows already in hand.
    """
    newest = (
        select(
            Gameweek.id,
            Gameweek.league_id,
            Gameweek.starts_on,
            Gameweek.number,
            Gameweek.status,
            Gameweek.locks_at_utc,
            Gameweek.picks_open_at_utc,
            func.row_number()
            .over(
                partition_by=Gameweek.league_id,
                order_by=current_round_order(),
            )
            .label("rn"),
        )
        .where(Gameweek.format == "legacy", Gameweek.league_id.in_(league_ids))
        .subquery()
    )
    gameweek_rows = (await db.execute(select(newest).where(newest.c.rn == 1))).all()
    if not gameweek_rows:
        return {}

    # A round belongs to one league since Batch 14, so scoping the picks by round
    # already scopes them by league. Pairing the two anyway keeps a leg here the
    # same set `build_coupon` calls a leg, which filters on both.
    league_of = {row.id: row.league_id for row in gameweek_rows}
    pick_rows = (
        await db.execute(
            select(Pick, Fixture)
            .join(Fixture, Fixture.id == Pick.fixture_id)
            .where(Pick.gameweek_id.in_(league_of))
        )
    ).all()

    legs: dict[uuid.UUID, list[tuple[Decimal, PickStatus]]] = {}
    my_picks: dict[uuid.UUID, MyPick] = {}
    for pick, fixture in pick_rows:
        if pick.league_id != league_of[pick.gameweek_id]:
            continue
        legs.setdefault(pick.gameweek_id, []).append((pick.odds_at_pick, pick.status))
        if pick.player_id == player_id:
            my_picks[pick.gameweek_id] = MyPick(
                fixture_id=str(fixture.id),
                home=fixture.home,
                away=fixture.away,
                market=pick.market.value,
                outcome=pick.outcome.value,
                runner_name=pick.runner_name,
                odds=float(pick.odds_at_pick),
                status=pick.status.value,
            )

    season_weeks = await labels.of(db, gameweek_rows)
    prices = {row.id: accumulator(legs.get(row.id, [])) for row in gameweek_rows}
    return {
        row.league_id: CurrentRound(
            gameweek_id=str(row.id),
            starts_on=row.starts_on,
            number=row.number,
            season_week=season_weeks.get(row.id),
            status=row.status.value,
            locks_at_utc=row.locks_at_utc,
            picks_open_at_utc=row.picks_open_at_utc,
            leg_count=len(legs.get(row.id, [])),
            combined_odds=float(prices[row.id].combined_odds),
            void_leg_count=prices[row.id].void_leg_count,
            my_pick=my_picks.get(row.id),
        )
        for row in gameweek_rows
    }


async def _last_results(
    db: AsyncSession, league_ids: list[uuid.UUID], player_id: uuid.UUID, labels: SeasonLabels
) -> dict[uuid.UUID, LastResult]:
    """Each league's most recently settled round, keyed by league.

    Two queries for the whole set, the same shape as :func:`_latest_rounds`: one row per
    league by window function, then every pick on those rounds. It is a *separate* read
    from the current round on purpose — see :class:`LastResult` for why reading it off
    ``current_round`` shows the member their week on some leagues and not others.

    Ordered by ``starts_on`` alone rather than by
    :func:`~src.services.gameweek.current_round_order`: among rounds that have settled,
    the most recent one is simply the latest, and none of that function's four tiers
    discriminates within a set where every row is terminal.
    """
    newest = (
        select(
            Gameweek.id,
            Gameweek.league_id,
            Gameweek.starts_on,
            Gameweek.number,
            func.row_number()
            .over(partition_by=Gameweek.league_id, order_by=Gameweek.starts_on.desc())
            .label("rn"),
        )
        .where(
            Gameweek.league_id.in_(league_ids),
            Gameweek.format == "legacy",
            Gameweek.status == GameweekStatus.settled,
        )
        .subquery()
    )
    gameweek_rows = (await db.execute(select(newest).where(newest.c.rn == 1))).all()
    if not gameweek_rows:
        return {}

    # A round belongs to one league since Batch 14, so scoping by round already scopes by
    # league. Pairing them anyway keeps a leg here the same set `build_coupon` calls a leg.
    league_of = {row.id: row.league_id for row in gameweek_rows}
    pick_rows = (
        await db.execute(
            select(Pick, Fixture)
            .join(Fixture, Fixture.id == Pick.fixture_id)
            .where(Pick.gameweek_id.in_(league_of))
        )
    ).all()

    legs: dict[uuid.UUID, list[tuple[Decimal, PickStatus]]] = {}
    statuses: dict[uuid.UUID, list[PickStatus]] = {}
    my_picks: dict[uuid.UUID, MyPick] = {}
    for pick, fixture in pick_rows:
        if pick.league_id != league_of[pick.gameweek_id]:
            continue
        legs.setdefault(pick.gameweek_id, []).append((pick.odds_at_pick, pick.status))
        statuses.setdefault(pick.gameweek_id, []).append(pick.status)
        if pick.player_id == player_id:
            my_picks[pick.gameweek_id] = MyPick(
                fixture_id=str(fixture.id),
                home=fixture.home,
                away=fixture.away,
                market=pick.market.value,
                outcome=pick.outcome.value,
                runner_name=pick.runner_name,
                odds=float(pick.odds_at_pick),
                status=pick.status.value,
                points_awarded=pick.points_awarded,
            )

    season_weeks = await labels.of(db, gameweek_rows)
    prices = {row.id: accumulator(legs.get(row.id, [])) for row in gameweek_rows}
    return {
        row.league_id: LastResult(
            gameweek_id=str(row.id),
            starts_on=row.starts_on,
            number=row.number,
            season_week=season_weeks.get(row.id),
            leg_count=len(legs.get(row.id, [])),
            picks_won=sum(1 for s in statuses.get(row.id, []) if s is PickStatus.won),
            combined_odds=float(prices[row.id].combined_odds),
            void_leg_count=prices[row.id].void_leg_count,
            # Mirrors `gameweek_results`: a round nobody picked on is vacuously settled
            # and has no coupon outcome, rather than a true one over an empty set.
            all_won=(
                all(s is PickStatus.won for s in statuses[row.id]) if statuses.get(row.id) else None
            ),
            my_pick=my_picks.get(row.id),
        )
        for row in gameweek_rows
    }


async def _next_openings(
    db: AsyncSession, league_ids: list[uuid.UUID]
) -> dict[uuid.UUID, datetime]:
    """When each league next starts accepting picks, for the leagues where that is ahead.

    A league with no key here has nothing to count down to, and there are two very
    different reasons for that which the card must not conflate: either no future round
    announces an opening at all — the ordinary configuration, where a round is claimable
    from the moment discovery writes it — or the next opening has already passed, in which
    case the current round's own countdown is the one to show.
    """
    now = datetime.now(UTC).replace(tzinfo=None)
    rows = (
        await db.execute(
            select(
                Gameweek.league_id,
                func.min(Gameweek.picks_open_at_utc).label("opens_at"),
            )
            .where(
                Gameweek.league_id.in_(league_ids),
                Gameweek.format == "legacy",
                Gameweek.status.in_(PICKABLE_STATES),
                Gameweek.picks_open_at_utc.is_not(None),
                Gameweek.picks_open_at_utc > now,
            )
            .group_by(Gameweek.league_id)
        )
    ).all()
    return {row.league_id: row.opens_at for row in rows}


# ── Your data (Batch 136) ───────────────────────────────────────────────────────


@router.get("/export")
@limiter.limit("10/hour", key_func=per_user_key)
async def export_my_data(request: Request, user: CurrentUser, db: Db) -> JSONResponse:
    """Everything the product holds about the caller, as a JSON download.

    Their profile, leagues, every pick with its price and result, their notification
    settings and the devices signed in — and nothing about any other member. See
    :func:`~src.services.account_erasure.export_account` for what is left out and why.
    """
    body = await export_account(db, user)
    filename = f"the-coupon-my-data-{datetime.now(UTC):%Y-%m-%d}.json"
    return JSONResponse(
        body,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


class DeleteAccountRequest(BaseModel):
    """The caller's PIN, again: deletion cannot be undone, so a session alone is not enough."""

    #: Up to twelve digits since Batch 303, the same for every account; see ``HELD_PIN``.
    pin: str = Field(min_length=4, max_length=12)


@router.post("/delete", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("5/hour", key_func=per_user_key)
async def delete_my_account(
    request: Request,
    body: DeleteAccountRequest,
    user: CurrentUser,
    db: Db,
    storage: Annotated[AvatarStorage, Depends(avatar_storage)],
) -> None:
    """Delete the caller's account now. Their locked and settled picks stay, anonymously.

    Nothing else does — not even a pick on a round still open, which is a claim on the
    week rather than history (Batch 185).

    **403, not 401, for a wrong PIN.** The web client reads any 401 as an expired session
    and signs the member out after a refresh, which is the wrong answer to a typo on this
    screen of all screens.

    A site admin is refused: there is no undelete, and the site-admin console is the only
    way to repair anything this product does, so the last person able to use it must not
    be one click from losing it — the same rule the site-admin delete applies to itself.
    """
    if user.role == UserRole.admin:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A site admin can't delete their own account here.",
        )
    if not verify_pin(body.pin, user.pin_hash):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="That PIN isn't right.")
    # Read before the erasure, as the site-admin delete reads its member's leagues.
    league_ids = list(
        (
            await db.execute(
                select(LeagueMembership.league_id).where(
                    LeagueMembership.player_id == user.id,
                    LeagueMembership.deleted_at.is_(None),
                )
            )
        ).scalars()
    )
    player_id = user.id
    try:
        await erase_account(db, user, storage)
    except SoleAdminError as refused:
        leagues = ", ".join(refused.leagues)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"You're the only admin of {leagues}. Make another member an admin "
                "first, so the league still has someone to run it."
            ),
        ) from None
    await db.commit()
    log.info("account erased by its member", player_id=str(player_id))
    # Batch 185 (CORR-19). Batch 130 wired this into leaving, removal and the site-admin
    # delete; the self-service door added two days later never called it. A member who was
    # the last one yet to pick completes the round by going, and the league is told now —
    # not when somebody next moves a pick and is credited with completing it.
    for league_id in league_ids:
        await settle_completion_after_roster_change(db, league_id)


# ── The rename notice (Batch 148) ───────────────────────────────────────────────


class RenameNoticeOut(BaseModel):
    title: str
    body: str


class RenameNoticeState(BaseModel):
    """``notice`` is null for everyone but the members Batch 74 renamed, until they are told."""

    notice: RenameNoticeOut | None


@router.get("/rename-notice", response_model=RenameNoticeState)
async def get_rename_notice(user: CurrentUser, db: Db) -> RenameNoticeState:
    """Batch 93's notice, for a member push could not reach. See ``services/rename_notice``."""
    body = await pending_in_app_notice(db, user)
    if body is None:
        return RenameNoticeState(notice=None)
    return RenameNoticeState(notice=RenameNoticeOut(title=NOTICE_TITLE, body=body))


@router.post("/rename-notice/seen", status_code=status.HTTP_204_NO_CONTENT)
async def acknowledge_rename_notice(user: CurrentUser, db: Db) -> None:
    """The member dismissed the notice, which counts as telling them; push stops trying.

    Idempotent: a second call, or a call from any other member, changes nothing.
    """
    if await acknowledge_in_app_notice(db, user):
        await db.commit()


# ── The member's own PIN resets and sets (Batch 179) ───────────────────────────


class PinEventOut(BaseModel):
    """One step of a reset journey: ``reset`` when an admin cleared the PIN, ``set`` when one
    was chosen at ``/auth/pin/set``."""

    kind: Literal["reset", "set"]
    at: UtcDatetime


class PinEvents(BaseModel):
    events: list[PinEventOut]


@router.get("/pin-events", response_model=PinEvents)
async def get_pin_events(user: CurrentUser, db: Db) -> PinEvents:
    """The caller's resets and PIN sets from the last thirty days, newest first.

    The app shows them the next time it loads with a session, so a member who was not
    reached by push — no subscription, or quiet hours — still hears that their PIN was
    reset or chosen. Which of them a device has already shown is remembered on the device;
    see :func:`~src.services.credentials.recent_pin_events` for why not here.
    """
    now = datetime.now(UTC).replace(tzinfo=None)
    return PinEvents(
        events=[
            PinEventOut(kind="reset" if stage == "reset" else "set", at=at)
            for stage, at in await recent_pin_events(db, user.id, now)
        ]
    )
