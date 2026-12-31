"""Pick submission — the weekly land-grab.

``POST /api/v1/leagues/{slug}/picks`` submits (or, before lock, changes) the caller's one
pick for the gameweek. The endpoint snapshots the odds itself, so the frozen price is
authoritative rather than client-supplied, and it enforces both game rules:

* the claim period — after the league's announced opening (``PICKS_NOT_OPEN``) and
  before the deadline (``PICKS_LOCKED``);
* one pick per member per round (a re-pick updates in place, freeing the old selection);
* no two members holding the same claim (first-come; a taken claim → 409);
* no pick on a round the settle guard would never score (``ROUND_NOT_SCORING``, Batch 184);
* in a league that charges a fee, no pick from a member who is not paid up
  (``PAYMENT_REQUIRED``, 402, Batch 205).

How much a claim covers is the league's ``pick_scope``: one ``(fixture, market,
outcome)`` under the original ``selection`` rule, or the entire game under ``fixture``.
The refusal is ``SELECTION_TAKEN`` or ``FIXTURE_TAKEN`` accordingly.

The unique constraints on ``picks`` are the race backstop — a concurrent grab that slips
past the pre-check trips ``IntegrityError`` and is reported as a conflict.

Submitting may spend the odds provider's rate-limited quota. The member and league limits
count submissions, while the installation limit counts only pick-time cache misses that
actually go upstream. A spent allowance is refused with ``PICKS_BUSY`` (429) rather than
served a price the endpoint could not confirm.
"""

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Coroutine
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, TypeVar

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth import CurrentUser
from src.config import settings
from src.database import AsyncSessionLocal, get_db
from src.deps import LeagueMemberDep, LeagueMemberWriteDep, OddsProviderDep
from src.models.fixture import Fixture
from src.models.gameweek import Gameweek, GameweekFixture
from src.models.league import League, PickScope
from src.models.pick import Pick, PickMarket, PickOutcome
from src.models.two_game import TwoGame, TwoGameFixture
from src.rate_limit import consume_shared_limit, limiter, per_user_key
from src.services.dues import PAYMENT_REQUIRED, payment_required, record_due_on_pick
from src.services.football_week import settle_refusal
from src.services.gameweek import (
    PICKABLE_STATES,
    RoundProgress,
    pick_refusal,
    round_progress,
)
from src.services.notification_triggers import (
    DeliveredFanout,
    PreparedFanout,
    deliver_prepared_fanout,
    prepare_all_picked_fanout,
    prepare_pick_made_fanout,
    record_prepared_fanout,
)
from src.services.odds_notices import prepare_odds_unavailable_notice
from src.services.odds_provider import OddsProviderError, Selection, odds_failure
from src.services.round_completion import record_completion
from src.services.selection_text import selection_summary

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/v1/leagues", tags=["picks"])

Db = Annotated[AsyncSession, Depends(get_db)]

# Batch 191. One worker means an in-process bound is the deployment-wide bound. Four
# leaves six of the 5 + 5 pool slots for submissions, health checks and scheduler work;
# each fan-out uses a connection only for its short prepare and record phases.
_PICK_FANOUT_LIMIT = 4
_pick_fanout_slots = asyncio.Semaphore(_PICK_FANOUT_LIMIT)

# Releasing the database row lock before webpush is what frees the pool. This process lock
# preserves the completion event's single active sender across that gap. A crash can still
# retry an event whose pushes ran but whose delivered stamp did not commit — the same
# at-least-once edge the former transaction had on a partial fan-out.
_completion_fanout_locks: dict[uuid.UUID, asyncio.Lock] = {}

#: How often one member may submit or change a pick.
#:
#: This is a **provider budget**, not an abuse control, and it was set as though it were
#: the latter. Each submission freezes a price at `odds_cache_pick_ttl_seconds` (60s), so
#: re-picking the *same* fixture inside a minute is free but moving between fixtures costs
#: one upstream request each time — and deciding between fixtures is exactly what the hour
#: before lock is for.
#:
#: At the previous `60/hour` a single member could spend sixty requests against a plan
#: that, once `test_request_budget.py`'s peak browsing hour and the ad-hoc round allowance
#: are subtracted, has about twelve to spare. One member could exhaust the whole
#: allowance and the failure is silent: everyone else's prices stop refreshing.
#:
#: Ten is what one member can spend without being able to do that alone, and it is far
#: more than the journey needs — a member takes one pick and changes their mind a handful
#: of times. `test_request_budget.py` asserts it against the measured spare rather than
#: against this comment.
#:
#: What it cannot do on its own is bound the *total*, because a per-actor limit never
#: does: fifteen members at ten each is over the plan, and at `max_members`'s real
#: ceiling of fifty it is `500/hour` against a hundred. `PICK_SUBMIT_SHARED_LIMIT` below
#: is the other half — this one keeps a single member from taking the league's whole
#: share, that one keeps the league inside the provider's.
PICK_SUBMIT_LIMIT = "10/hour"

