"""Batch 283: the Fantasy reserve, a 7th pick that covers one void starter.

The owner's rules (23 Dec 2026): the reserve covers one void starter only; it scores only
when a starter is void and its own match is not; it never fills an empty slot; it is
optional. It follows every pick rule, swaps with a starter before the lock, is seen by
others from the lock, and an unused reserve counts nowhere in the stats.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select, update

from src.config import settings
from src.models.league import League
from src.models.notification import AuditLog, MemberNotification
from src.models.two_game import (
    FantasyPick,
    GameOperation,
    ProviderAttempt,
    ProviderSnapshot,
    TwoGame,
    TwoGameFixture,
    WeeklyFeeObligation,
)
from src.routers import two_game_reads as read_routes
from src.services.scoring import standings
from src.services.two_game_events import deliver_events
from src.services.two_game_reads import GameReads
from src.services.two_game_results import recompute_game
from src.services.two_game_settlement import result_key
from src.services.two_game_storage import london_utc
from src.services.weekly_fees import bill_all
from tests import test_two_game_fantasy as entry_tests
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


@pytest.fixture(autouse=True)
def reserve_on(monkeypatch):
    monkeypatch.setattr(settings, "fantasy_reserve_from", WEEK)


def postpone(results, *fixtures):
    for index in fixtures:
        results.statuses[results.fantasy.fixtures[index].provider_event_id] = "postponed"


async def pick(f, slot, fixture, *, outcome="HOME", odds="2.1500", player=0):
    saved = await f.save(slot, f.body(fixture, outcome=outcome, odds=odds), player=player)
    assert saved.status_code == 200, saved.text
    return saved.json()


async def settle(results, when=None):
    f = results.fantasy
    f.source.clock.now = when or london_utc(WEEK + timedelta(days=2), 2, 5)
    await results.worker().run()


async def own_picks(f, player=0):
    async with f.sessions() as db:
        rows = await db.scalars(
            select(FantasyPick)
            .where(FantasyPick.game_id == f.game.id, FantasyPick.player_id == f.players[player].id)
            .order_by(FantasyPick.slot)
        )
        return {row.slot: row for row in rows}


async def total(f, player=0):
    async with f.sessions() as db:
        table = await standings(db, f.league.id, season=2026)
    return next(row for row in table if row.player_id == str(f.players[player].id))


async def view(f, player=0):
    response = await f.request("GET", path=f.path, player=player)
    assert response.status_code == 200, response.text
    return response.json()


# ── Settlement: the four confirmed rules ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_reserve_replaces_a_void_starter(results):
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, 2, 1)
    await pick(f, RESERVE, 2)
    postpone(results, 0)
    await settle(results)
    picks = await own_picks(f)
    assert picks[1].status == "void" and picks[1].points_awarded == 0
    assert picks[RESERVE].status == "won" and picks[RESERVE].covers_slot == 1
    assert picks[RESERVE].points_awarded == WIN
    assert (await total(f)).total_points == 2 * WIN
    week = await view(f)
    reserve = week["reserve"]["pick"]
    assert reserve["is_reserve"] and reserve["covers_slot"] == 1
    assert reserve["reserve_state"] == "came_in" and reserve["points"] == WIN
    assert week["result"]["points"] == 2 * WIN and week["result"]["status"] == "scored"


@pytest.mark.asyncio
async def test_two_void_starters_only_one_is_covered(results):
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, 2, 1)
    await pick(f, 3, 3)
    await pick(f, RESERVE, 2)
    postpone(results, 0, 1)
    await settle(results)
    picks = await own_picks(f)
    assert picks[RESERVE].covers_slot == 1, "the lower-numbered void starter"
    assert [picks[slot].points_awarded for slot in (1, 2, 3, RESERVE)] == [0, 0, WIN, WIN]
    assert (await total(f)).total_points == 2 * WIN


@pytest.mark.asyncio
async def test_reserve_whose_own_match_is_void_scores_nothing(results):
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, 2, 1)
    await pick(f, RESERVE, 2)
    postpone(results, 0, 2)
    await settle(results)
    picks = await own_picks(f)
    assert picks[RESERVE].status == "void" and picks[RESERVE].covers_slot is None
    assert picks[RESERVE].points_awarded == 0
    assert (await total(f)).total_points == WIN
    assert (await view(f))["reserve"]["pick"]["reserve_state"] == "not_needed"


@pytest.mark.asyncio
async def test_all_starters_played_so_a_winning_reserve_scores_nothing(results):
    f = results.fantasy
    for slot in range(1, 7):
        await pick(f, slot, slot - 1)
    await pick(f, RESERVE, 6)
    await settle(results)
    picks = await own_picks(f)
    assert picks[RESERVE].status == "won"
    assert picks[RESERVE].points_awarded == 0 and picks[RESERVE].covers_slot is None
    own = await total(f)
    assert own.total_points == 6 * WIN
    # Rule 8: the unused reserve is no pick in the stats, though it won.
    assert (own.picks_played, own.picks_won, own.best_return) == (6, 6, WIN)
    week = await view(f)
    assert week["reserve"]["pick"]["reserve_state"] == "not_needed"
    assert week["result"]["points"] == 6 * WIN and week["result"]["status"] == "scored"
    profile = await f.request(
        "GET", path=f"/api/v1/leagues/{f.league.slug}/players/{f.players[0].id}/profile"
    )
    assert profile.status_code == 200, profile.text
    assert sorted(leg["slot"] for leg in profile.json()["history"]) == [1, 2, 3, 4, 5, 6]


@pytest.mark.asyncio
async def test_reserve_never_fills_an_empty_starter_slot(results):
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, RESERVE, 2)
    await settle(results)
    picks = await own_picks(f)
    assert set(picks) == {1, RESERVE}
    assert picks[RESERVE].points_awarded == 0 and picks[RESERVE].covers_slot is None
    own = await total(f)
    assert (own.total_points, own.picks_played) == (WIN, 1)


@pytest.mark.asyncio
async def test_reserve_waits_for_a_later_starter_then_comes_in(results):
    """The reserve's result can land first; a Sunday starter voided on Monday brings it in."""
    f = results.fantasy
    await pick(f, 1, 7)  # Sunday 23:59
    await pick(f, RESERVE, 0)  # Saturday 15:00
    await settle(results, london_utc(WEEK, 18))
    picks = await own_picks(f)
    assert picks[RESERVE].status == "won" and picks[RESERVE].points_awarded == 0
    assert (await view(f))["reserve"]["pick"]["reserve_state"] == "pending"
    postpone(results, 7)
    await settle(results)
    picks = await own_picks(f)
    assert picks[1].status == "void" and picks[RESERVE].covers_slot == 1
    assert (await total(f)).total_points == WIN


