"""Batch 295: a tie that went to extra time with no score after 90 minutes waits for a person.

Both markets settle on the score after 90 minutes (Batch 278). When the provider says a match
went to extra time and leaves that score out, its verdict now holds the match
(``EventSettlement.held``), every leg on it stays pending, and the site admins are pushed once
per fixture to enter the score after 90 minutes in Admin → Results (SX289-03).
"""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
from sqlalchemy import func, select

from src.models.notification import NotificationSend
from src.models.two_game import FantasyPick, GroupPick, ProviderSnapshot, ProviderWork
from src.services import result_holds
from src.services.odds_provider import HELD_EXTRA_TIME
from src.services.two_game_settlement import result_key
from src.services.two_game_storage import london_utc
from tests import test_two_game_settlement as settlement_tests

baseline_db_engine = settlement_tests.baseline_db_engine
result_store = settlement_tests.result_store
db_engine = settlement_tests.db_engine
fantasy = settlement_tests.fantasy
results = settlement_tests.results
WEEK = settlement_tests.WEEK

#: The 5 Dec shape: level after 90 minutes, settled in extra time, and only extra time given.
EXTRA_TIME_ONLY = {"home": 2, "away": 3, "periods": {"ot": {"home": 2, "away": 3}}}
HELD_TITLE = "A cup tie needs its 90-minute score"


class ExtraTimeOnly:
    """The synthetic provider, giving chosen events a score with extra time and no 90 minutes."""

    def __init__(self, results, events):
        self.events = set(events)
        self.inner = results.provider._client._transport.handler

    async def dispatch(self, request):
        response = await self.inner(request)
        if request.url.path.rsplit("/", 1)[-1] not in self.events:
            return response
        body = response.json()
        body["scores"] = EXTRA_TIME_ONLY
        return httpx.Response(response.status_code, json=body)


def extra_time_only(results, *fixtures):
    """From now on these fixtures read as finished after extra time, with 90 minutes unknown."""
    f = results.fantasy
    events = [f.fixtures[index].provider_event_id for index in fixtures]
    results.provider._client._transport.handler = ExtraTimeOnly(results, events).dispatch


def capture_pushes(monkeypatch):
    """Every admin push the hold and the cross-check send, as (player, title, body, data)."""
    sent = []

    async def capture(db, user_id, title, body, **kwargs):
        sent.append((user_id, title, body, kwargs["data"]))
        return 0

    monkeypatch.setattr(result_holds, "send_notification", capture)
    return sent


async def group_pick(f, fixture, *, player):
    body = {key: value for key, value in f.body(fixture).items() if key != "odds"}
    path = f.path.replace("fantasy", "group") + "/pick"
    saved = await f.request("PUT", player=player, body=body, path=path)
    assert saved.status_code == 200, saved.text


async def held_claims(f, fixture):
    async with f.sessions() as db:
        return await db.scalar(
            select(func.count())
            .select_from(NotificationSend)
            .where(
                NotificationSend.kind == result_holds.RESULT_HELD,
                NotificationSend.subject == str(f.fixtures[fixture].id),
            )
        )


@pytest.mark.asyncio
async def test_an_extra_time_tie_without_a_90_minute_score_stays_pending_and_alerts_once(
    results, monkeypatch
):
    f = results.fantasy
    await settlement_tests.site_admin(f, monkeypatch)
    sent = capture_pushes(monkeypatch)
    assert (await f.save(slot=1, body=f.body(0))).status_code == 200
    await group_pick(f, 0, player=1)
    extra_time_only(results, 0)

    def mine():
        return [entry for entry in sent if "Home 0 v Away 0" in entry[2]]

    f.source.clock.now = london_utc(WEEK, 18)
    assert (await results.worker().run())["resolved"] == 0
    assert results.calls == [f.fixtures[0].provider_event_id]
    async with f.sessions() as db:
        legs = [
            await db.scalar(select(model.status).where(model.fixture_id == f.fixtures[0].id))
            for model in (FantasyPick, GroupPick)
        ]
        assert legs == ["pending", "pending"]
        # The work stays queued, and the stored read says why.
        queued = await db.scalar(
            select(ProviderWork.kind).where(ProviderWork.fixture_id == f.fixtures[0].id)
        )
        assert queued == "settlement"
        read = await db.get(ProviderSnapshot, result_key(f.fixtures[0].id))
        assert read.payload["settlement"]["held"] == HELD_EXTRA_TIME
        assert read.payload["settlement"]["settled"] is False

    assert await result_holds.report_held_results(f.sessions, f.source.clock.now) >= 1
    told = mine()
    assert [(user, title, data) for user, title, _, data in told] == [
        (f.players[0].id, HELD_TITLE, dict(type="result_held", url="/admin/results"))
    ]
    assert told[0][2] == (
        "Home 0 v Away 0, which kicked off Sat 15:00, went to extra time and the result has "
        "no score after 90 minutes, so its picks cannot be settled. Enter the score after "
        "90 minutes in Admin → Results."
    )
    assert await held_claims(f, 0) == 1

    # The next read finds the same tie: still pending, and the admins are not told again.
    f.source.clock.now += timedelta(minutes=7)
    await results.worker().run()
    assert len(results.calls) == 2
    await result_holds.report_held_results(f.sessions, f.source.clock.now)
    assert mine() == told and await held_claims(f, 0) == 1
    async with f.sessions() as db:
        assert (
            await db.scalar(
                select(FantasyPick.status).where(FantasyPick.fixture_id == f.fixtures[0].id)
            )
            == "pending"
        )