#: How much of the provider's hour and day one league's pick submissions may spend.
#:
#: The aggregate bound the per-member limit above cannot provide (Batch 89, closing
#: OPS-10 / CORR-03). Denominated in **submissions, not upstream requests**: freezing a
#: price costs at most one provider request — one event is one request — so bounding
#: submissions bounds the spend without having to know, at the moment of charging,
#: whether this particular fetch will be served from the 60-second cache. That direction
#: is the safe one; it can over-count a re-pick of the same fixture inside a minute, never
#: under-count what actually goes upstream.
#:
#: `50/hour` is what the hour leaves once the measured peak browsing hour is subtracted
#: (`test_request_budget.py`: 28 requests, and it does not grow with membership because
#: the slate cache collapses every reader into one sweep). It is also the number that
#: makes the finding's worst case survivable: a full fifty-member league gets one pick
#: each per hour instead of the `500/hour` the unbounded path allowed.
#:
#: `100/day` because an hourly cap alone permits twenty-four times its own number a day,
#: and the day is the tighter plan — the same lesson `PROVIDER_SLATE_FETCH_LIMIT` learned.
#: Two hours of full-tilt picking is more rounds than a league locks in a day.
#:
#: **Keyed per league**, which bounds a league and not the installation. Batch 161 closed
#: the residual that left open: five leagues picking flat out is `250/hour` against a
#: hundred and twenty leagues is `1,000/hour`, and it is real spend rather than a ceiling
#: because the refusal path deliberately exempts the pick path. The answer is not a
#: tighter per-league bucket — that would refuse members of a league spending nothing —
#: but a second bucket beneath this one, keyed on the deployment. See
#: `PICK_SUBMIT_INSTALLATION_LIMIT`.
PICK_SUBMIT_SHARED_LIMIT = "50/hour;100/day"

#: The bucket every pick submission in one league is charged to, whichever member asked.
PICK_SUBMIT_SHARED_SCOPE = "pick-submit-provider-budget"

#: How much of the provider's hour and day **the whole deployment's** pick path may spend,
#: charged only when the price cache is about to go upstream (Batch 190).
#:
#: `50/hour` remains the measured peak-hour spare. `211/day` is the 500-request plan less
#: the measured 289-request one-window Saturday. Unlike the per-league submission bucket,
#: this one measures provider work: a changed mind served by the 60-second cache is free.
#:
#: Admission happens under the cache's refill lock immediately before the provider call.
#: That order is what makes a simultaneous cold burst exact rather than retrospective.
PICK_SUBMIT_INSTALLATION_LIMIT = "50/hour;211/day"

#: The bucket every real pick-time upstream request in the deployment is charged to.
PICK_SUBMIT_INSTALLATION_SCOPE = "pick-submit-installation-budget"

#: One bucket for the whole deployment, so the key is a constant rather than an identity.
PICK_SUBMIT_INSTALLATION_KEY = "installation"

#: What a member is told when the league's share of the provider budget is gone.
#:
#: A refusal, deliberately — not a queue and not a cached price. `_snapshot_selection`
#: says why a pick can never freeze a price it could not confirm: the frozen number is
#: what a winner is scored on, so a stale one is not a degraded pick but a wrong score.
#: And in a first-come land-grab the member has to be left in no doubt their claim did
#: not land, which a silent queue would not do (owner decision, 2026-08-27).
PICKS_BUSY = "PICKS_BUSY"

#: What a member is told when the price moved between the card and their tap (Batch 114).
#:
#: Sent as ``PRICE_MOVED:<current price>`` — the code alone is not an answer, because the
#: member's decision is *whether to take the new number*, and they cannot make it without
#: seeing it. A refusal rather than a silent freeze: the price is what a winner is scored
#: on, and scoring somebody on a number they never saw is the thing this exists to stop.
PRICE_MOVED = "PRICE_MOVED"

#: What a member is told when the round they are picking on can never score (Batch 184).
#:
#: A window edit can leave two rounds in one football week, and the settle guard scores
#: only one of them (Batch 121). Picking on the other used to succeed and then wait,
#: pending, for a settlement that would never come; now it is refused at the door.
ROUND_NOT_SCORING = "ROUND_NOT_SCORING"


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


# ── Schemas ─────────────────────────────────────────────────────────────────────


class SubmitPickRequest(BaseModel):
    fixture_id: str
    market: PickMarket
    outcome: PickOutcome
    #: The price the member was looking at when they tapped, as the card rendered it.
    #:
    #: Batch 114. The card shows a price up to thirty minutes old and this path freezes a
    #: sixty-second one, so what a member taps has never been quite what they are scored
    #: on. Sending it back makes the difference *visible*: a price that has moved is
    #: refused with `PRICE_MOVED` and the new number, and the member takes it or leaves it.
    #:
    #: Optional because the web app deploys from `main` while the API waits for
    #: `/ship-prod`, so both halves have to work alone. `None` means "no displayed price
    #: to honour" and skips the check, which is exactly the behaviour that shipped before.
    odds: Decimal | None = None


class PickResponse(BaseModel):
    id: str
    league_id: str
    gameweek_id: str
    fixture_id: str
    home: str
    away: str
    competition: str
    market: str
    outcome: str
    runner_name: str
    odds: float
    status: str
    points_awarded: int | None