@pytest.mark.asyncio
async def test_a_corrected_starter_takes_the_reserve_back_out(results):
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, RESERVE, 2)
    postpone(results, 0)
    await settle(results)
    assert (await total(f)).total_points == WIN
    async with f.sessions() as db, db.begin():
        await db.execute(
            update(FantasyPick)
            .where(FantasyPick.game_id == f.game.id, FantasyPick.slot == 1)
            .values(status="lost", points_awarded=0)
        )
        await recompute_game(db, f.game.id, f.source.clock.now)
    picks = await own_picks(f)
    assert picks[RESERVE].covers_slot is None and picks[RESERVE].points_awarded == 0
    own = await total(f)
    assert (own.total_points, own.picks_played, own.picks_won) == (0, 1, 0)
    async with f.sessions() as db:
        snapshot = await db.get(ProviderSnapshot, f"game-result:v1:{f.game.id}")
    member = snapshot.payload["members"][0]
    assert member["weekly_points"] == 0 and member["reserve"]["state"] == "not_needed"


@pytest.mark.asyncio
async def test_a_reserve_that_came_in_counts_as_a_normal_pick(results):
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, RESERVE, 2, outcome="AWAY", odds="4.0000")
    postpone(results, 0)
    await settle(results)
    picks = await own_picks(f)
    assert picks[RESERVE].status == "lost" and picks[RESERVE].covers_slot == 1
    own = await total(f)
    # A void starter is a pick that never ran, as before; the reserve that came in ran.
    assert (own.total_points, own.picks_played, own.picks_priced, own.picks_won) == (0, 1, 1, 0)


@pytest.mark.asyncio
async def test_a_week_without_a_reserve_reads_and_hashes_exactly_as_before(results):
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, 2, 1)
    postpone(results, 1)
    await settle(results)
    async with f.sessions() as db, db.begin():
        snapshot = await db.get(ProviderSnapshot, f"game-result:v1:{f.game.id}")
        member = snapshot.payload["members"][0]
        assert set(member) == {
            "player_id",
            "entered",
            "slots_filled",
            "entry_result",
            "weekly_points",
            "pending",
            "won",
            "lost",
            "void",
        }
        keys = sorted(["pick_id", "player_id", "slot", "status", "points"])
        assert [sorted(leg) for leg in snapshot.payload["legs"]] == [keys, keys]
        version = snapshot.payload["signature"]
        assert not await recompute_game(db, f.game.id, f.source.clock.now)
        assert (await db.get(ProviderSnapshot, snapshot.key)).payload["signature"] == version
    week = await view(f)
    assert all("is_reserve" not in entry["pick"] for entry in week["slots"] if entry["pick"])
    assert week["result"]["points"] == WIN and (await total(f)).total_points == WIN


# ── Entry: the reserve follows every pick rule ───────────────────────────────────────


