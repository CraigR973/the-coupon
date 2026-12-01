"""What each two-game notice asks its own reader to pay. Batch 260.

Every one used to end "£1 is owed for this calendar week regardless of participation.",
whatever that member owed. These pin the words against the figure that refuses an unpaid
pick, and that amounts which cannot be read cost a notice its money sentence and nothing
else.
"""

from __future__ import annotations

import json
import uuid
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import event as engine_event
from sqlalchemy import select, text, update

from src.config import settings
from src.models.gameweek import Gameweek
from src.models.league import League
from src.models.league_membership import LeagueMembership
from src.models.ledger import LedgerEntry, LedgerKind
from src.models.notification import MemberNotification, PushSubscription
from src.models.profile import Profile
from src.models.two_game import MembershipInterval, TwoGameRollout, WeeklyFeeObligation
from src.services import two_game_events as events
from src.services.push_notification_service import PushDeliveryReport
from src.services.two_game_storage import london_utc
from src.services.weekly_fees import bill_all, owed_through_week, project_fees
from tests import test_two_game_fantasy as entries
from tests import test_two_game_settlement as settlement
from tests import two_game_test_store as store

baseline_db_engine = store.baseline_db_engine
result_store = store.result_store
db_engine = store.db_engine

fantasy = entries.fantasy
results = settlement.results
WEEK = entries.WEEK
NEXT = WEEK + timedelta(days=7)
MONDAY = WEEK - timedelta(days=5)


async def member(f, player, joined):
    """Add one of the fixture's four profiles as a member who has paid nothing."""
    async with f.sessions() as db, db.begin():
        db.add(
            LeagueMembership(
                league_id=f.league.id, player_id=f.players[player].id, joined_at=joined
            )
        )


async def move(f, player, pence, kind=LedgerKind.adjustment):
    """Move one member's balance; each of the fixture's first three has paid £10."""
    async with f.sessions() as db, db.begin():
        db.add(
            LedgerEntry(
                league_id=f.league.id,
                player_id=f.players[player].id,
                kind=kind,
                amount_pence=pence,
                note="synthetic",
            )
        )


async def send(f, moment):
    """The minute job's two notice steps, at ``moment``."""
    f.source.clock.now = moment
    await events.lifecycle_events(f.sessions, moment)
    await events.deliver_events(f.sessions, clock=f.source.clock)


async def bodies(f, player, *kinds):
    """The bell list's text for one member, sorted; only these kinds when any are named."""
    async with f.sessions() as db:
        query = select(MemberNotification.body).where(
            MemberNotification.league_id == f.league.id,
            MemberNotification.user_id == f.players[player].id,
        )
        if kinds:
            query = query.where(MemberNotification.kind.in_(kinds))
        return sorted(await db.scalars(query))


def saturday(entering, after_lock):
    """Every notice a member without an entry gets across one Saturday, sorted."""
    return sorted(
        [
            f"Weekend fantasy, 21 Nov: entries open.{entering}",
            f"Saturday group, 21 Nov: entries open.{entering}",
            f"No entry yet for weekend fantasy, 21 Nov. Your deadline is Sat 12:00.{entering}",
            f"No entry yet for Saturday group, 21 Nov. Your deadline is Sat 14:30.{entering}",
            f"Weekend fantasy, 21 Nov: entries locked.{after_lock}",
            f"Saturday group, 21 Nov: entries locked.{after_lock}",
        ]
    )


@pytest.mark.asyncio
async def test_every_notice_asks_each_member_for_exactly_what_they_owe(fantasy):
    f = fantasy
    await member(f, 3, london_utc(MONDAY))
    await move(f, 1, -900)  # exactly this week's £1 left
    await move(f, 2, -1000)  # nothing left: owes this week's £1
    await move(f, 3, -100)  # paid nothing and already £1 behind: owes £2
    await bill_all(f.sessions, london_utc(WEEK, 8))
    recorded = await f.count(LedgerEntry), await f.count(WeeklyFeeObligation)
    for hour, minute in ((9, 0), (11, 30), (12, 0), (14, 30)):
        await send(f, london_utc(WEEK, hour, minute))
    in_credit = paid = saturday(" You're paid up.", "")
    owing_one = saturday(" Pay £1 to play.", " £1 is still owed, whether or not you played.")
    owing_two = saturday(" Pay £2 to play.", " £2 is still owed, whether or not you played.")
    for player, expected in enumerate((in_credit, paid, owing_one, owing_two)):
        assert await bodies(f, player) == expected
    assert (await f.count(LedgerEntry), await f.count(WeeklyFeeObligation)) == recorded


