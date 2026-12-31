"""Batch 302 (CR285-01): a follow-up step that fails after writing never turns a saved
league, registration or pick into a 500.

Each follow-up rolls back on failure, and a rollback expires every object in the session.
The failure is patched in *after a write*, as a real one fails: one that fails before
touching the database leaves the rollback nothing to undo, which is why ordinary tests
never saw this.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from src.auth import create_access_token, hash_pin
from src.database import AsyncSessionLocal
from src.deps import get_odds_provider, get_optional_odds_provider
from src.main import app
from src.models.league import League
from src.models.league_membership import LeagueMembership
from src.models.profile import Profile, UserRole
from src.services.betfair import FakeBetfair


@pytest_asyncio.fixture
async def client(db_engine) -> AsyncIterator[AsyncClient]:
    provider = FakeBetfair()
    app.dependency_overrides[get_odds_provider] = lambda: provider
    app.dependency_overrides[get_optional_odds_provider] = lambda: provider
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.pop(get_odds_provider, None)
    app.dependency_overrides.pop(get_optional_odds_provider, None)


@pytest_asyncio.fixture
async def client_and_fake(db_engine) -> AsyncIterator[tuple[AsyncClient, FakeBetfair]]:
    """The pick flow's client: the canned card, so a round can be opened and picked."""
    fake = FakeBetfair.with_sample_data()
    app.dependency_overrides[get_odds_provider] = lambda: fake
    app.dependency_overrides[get_optional_odds_provider] = lambda: fake
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c, fake
    app.dependency_overrides.pop(get_odds_provider, None)
    app.dependency_overrides.pop(get_optional_odds_provider, None)


async def _player(role: UserRole = UserRole.player) -> Profile:
    async with AsyncSessionLocal() as session:
        player = Profile(
            display_name=f"t302-{uuid.uuid4().hex[:8]}", pin_hash=hash_pin("1234"), role=role
        )
        session.add(player)
        await session.commit()
        await session.refresh(player)
        return player


def _auth(profile: Profile) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(profile.id, profile.role)}"}


async def _fails_after_a_write(*args: object, **kwargs: object) -> None:
    """A follow-up that writes, then fails: the shape that exposed the rollback read."""
    db = next(arg for arg in args if hasattr(arg, "execute"))
    await db.execute(text("SELECT pg_advisory_xact_lock(302302)"))
    await db.execute(text("CREATE TEMP TABLE IF NOT EXISTS t302_probe (x int)"))
    await db.execute(text("INSERT INTO t302_probe VALUES (1)"))
    raise RuntimeError("the follow-up failed after writing")


async def test_a_league_whose_round_population_fails_after_writing_is_still_created(
    client, monkeypatch
) -> None:
    """Since Batch 308 creation runs no follow-up at all; this fails if one comes back unsafe."""
    owner = await _player()
    monkeypatch.setattr("src.routers.leagues._populate_rounds", _fails_after_a_write)
    name = f"Coupon {uuid.uuid4().hex[:8]}"
    response = await client.post("/api/v1/leagues", json={"name": name}, headers=_auth(owner))
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["name"] == name and body["member_count"] == 1
    async with AsyncSessionLocal() as session:
        league = await session.scalar(select(League).where(League.slug == body["slug"]))
        assert league is not None and str(league.id) == body["id"]
        member = await session.scalar(
            select(LeagueMembership).where(
                LeagueMembership.league_id == league.id, LeagueMembership.player_id == owner.id
            )
        )
        assert member is not None


async def test_an_invite_registration_whose_notice_fails_after_writing_still_registers(
    client, monkeypatch
) -> None:
    from src.models.invite import Invite

    owner = await _player()
    async with AsyncSessionLocal() as session:
        league = League(slug=f"t302-{uuid.uuid4().hex[:8]}", name="Rollback", created_by=owner.id)
        session.add(league)
        await session.flush()
        session.add(LeagueMembership(league_id=league.id, player_id=owner.id))
        invite = Invite(
            league_id=league.id,
            token=f"tok-{uuid.uuid4().hex}",
            created_by=owner.id,
            is_active=True,
        )
        session.add(invite)
        await session.commit()
        slug, league_id, token = league.slug, league.id, invite.token
    monkeypatch.setattr("src.routers.auth.notify_member_joined", _fails_after_a_write)
    name = f"t302-new-{uuid.uuid4().hex[:8]}"

    response = await client.post(
        "/api/v1/auth/register", json={"display_name": name, "pin": "3719", "invite_token": token}
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["joined_league_slug"] == slug
    assert body["player"]["display_name"] == name and body["access_token"]
    async with AsyncSessionLocal() as session:
        player = await session.scalar(select(Profile).where(Profile.display_name == name))
        assert player is not None
        assert await session.scalar(
            select(LeagueMembership.id).where(
                LeagueMembership.league_id == league_id, LeagueMembership.player_id == player.id
            )
        )


async def test_a_pick_whose_completion_record_fails_after_writing_is_still_saved(
    client_and_fake, monkeypatch
) -> None:
    """The only member's pick completes the round, so the completion record runs and fails."""
    from src.models.pick import Pick
    from tests.test_picks_flow import _fixture_ids, _open_sample_gameweek, _seed_league, _submit

    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["t302-alice"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixture_id = next(iter((await _fixture_ids(session, gameweek.id)).values()))
        slug, gameweek_id = league.slug, gameweek.id
    monkeypatch.setattr("src.routers.picks.record_completion", _fails_after_a_write)

    response = await _submit(client, slug, alice, fixture_id, "MATCH_ODDS", "HOME")

    assert response.status_code == 201, response.text
    assert response.json()["all_picked"] is True
    async with AsyncSessionLocal() as session:
        saved = await session.scalar(
            select(Pick).where(Pick.gameweek_id == gameweek_id, Pick.player_id == alice.id)
        )
        assert saved is not None and str(saved.fixture_id) == fixture_id