@pytest.mark.asyncio
async def test_reserve_saves_beside_six_starters_and_is_optional(fantasy):
    f = fantasy
    empty = await view(f)
    assert empty["reserve_available"] and empty["reserve"]["slot"] == RESERVE
    assert empty["reserve"]["pick"] is None and len(empty["slots"]) == 6
    saved = await pick(f, RESERVE, 2)
    assert saved["slot"] == RESERVE and saved["pick"]["is_reserve"]
    assert saved["pick"]["reserve_state"] == "pending"
    week = await view(f)
    assert week["progress"] == dict(filled_count=0, slot_count=6, partial=False)
    assert week["reserve"]["pick"]["frozen_odds"] == "2.1500"
    removed = await f.request(
        "DELETE",
        slot=RESERVE,
        body=dict(expected_revision=1, operation_id=str(uuid.uuid4())),
    )
    assert removed.status_code == 200, removed.text
    assert (await view(f))["reserve"]["pick"] is None


@pytest.mark.asyncio
async def test_reserve_cannot_be_a_starters_match(fantasy):
    f = fantasy
    await pick(f, 1, 0)
    duplicate = await f.save(RESERVE, f.body(0, outcome="AWAY"))
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["detail"]["code"] == "FIXTURE_ALREADY_PICKED"
    assert duplicate.json()["detail"]["occupied_slot"] == 1


@pytest.mark.asyncio
async def test_a_moved_reserve_price_needs_confirming_and_is_then_fixed(fantasy):
    f = fantasy
    f.source.price = "3.4000"
    moved = await f.save(RESERVE, f.body(2))
    assert moved.status_code == 409, moved.text
    assert moved.json()["detail"]["code"] == "PRICE_MOVED"
    assert moved.json()["detail"]["slot"] == RESERVE
    confirmed = await f.save(RESERVE, f.body(2, odds="3.4000"))
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["pick"]["frozen_odds"] == "3.4000"


@pytest.mark.asyncio
async def test_no_reserve_before_the_first_reserve_week(fantasy, monkeypatch):
    f = fantasy
    monkeypatch.setattr(settings, "fantasy_reserve_from", WEEK + timedelta(days=7))
    refused = await f.save(RESERVE, f.body(2))
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"]["code"] == "RESERVE_NOT_AVAILABLE"
    assert await f.count(WeeklyFeeObligation) == await f.count(ProviderAttempt) == 0
    week = await view(f)
    assert not week["reserve_available"] and week["reserve"] is None


@pytest.mark.asyncio
async def test_switched_off_reserve_is_an_invalid_slot_as_before(fantasy, monkeypatch):
    f = fantasy
    monkeypatch.setattr(settings, "fantasy_reserve_from", None)
    refused = await f.save(RESERVE, f.body(2))
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"]["code"] == "INVALID_SLOT"
    assert (await view(f))["reserve"] is None


# ── Swap with a starter ──────────────────────────────────────────────────────────────


async def swap(f, starter_slot, starter_revision, reserve_revision, operation_id=None):
    return await f.request(
        "POST",
        path=f.path + "/swap",
        body=dict(
            starter_slot=starter_slot,
            starter_revision=starter_revision,
            reserve_revision=reserve_revision,
            operation_id=operation_id or str(uuid.uuid4()),
        ),
    )


@pytest.mark.asyncio
async def test_swap_exchanges_reserve_and_starter_keeping_prices_and_ids(fantasy):
    f = fantasy
    starter = await pick(f, 1, 0)
    f.source.price = "3.4000"
    reserve = await pick(f, RESERVE, 2, odds="3.4000")
    reserve_body_odds = reserve["pick"]["frozen_odds"]
    calls = len(f.source.calls)
    operation = str(uuid.uuid4())
    swapped = await swap(f, 1, 1, 1, operation)
    assert swapped.status_code == 200, swapped.text
    body = swapped.json()
    assert body["starter"]["pick"]["id"] == reserve["pick"]["id"]
    assert body["starter"]["pick"]["frozen_odds"] == reserve_body_odds
    assert "is_reserve" not in body["starter"]["pick"]
    assert body["reserve"]["pick"]["id"] == starter["pick"]["id"]
    assert body["reserve"]["pick"]["frozen_odds"] == starter["pick"]["frozen_odds"]
    assert body["starter"]["revision"] == body["reserve"]["revision"] == 2
    assert len(f.source.calls) == calls, "a swap asks for no price"
    again = await swap(f, 1, 1, 1, operation)
    assert again.status_code == 200 and again.json() == body
    week = await view(f)
    assert week["slots"][0]["pick"]["fixture_id"] == str(f.fixtures[2].id)
    assert week["reserve"]["pick"]["fixture_id"] == str(f.fixtures[0].id)
    assert week["slots"][0]["revision"] == week["reserve"]["revision"] == 2
    stale = await swap(f, 1, 1, 1)
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "ENTRY_CHANGED"