class SubmitPickResponse(PickResponse):
    """A submitted pick, and how full the league's coupon is now. Batch 107.

    Only the submit path returns these three. ``GET .../pick`` answers "what did I pick",
    which is a question about one member and needs no count; adding them there would put
    an aggregate over the whole league on a read that runs on every screen that shows a
    member their own selection.

    The point of returning them at all is that the client can draw the completion state on
    the same paint as the pick, instead of firing a refetch it would have to race against
    the write it just made. The member who fills the coupon is the one person for whom
    something has changed, and they are the one person the push cannot be relied on to
    reach in time — they are holding the phone.

    They are the same numbers the league's push quotes, read once (see ``submit_pick``),
    so the screen and the tray cannot disagree.
    """

    #: Active members of the league holding a pick for this round, this one included.
    picked_count: int
    #: Active members of the league, whatever they have done with their notifications.
    member_count: int
    #: Whether this round's coupon is now full. Not simply ``picked == member``: an empty
    #: league is not a complete one (see ``RoundProgress``).
    all_picked: bool


def _to_response(pick: Pick, fixture: Fixture) -> PickResponse:
    return PickResponse(
        id=str(pick.id),
        league_id=str(pick.league_id),
        gameweek_id=str(pick.gameweek_id),
        fixture_id=str(fixture.id),
        home=fixture.home,
        away=fixture.away,
        competition=fixture.competition,
        market=pick.market.value,
        outcome=pick.outcome.value,
        runner_name=pick.runner_name,
        odds=float(pick.odds_at_pick),
        status=pick.status.value,
        points_awarded=pick.points_awarded,
    )


# ── Submit / change a pick ────────────────────────────────────────────────────


