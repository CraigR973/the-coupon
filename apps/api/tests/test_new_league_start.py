"""Batch 308: a new league plays two games and has not started until its first week is set."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, update

from src.config import settings
from src.database import AsyncSessionLocal
from src.deps import get_odds_provider, get_optional_odds_provider
from src.main import app
from src.models.gameweek import Gameweek
from src.models.league import League
from src.models.ledger import LedgerEntry
from src.models.profile import Profile, UserRole
from src.models.two_game import (
    NOT_STARTED,
    MembershipInterval,
    TwoGame,
    TwoGameRollout,
    WeeklyFeeObligation,
)
from src.services.gameweek import discover_fixtures, uk_today
from src.services.two_game_rollout_admin import (
    RolloutRefused,
    activate_rollout,
    reconciliation,
    rollout_status,
)
from src.services.two_game_storage import leagues_not_started, legacy_date_blocked
from src.services.weekly_fees import bill_all
from tests.test_round_population import (
    CountingBetfair,
    _auth,
    _cadence,
    _create_league,
    _future_window,
    _player,
    _pool_cadence,
    _rounds,
)

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def client(monkeypatch) -> AsyncIterator[AsyncClient]:
    monkeypatch.setattr(settings, "two_games_enabled", True)
    app.dependency_overrides[get_odds_provider] = CountingBetfair
    app.dependency_overrides[get_optional_odds_provider] = CountingBetfair
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as opened:
        yield opened
    app.dependency_overrides.pop(get_odds_provider, None)
    app.dependency_overrides.pop(get_optional_odds_provider, None)


async def _league(slug: str) -> League:
    async with AsyncSessionLocal() as db:
        return (await db.scalars(select(League).where(League.slug == slug))).one()


async def _join(client: AsyncClient, slug: str, player: Profile) -> None:
    code = (await _league(slug)).join_code
    joined = await client.post(
        "/api/v1/leagues/join-by-code", json={"code": code}, headers=_auth(player)
    )
    assert joined.status_code == 200, joined.text


async def _retire(league_id: uuid.UUID) -> None:
    """Committed rows outlive this module: leave no active league for the next one to bill."""
    async with AsyncSessionLocal() as db, db.begin():
        await db.execute(
            update(TwoGameRollout)
            .where(TwoGameRollout.league_id == league_id)
            .values(enabled=False)
        )
        await db.execute(
            update(League)
            .where(League.id == league_id)
            .values(deleted_at=datetime.now(UTC).replace(tzinfo=None))
        )


async def _count(model: type, league_id: uuid.UUID) -> int:
    async with AsyncSessionLocal() as db:
        return int(
            await db.scalar(
                select(func.count()).select_from(model).where(model.league_id == league_id)
            )
            or 0
        )


def _first_week() -> tuple[datetime, datetime]:
    """Now, and a first Saturday far enough ahead that its opening has not passed."""
    now = datetime.now(UTC).replace(tzinfo=None)
    day = uk_today() + timedelta(days=14)
    return now, datetime.combine(day + timedelta(days=(5 - day.weekday()) % 7), datetime.min.time())


@pytest.mark.parametrize("switch", [True, False])
async def test_a_new_league_is_created_waiting_to_start(client, monkeypatch, switch) -> None:
    """Whatever the two-games switch says: the old format is never the fallback."""
    monkeypatch.setattr(settings, "two_games_enabled", switch)
    slug = await _create_league(client, await _player(), _future_window(1, 19 * 60))
    league = await _league(slug)
    async with AsyncSessionLocal() as db:
        row = await db.get(TwoGameRollout, league.id)
        assert row is not None
        assert row.first_week == NOT_STARTED and not row.enabled and not row.suspended
        assert await leagues_not_started(db, [league.id]) == {league.id}
        assert await legacy_date_blocked(db, league.id, uk_today())
        assert await legacy_date_blocked(db, league.id, uk_today() + timedelta(days=400))


async def test_no_old_round_reaches_it_by_creation_refresh_or_discovery(client) -> None:
    """The fixtures are pooled for its own window, so only the format keeps the rounds away."""
    owner, window = await _player(), _future_window(2, 17 * 60 + 5)
    await _pool_cadence(window, competition_id="t308-pool")
    slug = await _create_league(client, owner, window)
    assert await _rounds(slug) == []

    refreshed = await client.post(f"/api/v1/leagues/{slug}/gameweeks/refresh", headers=_auth(owner))
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["rounds"] == [] and refreshed.json()["fetched_dates"] == []
    assert refreshed.json()["skipped_dates"] == [day.isoformat() for day in _cadence(window)]

    async with AsyncSessionLocal() as db:
        await discover_fixtures(
            db, CountingBetfair(), [await _league(slug)], uk_today(), settings.slate_horizon_weeks
        )
        await db.commit()
    assert await _rounds(slug) == []


async def test_a_league_that_has_not_started_owes_nothing(client) -> None:
    """It charges a fee and has two members; the biller runs now and in a year's time."""
    owner, joiner = await _player(role=UserRole.admin), await _player()
    slug = await _create_league(client, owner, _future_window(3, 18 * 60))
    priced = await client.patch(
        f"/api/v1/leagues/{slug}",
        json={"entry_fee_pence": 100, "payment_link_url": "https://monzo.me/synthetic"},
        headers=_auth(owner),
    )
    assert priced.status_code == 200, priced.text
    await _join(client, slug, joiner)
    league = await _league(slug)
    assert league.entry_fee_pence == 100

    now = datetime.now(UTC).replace(tzinfo=None)
    for moment in (now, now + timedelta(days=365)):
        await bill_all(AsyncSessionLocal, moment)
    for model in (LedgerEntry, WeeklyFeeObligation, MembershipInterval, Gameweek, TwoGame):
        assert await _count(model, league.id) == 0, model.__name__