@pytest.mark.asyncio
async def test_the_phone_push_says_what_the_bell_list_says(fantasy, monkeypatch):
    f = fantasy
    monkeypatch.setattr(settings, "vapid_private_key", "synthetic-local-private-key")
    monkeypatch.setattr(settings, "vapid_public_key", "synthetic-local-public-key")
    await move(f, 2, -1100)
    async with f.sessions() as db, db.begin():
        for player in (0, 2):
            db.add(
                PushSubscription(
                    user_id=f.players[player].id,
                    subscription=dict(
                        endpoint=f"https://synthetic.invalid/push/{f.players[player].id}",
                        keys=dict(p256dh="synthetic", auth="synthetic"),
                    ),
                )
            )
    pushed = {}

    async def capture(plan):
        for push in plan.pushes:
            pushed.setdefault(push.user_id, []).append(json.loads(push.payload)["body"])
        return PushDeliveryReport((), plan.attempted_at)

    monkeypatch.setattr(events, "deliver_prepared_notification", capture)
    await send(f, london_utc(WEEK, 9))
    assert {player: sorted(texts) for player, texts in pushed.items()} == {
        f.players[player].id: await bodies(f, player) for player in (0, 2)
    }
    assert "Weekend fantasy, 21 Nov: entries open. Pay £2 to play." in pushed[f.players[2].id]
    assert "Weekend fantasy, 21 Nov: entries open. You're paid up." in pushed[f.players[0].id]


@pytest.mark.asyncio
async def test_the_amount_a_notice_asks_for_is_the_one_a_save_is_refused_for(fantasy):
    f = fantasy
    await move(f, 2, -1150)
    await send(f, london_utc(WEEK, 9))
    assert await bodies(f, 2, "game_reminder") == [
        "No entry yet for weekend fantasy, 21 Nov. Your deadline is Sat 12:00. Pay £2.50 to play."
    ]
    refused = await f.save(player=2)
    assert refused.status_code == 402, refused.text
    assert refused.json()["detail"]["amount_owed_pence"] == 250
    await move(f, 2, 250, LedgerKind.payment)
    assert (await f.save(player=2)).status_code == 200


@pytest.mark.asyncio
async def test_the_amounts_agree_with_the_pick_gate_for_every_kind_of_balance(fantasy):
    f = fantasy
    _, later, _, _ = await entries.additional_week(f, NEXT)
    await member(f, 3, london_utc(WEEK + timedelta(days=3)))  # joined for next week only
    await move(f, 1, -1050)  # 50p behind before either week
    await move(f, 2, -900)  # exactly one week left
    async with f.sessions() as db, db.begin():  # left in this week, back for the next
        returned = Profile(display_name=f"Returned {uuid.uuid4().hex}", pin_hash="x")
        db.add(returned)
        await db.flush()
        stay = dict(league_id=f.league.id, player_id=returned.id)
        db.add(LeagueMembership(**stay, joined_at=london_utc(WEEK + timedelta(days=3))))
        db.add(
            MembershipInterval(
                **stay,
                joined_at=london_utc(MONDAY),
                left_at=london_utc(WEEK),
                provenance="recorded_membership",
            )
        )
    ids = [*(row.id for row in f.players), returned.id]
    now = london_utc(WEEK + timedelta(days=4))
    weeks = ((f.parent.id, (0, 150, 0, 0, 100)), (later.id, (0, 250, 100, 100, 200)))
    async with f.sessions() as db:
        league = await db.get(League, f.league.id)
        for week_id, expected in weeks:
            week = await db.get(Gameweek, week_id)
            owed = await owed_through_week(db, league, week, ids, now)
            assert tuple(owed[player_id] for player_id in ids) == expected
            for player_id in ids:
                gate = await project_fees(db, league, player_id, week.starts_on, now)
                assert owed[player_id] == gate.for_week(week).amount_owed_pence
    assert await f.count(WeeklyFeeObligation) == 0