@router.post(
    "/{slug}/picks", response_model=SubmitPickResponse, status_code=status.HTTP_201_CREATED
)
@limiter.limit(PICK_SUBMIT_LIMIT, key_func=per_user_key)
async def submit_pick(
    request: Request,
    slug: str,
    body: SubmitPickRequest,
    player: CurrentUser,
    # Batch 125. The *write* variant: a site admin who never joined this league can
    # read it for oversight, but claiming a selection consumes one from the league's
    # pool — taking it from a genuine member, off every member list and standing, and
    # with no membership to leave in order to undo it.
    league: LeagueMemberWriteDep,
    provider: OddsProviderDep,
    db: Db,
    # Batch 162. Starlette runs these after the response has been sent, which is the
    # whole point: the member is told their pick landed and the league is told afterwards.
    background: BackgroundTasks,
) -> SubmitPickResponse:
    fixture = await _resolve_fixture(body.fixture_id, db)
    gameweek = await _round_playing(db, league, fixture)
    # Both ends of the claim period: ``PICKS_NOT_OPEN`` before the league's announced
    # opening (Batch 27), ``PICKS_LOCKED`` after the deadline.
    refusal = pick_refusal(gameweek, _now())
    if refusal is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=refusal)

    # Batch 184 (CORR-20). A round the settle guard refuses can never score, so a pick on
    # it is a pick that would sit pending for ever. Asked after the clock, because a round
    # that is over is over whatever else is true of it, and before anything is charged.
    if await settle_refusal(db, gameweek) is not None:
        log.info(
            "pick refused: the round cannot score",
            league_id=str(league.id),
            gameweek_id=str(gameweek.id),
            player_id=str(player.id),
        )
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=ROUND_NOT_SCORING)

    # The league may offer only a subset of the two markets. A market it does not offer
    # is refused here as well as hidden from the slate, so the rule holds even if a
    # client posts a fixture id and market straight past the pick screen.
    if body.market not in league.offered_markets:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="MARKET_NOT_OFFERED"
        )

    # Batch 205 (ADR 0009). A league that charges a fee takes a pick only from a member who
    # is paid up — anything outstanding from earlier rounds, and this one — so a missed
    # week rolls over. Here, after the free checks and before the budget charge, so a
    # refused pick spends no provider request. 402 with its own code, never 401: a 401
    # signs the member out. A league without a fee is refused nothing and asked nothing.
    if await payment_required(db, league, gameweek, player.id):
        log.info(
            "pick refused: payment required",
            league_id=str(league.id),
            gameweek_id=str(gameweek.id),
            player_id=str(player.id),
        )
        raise HTTPException(status_code=status.HTTP_402_PAYMENT_REQUIRED, detail=PAYMENT_REQUIRED)

    # Charged here and not earlier: everything above is free, and a submission refused
    # for being locked or for a market the league does not offer has spent nothing, so
    # charging it would price the budget against members who never reached the provider.
    # Everything below *has* spent it — the claim pre-check and the commit come after the
    # fetch, so a submission that goes on to lose the race still cost its request. Batch
    # 57's lock-then-fetch ordering is untouched.
    if not consume_shared_limit(
        _league_budget_key(league), PICK_SUBMIT_SHARED_LIMIT, PICK_SUBMIT_SHARED_SCOPE
    ):
        log.warning(
            "pick refused: the league's share of the provider budget is spent",
            league_id=str(league.id),
            gameweek_id=str(gameweek.id),
            player_id=str(player.id),
        )
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=PICKS_BUSY)

    # The installation bucket sits beneath the league's submission bucket, but the cache
    # invokes it only for a real miss, under its refill lock and immediately before the
    # provider call. A warm pick spends no installation capacity; a refused cold pick
    # never reaches upstream. The league bucket remains submission-based by design.
    def consume_installation_budget() -> None:
        if consume_shared_limit(
            PICK_SUBMIT_INSTALLATION_KEY,
            PICK_SUBMIT_INSTALLATION_LIMIT,
            PICK_SUBMIT_INSTALLATION_SCOPE,
        ):
            return
        log.warning(
            "pick refused: the deployment's share of the provider budget is spent",
            league_id=str(league.id),
            gameweek_id=str(gameweek.id),
            player_id=str(player.id),
        )
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=PICKS_BUSY)

    # Batch 217. A pick refused for odds tells the site admins why, once per round per
    # reason, before the member is answered.
    async def tell_admins(exc: OddsProviderError) -> None:
        await _tell_admins_odds_unavailable(db, league, gameweek, exc)

    selection = await _snapshot_selection(
        provider,
        fixture,
        body.market,
        body.outcome,
        body.odds,
        before_upstream=consume_installation_budget,
        on_unavailable=tell_admins,
    )

    # And again, because the line above left the process. `_snapshot_selection` is an
    # outbound HTTP call to a third party on the request path, and the deadline it was
    # cleared against is the one the whole product turns on — a pick that lands at
    # 14:30:03 scores like any other. `pick_refusal` is authoritative on time rather than
    # on `status` (see its docstring), so asking it twice is cheap and needs no lock: the
    # second answer is simply the true one at the moment of writing.
    refusal = pick_refusal(gameweek, _now())
    if refusal is not None:
        log.info(
            "pick refused: lock passed while the price was being fetched",
            league_id=str(league.id),
            gameweek_id=str(gameweek.id),
            player_id=str(player.id),
        )
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=refusal)

    # Pre-check: has another member already claimed this? How much of the fixture a
    # claim covers is the league's choice — one selection, or the whole game.
    conflict_detail = await _claim_conflict(db, league, gameweek, fixture, body, player.id)
    if conflict_detail is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=conflict_detail)

    # Batch 205. The gate counted this round's due; make sure the ledger holds it, in the
    # pick's own transaction. Normally the opening already wrote it and this writes
    # nothing. Before the pick row exists, so its own write cannot flush the pick early and
    # lift a lost race out of the ``IntegrityError`` handler below.
    await record_due_on_pick(db, league, gameweek, player.id)

    # One pick per member per gameweek: update in place if they already have one.
    existing = await db.execute(
        select(Pick).where(
            Pick.league_id == league.id,
            Pick.gameweek_id == gameweek.id,
            Pick.player_id == player.id,
        )
    )
    pick = existing.scalar_one_or_none()
    # Captured *before* `_apply_selection` overwrites the row. `submit_pick` updates in
    # place, so after that call there is nothing left to say whether this was a claim or a
    # move — and they are different events to everyone else in the league (Batch 76). A
    # move frees the old selection back into the grab, which is the more useful half.
    moved = pick is not None
    if pick is None:
        pick = Pick(league_id=league.id, gameweek_id=gameweek.id, player_id=player.id)
        db.add(pick)
    _apply_selection(pick, fixture, body, selection, league.pick_scope)
    # A rollback expires every ORM object in the session. Preserve the response code
    # while ``league`` is still readable so a loser in the database race gets the
    # intended conflict instead of an implicit async reload and a 500.
    taken_detail = _taken_detail(league)

    try:
        await db.commit()
    except IntegrityError:
        # A concurrent grab won the claim (or the member's pick) between pre-check
        # and commit — the unique constraints are the source of truth.
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=taken_detail)
    await db.refresh(pick)

    log.info(
        "pick submitted",
        league_id=str(league.id),
        gameweek_id=str(gameweek.id),
        player_id=str(player.id),
        selection=f"{body.market.value}:{body.outcome.value}",
    )

    # Read once, after the commit so this pick is counted in it, and shared by the response
    # and every alert below. Two reads would be free to disagree, and the member watching
    # the screen and the league watching their phones would be told different things about
    # the same instant.
    progress = await round_progress(db, gameweek)

    # Serialised before the alert, not after. The blocks below roll back on failure, and a
    # rollback expires every object in the session — so building the response afterwards
    # would re-read a committed row through an implicit lazy load, outside the transaction
    # that was just discarded. The response is the endpoint's contract; nothing about
    # announcing the pick may put it at risk.
    response = SubmitPickResponse(
        **_to_response(pick, fixture).model_dump(),
        picked_count=progress.picked_count,
        member_count=progress.member_count,
        all_picked=progress.all_picked,
    )

    # Batch 76 — announce the grab. After the commit, deliberately: the pick is the thing
    # that must land, and a push that fails must not roll one back. Failures are swallowed
    # for the same reason, so a dead subscription cannot turn a successful claim into a
    # 500 the member reads as "it did not save".
    #
    # Sends are inline, matching `notify_member_joined`. Eleven webpush calls on the
    # submit path is a real latency cost and it is accepted rather than unnoticed —
    # moving delivery off the request is the delivery-layer change this batch is scoped
    # out of, and reach is 5 active subscriptions across 13 profiles today.
    #
    # Batch 107 splits that into three steps with a transaction each, and the split is the
    # design rather than tidiness. Recording the completion has to survive a delivery that
    # fails, so it commits before delivery is attempted; delivery has to be able to fail
    # and be retried, so it commits alone; and the ordinary alert must not be able to undo
    # either. One `try` around all three would tie the durable record to the outcome of a
    # webpush call, which is the exact coupling the row exists to break.
    # Batch 181: every league calls a member by their own name, so the alert does too.
    picker_name = player.display_name

    # Batch 116. What the alert calls the selection, in the words the coupon uses. It
    # interpolated `pick.runner_name`, which is composed from the market alone — a team
    # name for Match Odds, the bare word `Yes` for Both Teams To Score — so half the
    # selections this product offers reached the tray as a price with no fixture attached.
    # `fixture` is already loaded here, so naming it costs no query.
    named_selection = selection_summary(pick.market, pick.outcome, fixture.home, fixture.away)

    # Batch 302 (CR285-01): the ids the fan-out needs, read while the objects are live. The
    # completion record below rolls back on failure, which expires every object, and the
    # pick has committed by then; reading them afterwards answered 500 for a saved pick.
    league_id, gameweek_id, picker_id = league.id, gameweek.id, player.id
    odds_at_pick = pick.odds_at_pick

    # Whether *this* submission completed the round. The database decides it, not the
    # count above: two members claiming the last two selections seconds apart both read a
    # full coupon, and only the insert that lands is the transition.
    completed_now = False
    if progress.all_picked:
        completed_now = (
            await _announce(
                db,
                "completion event could not be recorded",
                league,
                gameweek,
                record_completion(
                    db,
                    gameweek,
                    picker_id=player.id,
                    picker_name=picker_name,
                    selection=pick.runner_name,
                    odds=pick.odds_at_pick,
                    member_count=progress.member_count,
                    # The data the phrase is rendered from, frozen with the rest of the
                    # row: this alert is sent once a round and its retry cannot re-read a
                    # pick the member may have moved since.
                    market=pick.market,
                    outcome=pick.outcome,
                    fixture_home=fixture.home,
                    fixture_away=fixture.away,
                ),
            )
            is True
        )

    # ``round_progress`` opened a fresh read transaction after the pick commit. FastAPI
    # keeps yielded dependencies alive until background tasks finish, so leaving that
    # transaction open would make the request itself hold one connection throughout the
    # fan-out even though the fan-out's own phases are detached. There are no pending
    # writes here; ending it releases the connection before the task is scheduled.
    await db.commit()

    # Batch 162. The fan-out itself now runs *after* the response, not before it.
    #
    # Measured: 49 sequential sends taking 8,759 ms on a fifty-member league, about 1.7
    # seconds at production's twelve — added to the submitting member's own request, on
    # the one action the whole product is built around. The event loop was never blocked;
    # the member was.
    #
    # `record_completion` above deliberately stays on the request path. It is a durable
    # write, not a send, and it is what makes this safe: a fan-out that never ran leaves
    # `delivered_at` null and the next pick on the round retries it, which is exactly
    # Batch 107's guarantee and is unchanged by moving the sending.
    background.add_task(
        _announce_after_response,
        league_id=league_id,
        gameweek_id=gameweek_id,
        all_picked=progress.all_picked,
        completed_now=completed_now,
        picker_id=picker_id,
        picker_name=picker_name,
        selection=named_selection,
        odds=odds_at_pick,
        moved=moved,
        progress=progress,
    )

    return response