async def test_setting_the_first_week_starts_it_and_bills_from_that_week(client) -> None:
    owner, joiner = await _player(role=UserRole.admin), await _player()
    slug = await _create_league(client, owner, _future_window(4, 18 * 60))
    await _join(client, slug, joiner)
    league = await _league(slug)
    now, first = _first_week()
    try:
        async with AsyncSessionLocal() as db, db.begin():
            league_row = await db.get(League, league.id)
            assert league_row is not None
            league_row.entry_fee_pence = 100
            assert (await rollout_status(db, league.id, now))["rollout"] is None
            with pytest.raises(RolloutRefused) as early:
                await reconciliation(db, league.id, now)
            assert early.value.code == "NOT_ACTIVATED"
            await activate_rollout(
                db, league_id=league.id, first_week=first.date(), actor_id=owner.id, now=now
            )
        async with AsyncSessionLocal() as db:
            row = await db.get(TwoGameRollout, league.id)
            assert row is not None and row.enabled and row.first_week == first.date()
            assert await leagues_not_started(db, [league.id]) == set()
            with pytest.raises(RolloutRefused) as again:
                await activate_rollout(
                    db, league_id=league.id, first_week=first.date(), actor_id=owner.id, now=now
                )
            assert again.value.code == "ALREADY_ACTIVATED"

        await bill_all(AsyncSessionLocal, now)
        assert await _count(LedgerEntry, league.id) == 0, "nothing before its first week"
        await bill_all(AsyncSessionLocal, first)
        async with AsyncSessionLocal() as db:
            owed = list(
                await db.execute(
                    select(WeeklyFeeObligation.player_id, WeeklyFeeObligation.week_label).where(
                        WeeklyFeeObligation.league_id == league.id
                    )
                )
            )
        assert {tuple(row) for row in owed} == {
            (owner.id, first.date()),
            (joiner.id, first.date()),
        }
        assert await _rounds(slug) and all(
            week.format == "two_game" for week in await _rounds(slug)
        )
    finally:
        await _retire(league.id)


async def test_members_are_told_it_has_not_started_until_it_has(client) -> None:
    owner: Profile = await _player(role=UserRole.admin)
    slug = await _create_league(client, owner, _future_window(5, 18 * 60))
    league = await _league(slug)

    async def flags() -> tuple[bool, bool]:
        mine = await client.get("/api/v1/leagues/mine", headers=_auth(owner))
        home = await client.get("/api/v1/me/cross-league-summary", headers=_auth(owner))
        assert mine.status_code == home.status_code == 200
        [listed] = [row for row in mine.json() if row["slug"] == slug]
        [carded] = [row for row in home.json()["per_league"] if row["slug"] == slug]
        assert carded["current_round"] is None and carded["next_opens_at_utc"] is None
        return listed["not_started"], carded["not_started"]

    assert await flags() == (True, True)
    now, first = _first_week()
    try:
        async with AsyncSessionLocal() as db, db.begin():
            await activate_rollout(
                db, league_id=league.id, first_week=first.date(), actor_id=owner.id, now=now
            )
        assert await flags() == (False, False)
    finally:
        await _retire(league.id)