@pytest.mark.asyncio
async def test_swap_moves_a_starter_into_an_empty_reserve_and_back(fantasy):
    f = fantasy
    await pick(f, 3, 0)
    to_reserve = await swap(f, 3, 1, 0)
    assert to_reserve.status_code == 200, to_reserve.text
    assert to_reserve.json()["starter"]["pick"] is None
    picks = await own_picks(f)
    assert set(picks) == {RESERVE}
    back = await swap(f, 3, 2, 1)
    assert back.status_code == 200, back.text
    assert set(await own_picks(f)) == {3}
    nothing = await swap(f, 4, 0, 2)
    assert nothing.status_code == 409 and nothing.json()["detail"]["code"] == "NOTHING_TO_SWAP"
    invalid = await swap(f, RESERVE, 0, 2)
    assert invalid.status_code == 422 and invalid.json()["detail"]["code"] == "INVALID_SLOT"


@pytest.mark.asyncio
async def test_swap_is_refused_from_the_lock(fantasy):
    f = fantasy
    await pick(f, 1, 0)
    await pick(f, RESERVE, 2)
    f.source.clock.now = london_utc(WEEK, 12)
    refused = await swap(f, 1, 1, 1)
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["code"] == "LOCKED"
    picks = await own_picks(f)
    assert picks[1].fixture_id == f.fixtures[0].id and picks[RESERVE].fixture_id == f.fixtures[2].id
    async with f.sessions() as db:
        operations = await db.scalars(
            select(GameOperation).where(GameOperation.league_id == f.league.id)
        )
        assert sorted(row.slot for row in operations) == [1, RESERVE]


# ── Others see the reserve from the lock ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_others_see_the_reserve_only_from_the_lock_marked_as_the_reserve(
    fantasy, monkeypatch
):
    f = fantasy
    monkeypatch.setattr(
        read_routes,
        "game_reads",
        lambda: GameReads(f.sessions, two_games_enabled=True, clock=f.source.clock),
    )
    await pick(f, 1, 0)
    await pick(f, RESERVE, 2)
    path = f"/api/v1/leagues/{f.league.id}/weeks/{f.parent.id}/results"

    async def alice_as_bob_sees():
        response = await f.request("GET", path=path, player=1)
        assert response.status_code == 200, response.text
        rows = {row["player_id"]: row for row in response.json()["fantasy"]["members"]}
        return rows.get(str(f.players[0].id))

    f.source.clock.now = london_utc(WEEK, 12) - timedelta(minutes=1)
    before = await alice_as_bob_sees()
    assert before is None or "picks" not in before
    assert str(f.fixtures[2].id) not in str(before)
    f.source.clock.now = london_utc(WEEK, 12)
    after = await alice_as_bob_sees()
    reserve = next(row for row in after["picks"] if row["slot"] == RESERVE)
    assert reserve["is_reserve"] and reserve["reserve_state"] == "pending"
    assert reserve["fixture_id"] == str(f.fixtures[2].id)
    starter = next(row for row in after["picks"] if row["slot"] == 1)
    assert not {"is_reserve", "covers_slot", "reserve_state"} & starter.keys()
    assert after["slots_filled"] == 1 and after["reserve"]["state"] == "pending"
    home = await f.request("GET", path="/api/v1/me/games")
    card = next(
        card
        for league in home.json()["leagues"]
        if league["league_id"] == str(f.league.id)
        for card in league["games"]
        if card["game_kind"] == "fantasy"
    )
    assert card["progress"]["slots_filled"] == 1 and len(card["slots"]) == 6
    assert card["reserve_available"] and card["reserve"]["pick"]["is_reserve"]


@pytest.mark.asyncio
async def test_reserve_price_is_the_saved_one_after_the_price_moves(fantasy):
    f = fantasy
    await pick(f, RESERVE, 2)
    f.source.price = "5.0000"
    async with f.sessions() as db:
        saved = await db.scalar(
            select(FantasyPick.frozen_odds).where(
                FantasyPick.game_id == f.game.id, FantasyPick.slot == RESERVE
            )
        )
    assert saved == Decimal("2.1500")
    assert (await view(f))["reserve"]["pick"]["frozen_odds"] == "2.1500"


# ── Batch 304: a fixture correction weighs a reserve by its effective points ─────────


async def unused_winning_reserve(results):
    """Six starters who all played, and a reserve on fixture 6 that won but was never needed."""
    f = results.fantasy
    for slot in range(1, 7):
        await pick(f, slot, slot - 1)
    await pick(f, RESERVE, 6)
    await settle(results)
    picks = await own_picks(f)
    assert (picks[RESERVE].status, picks[RESERVE].points_awarded) == ("won", 0)
    return f


async def correct(f, monkeypatch, *, home, away, fixture=6):
    response = await settlement_tests.admin_correction(
        f, monkeypatch, fixture=fixture, home=home, away=away
    )
    assert response.status_code == 200, response.text
    return response.json()


async def audits(f, fixture=6):
    async with f.sessions() as db:
        return await db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.target_id == f.fixtures[fixture].id)
        )