async def _announce_after_response(
    *,
    league_id: uuid.UUID,
    gameweek_id: uuid.UUID,
    all_picked: bool,
    completed_now: bool,
    picker_id: uuid.UUID,
    picker_name: str,
    selection: str,
    odds: Decimal,
    moved: bool,
    progress: RoundProgress,
) -> None:
    """Prepare, send and record both announcements after the response.

    No ORM object crosses a phase. Preparation copies the audience, subscriptions and
    payload, then closes its session. Webpush runs without a session. Outcome recording
    opens a short second transaction. The semaphore covers the whole task so a lock-time
    burst cannot turn those short phases into pool exhaustion.
    """
    try:
        async with _pick_fanout_slots:
            if all_picked:
                completion_lock = _completion_fanout_locks.setdefault(gameweek_id, asyncio.Lock())
                async with completion_lock:
                    await _run_fanout_safely(
                        "all-picked alert failed",
                        league_id,
                        gameweek_id,
                        _run_completion_fanout(gameweek_id),
                    )

            # The completion **replaces** the ordinary alert rather than accompanying it —
            # one event reaches the tray, not two. A submission that merely arrived into
            # an already-full coupon is ordinary and still announces itself at `12/12`.
            if not completed_now:
                await _run_fanout_safely(
                    "pick alert failed",
                    league_id,
                    gameweek_id,
                    _run_pick_fanout(
                        gameweek_id=gameweek_id,
                        picker_id=picker_id,
                        picker_name=picker_name,
                        selection=selection,
                        odds=odds,
                        moved=moved,
                        progress=progress,
                    ),
                )
    except Exception:
        # Includes semaphore entry and any future setup added above the per-fan-out
        # wrappers. The pick has committed and no alert failure may escape this task.
        log.exception(
            "pick announcement task failed",
            league_id=str(league_id),
            gameweek_id=str(gameweek_id),
        )


