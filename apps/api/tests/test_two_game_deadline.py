"""Batch 294: the owner's void rule, applied at Monday 00:00.

"A match not played by the Monday 00:00 that ends its football week counts as void, and a
reserve can come in for it. A late result for a match played in time still counts."
(decision 3, 24 Dec 2026). Also SX289-06: an unused reserve stops holding the week open
once every starter is settled and none is void, and UX290-01: a result 4 h late says so.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, update

from src.config import settings
from src.models.fixture import Fixture
from src.models.notification import NotificationSend
from src.models.two_game import FantasyPick, GroupPick, ProviderSnapshot, TwoGame, TwoGameEvent
from src.routers import two_game_reads as read_routes
from src.services.two_game_deadline import (
    LATE_RESULT_EVERY,
    DeadlineWorker,
    deadline_key,
    is_not_started,
    judge,
    week_deadline,
)
from src.services.two_game_reads import GameReads
from src.services.two_game_results import RESULT_LATE_AFTER, recompute_game
from src.services.two_game_settlement import SLOW_RESULT_AFTER, advance_generation
from src.services.two_game_storage import london_utc
from tests import test_result_holds as hold_tests
from tests import test_two_game_settlement as settlement_tests

baseline_db_engine = settlement_tests.baseline_db_engine
result_store = settlement_tests.result_store
db_engine = settlement_tests.db_engine
fantasy = settlement_tests.fantasy
results = settlement_tests.results
WEEK = settlement_tests.WEEK
RESERVE = 7
#: Every synthetic result is 2-0 to the home side; a HOME pick at 2.15 scores 22.
WIN = 22
SATURDAY_EVENING = london_utc(WEEK, 18)
DEADLINE = london_utc(WEEK + timedelta(days=2))


@pytest.fixture(autouse=True)
def reserve_on(monkeypatch):
    monkeypatch.setattr(settings, "fantasy_reserve_from", WEEK)


@pytest.fixture
def home_reads(results, monkeypatch):
    f = results.fantasy
    monkeypatch.setattr(
        read_routes,
        "game_reads",
        lambda: GameReads(f.sessions, two_games_enabled=True, clock=f.source.clock),
    )
    return results


def say(results, fixture, status):
    results.statuses[results.fantasy.fixtures[fixture].provider_event_id] = status


async def pick(f, slot, fixture, *, player=0):
    saved = await f.save(slot, f.body(fixture), player=player)
    assert saved.status_code == 200, saved.text
    return saved.json()


async def group_pick(f, fixture, *, player=0):
    body = {key: value for key, value in f.body(fixture).items() if key != "odds"}
    saved = await f.request(
        "PUT", player=player, body=body, path=f.path.replace("fantasy", "group") + "/pick"
    )
    assert saved.status_code == 200, saved.text


async def settle(results, when):
    results.fantasy.source.clock.now = when
    await results.worker().run()


def deadline_worker(results):
    f = results.fantasy
    return DeadlineWorker(f.sessions, results.acquire, source="oddsapi", clock=f.source.clock)


async def run_deadline(results, when):
    results.fantasy.source.clock.now = when
    worker = deadline_worker(results)
    voided = await worker.void_unplayed()
    corrected = await worker.check_late_results()
    return voided, corrected


async def own_picks(f, player=0):
    async with f.sessions() as db:
        rows = await db.scalars(
            select(FantasyPick)
            .where(FantasyPick.game_id == f.game.id, FantasyPick.player_id == f.players[player].id)
            .order_by(FantasyPick.slot)
            .execution_options(populate_existing=True)
        )
        return {row.slot: row for row in rows}


async def stored(f, model, key):
    async with f.sessions() as db:
        return await db.get(model, key, populate_existing=True)


async def sends(f, kind, fixture):
    async with f.sessions() as db:
        return list(
            await db.scalars(
                select(NotificationSend).where(
                    NotificationSend.kind == kind,
                    NotificationSend.subject == str(f.fixtures[fixture].id),
                )
            )
        )


async def events(f, game_id):
    async with f.sessions() as db:
        return [
            row.kind
            for row in await db.scalars(
                select(TwoGameEvent)
                .where(TwoGameEvent.game_id == game_id)
                .order_by(TwoGameEvent.version)
            )
        ]


async def move(f, fixture, kickoff):
    async with f.sessions() as db, db.begin():
        await db.execute(
            update(Fixture).where(Fixture.id == f.fixtures[fixture].id).values(kickoff_utc=kickoff)
        )


# ── The rule, as a pure function ─────────────────────────────────────────────────────


def _fixture(kickoff: datetime) -> Fixture:
    return Fixture(provider_event_id="e", home="H", away="A", kickoff_utc=kickoff)


def test_deadline_is_the_monday_midnight_after_the_saturday():
    assert week_deadline(WEEK) == DEADLINE
    # In summer the London midnight is 23:00 UTC on the Sunday.
    summer = datetime(2027, 8, 14).date()
    assert week_deadline(summer) == datetime(2027, 8, 15, 23, 0)


@pytest.mark.parametrize("word", ["pending", "Not Started", "NS", "", " scheduled "])
def test_not_started_words(word):
    assert is_not_started(word)


@pytest.mark.parametrize("word", ["live", "in_progress", "finished", "HT", "a new word"])
def test_any_other_word_counts_as_played(word):
    kickoff = london_utc(WEEK, 15)
    verdict = judge(_fixture(kickoff), DEADLINE, [(kickoff + timedelta(hours=3), word)])
    assert verdict.state == "played"


def test_evidence_must_come_from_a_read_after_kickoff():
    kickoff = london_utc(WEEK, 15)
    before = [(kickoff - timedelta(hours=1), "pending")]
    assert judge(_fixture(kickoff), DEADLINE, before).state == "undecided"
    after = [*before, (kickoff + timedelta(hours=3), "pending")]
    verdict = judge(_fixture(kickoff), DEADLINE, after)
    assert (verdict.state, verdict.reason, verdict.watch) == ("unplayed", "not_started", True)


def test_the_latest_read_decides():
    kickoff = london_utc(WEEK, 15)
    reads = [(kickoff + timedelta(hours=3), "live"), (kickoff + timedelta(hours=5), "postponed")]
    verdict = judge(_fixture(kickoff), DEADLINE, reads)
    assert (verdict.state, verdict.reason, verdict.watch) == ("unplayed", "void_word", False)


def test_a_match_moved_past_the_deadline_is_unplayed_without_any_read():
    verdict = judge(_fixture(DEADLINE + timedelta(days=1)), DEADLINE, [])
    assert (verdict.state, verdict.reason, verdict.watch) == ("unplayed", "moved", False)


def test_members_hear_a_result_is_late_when_the_admins_are_pushed():
    assert RESULT_LATE_AFTER == SLOW_RESULT_AFTER


# ── Monday 00:00 ─────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_monday_voids_an_unplayed_leg_and_pushes_the_admins(results):
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, 2, 1)
    say(results, 0, "pending")
    await settle(results, SATURDAY_EVENING)
    await settle(results, london_utc(WEEK + timedelta(days=1), 23, 30))
    assert (await own_picks(f))[1].status == "pending"
    # Not a minute early.
    assert await run_deadline(results, DEADLINE - timedelta(minutes=1)) == (0, 0)
    assert (await own_picks(f))[1].status == "pending"
    voided, _ = await run_deadline(results, DEADLINE + timedelta(minutes=1))
    assert voided == 1
    picks = await own_picks(f)
    assert picks[1].status == "void" and picks[1].points_awarded == 0
    assert picks[2].status == "won" and picks[2].points_awarded == WIN
    game = await stored(f, TwoGame, f.game.id)
    assert game.finalized_at is not None and game.result_status == "scored"
    assert len(await sends(f, "deadline_void", 0)) == 1
    record = await stored(f, ProviderSnapshot, deadline_key(f.fixtures[0].id))
    assert record.payload["state"] == "watching" and record.payload["reason"] == "not_started"
    assert record.payload["legs"] == [dict(kind="fantasy", pick_id=str(picks[1].id))]
    # A second pass changes nothing and pushes nobody again.
    assert (await run_deadline(results, DEADLINE + timedelta(minutes=2)))[0] == 0
    assert len(await sends(f, "deadline_void", 0)) == 1


@pytest.mark.asyncio
async def test_the_reserve_comes_in_for_a_starter_voided_at_the_deadline(results):
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, RESERVE, 2)
    say(results, 0, "pending")
    await settle(results, SATURDAY_EVENING)
    assert (await own_picks(f))[RESERVE].status == "won"
    await run_deadline(results, DEADLINE + timedelta(minutes=1))
    picks = await own_picks(f)
    assert picks[1].status == "void"
    assert picks[RESERVE].covers_slot == 1 and picks[RESERVE].points_awarded == WIN


@pytest.mark.asyncio
async def test_monday_voids_an_unplayed_group_pick_too(results):
    f = results.fantasy
    await group_pick(f, 0)
    say(results, 0, "pending")
    await settle(results, SATURDAY_EVENING)
    await run_deadline(results, DEADLINE + timedelta(minutes=1))
    async with f.sessions() as db:
        row = await db.scalar(select(GroupPick).where(GroupPick.game_id == f.group.id))
        group = await db.get(TwoGame, f.group.id)
    assert row.status == "void"
    assert group.finalized_at is not None and group.result_status == "void"


@pytest.mark.asyncio
async def test_a_played_match_without_a_result_stays_pending(results):
    f = results.fantasy
    await pick(f, 1, 0)
    say(results, 0, "in_progress")
    await settle(results, SATURDAY_EVENING)
    assert await run_deadline(results, DEADLINE + timedelta(minutes=1)) == (0, 0)
    assert (await own_picks(f))[1].status == "pending"
    assert await sends(f, "deadline_void", 0) == []


@pytest.mark.asyncio
async def test_a_late_sunday_match_with_no_read_yet_waits_for_one(results):
    f = results.fantasy
    await pick(f, 1, 7)  # Sunday 23:59: no result read is due until 02:04 on Monday
    say(results, 7, "pending")
    assert (await run_deadline(results, DEADLINE + timedelta(minutes=1)))[0] == 0
    assert (await own_picks(f))[1].status == "pending"
    await settle(results, london_utc(WEEK + timedelta(days=2), 2, 5))
    assert (await run_deadline(results, london_utc(WEEK + timedelta(days=2), 2, 6)))[0] == 1
    assert (await own_picks(f))[1].status == "void"


@pytest.mark.asyncio
async def test_a_match_moved_past_the_deadline_is_void_and_not_watched(results):
    f = results.fantasy
    await pick(f, 1, 0)
    await move(f, 0, DEADLINE + timedelta(days=1))
    assert (await run_deadline(results, DEADLINE + timedelta(minutes=1)))[0] == 1
    assert (await own_picks(f))[1].status == "void"
    record = await stored(f, ProviderSnapshot, deadline_key(f.fixtures[0].id))
    assert (record.payload["reason"], record.payload["state"]) == ("moved", "closed")
    assert results.calls == []


# ── A late result for a match played in time ─────────────────────────────────────────


#: When the first late read falls due after a void at one minute past the deadline.
DUE = DEADLINE + LATE_RESULT_EVERY + timedelta(minutes=2)


async def void_at_deadline(results, fixture=0):
    f = results.fantasy
    await pick(f, 1, fixture)
    say(results, fixture, "pending")
    await settle(results, SATURDAY_EVENING)
    assert (await run_deadline(results, DEADLINE + timedelta(minutes=1)))[0] == 1
    assert (await own_picks(f))[1].status == "void"


@pytest.mark.asyncio
async def test_a_late_result_for_a_match_played_in_time_corrects_the_void(results):
    f = results.fantasy
    await void_at_deadline(results)
    calls = len(results.calls)
    say(results, 0, "finished")
    # The provider has only just said "not started", so the first late read waits.
    assert await run_deadline(results, DEADLINE + timedelta(hours=1)) == (0, 0)
    assert len(results.calls) == calls
    _, corrected = await run_deadline(results, DEADLINE + LATE_RESULT_EVERY + timedelta(minutes=2))
    assert corrected == 1 and len(results.calls) == calls + 1
    picks = await own_picks(f)
    assert picks[1].status == "won" and picks[1].points_awarded == WIN
    assert await events(f, f.game.id) == ["game_result", "game_corrected"]
    assert len(await sends(f, "late_result", 0)) == 1
    record = await stored(f, ProviderSnapshot, deadline_key(f.fixtures[0].id))
    assert record.payload["state"] == "corrected"
    # Nothing is read again.
    await run_deadline(results, DEADLINE + timedelta(days=1))
    assert len(results.calls) == calls + 1


@pytest.mark.asyncio
async def test_late_reads_come_every_few_hours_for_a_week_then_stop(results):
    f = results.fantasy
    await void_at_deadline(results)
    calls = len(results.calls)
    await run_deadline(results, DEADLINE + LATE_RESULT_EVERY + timedelta(minutes=2))
    assert len(results.calls) == calls + 1, "still pending: read once"
    await run_deadline(results, DEADLINE + 2 * LATE_RESULT_EVERY)
    assert len(results.calls) == calls + 1, "not again before the next read is due"
    await run_deadline(results, DEADLINE + 2 * LATE_RESULT_EVERY + timedelta(minutes=3))
    assert len(results.calls) == calls + 2
    await run_deadline(results, DEADLINE + timedelta(days=7, minutes=1))
    assert len(results.calls) == calls + 2, "the week is up: closed without a read"
    record = await stored(f, ProviderSnapshot, deadline_key(f.fixtures[0].id))
    assert record.payload["state"] == "expired"
    assert (await own_picks(f))[1].status == "void"


class DatedResults:
    """The synthetic provider, saying when each event kicked off."""

    def __init__(self, results, dates):
        self.results, self.dates = results, dates
        self.inner = results.provider._client._transport.handler

    async def dispatch(self, request):
        response = await self.inner(request)
        event = request.url.path.rsplit("/", 1)[-1]
        if event in self.dates:
            body = response.json()
            body["date"] = self.dates[event].isoformat() + "Z"
            return httpx.Response(response.status_code, json=body)
        return response


@pytest.mark.asyncio
async def test_a_result_for_a_match_moved_to_a_later_day_stays_void(results):
    f = results.fantasy
    await void_at_deadline(results)
    say(results, 0, "finished")
    dated = DatedResults(
        results, {f.fixtures[0].provider_event_id: DEADLINE + timedelta(days=1, hours=19)}
    )
    results.provider._client._transport.handler = dated.dispatch
    _, corrected = await run_deadline(results, DUE)
    assert corrected == 0
    assert (await own_picks(f))[1].status == "void"
    record = await stored(f, ProviderSnapshot, deadline_key(f.fixtures[0].id))
    assert record.payload["state"] == "played_late"
    assert await sends(f, "late_result", 0) == []


@pytest.mark.asyncio
async def test_a_provider_void_after_the_deadline_closes_the_watch(results):
    f = results.fantasy
    await void_at_deadline(results)
    say(results, 0, "postponed")
    await run_deadline(results, DUE)
    record = await stored(f, ProviderSnapshot, deadline_key(f.fixtures[0].id))
    assert record.payload["state"] == "confirmed_void"
    assert (await own_picks(f))[1].status == "void"


@pytest.mark.asyncio
async def test_the_owners_own_result_since_the_void_stands(results):
    f = results.fantasy
    await void_at_deadline(results)
    async with f.sessions() as db, db.begin():
        await advance_generation(db, f.fixtures[0].id, DEADLINE + timedelta(minutes=1))
    say(results, 0, "finished")
    _, corrected = await run_deadline(results, DUE)
    assert corrected == 0 and (await own_picks(f))[1].status == "void"
    record = await stored(f, ProviderSnapshot, deadline_key(f.fixtures[0].id))
    assert record.payload["state"] == "superseded"


@pytest.mark.asyncio
async def test_a_late_result_with_no_score_after_90_minutes_waits_for_a_person(
    results, monkeypatch
):
    """Batch 295: played in time, but after extra time and with no 90-minute score, so
    there is nothing to correct the void on. It stays void until an admin enters that
    score, the admins hear once, and the watch carries on."""
    f = results.fantasy
    await void_at_deadline(results)
    await settlement_tests.site_admin(f, monkeypatch)
    sent = hold_tests.capture_pushes(monkeypatch)
    say(results, 0, "finished")
    hold_tests.extra_time_only(results, 0)
    calls = len(results.calls)

    _, corrected = await run_deadline(results, DUE)
    assert corrected == 0 and len(results.calls) == calls + 1
    assert (await own_picks(f))[1].status == "void"
    record = await stored(f, ProviderSnapshot, deadline_key(f.fixtures[0].id))
    assert record.payload["state"] == "watching"
    assert len(await sends(f, "result_held", 0)) == 1
    assert await sends(f, "late_result", 0) == []
    told = [entry for entry in sent if "Home 0 v Away 0" in entry[2]]
    assert [(user, title) for user, title, *_ in told] == [(f.players[0].id, hold_tests.HELD_TITLE)]

    # The next late read finds the same: still void, and nobody is told twice.
    await run_deadline(results, DUE + LATE_RESULT_EVERY + timedelta(minutes=3))
    assert len(results.calls) == calls + 2
    assert (await own_picks(f))[1].status == "void"
    assert len(await sends(f, "result_held", 0)) == 1
    assert [entry for entry in sent if "Home 0 v Away 0" in entry[2]] == told


# ── SX289-06: an unused reserve stops holding the week open ──────────────────────────


@pytest.mark.asyncio
async def test_an_unused_reserve_no_longer_holds_the_week_open(results):
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, 2, 1)
    await pick(f, RESERVE, 7)  # Sunday 23:59, no result until Monday
    await settle(results, london_utc(WEEK + timedelta(days=1), 22))
    picks = await own_picks(f)
    assert picks[1].status == picks[2].status == "won" and picks[RESERVE].status == "pending"
    assert picks[RESERVE].points_awarded == 0 and picks[RESERVE].covers_slot is None
    await settle(results, DEADLINE + timedelta(minutes=1))
    game = await stored(f, TwoGame, f.game.id)
    assert game.finalized_at is not None and game.result_status == "scored"
    view = (await f.request("GET", path=f.path)).json()
    assert view["reserve"]["pick"]["reserve_state"] == "not_needed"
    assert view["result"]["status"] == "scored" and view["result"]["points"] == 2 * WIN
    # The reserve's own result, landing later, changes nothing and re-announces nothing.
    await settle(results, london_utc(WEEK + timedelta(days=2), 2, 5))
    assert (await own_picks(f))[RESERVE].status == "won"
    assert (await own_picks(f))[RESERVE].points_awarded == 0
    assert await events(f, f.game.id) == ["game_result"]


@pytest.mark.asyncio
async def test_a_reserve_still_holds_the_week_while_a_starter_is_void(results):
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, RESERVE, 7)
    say(results, 0, "postponed")
    await settle(results, DEADLINE + timedelta(minutes=1))
    picks = await own_picks(f)
    assert picks[1].status == "void" and picks[RESERVE].status == "pending"
    game = await stored(f, TwoGame, f.game.id)
    assert game.finalized_at is None
    await settle(results, london_utc(WEEK + timedelta(days=2), 2, 5))
    picks = await own_picks(f)
    assert picks[RESERVE].covers_slot == 1 and picks[RESERVE].points_awarded == WIN


@pytest.mark.asyncio
async def test_a_correction_that_voids_a_starter_brings_a_settled_out_reserve_back(results):
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, RESERVE, 7)
    await settle(results, DEADLINE + timedelta(minutes=1))
    assert (await stored(f, TwoGame, f.game.id)).finalized_at is not None
    async with f.sessions() as db, db.begin():
        await db.execute(
            update(FantasyPick)
            .where(FantasyPick.game_id == f.game.id, FantasyPick.slot == 1)
            .values(status="void", points_awarded=0)
        )
        await recompute_game(db, f.game.id, DEADLINE + timedelta(minutes=2))
    view = (await f.request("GET", path=f.path)).json()
    assert view["reserve"]["pick"]["reserve_state"] == "pending"
    assert view["result"]["status"] == "pending"


# ── UX290-01: "A result is late" ─────────────────────────────────────────────────────


async def home_card(f, kind):
    home = await f.request("GET", path="/api/v1/me/games")
    assert home.status_code == 200, home.text
    league = next(row for row in home.json()["leagues"] if row["league_id"] == str(f.league.id))
    return next(card for card in league["games"] if card["game_kind"] == kind)


@pytest.mark.asyncio
async def test_a_result_four_hours_late_says_so_on_home_and_both_games(home_reads):
    results = home_reads
    f = results.fantasy
    await pick(f, 1, 0)
    await group_pick(f, 0)
    say(results, 0, "pending")
    kickoff = f.fixtures[0].kickoff_utc
    await settle(results, kickoff + RESULT_LATE_AFTER - timedelta(minutes=1))
    fantasy_view = (await f.request("GET", path=f.path)).json()
    group_view = (await f.request("GET", path=f.path.replace("fantasy", "group"))).json()
    assert "late" not in fantasy_view["result"] and "late" not in group_view["result"]
    assert "late" not in (await home_card(f, "fantasy"))["result"]
    f.source.clock.now = kickoff + RESULT_LATE_AFTER
    fantasy_view = (await f.request("GET", path=f.path)).json()
    group_view = (await f.request("GET", path=f.path.replace("fantasy", "group"))).json()
    assert fantasy_view["result"]["late"] is True and group_view["result"]["late"] is True
    assert (await home_card(f, "fantasy"))["result"]["late"] is True
    assert (await home_card(f, "group"))["result"]["late"] is True
    # Once the result is in, the line goes.
    say(results, 0, "finished")
    await settle(results, kickoff + RESULT_LATE_AFTER + timedelta(hours=1))
    assert "late" not in (await f.request("GET", path=f.path)).json()["result"]
    assert "late" not in (await home_card(f, "group"))["result"]


@pytest.mark.asyncio
async def test_a_settled_out_reserve_never_makes_a_week_look_late(results):
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, RESERVE, 2)
    say(results, 2, "pending")
    await settle(results, f.fixtures[0].kickoff_utc + timedelta(hours=5))
    picks = await own_picks(f)
    assert picks[1].status == "won" and picks[RESERVE].status == "pending"
    assert "late" not in (await f.request("GET", path=f.path)).json()["result"]


def test_deadline_key_is_per_fixture():
    one, two = uuid.uuid4(), uuid.uuid4()
    assert deadline_key(one) != deadline_key(two)
    assert deadline_key(one).startswith("deadline-void:v1:")


@pytest.mark.asyncio
async def test_a_watch_with_nothing_left_void_closes_without_a_read(results):
    f = results.fantasy
    await void_at_deadline(results)
    calls = len(results.calls)
    async with f.sessions() as db, db.begin():
        await db.execute(
            update(FantasyPick)
            .where(FantasyPick.game_id == f.game.id, FantasyPick.slot == 1)
            .values(status="lost", points_awarded=0)
        )
    await run_deadline(results, DUE)
    assert len(results.calls) == calls
    record = await stored(f, ProviderSnapshot, deadline_key(f.fixtures[0].id))
    assert record.payload["state"] == "nothing_to_correct"


@pytest.mark.asyncio
async def test_the_api_says_it_applies_the_void_rule(home_reads):
    """The web states the rule only when the API it talks to says so (it ships first)."""
    f = home_reads.fantasy
    assert (await f.request("GET", path=f.path)).json()["void_rule"] is True
    assert (await home_card(f, "fantasy"))["void_rule"] is True
    assert (await home_card(f, "group"))["void_rule"] is True