@pytest.mark.asyncio
async def test_a_correction_that_leaves_an_unused_reserve_alone_reports_no_change(
    results, monkeypatch
):
    """SX289-04: an unused reserve that won holds 0, its effective points.

    Weighed raw, a correction on its match saw "0 → 22": it listed the reserve as changed in
    the admin's answer and in the league's audit log, and the reserve rule then put it back
    to 0. A new score with the same outcome changes nothing about the reserve, so nothing is
    listed and nothing is audited.
    """
    f = await unused_winning_reserve(results)
    body = await correct(f, monkeypatch, home=3, away=1)
    assert body["picks_checked"] == 1
    assert body["fantasy_changed"] == [] and body["leagues_audited"] == []
    assert await audits(f) == 0
    picks = await own_picks(f)
    assert (picks[RESERVE].status, picks[RESERVE].points_awarded) == ("won", 0)
    assert picks[RESERVE].covers_slot is None
    assert (await total(f)).total_points == 6 * WIN


@pytest.mark.asyncio
async def test_a_repeated_correction_on_a_reserves_match_changes_nothing(results, monkeypatch):
    """The handler's promise holds with a reserve on the match: a repeat lists nothing, audits
    nothing, and publishes no new version of the result or of the week."""
    f = await unused_winning_reserve(results)
    await correct(f, monkeypatch, home=3, away=1)
    async with f.sessions() as db:
        generation = (await db.get(ProviderSnapshot, result_key(f.fixtures[6].id))).payload[
            "generation"
        ]
        version = (await db.get(TwoGame, f.game.id)).result_version
    before = await audits(f)
    again = await correct(f, monkeypatch, home=3, away=1)
    assert again["fantasy_changed"] == [] and again["leagues_audited"] == []
    assert await audits(f) == before
    async with f.sessions() as db:
        assert (await db.get(ProviderSnapshot, result_key(f.fixtures[6].id))).payload[
            "generation"
        ] == generation
        assert (await db.get(TwoGame, f.game.id)).result_version == version


@pytest.mark.asyncio
async def test_an_unused_reserve_whose_result_changes_reports_the_points_it_holds(
    results, monkeypatch
):
    """Still listed when its own result moves, won to lost, with the points it holds: 0 to 0,
    never the 22 it did not score."""
    f = await unused_winning_reserve(results)
    body = await correct(f, monkeypatch, home=0, away=2)
    assert [
        (row["slot"], row["status_before"], row["status"], row["points_before"], row["points"])
        for row in body["fantasy_changed"]
    ] == [(RESERVE, "won", "lost", 0, 0)]
    assert len(body["leagues_audited"]) == 1 and await audits(f) == 1
    picks = await own_picks(f)
    assert (picks[RESERVE].status, picks[RESERVE].points_awarded) == ("lost", 0)
    assert (await total(f)).total_points == 6 * WIN


@pytest.mark.asyncio
async def test_a_reserve_in_use_is_still_weighed_by_its_own_result(results, monkeypatch):
    """A reserve covering a void starter scores its own result, so a correction that keeps it
    winning lists nothing, and one that turns it into a loss lists 22 to 0."""
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, RESERVE, 2)
    postpone(results, 0)
    await settle(results)
    assert (await own_picks(f))[RESERVE].points_awarded == WIN
    kept = await correct(f, monkeypatch, fixture=2, home=3, away=1)
    assert kept["fantasy_changed"] == []
    lost = await correct(f, monkeypatch, fixture=2, home=0, away=2)
    assert [
        (row["slot"], row["points_before"], row["points"]) for row in lost["fantasy_changed"]
    ] == [(RESERVE, WIN, 0)]
    picks = await own_picks(f)
    # A reserve that lost still came in for the void starter; it scores its own 0.
    assert (picks[RESERVE].status, picks[RESERVE].points_awarded) == ("lost", 0)
    assert picks[RESERVE].covers_slot == 1
    assert (await total(f)).total_points == 0


# ── Batch 312: a correction also reports the reserve it brings in, or sends back out ─


async def enter(f, monkeypatch, fixture, **result):
    """A site admin corrects one match, by score or as not played."""
    await settlement_tests.site_admin(f, monkeypatch)
    response = await f.request(
        "POST",
        path=f"/api/v1/admin/fixtures/{f.fixtures[fixture].id}/correct",
        body=dict(result, reason="Synthetic reserve correction"),
    )
    assert response.status_code == 200, response.text
    return response.json()


PRICE = {"HOME": "2.1500", "AWAY": "4.0000"}
VOID = dict(void=True)
HOME_WIN = dict(home_goals=2, away_goals=0)
AWAY_WIN = dict(home_goals=0, away_goals=2)