async def _prepare_completion_fanout(gameweek_id: uuid.UUID) -> PreparedFanout | None:
    async with AsyncSessionLocal() as db:
        gameweek = await db.get(Gameweek, gameweek_id)
        if gameweek is None:
            return None
        prepared = await prepare_all_picked_fanout(db, gameweek)
        await db.commit()
        return prepared


async def _prepare_pick_fanout(
    *,
    gameweek_id: uuid.UUID,
    picker_id: uuid.UUID,
    picker_name: str,
    selection: str,
    odds: Decimal,
    moved: bool,
    progress: RoundProgress,
) -> PreparedFanout | None:
    async with AsyncSessionLocal() as db:
        gameweek = await db.get(Gameweek, gameweek_id)
        if gameweek is None:
            return None
        prepared = await prepare_pick_made_fanout(
            db,
            gameweek,
            picker_id=picker_id,
            picker_name=picker_name,
            selection=selection,
            odds=odds,
            moved=moved,
            progress=progress,
        )
        await db.commit()
        return prepared


async def _record_fanout(delivered: DeliveredFanout) -> None:
    async with AsyncSessionLocal() as db:
        await record_prepared_fanout(db, delivered)
        await db.commit()


async def _run_completion_fanout(gameweek_id: uuid.UUID) -> None:
    prepared = await _prepare_completion_fanout(gameweek_id)
    if prepared is None:
        return
    delivered = await deliver_prepared_fanout(prepared)
    await _record_fanout(delivered)


async def _run_pick_fanout(
    *,
    gameweek_id: uuid.UUID,
    picker_id: uuid.UUID,
    picker_name: str,
    selection: str,
    odds: Decimal,
    moved: bool,
    progress: RoundProgress,
) -> None:
    prepared = await _prepare_pick_fanout(
        gameweek_id=gameweek_id,
        picker_id=picker_id,
        picker_name=picker_name,
        selection=selection,
        odds=odds,
        moved=moved,
        progress=progress,
    )
    if prepared is None:
        return
    delivered = await deliver_prepared_fanout(prepared)
    await _record_fanout(delivered)


async def _tell_admins_odds_unavailable(
    db: AsyncSession, league: League, gameweek: Gameweek, exc: OddsProviderError
) -> None:
    """Tell the site admins a pick was refused for odds, once per round per reason.

    Batch 217. The steps Batch 213's notices take, each with its own session: the claim
    and the inbox rows commit before any push, so a refusal racing this one finds the
    claim taken and sends nothing, and the pushes go with no connection held. The
    request's own transaction holds only reads by now and is ended first for the same
    reason. Never raises: the member is owed their ``503`` whatever happens here.
    """
    league_id, league_name, gameweek_id = league.id, league.name, gameweek.id
    try:
        await db.commit()
        async with AsyncSessionLocal() as session:
            prepared = await prepare_odds_unavailable_notice(
                session,
                league_id=league_id,
                league_name=league_name,
                gameweek_id=gameweek_id,
                exc=exc,
                now=_now(),
            )
            await session.commit()
        if prepared is None:
            return
        delivered = await deliver_prepared_fanout(prepared)
        await _record_fanout(delivered)
        log.info(
            "odds unavailable notice sent",
            league_id=str(league_id),
            gameweek_id=str(gameweek_id),
            reason=odds_failure(exc).value,
            targeted=prepared.targeted,
        )
    except Exception:
        log.exception(
            "odds unavailable notice failed",
            league_id=str(league_id),
            gameweek_id=str(gameweek_id),
        )


async def _run_fanout_safely(
    what: str,
    league_id: uuid.UUID,
    gameweek_id: uuid.UUID,
    work: Coroutine[Any, Any, None],
) -> None:
    """Swallow every phase's failure after the pick has committed."""
    try:
        await work
    except Exception:
        log.exception(what, league_id=str(league_id), gameweek_id=str(gameweek_id))


T = TypeVar("T")


async def _announce(
    db: AsyncSession,
    what: str,
    league: League,
    gameweek: Gameweek,
    work: Coroutine[Any, Any, T],
) -> T | None:
    """Run one post-commit announcement, committing or discarding it on its own.

    ``None`` means it failed and was swallowed. Nothing above this line may be put at
    risk by a notification: the pick has already committed and the response has already
    been built, and a dead push subscription must not turn a landed claim into a 500 the
    member reads as "it did not save".
    """
    try:
        result = await work
        await db.commit()
    except Exception:
        log.exception(what, league_id=str(league.id), gameweek_id=str(gameweek.id))
        await db.rollback()
        return None
    return result


# ── Read: my pick for a gameweek ──────────────────────────────────────────────