@pytest.mark.asyncio
async def test_next_weeks_opening_asks_for_it_before_mondays_bill_and_bills_nothing(fantasy):
    f = fantasy
    await entries.additional_week(f, NEXT)
    await move(f, 1, -900)  # this week's £1 is covered, next week's is not
    await move(f, 2, -1000)  # neither is
    await bill_all(f.sessions, london_utc(MONDAY, 9))
    recorded = await f.count(LedgerEntry), await f.count(WeeklyFeeObligation)
    await send(f, london_utc(WEEK, 12))
    opening = "Weekend fantasy, 28 Nov: entries open."
    locked = "Weekend fantasy, 21 Nov: entries locked."
    expected = (
        (f"{opening} You're paid up.", locked),
        (f"{opening} Pay £1 to play.", locked),
        (f"{opening} Pay £2 to play.", f"{locked} £1 is still owed, whether or not you played."),
    )
    for player, wanted in enumerate(expected):
        assert set(wanted) <= set(await bodies(f, player))
    assert (await f.count(LedgerEntry), await f.count(WeeklyFeeObligation)) == recorded


@pytest.mark.asyncio
async def test_a_payment_between_two_notices_changes_the_second_and_not_the_first(fantasy):
    f = fantasy
    await move(f, 1, -1100)
    await move(f, 2, -1100)
    await bill_all(f.sessions, london_utc(WEEK, 8))
    await send(f, london_utc(WEEK, 9))
    reminder = "No entry yet for weekend fantasy, 21 Nov. Your deadline is Sat 12:00."
    for player in (1, 2):
        assert await bodies(f, player, "game_reminder") == [f"{reminder} Pay £2 to play."]
    await move(f, 1, 200, LedgerKind.payment)
    await move(f, 2, 100, LedgerKind.payment)
    await send(f, london_utc(WEEK, 9, 1))
    for player in (1, 2):
        assert await bodies(f, player, "game_reminder") == [f"{reminder} Pay £2 to play."]
    await send(f, london_utc(WEEK, 12))
    locked = "Weekend fantasy, 21 Nov: entries locked."
    assert await bodies(f, 1, "game_locked") == [locked]
    assert await bodies(f, 2, "game_locked") == [
        f"{locked} £1 is still owed, whether or not you played."
    ]


@pytest.mark.parametrize("how", ["code", "database"])
@pytest.mark.asyncio
async def test_amounts_that_cannot_be_read_cost_only_the_money_sentence(results, monkeypatch, how):
    f = results.fantasy
    await move(f, 1, -1000)
    await move(f, 2, -1000)
    await bill_all(f.sessions, london_utc(WEEK, 8))
    assert (await f.save()).status_code == 200
    logged = []

    async def unreadable(db, *_):
        if how == "database":
            await db.execute(text("SELECT 1/0"))
        raise RuntimeError("synthetic amounts failure")

    monkeypatch.setattr(events, "owed_through_week", unreadable)
    monkeypatch.setattr(
        events, "log", SimpleNamespace(exception=lambda message, **_: logged.append(message))
    )
    await send(f, london_utc(WEEK, 9))
    f.source.clock.now = london_utc(WEEK + timedelta(days=2))
    await results.worker().run()
    await send(f, f.source.clock.now)
    entered = [
        "Weekend fantasy, 21 Nov: entries open.",
        "Saturday group, 21 Nov: entries open.",
        "Weekend fantasy, 21 Nov: entries locked.",
        "Saturday group, 21 Nov: entries locked.",
        "Saturday group, 21 Nov: no coupon.",
        "Weekend fantasy, 21 Nov: 22 points from 1 pick.",
    ]
    absent = [
        *entered[:5],
        "No entry yet for weekend fantasy, 21 Nov. Your deadline is Sat 12:00.",
        "Weekend fantasy, 21 Nov: no entry.",
    ]
    assert await bodies(f, 0) == sorted(entered)
    assert await bodies(f, 1) == await bodies(f, 2) == sorted(absent)
    assert logged == ["two-game notice sent without its amounts"] * 5