async def lines(f, rows):
    """Each listed pick as (member, slot, status before, after, points before, after)."""
    async with f.sessions() as db:
        owners = dict(
            (
                await db.execute(
                    select(FantasyPick.id, FantasyPick.player_id).where(
                        FantasyPick.id.in_([uuid.UUID(row["pick_id"]) for row in rows])
                    )
                )
            ).all()
        )
    member = {player.id: index for index, player in enumerate(f.players)}
    listed = [
        (
            member[owners[uuid.UUID(row["pick_id"])]],
            row["slot"],
            row["status_before"],
            row["status"],
            row["points_before"],
            row["points"],
        )
        for row in rows
    ]
    assert len(listed) == len(set(listed)) == len({row["pick_id"] for row in rows})
    return sorted(listed)


async def audit_rows(f, fixture, league=None):
    async with f.sessions() as db:
        rows = await db.scalars(
            select(AuditLog)
            .where(
                AuditLog.target_id == f.fixtures[fixture].id,
                AuditLog.changes["league_id"].astext == str((league or f.league).id),
            )
            .order_by(AuditLog.timestamp, AuditLog.id)
        )
        return [row.changes["picks"] for row in rows]


async def versions(f, fixture):
    async with f.sessions() as db:
        truth = await db.get(ProviderSnapshot, result_key(f.fixtures[fixture].id))
        return truth.payload["generation"], (await db.get(TwoGame, f.game.id)).result_version


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("outcome", "status", "worth"), [("HOME", "won", WIN), ("AWAY", "lost", 0)]
)
async def test_a_correction_lists_the_reserve_it_brings_in_and_the_undo_lists_it_going_out(
    results, monkeypatch, outcome, status, worth
):
    """In the admin's answer and the league's audit row alike, once each, and a losing
    reserve that comes in is still listed, 0 to 0."""
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, 2, 1)
    await pick(f, RESERVE, 2, outcome=outcome, odds=PRICE[outcome])
    await settle(results)
    assert (await total(f)).total_points == 2 * WIN

    voided = await enter(f, monkeypatch, 0, **VOID)
    assert await lines(f, voided["fantasy_changed"]) == [
        (0, 1, "won", "void", WIN, 0),
        (0, RESERVE, status, status, 0, worth),
    ]
    starter, reserve = voided["fantasy_changed"]
    assert starter.keys() == reserve.keys()
    assert {key: reserve[key] for key in ("league_slug", "week_id", "game_id")} == {
        key: starter[key] for key in ("league_slug", "week_id", "game_id")
    }
    assert voided["leagues_audited"] == [f.league.slug] and voided["picks_checked"] == 1
    assert await audit_rows(f, 0) == [voided["fantasy_changed"]]
    assert (await own_picks(f))[RESERVE].covers_slot == 1
    assert (await total(f)).total_points == WIN + worth

    undone = await enter(f, monkeypatch, 0, **HOME_WIN)
    assert await lines(f, undone["fantasy_changed"]) == [
        (0, 1, "void", "won", 0, WIN),
        (0, RESERVE, status, status, worth, 0),
    ]
    # Two rows committed at one pretend moment, so they are compared without an order.
    recorded = await audit_rows(f, 0)
    assert len(recorded) == 2 and undone["fantasy_changed"] in recorded
    assert (await own_picks(f))[RESERVE].covers_slot is None
    assert (await total(f)).total_points == 2 * WIN


@pytest.mark.asyncio
async def test_the_same_correction_twice_reports_no_reserve_the_second_time(results, monkeypatch):
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, RESERVE, 2)
    await settle(results)
    for number, result in enumerate((VOID, HOME_WIN), 1):
        first = await enter(f, monkeypatch, 0, **result)
        assert len(first["fantasy_changed"]) == 2
        held = await versions(f, 0)
        again = await enter(f, monkeypatch, 0, **result)
        assert again["fantasy_changed"] == [] and again["leagues_audited"] == []
        assert not again["delivery_pending"]
        assert len(await audit_rows(f, 0)) == number
        assert await versions(f, 0) == held


@pytest.mark.asyncio
async def test_only_the_member_whose_reserve_moved_has_it_listed(results, monkeypatch):
    """One correction voids a starter of two members, and only one of them has a reserve; a
    third member's reserve, whose own starters all played, stays out of it."""
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, RESERVE, 2)
    await pick(f, 4, 0, player=1)
    await pick(f, 1, 1, player=2)
    await pick(f, RESERVE, 3, player=2)
    await settle(results)
    body = await enter(f, monkeypatch, 0, **VOID)
    assert body["picks_checked"] == 2
    assert await lines(f, body["fantasy_changed"]) == [
        (0, 1, "won", "void", WIN, 0),
        (0, RESERVE, "won", "won", 0, WIN),
        (1, 4, "won", "void", WIN, 0),
    ]
    assert await audit_rows(f, 0) == [body["fantasy_changed"]]
    assert [(await total(f, player)).total_points for player in range(3)] == [WIN, 0, WIN]