@router.get("/{slug}/gameweeks/{gameweek_id}/pick", response_model=PickResponse | None)
async def my_pick(
    slug: str,
    gameweek_id: uuid.UUID,
    player: CurrentUser,
    league: LeagueMemberDep,
    db: Db,
) -> PickResponse | None:
    """The caller's pick for one round, or ``null``.

    ``gameweek_id`` is typed as a real ``UUID`` so FastAPI answers 422 for a malformed
    one. It used to be ``str``, which reached the query and raised inside the driver as an
    unhandled 500 — every other router in this codebase already types its ids this way.
    """
    parent_format = await db.scalar(
        select(Gameweek.format).where(Gameweek.id == gameweek_id, Gameweek.league_id == league.id)
    )
    if parent_format == "two_game":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "UNSUPPORTED_FORMAT",
                "destination": f"/leagues/{league.id}/weeks/{gameweek_id}/group",
            },
        )
    result = await db.execute(
        select(Pick, Fixture)
        .join(Fixture, Fixture.id == Pick.fixture_id)
        .where(
            Pick.league_id == league.id,
            Pick.gameweek_id == gameweek_id,
            Pick.player_id == player.id,
        )
    )
    row = result.first()
    if row is None:
        return None
    pick, fixture = row
    return _to_response(pick, fixture)


# ── Helpers ───────────────────────────────────────────────────────────────────


def _league_budget_key(league: League) -> str:
    """The bucket identity: the league, not the member and not the caller's address.

    The league is what the limit is *about* — fifty members submitting one pick each is
    the shape the provider plan cannot absorb, and every one of those requests carries a
    different user id and may carry a different IP. Keying on either of those is the gap
    this closes rather than the fix for it.
    """
    return f"league:{league.id}"


async def _resolve_fixture(fixture_id: str, db: AsyncSession) -> Fixture:
    """The fixture, or a 404 — never a 500.

    ``fixture_id`` arrives as a string on the request body and the column is a real
    ``UUID``, so handing it straight to ``db.get`` let a malformed value raise inside the
    driver and surface as an unhandled 500. A stale link or a client bug is a client
    error; spending a 500 on it trains you to ignore the alert that means something.

    The same shape as ``routers/players.py:83`` deliberately — that is where this
    codebase already decided what a malformed id means here.
    """
    try:
        target = uuid.UUID(fixture_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Fixture not found"
        ) from None
    fixture = await db.get(Fixture, target)
    if fixture is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fixture not found")
    return fixture


async def _round_playing(db: AsyncSession, league: League, fixture: Fixture) -> Gameweek:
    """The round of *this league* that has this fixture on its card.

    Fixtures are pooled since Batch 14, so a fixture no longer names the round it
    belongs to — it can be on several leagues' cards at once. The round has to be
    found from the league and the fixture together.

    A fixture the league is not playing is a 404 rather than a lock error: as far as
    this league is concerned that match is not on the card at all. The pick uniqueness
    rules are keyed on the round, so picking through a fixture the league never
    selected would otherwise write a pick nothing could settle.

    A league can carry the same fixture on two rounds — a match that moves between
    windows stays on the round it was first discovered for, because ``sync_slate``
    unlinks only on an explicit void status and never on a fixture's mere absence.
    **Rounds that are not over win**, newest first: a pick can only ever land on
    one whose deadline is still ahead, so resolving to a locked one would refuse a
    submission the member could legitimately make. ``scheduled`` counts, so a member
    whose league announces an opening is told to come back rather than told the game
    they are looking at is finished.
    """
    result = await db.execute(
        select(Gameweek)
        .join(GameweekFixture, GameweekFixture.gameweek_id == Gameweek.id)
        .where(GameweekFixture.fixture_id == fixture.id, Gameweek.league_id == league.id)
        .order_by(
            Gameweek.status.in_(PICKABLE_STATES).desc(),
            Gameweek.starts_on.desc(),
        )
        .limit(1)
    )
    gameweek = result.scalar_one_or_none()
    if gameweek is None:
        new_game = await db.scalar(
            select(TwoGame)
            .join(TwoGameFixture, TwoGameFixture.game_id == TwoGame.id)
            .where(TwoGame.league_id == league.id, TwoGameFixture.fixture_id == fixture.id)
            .limit(1)
        )
        if new_game is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "UNSUPPORTED_FORMAT",
                    "destination": f"/leagues/{league.id}/weeks/{new_game.week_id}/{new_game.kind}",
                },
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Fixture is not on this league's slate"
        )
    if gameweek.format == "two_game":
        raise HTTPException(status_code=409, detail={"code": "UNSUPPORTED_FORMAT"})
    return gameweek


#: The precision a price is compared at, which is the precision it is *scored* at:
#: ``picks.odds_at_pick`` is ``Numeric(6, 2)`` and a winner takes ``round(odds x 10)``.
#: Comparing any finer would refuse a member over a difference that cannot reach their
#: score, and would make the check hostage to the float the card round-trips through.
_PRICE_STEP = Decimal("0.01")


def _same_price(displayed: Decimal, current: Decimal) -> bool:
    """Whether the price a member tapped is still the price they would be scored on."""
    return displayed.quantize(_PRICE_STEP) == current.quantize(_PRICE_STEP)