@pytest.mark.parametrize(
    ("label", "dubai"),
    [(WEEK, "Sat 16:00"), (date(2027, 6, 19), "Sat 15:00")],
    ids=["winter", "summer"],
)
@pytest.mark.asyncio
async def test_the_deadline_is_on_the_readers_own_clock(fantasy, label, dubai):
    f = fantasy
    if label != WEEK:
        await entries.additional_week(f, label)
    zones = ("Europe/London", "Asia/Dubai", "Atlantic/Canary")
    async with f.sessions() as db, db.begin():
        await db.execute(
            update(TwoGameRollout)
            .where(TwoGameRollout.league_id == f.league.id)
            .values(first_week=label)
        )
        for player, zone in enumerate(zones):
            (await db.get(Profile, f.players[player].id)).timezone = zone
    await send(f, london_utc(label, 9))
    for player, shown in enumerate(("Sat 12:00", dubai, "Sat 12:00")):
        assert await bodies(f, player, "game_reminder") == [
            f"No entry yet for weekend fantasy, {label:%-d %b}. Your deadline is {shown}. "
            "You're paid up."
        ]


@pytest.mark.asyncio
async def test_the_amounts_take_as_many_reads_for_twelve_members_as_for_one(fantasy):
    f = fantasy
    async with f.sessions() as db, db.begin():
        more = [Profile(display_name=f"Reader {uuid.uuid4().hex}", pin_hash="x") for _ in range(9)]
        db.add_all(more)
        await db.flush()
        db.add_all(
            LeagueMembership(league_id=f.league.id, player_id=row.id, joined_at=london_utc(MONDAY))
            for row in more
        )
    await bill_all(f.sessions, london_utc(WEEK, 8))
    ids = [row.id for row in (*f.players[:3], *more)]
    reads = {}
    async with f.sessions() as db:
        connection = await db.connection()
        seen = []
        engine_event.listen(
            connection.sync_connection, "before_cursor_execute", lambda *call: seen.append(call[2])
        )
        league, week = await db.get(League, f.league.id), await db.get(Gameweek, f.parent.id)
        for size in (1, 12):
            seen.clear()
            owed = await owed_through_week(db, league, week, ids[:size], london_utc(WEEK, 9))
            reads[size] = len(seen)
            assert list(owed) == ids[:size]
    assert list(owed.values()) == [0] * 3 + [100] * 9
    assert reads[1] == reads[12] <= 8


@pytest.mark.asyncio
async def test_the_amounts_are_read_once_a_notice_and_never_for_a_result(results, monkeypatch):
    f = results.fantasy
    await bill_all(f.sessions, london_utc(WEEK, 8))
    read_for = []

    async def counted(db, league, week, player_ids, now):
        read_for.append((week.starts_on, len(player_ids)))
        return await owed_through_week(db, league, week, player_ids, now)

    monkeypatch.setattr(events, "owed_through_week", counted)
    await send(f, london_utc(WEEK, 9))  # both games open, and the Fantasy reminder
    assert read_for == [(WEEK, 3)] * 3
    f.source.clock.now = london_utc(WEEK + timedelta(days=2))
    await results.worker().run()
    await send(f, f.source.clock.now)  # both games locked, and both results
    assert read_for == [(WEEK, 3)] * 5
    assert len(await bodies(f, 0, "game_result")) == 2


@pytest.mark.asyncio
async def test_a_fantasy_result_counts_one_pick_and_six_picks(results):
    f = results.fantasy
    await bill_all(f.sessions, london_utc(WEEK, 8))
    assert (await f.save()).status_code == 200
    for slot in range(1, 7):
        assert (await f.save(slot, f.body(slot - 1), player=1)).status_code == 200
    f.source.clock.now = london_utc(WEEK + timedelta(days=2))
    await results.worker().run()
    await send(f, f.source.clock.now)
    for player, result in enumerate(
        ("22 points from 1 pick.", "132 points from 6 picks.", "no entry.")
    ):
        assert await bodies(f, player, "game_result") == [
            "Saturday group, 21 Nov: no coupon.",
            f"Weekend fantasy, 21 Nov: {result}",
        ]


@pytest.mark.parametrize(
    ("kind", "pence", "line"),
    [
        ("game_opened", 100, " Pay £1 to play."),
        ("game_reminder", 250, " Pay £2.50 to play."),
        ("game_opened", 0, " You're paid up."),
        ("game_reminder", 0, " You're paid up."),
        ("game_locked", 200, " £2 is still owed, whether or not you played."),
        ("game_locked", 0, ""),
        ("game_opened", None, ""),
        ("game_locked", None, ""),
    ],
)
def test_the_money_sentence(kind, pence, line):
    assert events.money_line(kind, pence) == line