@pytest.mark.asyncio
async def test_a_reserve_on_the_corrected_match_keeps_one_line_with_its_final_points(
    results, monkeypatch
):
    """The corrected match is one member's reserve and another member's starter, and the
    other member's own reserve is on a different match."""
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, RESERVE, 2)
    await pick(f, 1, 2, player=1)
    await pick(f, RESERVE, 3, player=1)
    postpone(results, 0)
    await settle(results)
    assert (await own_picks(f))[RESERVE].covers_slot == 1

    voided = await enter(f, monkeypatch, 2, **VOID)
    assert await lines(f, voided["fantasy_changed"]) == [
        (0, RESERVE, "won", "void", WIN, 0),
        (1, 1, "won", "void", WIN, 0),
        (1, RESERVE, "won", "won", 0, WIN),
    ]
    assert await audit_rows(f, 2) == [voided["fantasy_changed"]]
    assert (await own_picks(f))[RESERVE].covers_slot is None
    assert [(await total(f, player)).total_points for player in (0, 1)] == [0, WIN]

    undone = await enter(f, monkeypatch, 2, **HOME_WIN)
    assert await lines(f, undone["fantasy_changed"]) == [
        (0, RESERVE, "void", "won", 0, WIN),
        (1, 1, "void", "won", 0, WIN),
        (1, RESERVE, "won", "won", WIN, 0),
    ]
    assert [(await total(f, player)).total_points for player in (0, 1)] == [WIN, WIN]


@pytest.mark.asyncio
async def test_a_pending_reserve_is_not_listed_until_it_counts(results, monkeypatch):
    """A Sunday reserve that had settled out holds 0; the void puts it back in play, so it
    holds nothing yet. It does not count before or after, so it has no line."""
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, RESERVE, 7)  # Sunday 23:59
    await settle(results, london_utc(WEEK, 18))
    assert (await own_picks(f))[RESERVE].points_awarded == 0
    voided = await enter(f, monkeypatch, 0, **VOID)
    assert await lines(f, voided["fantasy_changed"]) == [(0, 1, "won", "void", WIN, 0)]
    reserve = (await own_picks(f))[RESERVE]
    assert (reserve.status, reserve.points_awarded, reserve.covers_slot) == ("pending", None, None)
    undone = await enter(f, monkeypatch, 0, **HOME_WIN)
    assert await lines(f, undone["fantasy_changed"]) == [(0, 1, "void", "won", 0, WIN)]
    assert (await own_picks(f))[RESERVE].points_awarded == 0


@pytest.mark.asyncio
async def test_a_reserve_that_only_covers_another_starter_is_not_listed(results, monkeypatch):
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, 2, 1)
    await pick(f, RESERVE, 2)
    postpone(results, 1)
    await settle(results)
    assert (await own_picks(f))[RESERVE].covers_slot == 2
    body = await enter(f, monkeypatch, 0, **VOID)
    assert await lines(f, body["fantasy_changed"]) == [(0, 1, "won", "void", WIN, 0)]
    reserve = (await own_picks(f))[RESERVE]
    assert (reserve.covers_slot, reserve.points_awarded) == (1, WIN)


@pytest.mark.asyncio
async def test_each_league_records_its_own_reserve_and_a_deleted_league_none(results, monkeypatch):
    """Two leagues share the corrected match and each brings a reserve in."""
    f = results.fantasy
    await pick(f, 1, 0)
    await pick(f, RESERVE, 2)
    league, parent, game, _ = await entry_tests.additional_week(f, WEEK, another_league=True)
    async with f.sessions() as db, db.begin():
        for slot, fixture in ((1, 0), (RESERVE, 3)):
            db.add(TwoGameFixture(game_id=game.id, fixture_id=f.fixtures[fixture].id))
            await db.flush()
            db.add(
                FantasyPick(
                    league_id=league.id,
                    week_id=parent.id,
                    game_id=game.id,
                    fixture_id=f.fixtures[fixture].id,
                    player_id=f.players[0].id,
                    slot=slot,
                    market="MATCH_ODDS",
                    outcome="HOME",
                    runner_name=f.fixtures[fixture].home,
                    frozen_odds=Decimal("3.0000"),
                    quoted_at=f.source.clock.now,
                    provider="oddsapi",
                    bookmaker="Bet365",
                    operation_id=uuid.uuid4(),
                )
            )
    await settle(results)
    body = await enter(f, monkeypatch, 0, **VOID)
    assert body["leagues_audited"] == sorted([f.league.slug, league.slug])
    assert await lines(f, body["fantasy_changed"]) == [
        (0, 1, "won", "void", WIN, 0),
        (0, 1, "won", "void", 30, 0),
        (0, RESERVE, "won", "won", 0, WIN),
        (0, RESERVE, "won", "won", 0, 30),
    ]
    for own in (f.league, league):
        mine = [row for row in body["fantasy_changed"] if row["league_slug"] == own.slug]
        (recorded,) = await audit_rows(f, 0, own)
        assert [row["slot"] for row in recorded] == [1, RESERVE] and recorded == mine
    async with f.sessions() as db, db.begin():
        await db.execute(
            update(League).where(League.id == league.id).values(deleted_at=f.source.clock.now)
        )
    undone = await enter(f, monkeypatch, 0, **HOME_WIN)
    assert undone["leagues_audited"] == [f.league.slug]
    assert {row["league_slug"] for row in undone["fantasy_changed"]} == {f.league.slug}
    assert len(await audit_rows(f, 0, league)) == 1