async def _snapshot_selection(
    provider: OddsProviderDep,
    fixture: Fixture,
    market: PickMarket,
    outcome: PickOutcome,
    displayed: Decimal | None = None,
    *,
    before_upstream: Callable[[], None],
    on_unavailable: Callable[[OddsProviderError], Awaitable[None]],
) -> Selection:
    """Fetch the fixture's odds and return the chosen priced selection.

    Enforces the *only offer what the provider prices* rule: an outcome that isn't
    currently offered (unpriced or missing) is rejected rather than stored at a stale
    price. The price may come from the provider's short-lived cache — bounded by
    ``ODDS_CACHE_TTL_SECONDS`` — which is the trade the provider's rate limit forces.

    **This is the path that must not degrade.** Browsing the card falls back to the last
    known prices when the provider fails (Batch 48), because a stale price beats a broken
    screen. Here the price is frozen at this instant and a winner scores
    ``round(odds × 10)`` from it, so a stale or missing one is not a degraded pick, it is
    a wrong score. An unreachable provider refuses the submission — loudly, and as a
    ``503`` rather than an unhandled crash, so the client can say what happened.

    ``displayed`` closes the gap that argument leaves open (Batch 114). Freshness here was
    only ever *relative* freshness: the card is allowed to be half an hour old, this fetch
    a minute, and the member was silently scored on whichever number arrived last. Handed
    the price they were actually looking at, this refuses with ``PRICE_MOVED`` and the new
    one rather than freezing a number they never saw. The check costs no upstream request
    — it reads the answer the fetch above already returned — which is what makes the
    guarantee independent of the TTLs, and is why this path can go back to being strict
    and fresh instead of holding an hour-long cache to hide the movement.

    ``on_unavailable`` runs before the ``503`` (Batch 217). On 31 Oct this refusal was
    the only sign of an outage that lasted the whole morning, and it went to a log line
    that blamed the key; the reason and the provider's words are now fields of that line,
    and the site admins are told.
    """
    # The one price that gets frozen onto a scored pick, so it buys freshness the
    # browse path cannot afford — but for a single fixture, which is one request.
    try:
        odds = await provider.fetch_odds_for_pick(
            [fixture.provider_event_id],
            max_age_seconds=settings.odds_cache_pick_ttl_seconds,
            before_upstream=before_upstream,
        )
    except OddsProviderError as exc:
        log.warning(
            "pick refused: odds unavailable",
            fixture=fixture.provider_event_id,
            reason=odds_failure(exc).value,
            provider_said=exc.provider_said,
            error=repr(exc),
        )
        await on_unavailable(exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="ODDS_UNAVAILABLE"
        ) from exc
    for fixture_odds in odds:
        for selection in fixture_odds.selections:
            if selection.market.value != market.value or selection.outcome.value != outcome.value:
                continue
            if displayed is not None and not _same_price(displayed, selection.price):
                log.info(
                    "pick refused: the price moved under the member",
                    fixture=fixture.provider_event_id,
                    displayed=str(displayed),
                    current=str(selection.price),
                )
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    # The current price travels *in* the detail because `ApiError` keeps
                    # only a string one, and the member cannot decide whether to take it
                    # without seeing the number. `pickErrorMessage` splits it back out.
                    detail=f"{PRICE_MOVED}:{selection.price.quantize(_PRICE_STEP)}",
                )
            return selection
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="SELECTION_NOT_AVAILABLE"
    )


def _taken_detail(league: League) -> str:
    """The conflict code for a claim this league's rule refuses."""
    return "FIXTURE_TAKEN" if league.pick_scope is PickScope.fixture else "SELECTION_TAKEN"


async def _claim_conflict(
    db: AsyncSession,
    league: League,
    gameweek: Gameweek,
    fixture: Fixture,
    body: SubmitPickRequest,
    player_id: uuid.UUID,
) -> str | None:
    """The conflict code if another member already holds this claim, else ``None``.

    Under ``selection`` scope only the exact ``(fixture, market, outcome)`` is
    contested. Under ``fixture`` scope any pick on the game blocks, which is the
    whole point of the rule. The caller's own pick never conflicts with itself —
    a re-pick to the same claim is a no-op update, not a grab.
    """
    conditions = [
        Pick.league_id == league.id,
        Pick.gameweek_id == gameweek.id,
        Pick.fixture_id == fixture.id,
    ]
    if league.pick_scope is PickScope.selection:
        conditions += [Pick.market == body.market, Pick.outcome == body.outcome]

    result = await db.execute(select(Pick.player_id).where(*conditions))
    holders = set(result.scalars().all())
    if holders - {player_id}:
        return _taken_detail(league)
    return None


def _apply_selection(
    pick: Pick,
    fixture: Fixture,
    body: SubmitPickRequest,
    selection: Selection,
    scope: PickScope,
) -> None:
    """Write the frozen snapshot onto a new or re-picked row.

    ``(fixture, market, outcome)`` is the whole identity of a pick — the same key the
    league's uniqueness constraint uses and the one settlement resolves against — so no
    provider identifier is stored alongside it.

    ``scope`` is copied from the league because the fixture-level unique index is
    partial on this column: a PostgreSQL index predicate cannot join to ``leagues``.
    """
    pick.fixture_id = fixture.id
    pick.market = body.market
    pick.outcome = body.outcome
    pick.runner_name = selection.runner_name
    pick.odds_at_pick = selection.price
    pick.pick_scope = scope