@pytest.mark.asyncio
async def test_a_listed_reserve_changes_nothing_about_who_is_told(results, monkeypatch):
    """The members, the number of notices and their words are what they were before the
    reserve was listed: one "Result corrected" each for a correction, none for a repeat."""
    f = results.fantasy
    await bill_all(f.sessions, f.source.clock.now)  # every member is in the audience
    await pick(f, 1, 0)
    await pick(f, 2, 1)
    await pick(f, RESERVE, 2)
    await pick(f, 1, 1, player=1)
    await settle(results)

    async def told():
        await deliver_events(f.sessions, clock=f.source.clock)
        async with f.sessions() as db:
            rows = list(
                await db.scalars(
                    select(MemberNotification).where(MemberNotification.league_id == f.league.id)
                )
            )
        member = {player.id: index for index, player in enumerate(f.players)}
        return sorted(
            (member[row.user_id], row.title, row.body)
            for row in rows
            if row.kind == "game_corrected"
        )

    assert await told() == []
    body = await enter(f, monkeypatch, 0, **VOID)
    assert body["members_told"] == 0 and body["delivery_pending"]
    assert (await own_picks(f))[RESERVE].covers_slot == 1
    first = [
        (
            0,
            "Weekend fantasy",
            "Result corrected. Weekend fantasy, 21 Nov: 44 points from 2 picks.",
        ),
        (1, "Weekend fantasy", "Result corrected. Weekend fantasy, 21 Nov: 22 points from 1 pick."),
        (2, "Weekend fantasy", "Result corrected. Weekend fantasy, 21 Nov: no entry."),
    ]
    assert await told() == first
    await enter(f, monkeypatch, 0, **VOID)
    assert await told() == first


@pytest.mark.asyncio
async def test_every_correction_lists_exactly_the_picks_whose_result_or_use_changed(
    results, monkeypatch
):
    """A run of corrections over three members, checked each time against the owner's rule
    worked out here from the statuses alone, and against what the picks held before."""
    f = results.fantasy
    worth = {}
    for player, week in enumerate(
        (
            {1: (0, "HOME"), 2: (1, "HOME"), 3: (3, "AWAY"), RESERVE: (2, "HOME")},
            {1: (2, "AWAY"), 2: (4, "HOME"), RESERVE: (0, "HOME")},
            {3: (1, "HOME"), 5: (2, "HOME"), RESERVE: (4, "AWAY")},
        )
    ):
        for slot, (fixture, outcome) in week.items():
            await pick(f, slot, fixture, outcome=outcome, odds=PRICE[outcome], player=player)
            worth[(player, slot)] = {"HOME": WIN, "AWAY": 40}[outcome]
    await settle(results)

    async def held():
        async with f.sessions() as db:
            rows = list(
                await db.scalars(select(FantasyPick).where(FantasyPick.game_id == f.game.id))
            )
        member = {player.id: index for index, player in enumerate(f.players)}
        return {
            (member[row.player_id], row.slot): (row.status, row.points_awarded, row.covers_slot)
            for row in rows
        }

    before = await held()
    for fixture, result in (
        (0, VOID),
        (1, VOID),
        (2, VOID),
        (2, AWAY_WIN),
        (4, VOID),
        (0, HOME_WIN),
        (4, HOME_WIN),
        (4, HOME_WIN),
        (1, AWAY_WIN),
        (3, VOID),
        (2, HOME_WIN),
    ):
        body = await enter(f, monkeypatch, fixture, **result)
        after = await held()
        expected_lines = []
        for (player, slot), (status, points, covers) in after.items():
            starters = {
                other: after[(player, other)][0]
                for other in range(1, RESERVE)
                if (player, other) in after
            }
            void = min((other for other, held in starters.items() if held == "void"), default=None)
            covered = void if slot == RESERVE and status in ("won", "lost") else None
            scores = status == "won" and (slot != RESERVE or covered is not None)
            assert (points, covers) == (worth[(player, slot)] if scores else 0, covered)
            old_status, old_points, old_covers = before[(player, slot)]
            if old_status != status or (old_covers is None) != (covers is None):
                expected_lines.append((player, slot, old_status, status, old_points, points))
        assert await lines(f, body["fantasy_changed"]) == sorted(expected_lines)
        for player in range(3):
            week = sum(row[1] for (owner, _), row in after.items() if owner == player)
            assert (await total(f, player)).total_points == week
        async with f.sessions() as db, db.begin():
            assert not await recompute_game(db, f.game.id, f.source.clock.now)
        before = after
