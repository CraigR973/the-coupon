"""End-to-end pick → settle → standings flow on real Postgres.

Skipped unless ``DATABASE_URL`` points at a migrated database (the repo runs it via the
pgserver harness, mirroring Batch 1). It proves the pieces the pure tests can't:

* the submit endpoint snapshots the provider's odds and enforces uniqueness **both ways**
  (a taken selection → 409; a member's re-pick updates in place, freeing the old one);
* the two ``picks`` unique constraints reject duplicates at the DB level (the race backstop);
* an unpriced / locked selection is refused;
* ``settle_gameweek`` awards ``round(odds×10)``, and ``standings`` / ``build_coupon`` read back.
"""

from __future__ import annotations

import asyncio
import os
import threading
import time
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth import create_access_token, hash_pin
from src.config import settings
from src.database import AsyncSessionLocal, engine
from src.deps import get_odds_provider, get_optional_odds_provider
from src.main import app
from src.models.fixture import Fixture
from src.models.gameweek import Gameweek, GameweekFixture, GameweekStatus
from src.models.league import League, PickScope
from src.models.league_membership import LeagueMemberRole, LeagueMembership
from src.models.match import Match
from src.models.notification import MemberNotification, NotificationSend, PushSubscription
from src.models.pick import Pick, PickMarket, PickOutcome, PickStatus
from src.models.profile import Profile, UserRole
from src.models.team import Team
from src.services import coupon as coupon_svc
from src.services import scoring
from src.services.betfair import (
    SAMPLE_EPL_EVENT_ID,
    SAMPLE_EPL_ID,
    SAMPLE_EPL_MATCH_ODDS_MKT,
    SAMPLE_SATURDAY,
    SAMPLE_SL2_EVENT_ID,
    SAMPLE_SL2_ID,
    SAMPLE_SL2_MATCH_ODDS_MKT,
    FakeBetfair,
)
from src.services.football_provider import season_for
from src.services.gameweek import (
    RoundProgress,
    fixtures_for,
    members_missing_picks,
    sync_slate,
    window_for,
)
from src.services.odds_cache import CachingOddsProvider
from src.services.odds_provider import (
    Competition,
    FixtureOdds,
    Market,
    OddsProviderAPIError,
    OddsProviderError,
    OddsProviderRateLimited,
    Outcome,
    Selection,
)
from src.services.team_matching import normalise_name
from tests.season_dates import same_weekday_in_current_season
from tests.site_admin_pin import pin_hash_for
from tests.test_odds_cache import PAID_ONLY, _paid_only

pytestmark = pytest.mark.skipif(
    not os.environ.get("DATABASE_URL"), reason="DATABASE_URL not set — Postgres-backed test"
)

# Canned sample winners: Arsenal (home, EPL) and Forfar (home, SL2).
SAMPLE_ARSENAL_SEL = 1001
SAMPLE_FORFAR_SEL = 2001

# The canned non-British competition. `fetch_slate` drops it on the country rule, so no
# round ever pools it and it can only reach a surface from the provider's own catalogue.
SAMPLE_LA_LIGA_ID = "99999"


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _auth(profile: Profile) -> dict[str, str]:
    token = create_access_token(profile.id, profile.role)
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def client_and_fake() -> AsyncIterator[tuple[AsyncClient, FakeBetfair]]:
    fake = FakeBetfair.with_sample_data()
    app.dependency_overrides[get_odds_provider] = lambda: fake
    app.dependency_overrides[get_optional_odds_provider] = lambda: fake
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, fake
    app.dependency_overrides.pop(get_odds_provider, None)
    app.dependency_overrides.pop(get_optional_odds_provider, None)


async def _seed_league(session: AsyncSession, names: list[str]) -> tuple[list[Profile], League]:
    """Create N players and a league they all belong to; returns (players, league)."""
    tag = uuid.uuid4().hex[:8]
    players = [
        Profile(display_name=f"{name}-{tag}", pin_hash=hash_pin("1234"), role=UserRole.player)
        for name in names
    ]
    session.add_all(players)
    await session.flush()
    league = League(slug=f"cpn-{tag}", name=f"Coupon {tag}", created_by=players[0].id)
    session.add(league)
    await session.flush()
    for player in players:
        session.add(LeagueMembership(league_id=league.id, player_id=player.id))
    await session.commit()
    for player in players:
        await session.refresh(player)
    await session.refresh(league)
    return players, league


#: The season the canned slate plays in. ``SAMPLE_SATURDAY`` is fixed at 2026-08-01
#: because the canned catalogues quote that kick-off, and Batch 96 bounded the standings
#: table by season — so a service-level read here names this rather than taking today's.
SAMPLE_SLATE_SEASON = season_for(SAMPLE_SATURDAY)


async def _open_sample_gameweek(
    session: AsyncSession,
    fake: FakeBetfair,
    league: League,
    *,
    weeks_later: int = 0,
    starts_on: date | None = None,
) -> Gameweek:
    """Give ``league`` the canned card as an open round (lock in the future).

    Rounds are per-league since Batch 14, so every test's freshly seeded league gets
    its own and no test can collide with another's. ``weeks_later`` shifts the round
    forward for tests that need a league to have more than one — the canned slate
    only exists on ``SAMPLE_SATURDAY``, so the card is synced from there and the date
    moved afterwards.

    The lock moves with the date, because a round a week further out locks a week later.
    That used to be flat, which no test could see while "the current round" meant the
    newest ``starts_on``; since Batch 35 it means the open round locking soonest, and a
    league whose rounds all lock at the same instant is not a league.

    ``starts_on`` places the round on a given day instead, for the tests that read figures
    back off a *season-bounded* surface and so need the round inside the season being
    played rather than the one the canned data was written in. The lock does not follow
    it: those tests want the ordinary "locks in two hours" round.
    """
    slate = await fake.fetch_slate(window_for(league), SAMPLE_SATURDAY)
    if weeks_later or starts_on is not None:
        # Shift the *slate* rather than the synced round: moving the round afterwards
        # would find and rename the one already there instead of making a second.
        slate = slate.model_copy(
            update={"starts_on": starts_on or SAMPLE_SATURDAY + timedelta(weeks=weeks_later)}
        )
    gameweek = await sync_slate(session, league, slate)
    gameweek.status = GameweekStatus.open
    gameweek.locks_at_utc = _now() + timedelta(hours=2, weeks=weeks_later)
    await session.commit()
    await session.refresh(gameweek)
    return gameweek


async def _round_with_one_fixture(
    session: AsyncSession,
    league: League,
    starts_on: date,
    *,
    locks_at: datetime,
    event_id: str,
    home: str,
    away: str,
    competition: str,
    competition_id: str,
) -> tuple[Gameweek, Fixture]:
    """A hand-built round playing exactly one pooled fixture.

    For the edge cases that need a card the canned provider does not offer. Reuses
    a pooled fixture if another league already discovered the same event, since
    ``provider_event_id`` is unique across the pool.
    """
    gameweek = Gameweek(
        league_id=league.id,
        starts_on=starts_on,
        status=GameweekStatus.open,
        locks_at_utc=locks_at,
    )
    session.add(gameweek)
    await session.flush()

    existing = await session.execute(select(Fixture).where(Fixture.provider_event_id == event_id))
    fixture = existing.scalar_one_or_none()
    if fixture is None:
        fixture = Fixture(
            provider_event_id=event_id,
            home=home,
            away=away,
            kickoff_utc=_now(),
            competition=competition,
            competition_id=competition_id,
        )
        session.add(fixture)
        await session.flush()
    session.add(GameweekFixture(gameweek_id=gameweek.id, fixture_id=fixture.id))
    await session.commit()
    await session.refresh(gameweek)
    await session.refresh(fixture)
    return gameweek, fixture


async def _fixture_ids(session: AsyncSession, gameweek_id: uuid.UUID) -> dict[str, str]:
    return {f.provider_event_id: str(f.id) for f in await fixtures_for(session, gameweek_id)}


def _limit_amount(limit_value: str, granularity: str) -> int:
    """One window out of a shipped limit string, parsed the way slowapi parses it.

    Read from the constant rather than hard-coded so these tests move with the budget
    instead of quietly asserting a number that changed — the arithmetic behind it lives
    in ``test_request_budget.py``.
    """
    from limits import parse_many

    return next(
        item.amount for item in parse_many(limit_value) if item.GRANULARITY.name == granularity
    )


async def _submit(
    client: AsyncClient,
    slug: str,
    player: Profile,
    fixture_id: str,
    market: str,
    outcome: str,
    odds: float | None = None,
) -> Response:
    """Submit a pick. ``odds`` is the price the card was showing (Batch 114).

    Left out by default so every test written before that batch keeps asserting what it
    always did — which is also what an API of this version receives from a web app that
    has not deployed yet.
    """
    body: dict[str, object] = {"fixture_id": fixture_id, "market": market, "outcome": outcome}
    if odds is not None:
        body["odds"] = odds
    return await client.post(f"/api/v1/leagues/{slug}/picks", json=body, headers=_auth(player))


# ── The full flow ─────────────────────────────────────────────────────────────


async def test_full_pick_flow(client_and_fake: tuple[AsyncClient, FakeBetfair]) -> None:
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob, carol, dave), league = await _seed_league(
            session, ["alice", "bob", "carol", "dave"]
        )
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
    epl, sl2 = fixtures[SAMPLE_EPL_EVENT_ID], fixtures[SAMPLE_SL2_EVENT_ID]
    slug = league.slug

    # Alice grabs Arsenal (home); Bob grabs Chelsea (away) — same fixture, distinct picks.
    r = await _submit(client, slug, alice, epl, "MATCH_ODDS", "HOME")
    assert r.status_code == 201, r.text
    assert r.json()["odds"] == 1.9 and r.json()["status"] == "pending"
    assert (await _submit(client, slug, bob, epl, "MATCH_ODDS", "AWAY")).status_code == 201

    # Carol is blocked from Arsenal (taken), so takes BTTS Yes instead.
    blocked = await _submit(client, slug, carol, epl, "MATCH_ODDS", "HOME")
    assert blocked.status_code == 409 and blocked.json()["detail"] == "SELECTION_TAKEN"
    assert (
        await _submit(client, slug, carol, epl, "BOTH_TEAMS_TO_SCORE", "YES")
    ).status_code == 201

    # Alice re-picks (Forfar, SL2): updates in place and frees Arsenal.
    assert (await _submit(client, slug, alice, sl2, "MATCH_ODDS", "HOME")).status_code == 201
    # Carol now grabs the freed Arsenal (re-pick away from BTTS).
    assert (await _submit(client, slug, carol, epl, "MATCH_ODDS", "HOME")).status_code == 201

    async with AsyncSessionLocal() as session:
        # One pick per member (re-picks updated in place, not appended).
        alice_picks = await session.execute(
            select(func.count())
            .select_from(Pick)
            .where(Pick.league_id == league.id, Pick.player_id == alice.id)
        )
        assert alice_picks.scalar_one() == 1
        total = await session.execute(
            select(func.count()).select_from(Pick).where(Pick.gameweek_id == gameweek.id)
        )
        assert total.scalar_one() == 3  # alice, bob, carol (dave never picked)

        await _assert_db_constraints(session, league.id, gameweek.id, epl, alice, dave)

        # Settle: Arsenal (EPL) and Forfar (SL2) win.
        fake.close_markets(
            {
                SAMPLE_EPL_MATCH_ODDS_MKT: SAMPLE_ARSENAL_SEL,
                SAMPLE_SL2_MATCH_ODDS_MKT: SAMPLE_FORFAR_SEL,
            }
        )
        settlements = await fake.settle([SAMPLE_EPL_EVENT_ID, SAMPLE_SL2_EVENT_ID])
        gameweek = (
            await session.execute(select(Gameweek).where(Gameweek.id == gameweek.id))
        ).scalar_one()
        resolved = await scoring.settle_gameweek(session, gameweek, settlements)
        await session.commit()
        assert resolved == 3
        assert gameweek.status is GameweekStatus.settled

        await _assert_scores(session, league.id, alice.id, bob.id, carol.id)

        # The canned slate is on a fixed 2026 date, so this names the season it belongs
        # to rather than taking today's (Batch 96) — otherwise these figures read zero
        # from 1 July 2027, when SAMPLE_SATURDAY becomes a past season.
        standings = await scoring.standings(session, league.id, season=SAMPLE_SLATE_SEASON)
        by_name = {s.display_name.split("-")[0]: s for s in standings}
        assert by_name["alice"].total_points == 24 and by_name["alice"].rank == 1
        assert by_name["carol"].total_points == 19 and by_name["carol"].rank == 2
        assert by_name["bob"].total_points == 0 and by_name["bob"].rank == 3
        assert by_name["bob"].picks_played == 1 and by_name["bob"].picks_won == 0
        # A member who never picked still appears, tied on 0.
        assert by_name["dave"].total_points == 0 and by_name["dave"].picks_played == 0

        coupon = await coupon_svc.build_coupon(session, league.id, gameweek)
        assert coupon.leg_count == 3
        assert coupon.combined_odds == 19.61  # 2.4 × 4.3 × 1.9 = 19.608
        assert coupon.all_won is False  # Bob's Chelsea lost
        assert coupon.status == "settled"


async def _assert_db_constraints(
    session: AsyncSession,
    league_id: uuid.UUID,
    gameweek_id: uuid.UUID,
    epl_fixture_id: str,
    alice: Profile,
    dave: Profile,
) -> None:
    """Both unique constraints reject duplicates at the DB level (race backstop)."""
    # (1) one pick per member per gameweek — a 2nd row for Alice violates it.
    session.add(
        Pick(
            league_id=league_id,
            gameweek_id=gameweek_id,
            fixture_id=uuid.UUID(epl_fixture_id),
            player_id=alice.id,
            market=PickMarket.MATCH_ODDS,
            outcome=PickOutcome.DRAW,
            runner_name="The Draw",
            odds_at_pick=Decimal("3.75"),
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()

    # (2) no two members hold the same selection — Dave taking Arsenal (Carol holds it).
    session.add(
        Pick(
            league_id=league_id,
            gameweek_id=gameweek_id,
            fixture_id=uuid.UUID(epl_fixture_id),
            player_id=dave.id,
            market=PickMarket.MATCH_ODDS,
            outcome=PickOutcome.HOME,
            runner_name="Arsenal",
            odds_at_pick=Decimal("1.90"),
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def _assert_scores(
    session: AsyncSession,
    league_id: uuid.UUID,
    alice_id: uuid.UUID,
    bob_id: uuid.UUID,
    carol_id: uuid.UUID,
) -> None:
    picks = {
        p.player_id: p
        for p in (await session.execute(select(Pick).where(Pick.league_id == league_id))).scalars()
    }
    assert picks[alice_id].status is PickStatus.won and picks[alice_id].points_awarded == 24
    assert picks[carol_id].status is PickStatus.won and picks[carol_id].points_awarded == 19
    assert picks[bob_id].status is PickStatus.lost and picks[bob_id].points_awarded == 0


# ── Edge cases: unpriced selection and a locked gameweek ──────────────────────


async def test_unpriced_selection_is_refused(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["solo"])
        gameweek, fixture = await _round_with_one_fixture(
            session,
            league,
            date(2026, 8, 15),
            locks_at=_now() + timedelta(hours=2),
            event_id=SAMPLE_SL2_EVENT_ID,
            home="Forfar Athletic",
            away="Brechin City",
            competition="Scottish League Two",
            competition_id="10932510",
        )
        fixture_id = str(fixture.id)

    # BTTS "No" is unpriced in the sample SL2 market → not offerable.
    r = await _submit(client, league.slug, alice, fixture_id, "BOTH_TEAMS_TO_SCORE", "NO")
    assert r.status_code == 422 and r.json()["detail"] == "SELECTION_NOT_AVAILABLE"


async def test_locked_gameweek_rejects_submit(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["latecomer"])
        gameweek, fixture = await _round_with_one_fixture(
            session,
            league,
            date(2026, 8, 22),
            locks_at=_now() - timedelta(minutes=1),  # already past the deadline
            event_id=SAMPLE_EPL_EVENT_ID,
            home="Arsenal",
            away="Chelsea",
            competition="English Premier League",
            competition_id="10932509",
        )
        fixture_id = str(fixture.id)

    r = await _submit(client, league.slug, alice, fixture_id, "MATCH_ODDS", "HOME")
    assert r.status_code == 409 and r.json()["detail"] == "PICKS_LOCKED"


# ── Batch 27: the other end of the claim period ──────────────────────────────


async def test_a_round_that_has_not_opened_rejects_submit(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Refused as *not yet*, not as over — the two ask opposite things of a member."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["earlybird"])
        gameweek, fixture = await _round_with_one_fixture(
            session,
            league,
            date(2026, 8, 29),
            locks_at=_now() + timedelta(hours=2),
            event_id=SAMPLE_EPL_EVENT_ID,
            home="Arsenal",
            away="Chelsea",
            competition="English Premier League",
            competition_id="10932509",
        )
        gameweek.status = GameweekStatus.scheduled
        gameweek.picks_open_at_utc = _now() + timedelta(hours=1)
        await session.commit()
        fixture_id = str(fixture.id)

    r = await _submit(client, league.slug, alice, fixture_id, "MATCH_ODDS", "HOME")
    assert r.status_code == 409 and r.json()["detail"] == "PICKS_NOT_OPEN"


async def test_a_scheduled_round_accepts_a_pick_once_its_time_has_passed(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """The stored instant is the gate, not the label the hourly job keeps up with."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["punctual"])
        gameweek, fixture = await _round_with_one_fixture(
            session,
            league,
            date(2026, 9, 5),
            locks_at=_now() + timedelta(hours=2),
            event_id=SAMPLE_EPL_EVENT_ID,
            home="Arsenal",
            away="Chelsea",
            competition="English Premier League",
            competition_id="10932509",
        )
        # Still labelled ``scheduled`` because the open job has not run yet.
        gameweek.status = GameweekStatus.scheduled
        gameweek.picks_open_at_utc = _now() - timedelta(minutes=1)
        await session.commit()
        fixture_id = str(fixture.id)

    r = await _submit(client, league.slug, alice, fixture_id, "MATCH_ODDS", "HOME")
    assert r.status_code == 201, r.text


# ── Batch 9: the slate's member roster and fixture-level picked marker ────────


async def test_slate_reports_roster_and_fixture_level_marker(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """The slate names every member, who is missing, and which games are spoken for."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob, carol), league = await _seed_league(session, ["alice", "bob", "carol"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
    epl, sl2 = fixtures[SAMPLE_EPL_EVENT_ID], fixtures[SAMPLE_SL2_EVENT_ID]
    slug = league.slug

    # Alice and Bob take different selections on the *same* fixture — legal under
    # the selection-level rule, and the case the fixture marker has to collapse.
    assert (await _submit(client, slug, alice, epl, "MATCH_ODDS", "HOME")).status_code == 201
    assert (await _submit(client, slug, bob, epl, "MATCH_ODDS", "AWAY")).status_code == 201

    slate = (
        await client.get(f"/api/v1/leagues/{slug}/gameweek/current", headers=_auth(alice))
    ).json()

    # Roster: three members, ordered by display name, one of them yet to pick.
    assert [m["display_name"] for m in slate["members"]] == sorted(
        m["display_name"] for m in slate["members"]
    )
    assert len(slate["members"]) == 3
    assert slate["members_missing_picks"] == 1
    by_name = {m["display_name"].split("-")[0]: m for m in slate["members"]}
    assert by_name["alice"]["has_picked"] is True
    assert by_name["alice"]["fixture_id"] == epl
    assert by_name["alice"]["home"] == "Arsenal"
    assert by_name["alice"]["competition"] == "English Premier League"
    assert by_name["alice"]["odds"] == 1.9
    assert by_name["carol"]["has_picked"] is False
    assert by_name["carol"]["fixture_id"] is None and by_name["carol"]["odds"] is None

    fixture_by_id = {f["fixture_id"]: f for f in slate["fixtures"]}
    # Two holders on the EPL game, named once each; Alice sees it as hers.
    assert sorted(n.split("-")[0] for n in fixture_by_id[epl]["taken_by_names"]) == [
        "alice",
        "bob",
    ]
    assert fixture_by_id[epl]["mine"] is True
    # A held selection says when it was claimed (Batch 38); a free one does not.
    held = [s for s in fixture_by_id[epl]["selections"] if s["taken_by_player_id"]]
    assert held, "expected at least one claimed selection on the EPL fixture"
    assert all(s["taken_at"] for s in held)
    free = [s for s in fixture_by_id[epl]["selections"] if not s["taken_by_player_id"]]
    assert all(s["taken_at"] is None for s in free)
    # The untouched fixture carries no marker at all.
    assert fixture_by_id[sl2]["competition_id"] == SAMPLE_SL2_ID
    assert fixture_by_id[sl2]["taken_by_names"] == []
    assert fixture_by_id[sl2]["mine"] is False

    # Bob holds the same fixture but a different selection — so it is his too.
    bob_slate = (
        await client.get(f"/api/v1/leagues/{slug}/gameweek/current", headers=_auth(bob))
    ).json()
    assert {f["fixture_id"]: f for f in bob_slate["fixtures"]}[epl]["mine"] is True
    # Carol has picked nothing, so no fixture is hers.
    carol_slate = (
        await client.get(f"/api/v1/leagues/{slug}/gameweek/current", headers=_auth(carol))
    ).json()
    assert all(f["mine"] is False for f in carol_slate["fixtures"])
    assert carol_slate["members_missing_picks"] == 1


async def test_one_member_holding_two_selections_is_named_once(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """A re-pick within a fixture must not duplicate the holder in the marker."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["solo"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
    epl = fixtures[SAMPLE_EPL_EVENT_ID]

    assert (await _submit(client, league.slug, alice, epl, "MATCH_ODDS", "HOME")).status_code == 201
    slate = (
        await client.get(f"/api/v1/leagues/{league.slug}/gameweek/current", headers=_auth(alice))
    ).json()
    marker = {f["fixture_id"]: f for f in slate["fixtures"]}[epl]
    assert len(marker["taken_by_names"]) == 1
    assert slate["members_missing_picks"] == 0


# ── Batch 10: the per-league fixture rule ────────────────────────────────────


async def _set_pick_scope(league: League, scope: PickScope) -> None:
    async with AsyncSessionLocal() as session:
        await session.execute(update(League).where(League.id == league.id).values(pick_scope=scope))
        await session.commit()


@pytest.mark.parametrize(
    ("pick_scope", "conflict_detail"),
    [
        (PickScope.selection, "SELECTION_TAKEN"),
        (PickScope.fixture, "FIXTURE_TAKEN"),
    ],
)
async def test_simultaneous_claim_losers_receive_a_cors_conflict(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
    monkeypatch: pytest.MonkeyPatch,
    pick_scope: PickScope,
    conflict_detail: str,
) -> None:
    """Every loser of the database race receives the conflict the router promises.

    The barrier holds all ten requests after their pre-check, so the database unique
    key — not a later request observing the winner — decides the claim. This exercises
    the rollback path that used to dereference the expired league and answer 500 without
    CORS, which the browser surfaced as a network failure.
    """
    from src.routers import picks as picks_router

    _, fake = client_and_fake
    contenders = 10
    async with AsyncSessionLocal() as session:
        players, league = await _seed_league(session, [f"racer-{i}" for i in range(contenders)])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
    await _set_pick_scope(league, pick_scope)
    fixture_id = fixtures[SAMPLE_EPL_EVENT_ID]

    original_claim_conflict = picks_router._claim_conflict
    precheck_barrier = asyncio.Barrier(contenders)

    async def synchronised_claim_conflict(*args: Any, **kwargs: Any) -> str | None:
        detail = await original_claim_conflict(*args, **kwargs)
        await asyncio.wait_for(precheck_barrier.wait(), timeout=5)
        return detail

    monkeypatch.setattr(picks_router, "_claim_conflict", synchronised_claim_conflict)

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        responses = await asyncio.gather(
            *(
                client.post(
                    f"/api/v1/leagues/{league.slug}/picks",
                    json={
                        "fixture_id": fixture_id,
                        "market": "MATCH_ODDS",
                        "outcome": "HOME",
                    },
                    headers={**_auth(player), "Origin": settings.frontend_origin},
                )
                for player in players
            )
        )

    winners = [response for response in responses if response.status_code == 201]
    losers = [response for response in responses if response.status_code != 201]
    assert len(winners) == 1, [response.status_code for response in responses]
    assert len(losers) == contenders - 1
    for response in losers:
        assert response.status_code == 409, response.text
        assert response.json()["detail"] == conflict_detail
        assert response.headers["access-control-allow-origin"] == settings.frontend_origin

    async with AsyncSessionLocal() as session:
        held = await session.scalar(
            select(func.count()).select_from(Pick).where(Pick.gameweek_id == gameweek.id)
        )
    assert held == 1


async def test_fixture_scope_takes_the_whole_game(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Under the fixture rule, claiming any market on a game takes every market."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob), league = await _seed_league(session, ["alice", "bob"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
    await _set_pick_scope(league, PickScope.fixture)
    epl, sl2 = fixtures[SAMPLE_EPL_EVENT_ID], fixtures[SAMPLE_SL2_EVENT_ID]
    slug = league.slug

    assert (await _submit(client, slug, alice, epl, "MATCH_ODDS", "HOME")).status_code == 201

    # Bob is refused every other market on the same game — the away side, the
    # draw, and BTTS — all of which the selection rule would have allowed.
    for market, outcome in (
        ("MATCH_ODDS", "AWAY"),
        ("MATCH_ODDS", "DRAW"),
        ("BOTH_TEAMS_TO_SCORE", "YES"),
    ):
        refused = await _submit(client, slug, bob, epl, market, outcome)
        assert refused.status_code == 409, f"{market}:{outcome} → {refused.text}"
        assert refused.json()["detail"] == "FIXTURE_TAKEN"

    # A different game is still his for the taking.
    assert (await _submit(client, slug, bob, sl2, "MATCH_ODDS", "HOME")).status_code == 201


async def test_fixture_scope_hides_every_selection_on_a_claimed_game(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """The slate must not offer selections the submit endpoint is bound to refuse."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob), league = await _seed_league(session, ["alice", "bob"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
    await _set_pick_scope(league, PickScope.fixture)
    epl = fixtures[SAMPLE_EPL_EVENT_ID]

    assert (await _submit(client, league.slug, alice, epl, "MATCH_ODDS", "HOME")).status_code == 201

    slate = (
        await client.get(f"/api/v1/leagues/{league.slug}/gameweek/current", headers=_auth(bob))
    ).json()
    assert slate["pick_scope"] == "fixture"
    claimed = {f["fixture_id"]: f for f in slate["fixtures"]}[epl]
    assert claimed["selections"], "the fixture should still be priced"
    for selection in claimed["selections"]:
        assert selection["taken_by_player_id"] == str(alice.id)
        assert selection["mine"] is False

    # Alice sees the game as hers at the fixture level, but only the selection she
    # actually holds is marked `mine`, and the rest of the game stays open to her.
    # She owns it, so moving between its markets is a re-pick the API allows
    # (`test_fixture_scope_still_lets_a_member_repick_within_their_own_game`) — and a
    # client greys out whatever is already taken or already `mine`, so blanking the
    # whole game would lock the one member entitled to switch out of switching.
    alice_slate = (
        await client.get(f"/api/v1/leagues/{league.slug}/gameweek/current", headers=_auth(alice))
    ).json()
    alice_claimed = {f["fixture_id"]: f for f in alice_slate["fixtures"]}[epl]
    assert alice_claimed["mine"] is True
    mine = [s for s in alice_claimed["selections"] if s["mine"]]
    assert [(s["market"], s["outcome"]) for s in mine] == [("MATCH_ODDS", "HOME")]
    assert all(
        s["taken_by_player_id"] is None for s in alice_claimed["selections"] if not s["mine"]
    )


async def test_fixture_scope_still_lets_a_member_repick_within_their_own_game(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """A member owns the whole game, so switching market inside it is not a conflict."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["solo"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
    await _set_pick_scope(league, PickScope.fixture)
    epl = fixtures[SAMPLE_EPL_EVENT_ID]

    assert (await _submit(client, league.slug, alice, epl, "MATCH_ODDS", "HOME")).status_code == 201
    switched = await _submit(client, league.slug, alice, epl, "BOTH_TEAMS_TO_SCORE", "YES")
    assert switched.status_code == 201, switched.text
    assert switched.json()["outcome"] == "YES"


async def test_fixture_scope_names_the_other_holder_on_a_game_the_caller_also_holds(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """A league switched to the fixture rule keeps picks written under the old one.

    Both members legitimately hold a selection on the same game, so the slate has to
    pick which of them a selection reports — and reporting the *caller* would show the
    game as free to the one member `_claim_conflict` is about to refuse.
    """
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob), league = await _seed_league(session, ["alice", "bob"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
    epl = fixtures[SAMPLE_EPL_EVENT_ID]

    # Written under the selection rule, which permits both, then the league switches.
    assert (await _submit(client, league.slug, alice, epl, "MATCH_ODDS", "HOME")).status_code == 201
    assert (await _submit(client, league.slug, bob, epl, "MATCH_ODDS", "DRAW")).status_code == 201
    await _set_pick_scope(league, PickScope.fixture)

    slate = (
        await client.get(f"/api/v1/leagues/{league.slug}/gameweek/current", headers=_auth(alice))
    ).json()
    claimed = {f["fixture_id"]: f for f in slate["fixtures"]}[epl]
    # Bob holds it too, so every selection Alice does not already own reads as his.
    for selection in claimed["selections"]:
        if (selection["market"], selection["outcome"]) == ("MATCH_ODDS", "HOME"):
            assert selection["mine"] is True
        else:
            assert selection["taken_by_player_id"] == str(bob.id)
            assert selection["mine"] is False


async def test_the_fixture_index_is_the_race_backstop(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """The partial unique index rejects a second holder even past the pre-check."""
    _, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob), league = await _seed_league(session, ["alice", "bob"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
    await _set_pick_scope(league, PickScope.fixture)
    epl = fixtures[SAMPLE_EPL_EVENT_ID]

    async with AsyncSessionLocal() as session:
        for player, outcome in ((alice, PickOutcome.HOME), (bob, PickOutcome.AWAY)):
            session.add(
                Pick(
                    league_id=league.id,
                    gameweek_id=gameweek.id,
                    fixture_id=uuid.UUID(epl),
                    player_id=player.id,
                    market=PickMarket.MATCH_ODDS,
                    outcome=outcome,
                    runner_name="whoever",
                    odds_at_pick=Decimal("2.00"),
                    pick_scope=PickScope.fixture,
                )
            )
        with pytest.raises(IntegrityError):
            await session.commit()

    # The same two rows are fine under the selection rule — the index is partial.
    async with AsyncSessionLocal() as session:
        for player, outcome in ((alice, PickOutcome.HOME), (bob, PickOutcome.AWAY)):
            session.add(
                Pick(
                    league_id=league.id,
                    gameweek_id=gameweek.id,
                    fixture_id=uuid.UUID(epl),
                    player_id=player.id,
                    market=PickMarket.MATCH_ODDS,
                    outcome=outcome,
                    runner_name="whoever",
                    odds_at_pick=Decimal("2.00"),
                    pick_scope=PickScope.selection,
                )
            )
        await session.commit()


async def test_tightening_to_fixture_scope_is_refused_when_it_would_break(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Two members already sharing a game must not be silently made illegal."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob), league = await _seed_league(session, ["alice", "bob"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
    epl = fixtures[SAMPLE_EPL_EVENT_ID]
    slug = league.slug

    assert (await _submit(client, slug, alice, epl, "MATCH_ODDS", "HOME")).status_code == 201
    assert (await _submit(client, slug, bob, epl, "MATCH_ODDS", "AWAY")).status_code == 201

    async with AsyncSessionLocal() as session:
        await session.execute(
            update(LeagueMembership)
            .where(
                LeagueMembership.league_id == league.id,
                LeagueMembership.player_id == alice.id,
            )
            .values(role=LeagueMemberRole.admin)
        )
        await session.commit()

    refused = await client.patch(
        f"/api/v1/leagues/{slug}",
        json={"pick_scope": "fixture"},
        headers=_auth(alice),
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"] == "PICK_SCOPE_CONFLICT"

    # Nothing changed: the league is still on the selection rule.
    detail = await client.get(f"/api/v1/leagues/{slug}", headers=_auth(alice))
    assert detail.json()["pick_scope"] == "selection"


async def test_switching_scope_restamps_pending_picks(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Old rows must not be exempted from the rule their league just adopted."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob), league = await _seed_league(session, ["alice", "bob"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
    epl, sl2 = fixtures[SAMPLE_EPL_EVENT_ID], fixtures[SAMPLE_SL2_EVENT_ID]
    slug = league.slug

    # Different games, so tightening the rule is legal.
    assert (await _submit(client, slug, alice, epl, "MATCH_ODDS", "HOME")).status_code == 201
    assert (await _submit(client, slug, bob, sl2, "MATCH_ODDS", "HOME")).status_code == 201

    async with AsyncSessionLocal() as session:
        await session.execute(
            update(LeagueMembership)
            .where(
                LeagueMembership.league_id == league.id,
                LeagueMembership.player_id == alice.id,
            )
            .values(role=LeagueMemberRole.admin)
        )
        await session.commit()

    ok = await client.patch(
        f"/api/v1/leagues/{slug}", json={"pick_scope": "fixture"}, headers=_auth(alice)
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["pick_scope"] == "fixture"

    async with AsyncSessionLocal() as session:
        scopes = await session.execute(
            select(Pick.pick_scope).where(
                Pick.league_id == league.id, Pick.gameweek_id == gameweek.id
            )
        )
        assert set(scopes.scalars().all()) == {PickScope.fixture}


# ── Batch 12: browsing back through the season ───────────────────────────────


async def test_gameweek_list_counts_fixtures_and_this_leagues_picks(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """The season list is the browsable history, counted per league."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob), league = await _seed_league(session, ["alice", "bob"])
        older = await _open_sample_gameweek(session, fake, league)
        newer = await _open_sample_gameweek(session, fake, league, weeks_later=1)
        newer_fixtures = await _fixture_ids(session, newer.id)
    slug = league.slug

    assert (
        await _submit(
            client, slug, alice, newer_fixtures[SAMPLE_EPL_EVENT_ID], "MATCH_ODDS", "HOME"
        )
    ).status_code == 201

    listed = (await client.get(f"/api/v1/leagues/{slug}/gameweeks", headers=_auth(alice))).json()
    by_id = {row["gameweek_id"]: row for row in listed}

    # Newest first, and both gameweeks are retained — nothing is pruned.
    assert [row["gameweek_id"] for row in listed][:2] == [str(newer.id), str(older.id)]
    assert by_id[str(newer.id)]["pick_count"] == 1
    assert by_id[str(older.id)]["pick_count"] == 0
    assert by_id[str(newer.id)]["fixture_count"] >= 2

    # Rounds are per-league since Batch 14, so another league does not merely see
    # these rounds empty — it does not see them at all.
    async with AsyncSessionLocal() as session:
        (carol,), other_league = await _seed_league(session, ["carol"])
    other = (
        await client.get(f"/api/v1/leagues/{other_league.slug}/gameweeks", headers=_auth(carol))
    ).json()
    assert {row["gameweek_id"] for row in other}.isdisjoint({str(newer.id), str(older.id)})


async def test_slate_and_coupon_read_a_named_gameweek(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Both reads default to the round in play and both accept an explicit gameweek.

    "In play" is Batch 65's meaning of it: the round whose picks are locked and whose
    results are not in yet. Members reported the leagues jumping "straight to the next
    week as soon as the picks are locked", and this is that complaint at the two surfaces
    it was seen on. The week turns when the round settles, not when it shuts.
    """
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["alice"])
        older = await _open_sample_gameweek(session, fake, league)
        older_fixtures = await _fixture_ids(session, older.id)
    slug = league.slug

    # Pick while only the older round exists — next week's card appears afterwards,
    # which is both the realistic order and the only unambiguous one: the two rounds
    # draw on the same pooled fixtures, so a fixture id alone cannot say which round
    # a submission means.
    assert (
        await _submit(
            client, slug, alice, older_fixtures[SAMPLE_EPL_EVENT_ID], "MATCH_ODDS", "HOME"
        )
    ).status_code == 201

    async with AsyncSessionLocal() as session:
        # The older round is over — which is what makes it the one a member browses
        # *back* to. Re-fetch: the league instance above belongs to a closed session.
        stored = (
            await session.execute(select(Gameweek).where(Gameweek.id == older.id))
        ).scalar_one()
        stored.status = GameweekStatus.locked
        stored.locks_at_utc = _now() - timedelta(hours=1)
        newer = await _open_sample_gameweek(
            session, fake, await session.get(League, league.id), weeks_later=1
        )

    async def default_slate() -> dict[str, Any]:
        return (
            await client.get(f"/api/v1/leagues/{slug}/gameweek/current", headers=_auth(alice))
        ).json()

    async def default_coupon() -> dict[str, Any]:
        return (await client.get(f"/api/v1/leagues/{slug}/coupon", headers=_auth(alice))).json()

    # Default while the older round is being played: that round, with Alice's leg on it —
    # even though next week's card already exists and is already taking picks.
    playing = await default_slate()
    assert playing["gameweek_id"] == str(older.id)
    assert playing["members_missing_picks"] == 0
    assert (await default_coupon())["leg_count"] == 1

    # Named: next week's round, browsed forward to from the one in play.
    ahead = (
        await client.get(
            f"/api/v1/leagues/{slug}/gameweek/current?gameweek_id={newer.id}",
            headers=_auth(alice),
        )
    ).json()
    assert ahead["gameweek_id"] == str(newer.id)
    assert ahead["members_missing_picks"] == 1

    # The results land. Only now does the week turn.
    async with AsyncSessionLocal() as session:
        stored = (
            await session.execute(select(Gameweek).where(Gameweek.id == older.id))
        ).scalar_one()
        stored.status = GameweekStatus.settled
        stored.settled_at = _now()
        await session.commit()

    assert (await default_slate())["gameweek_id"] == str(newer.id)
    assert (await default_slate())["members_missing_picks"] == 1

    # Named: the older one, where Alice's pick is still visible.
    past_slate = (
        await client.get(
            f"/api/v1/leagues/{slug}/gameweek/current?gameweek_id={older.id}",
            headers=_auth(alice),
        )
    ).json()
    assert past_slate["gameweek_id"] == str(older.id)
    assert past_slate["members_missing_picks"] == 0

    past_coupon = (
        await client.get(
            f"/api/v1/leagues/{slug}/coupon?gameweek_id={older.id}", headers=_auth(alice)
        )
    ).json()
    assert past_coupon["gameweek_id"] == str(older.id)
    assert past_coupon["leg_count"] == 1

    settled_default = await default_coupon()
    assert settled_default["gameweek_id"] == str(newer.id)
    assert settled_default["leg_count"] == 0


async def test_results_lists_only_settled_gameweeks_with_winner_and_outcome(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Batch 25 — a settled week's headline: who won, their points, the coupon outcome."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob), league = await _seed_league(session, ["alice", "bob"])
        older = await _open_sample_gameweek(session, fake, league)
        older_fixtures = await _fixture_ids(session, older.id)
    slug = league.slug

    # Alice takes Arsenal (home, wins); Bob takes Brechin (away, loses to Forfar at home).
    assert (
        await _submit(
            client, slug, alice, older_fixtures[SAMPLE_EPL_EVENT_ID], "MATCH_ODDS", "HOME"
        )
    ).status_code == 201
    assert (
        await _submit(client, slug, bob, older_fixtures[SAMPLE_SL2_EVENT_ID], "MATCH_ODDS", "AWAY")
    ).status_code == 201

    async with AsyncSessionLocal() as session:
        # A second, still-open round — must not appear in the results list.
        newer = await _open_sample_gameweek(
            session, fake, await session.get(League, league.id), weeks_later=1
        )

        fake.close_markets(
            {
                SAMPLE_EPL_MATCH_ODDS_MKT: SAMPLE_ARSENAL_SEL,
                SAMPLE_SL2_MATCH_ODDS_MKT: SAMPLE_FORFAR_SEL,
            }
        )
        settlements = await fake.settle([SAMPLE_EPL_EVENT_ID, SAMPLE_SL2_EVENT_ID])
        gameweek = (
            await session.execute(select(Gameweek).where(Gameweek.id == older.id))
        ).scalar_one()
        await scoring.settle_gameweek(session, gameweek, settlements)
        await session.commit()

    results = (
        await client.get(
            f"/api/v1/leagues/{slug}/results",
            params={"season": SAMPLE_SLATE_SEASON},
            headers=_auth(alice),
        )
    ).json()

    assert [row["gameweek_id"] for row in results] == [str(older.id)]
    assert str(newer.id) not in {row["gameweek_id"] for row in results}
    row = results[0]
    assert row["winner_names"] == [alice.display_name]
    assert row["winner_points"] == 19  # round(1.9 × 10)
    assert row["leg_count"] == 2
    assert row["combined_odds"] == 5.89  # 1.9 × 3.1
    assert row["all_won"] is False  # Bob's Brechin lost
    # Batch 79: `all_won` alone reads the same for five of six and none of six.
    assert row["picks_won"] == 1, "Alice's Arsenal landed and Bob's Brechin did not"


async def test_a_fifty_leg_price_survives_every_coupon_summary(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Batch 183: one huge acca must not permanently 500 any read of the round."""
    client, _ = client_and_fake
    tag = uuid.uuid4().hex[:8]
    pin_hash = hash_pin("1234")
    async with AsyncSessionLocal() as session:
        players = [
            Profile(
                display_name=f"stress-{index:02d}-{tag}",
                pin_hash=pin_hash,
                role=UserRole.player,
            )
            for index in range(50)
        ]
        session.add_all(players)
        await session.flush()
        league = League(
            slug=f"stress-{tag}",
            name=f"Stress {tag}",
            created_by=players[0].id,
            max_members=50,
        )
        session.add(league)
        await session.flush()
        session.add_all(
            LeagueMembership(league_id=league.id, player_id=player.id) for player in players
        )
        gameweek = Gameweek(
            league_id=league.id,
            starts_on=same_weekday_in_current_season(SAMPLE_SATURDAY),
            number=1,
            status=GameweekStatus.settled,
            locks_at_utc=_now() - timedelta(hours=2),
            settled_at=_now(),
        )
        session.add(gameweek)
        await session.flush()

        fixtures = [
            Fixture(
                provider_event_id=f"stress-{tag}-{index:02d}",
                home=f"Home {index:02d}",
                away=f"Away {index:02d}",
                kickoff_utc=_now() - timedelta(hours=1, minutes=index),
                competition="Stress league",
                competition_id="stress-league",
            )
            for index in range(50)
        ]
        session.add_all(fixtures)
        await session.flush()
        session.add_all(
            GameweekFixture(gameweek_id=gameweek.id, fixture_id=fixture.id) for fixture in fixtures
        )
        session.add_all(
            Pick(
                league_id=league.id,
                gameweek_id=gameweek.id,
                fixture_id=fixture.id,
                player_id=player.id,
                market=PickMarket.MATCH_ODDS,
                outcome=PickOutcome.HOME,
                runner_name=fixture.home,
                odds_at_pick=Decimal("3.32"),
                points_awarded=33,
                status=PickStatus.won,
                pick_scope=PickScope.selection,
            )
            for player, fixture in zip(players, fixtures, strict=True)
        )
        await session.commit()

    coupon = await client.get(f"/api/v1/leagues/{league.slug}/coupon", headers=_auth(players[0]))
    results = await client.get(f"/api/v1/leagues/{league.slug}/results", headers=_auth(players[0]))
    home = await client.get("/api/v1/me/cross-league-summary", headers=_auth(players[0]))
    assert coupon.status_code == results.status_code == home.status_code == 200

    expected = float(Decimal("113999825143316519753879208.99"))
    home_league = {row["slug"]: row for row in home.json()["per_league"]}[league.slug]
    prices = {
        "coupon": coupon.json()["combined_odds"],
        "results": results.json()[0]["combined_odds"],
        "home current round": home_league["current_round"]["combined_odds"],
        "home last result": home_league["last_result"]["combined_odds"],
    }
    assert prices == {surface: expected for surface in prices}


# ── Batch 67: what a round looks like once it has been played ──────────────────
#
# `CombinedAccaView` showed a won/lost badge per leg and an "All legs won" line, which is
# the outcome and not the *result*. The scoreline is not on `fixtures` — the odds provider
# settles in market and outcome terms and keeps no goals — so it is reached through a
# name-based join to `matches`, and a wrong join would print a false scoreline against a
# real member's pick. These walk that through the endpoint the screen actually calls.


async def _record_played_match(
    home: str, away: str, competition_id: str, kickoff: datetime, score: tuple[int, int]
) -> None:
    """A finished match on the football-data side, as the sweep would have written it.

    Existing matches in the same competition and window are cleared first, and that is
    load-bearing rather than tidiness: this module commits, the fixture pool is shared by
    ``provider_event_id``, so every test here works against the *same* Arsenal v Chelsea
    row. Without the clear, the third test to seed a result finds three candidates on one
    day and `scorelines_for` correctly refuses to guess between them — the ambiguity guard
    firing on an artefact of test order rather than on anything real.
    """
    async with AsyncSessionLocal() as session:
        await session.execute(
            delete(Match).where(
                Match.competition_id == competition_id,
                Match.kickoff_utc >= kickoff - timedelta(days=7),
                Match.kickoff_utc <= kickoff + timedelta(days=7),
            )
        )
        teams = []
        for name in (home, away):
            team = Team(
                provider_team_id=f"t-{uuid.uuid4().hex[:10]}",
                name=name,
                normalised_name=normalise_name(name),
                competition_id=competition_id,
            )
            session.add(team)
            teams.append(team)
        await session.flush()
        session.add(
            Match(
                provider_match_id=f"m-{uuid.uuid4().hex[:10]}",
                competition_id=competition_id,
                competition="Sampled",
                season=2026,
                kickoff_utc=kickoff,
                home_team_id=teams[0].id,
                away_team_id=teams[1].id,
                home_goals=score[0],
                away_goals=score[1],
                finished=True,
            )
        )
        await session.commit()


async def _settle_sample_round(fake: FakeBetfair, gameweek_id: uuid.UUID) -> None:
    """Arsenal and Forfar win, and the round settles — the canned result the suite uses."""
    async with AsyncSessionLocal() as session:
        fake.close_markets(
            {
                SAMPLE_EPL_MATCH_ODDS_MKT: SAMPLE_ARSENAL_SEL,
                SAMPLE_SL2_MATCH_ODDS_MKT: SAMPLE_FORFAR_SEL,
            }
        )
        settlements = await fake.settle([SAMPLE_EPL_EVENT_ID, SAMPLE_SL2_EVENT_ID])
        stored = (
            await session.execute(select(Gameweek).where(Gameweek.id == gameweek_id))
        ).scalar_one()
        await scoring.settle_gameweek(session, stored, settlements)
        await session.commit()


async def test_a_settled_coupon_carries_each_legs_scoreline_and_points(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """The result, next to the outcome, for the legs whose match could be resolved.

    Both legs of the sample card are settled; only one of them has a played match on the
    football side. The other is the failing-open case in the same response: its outcome
    renders, its scoreline does not, and nothing errors.
    """
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob), league = await _seed_league(session, ["alice", "bob"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
        epl_fixture = (
            (
                await session.execute(
                    select(Fixture).where(Fixture.provider_event_id == SAMPLE_EPL_EVENT_ID)
                )
            )
            .scalars()
            .first()
        )
        assert epl_fixture is not None
        kickoff, competition_id = epl_fixture.kickoff_utc, epl_fixture.competition_id
    slug = league.slug

    assert (
        await _submit(client, slug, alice, fixtures[SAMPLE_EPL_EVENT_ID], "MATCH_ODDS", "HOME")
    ).status_code == 201
    assert (
        await _submit(client, slug, bob, fixtures[SAMPLE_SL2_EVENT_ID], "MATCH_ODDS", "AWAY")
    ).status_code == 201

    # Only the Arsenal game is on the football side. The Scottish one is the competition
    # the source does not carry — the every-week case for the non-league tiers.
    await _record_played_match("Arsenal", "Chelsea", competition_id, kickoff, (2, 1))
    await _settle_sample_round(fake, gameweek.id)

    coupon = (await client.get(f"/api/v1/leagues/{slug}/coupon", headers=_auth(alice))).json()

    assert coupon["status"] == "settled"
    by_fixture = {leg["fixture_id"]: leg for leg in coupon["legs"]}
    won = by_fixture[fixtures[SAMPLE_EPL_EVENT_ID]]
    assert (won["home_goals"], won["away_goals"]) == (2, 1)
    assert won["status"] == "won"
    assert won["points_awarded"] == 19  # round(1.9 × 10)

    unresolved = by_fixture[fixtures[SAMPLE_SL2_EVENT_ID]]
    assert unresolved["home_goals"] is None, "no match to resolve means no score, not nil-nil"
    assert unresolved["away_goals"] is None
    assert unresolved["status"] == "lost", "the outcome still renders"
    assert unresolved["points_awarded"] == 0


async def test_an_unsettled_round_carries_no_scoreline(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """A partial score beside a pending pick would read as final. Live scores are Batch 72."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["alice"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
        epl_fixture = (
            (
                await session.execute(
                    select(Fixture).where(Fixture.provider_event_id == SAMPLE_EPL_EVENT_ID)
                )
            )
            .scalars()
            .first()
        )
        assert epl_fixture is not None
        kickoff, competition_id = epl_fixture.kickoff_utc, epl_fixture.competition_id
    slug = league.slug

    assert (
        await _submit(client, slug, alice, fixtures[SAMPLE_EPL_EVENT_ID], "MATCH_ODDS", "HOME")
    ).status_code == 201
    await _record_played_match("Arsenal", "Chelsea", competition_id, kickoff, (2, 1))

    coupon = (await client.get(f"/api/v1/leagues/{slug}/coupon", headers=_auth(alice))).json()

    assert coupon["status"] != "settled"
    assert all(leg["home_goals"] is None for leg in coupon["legs"])


async def test_scrolling_back_to_an_older_settled_round_shows_its_result(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Not only the most recent one — the owner's seventh point is browsing history.

    The round is named explicitly while a *newer* one is current, which is the state a
    member is in when they scroll back through the season.
    """
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["alice"])
        older = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, older.id)
        epl_fixture = (
            (
                await session.execute(
                    select(Fixture).where(Fixture.provider_event_id == SAMPLE_EPL_EVENT_ID)
                )
            )
            .scalars()
            .first()
        )
        assert epl_fixture is not None
        kickoff, competition_id = epl_fixture.kickoff_utc, epl_fixture.competition_id
    slug = league.slug

    assert (
        await _submit(client, slug, alice, fixtures[SAMPLE_EPL_EVENT_ID], "MATCH_ODDS", "HOME")
    ).status_code == 201
    await _record_played_match("Arsenal", "Chelsea", competition_id, kickoff, (3, 0))
    await _settle_sample_round(fake, older.id)

    async with AsyncSessionLocal() as session:
        newer = await _open_sample_gameweek(
            session, fake, await session.get(League, league.id), weeks_later=1
        )
    current = (await client.get(f"/api/v1/leagues/{slug}/coupon", headers=_auth(alice))).json()
    assert current["gameweek_id"] == str(newer.id), "the league has moved on"

    browsed = (
        await client.get(
            f"/api/v1/leagues/{slug}/coupon?gameweek_id={older.id}", headers=_auth(alice)
        )
    ).json()

    assert browsed["gameweek_id"] == str(older.id)
    leg = browsed["legs"][0]
    assert (leg["home_goals"], leg["away_goals"]) == (3, 0)


async def test_an_unknown_or_malformed_gameweek_id_is_a_404(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """A query-string id the caller invented must 404, not 500."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["alice"])
        await _open_sample_gameweek(session, fake, league)
    slug = league.slug

    for bad in (str(uuid.uuid4()), "not-a-uuid", ""):
        slate = await client.get(
            f"/api/v1/leagues/{slug}/gameweek/current?gameweek_id={bad}", headers=_auth(alice)
        )
        coupon = await client.get(
            f"/api/v1/leagues/{slug}/coupon?gameweek_id={bad}", headers=_auth(alice)
        )
        assert slate.status_code == 404, f"{bad!r} → {slate.text}"
        assert coupon.status_code == 404, f"{bad!r} → {coupon.text}"


# ── Batch 13: the per-league member profile ──────────────────────────────────


async def test_profile_reports_this_leagues_record_and_settled_history(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Win rate and history come from the same settled picks the table counts."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob), league = await _seed_league(session, ["alice", "bob"])
        gameweek = await _open_sample_gameweek(
            session, fake, league, starts_on=same_weekday_in_current_season(SAMPLE_SATURDAY)
        )
        fixtures = await _fixture_ids(session, gameweek.id)
    epl, sl2 = fixtures[SAMPLE_EPL_EVENT_ID], fixtures[SAMPLE_SL2_EVENT_ID]
    slug = league.slug

    assert (await _submit(client, slug, alice, epl, "MATCH_ODDS", "HOME")).status_code == 201
    assert (await _submit(client, slug, bob, sl2, "MATCH_ODDS", "HOME")).status_code == 201

    # Settle: Arsenal (Alice) wins, Forfar (Bob) also wins — then check the split.
    async with AsyncSessionLocal() as session:
        fake.close_markets({SAMPLE_EPL_MATCH_ODDS_MKT: SAMPLE_ARSENAL_SEL})
        settlements = await fake.settle([SAMPLE_EPL_EVENT_ID])
        stored = (
            await session.execute(select(Gameweek).where(Gameweek.id == gameweek.id))
        ).scalar_one()
        await scoring.settle_gameweek(session, stored, settlements)
        await session.commit()

    profile = (
        await client.get(f"/api/v1/leagues/{slug}/players/{alice.id}/profile", headers=_auth(alice))
    ).json()

    assert profile["display_name"] == alice.display_name
    assert profile["picks_played"] == 1
    assert profile["picks_won"] == 1
    assert profile["win_rate_pct"] == 100
    assert profile["total_points"] == 19  # round(1.90 × 10)

    # History carries the settled pick, and only that one.
    assert len(profile["history"]) == 1
    entry = profile["history"][0]
    assert entry["home"] == "Arsenal" and entry["status"] == "won"
    assert entry["points_awarded"] == 19
    assert entry["odds"] == 1.9

    # Bob's pick never settled, so his record is untested rather than bad.
    bob_profile = (
        await client.get(f"/api/v1/leagues/{slug}/players/{bob.id}/profile", headers=_auth(alice))
    ).json()
    assert bob_profile["picks_played"] == 0
    assert bob_profile["win_rate_pct"] is None
    assert bob_profile["history"] == []


async def test_profile_is_scoped_to_the_league_it_is_read_through(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """A member of two leagues has two records, and one league cannot see the other."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob), first = await _seed_league(session, ["alice", "bob"])
        gameweek = await _open_sample_gameweek(session, fake, first)
        fixtures = await _fixture_ids(session, gameweek.id)
        # A second league Alice also belongs to, but has not picked in.
        second = League(slug=f"cpn2-{uuid.uuid4().hex[:8]}", name="Second", created_by=alice.id)
        session.add(second)
        await session.flush()
        session.add(LeagueMembership(league_id=second.id, player_id=alice.id))
        await session.commit()
        second_slug = second.slug
    epl = fixtures[SAMPLE_EPL_EVENT_ID]

    assert (await _submit(client, first.slug, alice, epl, "MATCH_ODDS", "HOME")).status_code == 201

    in_second = (
        await client.get(
            f"/api/v1/leagues/{second_slug}/players/{alice.id}/profile", headers=_auth(alice)
        )
    ).json()
    assert in_second["picks_played"] == 0, "the other league's picks must not leak in"

    # Bob is not in the second league, so he has no record there.
    missing = await client.get(
        f"/api/v1/leagues/{second_slug}/players/{bob.id}/profile", headers=_auth(alice)
    )
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Player is not in this league"


async def test_profile_rejects_a_non_member_caller_and_a_malformed_id(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["alice"])
        (outsider,), _ = await _seed_league(session, ["outsider"])

    # A member of another league cannot read this league's profiles at all.
    forbidden = await client.get(
        f"/api/v1/leagues/{league.slug}/players/{alice.id}/profile", headers=_auth(outsider)
    )
    assert forbidden.status_code == 403

    # A player id that cannot be a UUID is a miss, not a 500.
    malformed = await client.get(
        f"/api/v1/leagues/{league.slug}/players/not-a-uuid/profile", headers=_auth(alice)
    )
    assert malformed.status_code == 404


# ── Batch 14: per-league rounds and per-league windows ───────────────────────


async def test_two_leagues_play_different_cards_at_the_same_time(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """The change Batch 14 exists for: one global round no longer binds everyone."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), saturday_league = await _seed_league(session, ["alice"])
        (bob,), friday_league = await _seed_league(session, ["bob"])
        # A Friday-to-Monday league. The canned card sits on a Saturday, which is
        # inside that range, so both leagues can be given a real slate.
        friday_league.slate_start_weekday = 4
        friday_league.slate_start_minute = 19 * 60
        friday_league.slate_end_weekday = 0
        friday_league.slate_end_minute = 22 * 60
        friday_league.lock_offset_minutes = 60
        await session.commit()
        await session.refresh(friday_league)

        saturday_round = await _open_sample_gameweek(session, fake, saturday_league)
        friday_slate = await fake.fetch_slate(
            window_for(friday_league), SAMPLE_SATURDAY - timedelta(days=1)
        )
        friday_round = await sync_slate(session, friday_league, friday_slate)
        friday_round.status = GameweekStatus.open
        friday_round.locks_at_utc = _now() + timedelta(hours=2)
        await session.commit()
        await session.refresh(friday_round)

    # Each league's slate is its own round, on its own date.
    for player, league, expected in (
        (alice, saturday_league, saturday_round),
        (bob, friday_league, friday_round),
    ):
        slate = (
            await client.get(
                f"/api/v1/leagues/{league.slug}/gameweek/current", headers=_auth(player)
            )
        ).json()
        assert slate["gameweek_id"] == str(expected.id)
        assert slate["starts_on"] == expected.starts_on.isoformat()

    assert saturday_round.starts_on != friday_round.starts_on, "different windows, different dates"

    # The Friday league's lock is an hour before Friday 19:00, not 14:30 Saturday.
    assert friday_round.id != saturday_round.id


async def test_a_league_cannot_read_another_leagues_round(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Knowing a round's id must not be enough to read it.

    Before Batch 14 ``gameweek_by_id`` was a bare primary-key lookup, so any member
    of any league could read any round by id. Rounds are league-owned now and the
    lookup is scoped, so someone else's round is indistinguishable from one that
    does not exist.
    """
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), theirs = await _seed_league(session, ["alice"])
        (mallory,), mine = await _seed_league(session, ["mallory"])
        their_round = await _open_sample_gameweek(session, fake, theirs)
        await _open_sample_gameweek(session, fake, await session.get(League, mine.id))

    for path in ("gameweek/current", "coupon"):
        peek = await client.get(
            f"/api/v1/leagues/{mine.slug}/{path}?gameweek_id={their_round.id}",
            headers=_auth(mallory),
        )
        assert peek.status_code == 404, f"{path} leaked another league's round: {peek.text}"

    # And the owner can still read it perfectly well.
    ok = await client.get(
        f"/api/v1/leagues/{theirs.slug}/gameweek/current?gameweek_id={their_round.id}",
        headers=_auth(alice),
    )
    assert ok.status_code == 200


async def test_a_fixture_off_this_leagues_card_cannot_be_picked(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Pooled fixtures are shared, so membership of a card has to be checked."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), playing = await _seed_league(session, ["alice"])
        (bob,), not_playing = await _seed_league(session, ["bob"])
        gameweek = await _open_sample_gameweek(session, fake, playing)
        fixtures = await _fixture_ids(session, gameweek.id)
    epl = fixtures[SAMPLE_EPL_EVENT_ID]

    # Bob's league has no rounds at all, so the pooled fixture is not on his card.
    refused = await _submit(client, not_playing.slug, bob, epl, "MATCH_ODDS", "HOME")
    assert refused.status_code == 404
    assert refused.json()["detail"] == "Fixture is not on this league's slate"

    # Alice's league is playing it.
    assert (
        await _submit(client, playing.slug, alice, epl, "MATCH_ODDS", "HOME")
    ).status_code == 201


async def test_reminders_reach_every_league_not_just_one(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """``members_missing_picks`` had no league filter before Batch 14.

    A reminder for one round went to every member of every league in the database.
    """
    _, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), first = await _seed_league(session, ["alice"])
        (bob,), second = await _seed_league(session, ["bob"])
        first_round = await _open_sample_gameweek(session, fake, first)
        await _open_sample_gameweek(session, fake, await session.get(League, second.id))

        recipients = await members_missing_picks(session, first_round)

    names = {r.player_id for r in recipients}
    assert str(alice.id) in names
    assert str(bob.id) not in names, "another league's members must not be reminded"


# ── Batch 15: league admin configuration ─────────────────────────────────────


async def _make_admin(league: League, player: Profile) -> None:
    async with AsyncSessionLocal() as session:
        await session.execute(
            update(LeagueMembership)
            .where(
                LeagueMembership.league_id == league.id,
                LeagueMembership.player_id == player.id,
            )
            .values(role=LeagueMemberRole.admin)
        )
        await session.commit()


async def test_create_league_carries_window_markets_and_competitions(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Everything an admin configures is settable at creation, and echoed back."""
    client, _ = client_and_fake
    async with AsyncSessionLocal() as session:
        (creator,), _throwaway = await _seed_league(session, ["founder"])

    body = {
        "name": f"Config Crew {uuid.uuid4().hex[:6]}",
        "offered_markets": ["MATCH_ODDS"],
        "competitions": [{"slug": SAMPLE_EPL_ID, "name": "English Premier League"}],
        "slate_start_weekday": 4,
        "slate_start_minute": 19 * 60,
        "slate_end_weekday": 0,
        "slate_end_minute": 22 * 60,
        "lock_offset_minutes": 60,
    }
    r = await client.post("/api/v1/leagues", json=body, headers=_auth(creator))
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["offered_markets"] == ["MATCH_ODDS"]
    assert data["competitions"] == [{"slug": SAMPLE_EPL_ID, "name": "English Premier League"}]
    assert data["slate_window"] == {
        "start_weekday": 4,
        "start_minute": 1140,
        "end_weekday": 0,
        "end_minute": 1320,
        "lock_offset_minutes": 60,
        # Batch 27: unset unless asked for — "claimable as soon as it is published".
        "pick_open_offset_minutes": None,
    }

    # A league created with no config takes the old defaults: all UK, both markets, Sat 15:00.
    plain = await client.post(
        "/api/v1/leagues",
        json={"name": f"Plain {uuid.uuid4().hex[:6]}"},
        headers=_auth(creator),
    )
    pd = plain.json()
    assert pd["competitions"] is None
    assert pd["offered_markets"] == ["MATCH_ODDS", "BOTH_TEAMS_TO_SCORE"]
    assert pd["slate_window"]["start_weekday"] == 5 and pd["slate_window"]["start_minute"] == 900


async def test_admin_edits_window_markets_and_competitions(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """The same fields are editable after creation via PATCH, gated by LeagueAdminDep."""
    client, _ = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["boss"])
    await _make_admin(league, alice)
    slug = league.slug

    r = await client.patch(
        f"/api/v1/leagues/{slug}",
        json={
            "slate_start_weekday": 4,
            "lock_offset_minutes": 120,
            "offered_markets": ["BOTH_TEAMS_TO_SCORE"],
            "competitions": [{"slug": SAMPLE_SL2_ID, "name": "Scottish League Two"}],
        },
        headers=_auth(alice),
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["slate_window"]["start_weekday"] == 4
    assert data["slate_window"]["lock_offset_minutes"] == 120
    assert data["offered_markets"] == ["BOTH_TEAMS_TO_SCORE"]
    assert data["competitions"] == [{"slug": SAMPLE_SL2_ID, "name": "Scottish League Two"}]

    # Passing competitions: null returns to the all-UK group (distinct from "unchanged").
    back = await client.patch(
        f"/api/v1/leagues/{slug}", json={"competitions": None}, headers=_auth(alice)
    )
    assert back.status_code == 200 and back.json()["competitions"] is None
    # Omitting competitions leaves the all-UK setting untouched.
    untouched = await client.patch(
        f"/api/v1/leagues/{slug}", json={"lock_offset_minutes": 45}, headers=_auth(alice)
    )
    assert untouched.json()["competitions"] is None


async def test_admin_sets_and_clears_the_pick_open_time(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Batch 27's control, alongside the rest of the window settings."""
    client, _ = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["timekeeper"])
    await _make_admin(league, alice)
    slug = league.slug

    # A new league announces no opening — the pre-batch rule.
    before = await client.get(f"/api/v1/leagues/{slug}", headers=_auth(alice))
    assert before.json()["slate_window"]["pick_open_offset_minutes"] is None

    a_week = 7 * 24 * 60
    r = await client.patch(
        f"/api/v1/leagues/{slug}",
        json={"pick_open_offset_minutes": a_week},
        headers=_auth(alice),
    )
    assert r.status_code == 200, r.text
    assert r.json()["slate_window"]["pick_open_offset_minutes"] == a_week

    # Omitting it leaves the announcement alone…
    kept = await client.patch(
        f"/api/v1/leagues/{slug}", json={"lock_offset_minutes": 45}, headers=_auth(alice)
    )
    assert kept.json()["slate_window"]["pick_open_offset_minutes"] == a_week
    # …and null switches it back off, which is why null cannot mean "unchanged" here.
    cleared = await client.patch(
        f"/api/v1/leagues/{slug}", json={"pick_open_offset_minutes": None}, headers=_auth(alice)
    )
    assert cleared.json()["slate_window"]["pick_open_offset_minutes"] is None


async def test_a_claim_period_cannot_close_before_it_opens(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Refused as a 422 in both directions, rather than reaching the database's check."""
    client, _ = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["backwards"])
    await _make_admin(league, alice)
    slug = league.slug

    # Picks opening *after* they lock — both offsets count back from the same anchor.
    r = await client.patch(
        f"/api/v1/leagues/{slug}",
        json={"lock_offset_minutes": 60, "pick_open_offset_minutes": 30},
        headers=_auth(alice),
    )
    assert r.status_code == 422, r.text

    # And a lock moved on its own must still clear an offset it never mentions.
    ok = await client.patch(
        f"/api/v1/leagues/{slug}", json={"pick_open_offset_minutes": 120}, headers=_auth(alice)
    )
    assert ok.status_code == 200, ok.text
    late_lock = await client.patch(
        f"/api/v1/leagues/{slug}", json={"lock_offset_minutes": 180}, headers=_auth(alice)
    )
    assert late_lock.status_code == 422, late_lock.text

    # Creation is guarded the same way.
    bad = await client.post(
        "/api/v1/leagues",
        json={
            "name": f"Backwards {uuid.uuid4().hex[:6]}",
            "lock_offset_minutes": 60,
            "pick_open_offset_minutes": 30,
        },
        headers=_auth(alice),
    )
    assert bad.status_code == 422, bad.text


async def test_offered_markets_hide_from_the_slate_and_block_submit(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """A market the league does not offer is neither shown nor accepted."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["mo-only"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
        # Restrict this league to Match Odds only.
        stored = await session.get(League, league.id)
        assert stored is not None
        stored.offered_markets = [PickMarket.MATCH_ODDS]
        await session.commit()
    epl = fixtures[SAMPLE_EPL_EVENT_ID]
    slug = league.slug

    slate = (
        await client.get(f"/api/v1/leagues/{slug}/gameweek/current", headers=_auth(alice))
    ).json()
    epl_fixture = {f["fixture_id"]: f for f in slate["fixtures"]}[epl]
    assert {s["market"] for s in epl_fixture["selections"]} == {"MATCH_ODDS"}, "BTTS must be hidden"

    # Submitting the hidden market is refused even posted directly.
    refused = await _submit(client, slug, alice, epl, "BOTH_TEAMS_TO_SCORE", "YES")
    assert refused.status_code == 422 and refused.json()["detail"] == "MARKET_NOT_OFFERED"
    # The offered market is still pickable.
    assert (await _submit(client, slug, alice, epl, "MATCH_ODDS", "HOME")).status_code == 201


async def test_competition_catalogue_comes_from_the_provider_not_from_fixtures(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Batch 21: the picker is populated without this league having run a slate.

    `fixtures` is a pool shared by every league, so "empty" is not assertable in this
    committed database. The discriminator is `SAMPLE_LA_LIGA_ID` instead: `fetch_slate`
    drops it on the country rule, so no round can ever pool it and its presence in the
    catalogue can only mean the provider was asked.
    """
    client, _ = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["cataloguer"])
        rows = await session.execute(select(Fixture.competition_id).distinct())
        pooled = set(rows.scalars().all())
    await _make_admin(league, alice)

    cat = (
        await client.get(f"/api/v1/leagues/{league.slug}/competitions", headers=_auth(alice))
    ).json()
    assert cat["all_uk"] is True
    assert cat["selected"] == []
    by_slug = {c["slug"]: c["name"] for c in cat["available"]}
    assert by_slug.get(SAMPLE_EPL_ID) == "English Premier League"
    assert by_slug.get(SAMPLE_SL2_ID) == "Scottish League Two"
    assert SAMPLE_LA_LIGA_ID not in pooled
    assert by_slug.get(SAMPLE_LA_LIGA_ID) == "Spanish La Liga"


async def test_competition_catalogue_falls_back_to_pooled_when_the_provider_is_down(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """An upstream failure degrades to the old catalogue rather than locking the admin out.

    The picker is also how a league *un*-narrows itself, so a 503 here would leave an
    admin unable to change a selection they can no longer see.
    """
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["degrader"])
        # Pool the sample fixtures into the shared table via this league's round.
        await _open_sample_gameweek(session, fake, league)
    await _make_admin(league, alice)

    app.dependency_overrides[get_odds_provider] = lambda: _BrokenCatalogue()
    try:
        r = await client.get(f"/api/v1/leagues/{league.slug}/competitions", headers=_auth(alice))
    finally:
        app.dependency_overrides[get_odds_provider] = lambda: fake

    assert r.status_code == 200
    by_slug = {c["slug"]: c["name"] for c in r.json()["available"]}
    assert by_slug.get(SAMPLE_EPL_ID) == "English Premier League"
    assert by_slug.get(SAMPLE_SL2_ID) == "Scottish League Two"


class _BrokenCatalogue(FakeBetfair):
    """The canned provider with an unreachable competition catalogue."""

    async def fetch_competitions(self, **_: object) -> list[Competition]:
        raise OddsProviderAPIError("upstream unreachable")


async def test_the_ad_hoc_round_endpoint_is_gone(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Batch 112 removed it, and "removed" means the route is not there.

    Three tests stood here — a filtered round, its rate limit, and its 422 on a barren
    date. They went with the endpoint. What replaces them is the assertion that nothing was
    left behind: a league's rounds are its cadence and nothing else, and an extra week
    becomes a deployment-level fact in Batch 113 rather than a per-league write.

    A `405` rather than a `404` because `GET /{slug}/gameweeks` — the season list — still
    lives at this path. That is the point of asserting it: the method is gone, the
    collection is not.
    """
    client, _ = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["noadhoc"])
    await _make_admin(league, alice)

    posted = await client.post(
        f"/api/v1/leagues/{league.slug}/gameweeks",
        json={"starts_on": SAMPLE_SATURDAY.isoformat()},
        headers=_auth(alice),
    )

    assert posted.status_code == 405, posted.text
    listed = await client.get(f"/api/v1/leagues/{league.slug}/gameweeks", headers=_auth(alice))
    assert listed.status_code == 200, "the season list is untouched"


async def test_config_surfaces_are_gated_to_admins(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """A plain member cannot edit config, read the catalogue, or create a round."""
    client, _ = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob), league = await _seed_league(session, ["admin", "member"])
    await _make_admin(league, alice)  # bob stays a plain member
    slug = league.slug

    assert (
        await client.patch(
            f"/api/v1/leagues/{slug}", json={"lock_offset_minutes": 45}, headers=_auth(bob)
        )
    ).status_code == 403
    assert (
        await client.get(f"/api/v1/leagues/{slug}/competitions", headers=_auth(bob))
    ).status_code == 403
    # The admin is allowed the catalogue.
    assert (
        await client.get(f"/api/v1/leagues/{slug}/competitions", headers=_auth(alice))
    ).status_code == 200


# ── Batch 26: the cross-league summary behind home and the career profile ────


async def _also_in(session: AsyncSession, name: str, members: list[Profile]) -> League:
    """A further league the given players belong to, created by the first of them."""
    league = League(slug=f"cpn-{uuid.uuid4().hex[:8]}", name=name, created_by=members[0].id)
    session.add(league)
    await session.flush()
    for player in members:
        session.add(LeagueMembership(league_id=league.id, player_id=player.id))
    await session.commit()
    await session.refresh(league)
    return league


async def _settle_all(gameweek: Gameweek, fake: FakeBetfair) -> None:
    """Settle a round against the canned EPL result (Arsenal win)."""
    async with AsyncSessionLocal() as session:
        fake.close_markets({SAMPLE_EPL_MATCH_ODDS_MKT: SAMPLE_ARSENAL_SEL})
        settlements = await fake.settle([SAMPLE_EPL_EVENT_ID])
        stored = (
            await session.execute(select(Gameweek).where(Gameweek.id == gameweek.id))
        ).scalar_one()
        await scoring.settle_gameweek(session, stored, settlements)
        await session.commit()


async def test_standings_by_league_keeps_leagues_apart(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """The batched table must agree with the per-league one and never pool picks."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob), first = await _seed_league(session, ["alice", "bob"])
        gameweek = await _open_sample_gameweek(session, fake, first)
        fixtures = await _fixture_ids(session, gameweek.id)
        second = await _also_in(session, "Second", [alice, bob])
    epl = fixtures[SAMPLE_EPL_EVENT_ID]

    assert (await _submit(client, first.slug, alice, epl, "MATCH_ODDS", "HOME")).status_code == 201
    await _settle_all(gameweek, fake)

    async with AsyncSessionLocal() as session:
        # Batch 80 added the form run; Batch 81 made it the default, so the batched call
        # and the per-league one agree without either being asked for anything special.
        # There is one ranking rule in the codebase and these two must never disagree.
        ids = [first.id, second.id]
        tables = await scoring.standings_by_league(session, ids, season=SAMPLE_SLATE_SEASON)
        for league_id in ids:
            assert tables[league_id] == await scoring.standings(
                session, league_id, season=SAMPLE_SLATE_SEASON
            )

        # `with_form=False` survives for exactly one caller: the table `routers/me.py`
        # rewinds to difference two ranks, which is never drawn.
        lean = await scoring.standings_by_league(
            session, ids, with_form=False, season=SAMPLE_SLATE_SEASON
        )
        assert all(row.recent_form == [] for row in lean[first.id])
        assert any(row.recent_form for row in tables[first.id]), "the default really is on"

    in_first = next(s for s in tables[first.id] if s.player_id == str(alice.id))
    in_second = next(s for s in tables[second.id] if s.player_id == str(alice.id))
    assert in_first.total_points == 19  # round(1.90 × 10)
    assert in_second.total_points == 0, "the first league's picks must not leak into the second"


async def test_cross_league_summary_totals_points_and_breaks_them_down(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Points and win rate sum across leagues; each league keeps its own rank."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob, carol), first = await _seed_league(session, ["alice", "bob", "carol"])
        first_gw = await _open_sample_gameweek(
            session, fake, first, starts_on=same_weekday_in_current_season(SAMPLE_SATURDAY)
        )
        first_fixtures = await _fixture_ids(session, first_gw.id)
        second = await _also_in(session, "Second", [alice, bob, carol])
        second_gw = await _open_sample_gameweek(
            session, fake, second, starts_on=same_weekday_in_current_season(SAMPLE_SATURDAY)
        )
        second_fixtures = await _fixture_ids(session, second_gw.id)

    # Alice wins in both leagues; the same fixture is claimable in each because
    # uniqueness is per league.
    for slug, fixtures in ((first.slug, first_fixtures), (second.slug, second_fixtures)):
        submitted = await _submit(
            client, slug, alice, fixtures[SAMPLE_EPL_EVENT_ID], "MATCH_ODDS", "HOME"
        )
        assert submitted.status_code == 201
    await _settle_all(first_gw, fake)
    await _settle_all(second_gw, fake)

    summary = (await client.get("/api/v1/me/cross-league-summary", headers=_auth(alice))).json()

    assert summary["leagues_count"] == 2
    assert summary["total_points"] == 38, "19 in each league — the same scale, so it sums"
    assert summary["picks_played"] == 2
    assert summary["picks_won"] == 2
    assert summary["win_rate_pct"] == 100

    by_slug = {entry["slug"]: entry for entry in summary["per_league"]}
    assert set(by_slug) == {first.slug, second.slug}
    for slug in (first.slug, second.slug):
        assert by_slug[slug]["total_points"] == 19
        assert by_slug[slug]["rank"] == 1
        assert by_slug[slug]["member_count"] == 3
    assert by_slug[second.slug]["name"] == "Second"

    # Ordered by league name, as the breakdown is rendered.
    assert [entry["name"] for entry in summary["per_league"]] == sorted(
        entry["name"] for entry in summary["per_league"]
    )


async def test_the_summary_averages_no_rank_across_leagues_of_different_sizes(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Batch 157: rank is per-league only; no aggregate of it comes back at all.

    This used to assert ``avg_rank == 2.0`` and ``avg_rank_leagues == 1`` — a mean
    that skipped the two-person league because it ranks 1 by default. The owner's
    2026-09-22 decision dropped the pair instead of fixing the mean: third of
    fifteen and third of three are not the same achievement, so no average of them
    is actionable. The setup is kept because it is the case that made the old
    number wrong, and it now pins the fields' absence where they mattered most.
    """
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob, carol), big = await _seed_league(session, ["alice", "bob", "carol"])
        gameweek = await _open_sample_gameweek(
            session, fake, big, starts_on=same_weekday_in_current_season(SAMPLE_SATURDAY)
        )
        fixtures = await _fixture_ids(session, gameweek.id)
        tiny = await _also_in(session, "Tiny", [alice, bob])
    epl = fixtures[SAMPLE_EPL_EVENT_ID]

    # Bob scores in the big league, so Alice sits second there.
    assert (await _submit(client, big.slug, bob, epl, "MATCH_ODDS", "HOME")).status_code == 201
    await _settle_all(gameweek, fake)

    summary = (await client.get("/api/v1/me/cross-league-summary", headers=_auth(alice))).json()

    by_slug = {entry["slug"]: entry for entry in summary["per_league"]}
    assert by_slug[big.slug]["rank"] == 2
    assert by_slug[tiny.slug]["rank"] == 1, "the small league still reports its own rank"
    assert by_slug[tiny.slug]["member_count"] == 2

    # Rank survives per league and differs between them (2 and 1 above); nothing at
    # the top level combines the two. Matched on substring, so a renamed revival
    # ("mean_rank", "rank_across_leagues") fails here too.
    ranky = [key for key in summary if "rank" in key]
    assert ranky == [], f"the summary aggregates rank again: {ranky}"


async def test_cross_league_summary_carries_each_leagues_current_round(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Home's card needs this week's pick and coupon per league, or says there is none."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob), playing = await _seed_league(session, ["alice", "bob"])
        gameweek = await _open_sample_gameweek(session, fake, playing)
        fixtures = await _fixture_ids(session, gameweek.id)
        idle = await _also_in(session, "Idle", [alice, bob])
    epl, sl2 = fixtures[SAMPLE_EPL_EVENT_ID], fixtures[SAMPLE_SL2_EVENT_ID]

    assert (
        await _submit(client, playing.slug, alice, epl, "MATCH_ODDS", "HOME")
    ).status_code == 201
    assert (await _submit(client, playing.slug, bob, sl2, "MATCH_ODDS", "HOME")).status_code == 201

    summary = (await client.get("/api/v1/me/cross-league-summary", headers=_auth(alice))).json()
    by_slug = {entry["slug"]: entry for entry in summary["per_league"]}

    current = by_slug[playing.slug]["current_round"]
    assert current["gameweek_id"] == str(gameweek.id)
    assert current["status"] == "open"
    # Batch 117. `LastResult` carried this and `CurrentRound` did not, so home named the
    # round it had finished with and never the one it was asking about. It is the same
    # number the round was assigned at discovery — asserted against the row rather than
    # against a literal, because a shared database makes the sequence depend on what else
    # the league already holds.
    assert current["number"] == gameweek.number
    assert current["leg_count"] == 2, "the whole league's acca, not just the caller's leg"
    assert current["combined_odds"] == 4.56  # 1.9 × 2.4
    assert current["my_pick"]["home"] == "Arsenal"
    assert current["my_pick"]["odds"] == 1.9
    assert current["my_pick"]["status"] == "pending"

    # A league with no rounds yet has nothing to show for the week.
    assert by_slug[idle.slug]["current_round"] is None

    # Bob has not picked in the round, so his card must show the gap rather than a leg.
    bob_summary = (await client.get("/api/v1/me/cross-league-summary", headers=_auth(bob))).json()
    bob_round = {e["slug"]: e for e in bob_summary["per_league"]}[playing.slug]["current_round"]
    assert bob_round["my_pick"]["home"] == "Forfar Athletic"
    assert bob_round["leg_count"] == 2


async def test_a_one_off_round_does_not_hijack_this_week_on_home_or_the_coupon(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Batch 35: a Boxing Day round added in August must not become "this week".

    Both surfaces are asserted in one test on purpose. Home's card and the Coupon tab
    read the current round through two different queries — a window function over every
    league in ``routers/me.py``, and ``latest_gameweek`` one league at a time — and they
    are one rule spelled twice. Home is where a disagreement shows, because a member in
    three leagues sees one card jump forward to a round that opens in December while the
    others still show Saturday.
    """
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["one-off"])
        this_week = await _open_sample_gameweek(session, fake, league)
        # The one-off: far ahead of the cadence, and locking long after this week's round.
        await _round_with_one_fixture(
            session,
            league,
            SAMPLE_SATURDAY + timedelta(weeks=20),
            locks_at=_now() + timedelta(weeks=20),
            event_id="e-boxing-day",
            home="Manchester United",
            away="Newcastle",
            competition="English Premier League",
            competition_id=SAMPLE_EPL_ID,
        )

    summary = (await client.get("/api/v1/me/cross-league-summary", headers=_auth(alice))).json()
    card = {entry["slug"]: entry for entry in summary["per_league"]}[league.slug]["current_round"]
    assert card["gameweek_id"] == str(this_week.id), "home's card follows the round to act on"

    coupon = await client.get(f"/api/v1/leagues/{league.slug}/coupon", headers=_auth(alice))
    assert coupon.json()["gameweek_id"] == str(this_week.id), "and the Coupon tab agrees"

    slate = await client.get(
        f"/api/v1/leagues/{league.slug}/gameweek/current", headers=_auth(alice)
    )
    assert slate.json()["gameweek_id"] == str(this_week.id), "and so does the pick screen"


async def test_cross_league_summary_shows_an_unpicked_round_and_no_leagues(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """No pick yet is `my_pick: null`; no memberships at all is an empty summary."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["alice"])
        await _open_sample_gameweek(session, fake, league)
        loner = Profile(
            display_name=f"loner-{uuid.uuid4().hex[:8]}",
            pin_hash=hash_pin("1234"),
            role=UserRole.player,
        )
        session.add(loner)
        await session.commit()
        await session.refresh(loner)

    summary = (await client.get("/api/v1/me/cross-league-summary", headers=_auth(alice))).json()
    current = summary["per_league"][0]["current_round"]
    assert current["my_pick"] is None
    assert current["leg_count"] == 0
    assert current["combined_odds"] == 1.0, "an empty acca prices at evens, not zero"
    assert summary["win_rate_pct"] is None, "an untested record is not a bad one"

    empty = (await client.get("/api/v1/me/cross-league-summary", headers=_auth(loner))).json()
    assert empty == {
        "total_points": 0,
        "picks_played": 0,
        "picks_won": 0,
        "win_rate_pct": None,
        # Batch 70's figures, at their zero. Asserted as an exact shape on purpose: a
        # field silently appearing or vanishing from this response is what the deployed
        # web app would meet in the window before `/ship-prod`.
        "picks_priced": 0,
        "cumulative_odds": 0.0,
        "average_odds": None,
        "points_per_pick": None,
        "best_return": None,
        "longshot_picks": 0,
        "favourite_picks": 0,
        "longshot_odds": 3.0,
        "leagues_count": 0,
        "per_league": [],
    }


# ── Batch 70: one aggregate, three surfaces, one answer ───────────────────────


async def test_the_leaderboard_the_profile_and_the_home_summary_agree(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """`Standing` is the single ranking rule, and this is the property that makes it worth it.

    The leaderboard, the per-league profile and the cross-league summary read the same
    aggregate on purpose, so the figures cannot disagree. Batch 70 added seven fields to
    it, which is exactly the change that could make them start disagreeing — the profile
    used to recompute win rate for itself.

    One fixture set, three endpoints, field by field.
    """
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob), league = await _seed_league(session, ["alice", "bob"])
        # Three surfaces, and the cross-league summary is always "this season" with no
        # parameter to name — so the round is seeded into the season being played rather
        # than left on the canned 2026 Saturday. Naming a season on the two that accept
        # one would make the agreement this test exists to prove vacuous.
        gameweek = await _open_sample_gameweek(
            session, fake, league, starts_on=same_weekday_in_current_season(SAMPLE_SATURDAY)
        )
        fixtures = await _fixture_ids(session, gameweek.id)
    slug = league.slug

    assert (
        await _submit(client, slug, alice, fixtures[SAMPLE_EPL_EVENT_ID], "MATCH_ODDS", "HOME")
    ).status_code == 201
    assert (
        await _submit(client, slug, bob, fixtures[SAMPLE_SL2_EVENT_ID], "MATCH_ODDS", "AWAY")
    ).status_code == 201
    await _settle_sample_round(fake, gameweek.id)

    table = (await client.get(f"/api/v1/leagues/{slug}/standings", headers=_auth(alice))).json()
    row = next(entry for entry in table if entry["player_id"] == str(alice.id))
    profile = (
        await client.get(f"/api/v1/leagues/{slug}/players/{alice.id}/profile", headers=_auth(alice))
    ).json()
    summary = (await client.get("/api/v1/me/cross-league-summary", headers=_auth(alice))).json()
    card = {entry["slug"]: entry for entry in summary["per_league"]}[slug]

    shared = (
        "total_points",
        "picks_played",
        "picks_won",
        "picks_priced",
        "cumulative_odds",
        "average_odds",
        "points_per_pick",
        "best_return",
        "longshot_picks",
        "favourite_picks",
    )
    for field in shared:
        assert row[field] == profile[field] == card[field], field
    assert row["win_rate_pct"] == profile["win_rate_pct"]

    # And Alice's own numbers are the ones her single won pick implies.
    assert row["picks_played"] == 1
    assert row["picks_priced"] == 1
    assert row["cumulative_odds"] == 1.9
    assert row["average_odds"] == 1.9
    assert row["favourite_picks"] == 1, "1.90 is short of the longshot line"
    assert row["best_return"] == 19  # round(1.9 × 10)

    # A member in one league sees that league's figures as their whole record.
    assert summary["cumulative_odds"] == card["cumulative_odds"]
    assert summary["longshot_odds"] == row["longshot_odds"]


# ── Batch 48: the pick screen survives the odds provider ──────────────────────
#
# `_live_odds` used to call `fetch_odds` with no fallback, so a provider failure
# propagated and `GET /leagues/{slug}/gameweek/current` — the screen every member opens
# to make their pick — answered 500. Observed in production on 2026-08-21, the day
# before launch: `/odds/multi` returned 429, the slate 500ed, and the Football tab
# beside it kept working because it reads only the database.
#
# These drive the real request path, with the real cache wrapper in front of a provider
# that refuses, because the fallback *is* the cache.


class _BrokenOdds(FakeBetfair):
    """The canned provider with prices that raise the way a rate-limited one does.

    Only ``fetch_odds`` breaks. That is the shape of the real failure: the card is in
    the database and upstream is asked for nothing but the prices on it.
    """

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self.breaking = True

    async def fetch_odds(
        self, event_ids: Sequence[str], *, max_age_seconds: float | None = None
    ) -> list[FixtureOdds]:
        if self.breaking:
            raise OddsProviderAPIError("odds-api.io /odds unexpected status 429")
        return await super().fetch_odds(event_ids, max_age_seconds=max_age_seconds)


def _cached(stub: _BrokenOdds) -> CachingOddsProvider:
    """The stub behind the wrapper the request path actually gets.

    Held in a closure, never a default argument: FastAPI reads an override's signature
    as request parameters, and pydantic deep-copies a default per request, which would
    hand every load its own empty cache and quietly test nothing.

    ``ttl_seconds=0`` makes every entry instantly stale, so each call attempts a refresh
    — which is the only way a failing provider is ever reached, and what the fallback has
    to survive. The entries stay behind it regardless; that is the point.
    """
    return CachingOddsProvider(stub, ttl_seconds=0.0)


async def test_the_slate_serves_the_last_known_prices_when_the_provider_refuses(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """A warm cache turns a provider outage into stale prices, not a 500."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["stale"])
        await _open_sample_gameweek(session, fake, league)

    stub = _BrokenOdds.with_sample_data()
    stub.breaking = False
    cached = _cached(stub)
    app.dependency_overrides[get_odds_provider] = lambda: cached
    try:
        # One healthy load to warm the cache — this is how it happens in production too.
        healthy = await client.get(
            f"/api/v1/leagues/{league.slug}/gameweek/current", headers=_auth(alice)
        )
        assert healthy.status_code == 200
        assert healthy.json()["odds_degraded"] is False
        priced = {f["fixture_id"]: f["selections"] for f in healthy.json()["fixtures"]}
        assert any(priced.values()), "the warm load has prices to be remembered by"

        stub.breaking = True
        degraded = await client.get(
            f"/api/v1/leagues/{league.slug}/gameweek/current", headers=_auth(alice)
        )
    finally:
        app.dependency_overrides[get_odds_provider] = lambda: fake

    assert degraded.status_code == 200, "the core screen of the product stays up"
    body = degraded.json()
    assert body["odds_degraded"] is True, "and says the prices may be out of date"
    assert {f["fixture_id"]: f["selections"] for f in body["fixtures"]} == priced


async def test_the_slate_shows_the_fixtures_when_there_is_nothing_cached_either(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """A cold cache degrades to a card with no prices — which beats an error page."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["cold"])
        await _open_sample_gameweek(session, fake, league)

    cached = _cached(_BrokenOdds.with_sample_data())
    app.dependency_overrides[get_odds_provider] = lambda: cached
    try:
        r = await client.get(
            f"/api/v1/leagues/{league.slug}/gameweek/current", headers=_auth(alice)
        )
    finally:
        app.dependency_overrides[get_odds_provider] = lambda: fake

    assert r.status_code == 200
    body = r.json()
    assert body["odds_degraded"] is True
    assert len(body["fixtures"]) == 2, "the card is in the database and still renders"
    assert all(f["selections"] == [] for f in body["fixtures"]), "with nothing to claim"


async def test_a_pick_is_refused_rather_than_frozen_at_a_price_we_could_not_confirm(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Browsing degrades; picking must not.

    The cache is warm here — a stale price is sitting right there — and the submission
    still refuses, because a winner scores ``round(odds × 10)`` from the number frozen at
    this instant. A stale price is not a degraded pick, it is a wrong score.
    """
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["loud"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
    epl = fixtures[SAMPLE_EPL_EVENT_ID]

    stub = _BrokenOdds.with_sample_data()
    stub.breaking = False
    cached = _cached(stub)
    app.dependency_overrides[get_odds_provider] = lambda: cached
    try:
        warm = await client.get(
            f"/api/v1/leagues/{league.slug}/gameweek/current", headers=_auth(alice)
        )
        assert warm.status_code == 200

        stub.breaking = True
        refused = await _submit(client, league.slug, alice, epl, "MATCH_ODDS", "HOME")

        # And the same screen, at the same moment, still serves the card.
        slate = await client.get(
            f"/api/v1/leagues/{league.slug}/gameweek/current", headers=_auth(alice)
        )
    finally:
        app.dependency_overrides[get_odds_provider] = lambda: fake

    assert refused.status_code == 503
    assert refused.json()["detail"] == "ODDS_UNAVAILABLE"
    assert slate.status_code == 200 and slate.json()["odds_degraded"] is True

    async with AsyncSessionLocal() as session:
        picks = await session.execute(
            select(func.count()).select_from(Pick).where(Pick.gameweek_id == gameweek.id)
        )
        assert picks.scalar_one() == 0, "nothing was written at an unconfirmed price"


# ── Batch 217: the site admins are told why picks are refused ────────────────
#
# On 31 Oct every pick was refused from 03:00 UTC and nothing told anybody. The first
# refusal in a round now tells the site admins which league, why and what the provider
# said: once per round per reason, claimed in `notification_sends`.


class _RefusingOdds(FakeBetfair):
    """The canned provider, with prices that raise ``refusal`` while it is set."""

    refusal: OddsProviderError | None = None

    async def fetch_odds(
        self, event_ids: Sequence[str], *, max_age_seconds: float | None = None
    ) -> list[FixtureOdds]:
        if self.refusal is not None:
            raise self.refusal
        return await super().fetch_odds(event_ids, max_age_seconds=max_age_seconds)


async def _site_admin(session: AsyncSession) -> Profile:
    """A site admin with a phone to push to. Not a member of any league."""
    admin = Profile(
        display_name=f"site-{uuid.uuid4().hex[:8]}", pin_hash=hash_pin("1234"), role=UserRole.admin
    )
    session.add(admin)
    await session.flush()
    session.add(
        PushSubscription(
            user_id=admin.id,
            subscription={
                "endpoint": f"https://fcm.googleapis.com/push/{admin.id}",
                "keys": {"auth": "x", "p256dh": "y"},
            },
        )
    )
    await session.commit()
    await session.refresh(admin)
    return admin


async def _inbox(user_ids: Sequence[uuid.UUID]) -> list[MemberNotification]:
    async with AsyncSessionLocal() as session:
        rows = await session.execute(
            select(MemberNotification)
            .where(MemberNotification.user_id.in_(user_ids))
            .order_by(MemberNotification.created_at, MemberNotification.id)
        )
        return list(rows.scalars())


async def test_a_refused_pick_tells_the_site_admins_once_per_round_per_reason(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice, bob), league = await _seed_league(session, ["refused", "again"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
        admin = await _site_admin(session)
    epl = fixtures[SAMPLE_EPL_EVENT_ID]

    stub = _RefusingOdds.with_sample_data()
    stub.refusal = _paid_only()
    cached = CachingOddsProvider(stub, ttl_seconds=0.0)
    app.dependency_overrides[get_odds_provider] = lambda: cached
    try:
        with (
            patch.object(settings, "vapid_private_key", "priv"),
            patch.object(settings, "vapid_public_key", "pub"),
            patch("src.services.push_notification_service._send_push_sync") as push,
        ):
            first = await _submit(client, league.slug, alice, epl, "MATCH_ODDS", "HOME")
            second = await _submit(client, league.slug, bob, epl, "MATCH_ODDS", "AWAY")
    finally:
        app.dependency_overrides[get_odds_provider] = lambda: fake

    assert (first.status_code, second.status_code) == (503, 503)
    assert first.json()["detail"] == second.json()["detail"] == "ODDS_UNAVAILABLE"
    # Other modules leave site admins committed, and they are told too; count only ours.
    to_admin = [
        call for call in push.call_args_list if call.args[0]["endpoint"].endswith(str(admin.id))
    ]
    assert len(to_admin) == 1, "one push for the round's first refusal, none for the second"

    [notice] = await _inbox([admin.id, alice.id, bob.id])
    assert (notice.user_id, notice.kind, notice.league_id, notice.url) == (
        admin.id,
        "odds_unavailable",
        league.id,
        "/admin",
    )
    assert notice.body == (
        f"{league.name}: a pick was refused because the odds plan does not include Bet365. "
        f'The provider said: "{PAID_ONLY}"'
    )


async def test_another_reason_or_another_round_tells_them_again(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["reasons"])
        (carol,), other = await _seed_league(session, ["elsewhere"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        other_round = await _open_sample_gameweek(session, fake, other)
        epl = (await _fixture_ids(session, gameweek.id))[SAMPLE_EPL_EVENT_ID]
        other_epl = (await _fixture_ids(session, other_round.id))[SAMPLE_EPL_EVENT_ID]
        admin = await _site_admin(session)

    stub = _RefusingOdds.with_sample_data()
    cached = CachingOddsProvider(stub, ttl_seconds=0.0)
    app.dependency_overrides[get_odds_provider] = lambda: cached
    try:
        stub.refusal = _paid_only()
        await _submit(client, league.slug, alice, epl, "MATCH_ODDS", "HOME")
        stub.refusal = OddsProviderRateLimited("odds-api.io /odds rate-limited (429), not retried")
        await _submit(client, league.slug, alice, epl, "MATCH_ODDS", "HOME")
        stub.refusal = _paid_only()
        await _submit(client, other.slug, carol, other_epl, "MATCH_ODDS", "HOME")
    finally:
        app.dependency_overrides[get_odds_provider] = lambda: fake

    told = await _inbox([admin.id])
    assert [notice.league_id for notice in told] == [league.id, league.id, other.id]
    assert "does not include Bet365" in told[0].body
    assert "request allowance is used up" in told[1].body
    async with AsyncSessionLocal() as session:
        claims = await session.execute(
            select(NotificationSend.subject).where(
                NotificationSend.kind == "odds_unavailable",
                NotificationSend.subject.like(f"{gameweek.id}:%")
                | NotificationSend.subject.like(f"{other_round.id}:%"),
            )
        )
        assert set(claims.scalars()) == {
            f"{gameweek.id}:bookmaker_not_on_plan",
            f"{gameweek.id}:rate_limited",
            f"{other_round.id}:bookmaker_not_on_plan",
        }


async def test_a_notice_that_fails_still_answers_503(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """The member is owed their answer whatever happens to the admins' notice."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["unlucky"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        epl = (await _fixture_ids(session, gameweek.id))[SAMPLE_EPL_EVENT_ID]

    stub = _RefusingOdds.with_sample_data()
    stub.refusal = _paid_only()
    cached = CachingOddsProvider(stub, ttl_seconds=0.0)
    app.dependency_overrides[get_odds_provider] = lambda: cached
    try:
        with patch(
            "src.routers.picks.prepare_odds_unavailable_notice",
            side_effect=RuntimeError("the notice could not be written"),
        ):
            refused = await _submit(client, league.slug, alice, epl, "MATCH_ODDS", "HOME")
    finally:
        app.dependency_overrides[get_odds_provider] = lambda: fake

    assert refused.status_code == 503
    assert refused.json()["detail"] == "ODDS_UNAVAILABLE"


# ── Batch 57: a malformed id is a client error, not a 500 ────────────────────


async def test_a_malformed_fixture_id_is_a_404_not_a_500(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """It used to reach the driver and raise. Verified over HTTP: 500 before, 404 after."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["alice"])
        await _open_sample_gameweek(session, fake, league)

    resp = await _submit(client, league.slug, alice, "not-a-uuid", "MATCH_ODDS", "HOME")

    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "Fixture not found"


async def test_a_well_formed_but_absent_fixture_id_still_answers_404(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """The behaviour that was already right, held in place while the other was fixed."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["alice"])
        await _open_sample_gameweek(session, fake, league)

    resp = await _submit(client, league.slug, alice, str(uuid.uuid4()), "MATCH_ODDS", "HOME")

    assert resp.status_code == 404, resp.text


async def test_a_malformed_gameweek_id_is_a_422_not_a_500(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Typed `uuid.UUID` now, so FastAPI refuses it before a query is built."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["alice"])
        await _open_sample_gameweek(session, fake, league)

    resp = await client.get(
        f"/api/v1/leagues/{league.slug}/gameweeks/not-a-uuid/pick",
        headers=_auth(alice),
    )

    assert resp.status_code == 422, resp.text


# ── Batch 57: the deadline is re-checked after the provider call ─────────────


async def test_a_lock_that_passes_during_the_odds_fetch_refuses_the_pick(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """The window between clearing the deadline and committing was a real one.

    `_snapshot_selection` leaves the process to price the fixture. The deadline is a
    fixed instant and `_now()` keeps moving, so a slow answer used to be written *after*
    lock — at whatever time the third party happened to reply. The whole product turns on
    that instant: a pick landing at 14:30:03 scores like any other.

    Simulated the way it actually happens — a fixed deadline a moment away and a provider
    that takes longer than that to answer — rather than by moving the deadline, which the
    request would not see: `pick_refusal` is handed the ORM object already loaded in this
    request's session, so what it re-reads is the clock, not the row.
    """
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["alice"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
        # Lock a fraction of a second out: open when the request starts, shut when the
        # price comes back.
        gameweek.locks_at_utc = _now() + timedelta(milliseconds=250)
        await session.commit()
    epl = fixtures[SAMPLE_EPL_EVENT_ID]

    original_fetch = fake.fetch_odds

    async def _slow_fetch(*args: object, **kwargs: object) -> object:
        await asyncio.sleep(1.0)
        return await original_fetch(*args, **kwargs)  # type: ignore[arg-type]

    fake.fetch_odds = _slow_fetch  # type: ignore[method-assign]
    try:
        resp = await _submit(client, league.slug, alice, epl, "MATCH_ODDS", "HOME")
    finally:
        fake.fetch_odds = original_fetch  # type: ignore[method-assign]

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == "PICKS_LOCKED"

    # And nothing was written.
    async with AsyncSessionLocal() as session:
        count = await session.scalar(
            select(func.count()).select_from(Pick).where(Pick.gameweek_id == gameweek.id)
        )
    assert count == 0


# ── Batch 89: the league's share of the provider budget ──────────────────────


async def test_the_51st_pick_in_an_hour_is_refused_with_a_reason_not_a_stale_price(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """The aggregate bound the per-member limit could not give.

    `PICK_SUBMIT_LIMIT` bounds one member at ten an hour; a league at `max_members`'s real
    ceiling of fifty could therefore aim `500/hour` at a `100/hour` provider plan, and
    exhausting it is silent — everybody's prices simply stop refreshing. The shared
    per-league bucket is what closes that, and this is the behaviour it has to have.

    Six members are enough to reach the bound without any of them tripping their own
    ten-an-hour limit, which would refuse for the wrong reason and prove nothing. Each
    re-picks a selection of their own, so nothing here turns on the claim race: a re-pick
    to the same claim updates in place, and the budget is spent per submission either way.

    The refusal is a 429 carrying `PICKS_BUSY` rather than a queued write or a cached
    price. A pick freezes the number a winner is scored on, so serving one the provider
    did not confirm is a wrong score rather than a degraded read — and in a land-grab a
    member has to know their claim did not land.
    """
    from src.routers.picks import PICK_SUBMIT_LIMIT, PICK_SUBMIT_SHARED_LIMIT, PICKS_BUSY

    per_member = _limit_amount(PICK_SUBMIT_LIMIT, "hour")
    league_hourly = _limit_amount(PICK_SUBMIT_SHARED_LIMIT, "hour")
    members_needed = -(-(league_hourly + 1) // per_member)  # ceil, so the bound is reachable

    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        players, league = await _seed_league(session, [f"m{i}" for i in range(members_needed)])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
    epl, sl2 = fixtures[SAMPLE_EPL_EVENT_ID], fixtures[SAMPLE_SL2_EVENT_ID]

    # One priced selection each, so every submission is a clean 201 until the budget runs
    # out. `SL2` BTTS "No" is deliberately unpriced in the sample data and is not used.
    selections = [
        (epl, "MATCH_ODDS", "HOME"),
        (epl, "MATCH_ODDS", "AWAY"),
        (epl, "MATCH_ODDS", "DRAW"),
        (epl, "BOTH_TEAMS_TO_SCORE", "YES"),
        (sl2, "MATCH_ODDS", "HOME"),
        (sl2, "MATCH_ODDS", "AWAY"),
        (sl2, "MATCH_ODDS", "DRAW"),
        (sl2, "BOTH_TEAMS_TO_SCORE", "YES"),
    ]
    assert members_needed <= len(selections), "not enough priced selections for this bound"

    responses: list[Response] = []
    for player, (fixture_id, market, outcome) in zip(players, selections, strict=False):
        for _ in range(per_member):
            responses.append(
                await _submit(client, league.slug, player, fixture_id, market, outcome)
            )

    allowed = responses[:league_hourly]
    assert all(r.status_code == 201 for r in allowed), (
        "the allowance must be spendable in full: "
        f"{[r.status_code for r in allowed if r.status_code != 201]}"
    )

    refused = responses[league_hourly:]
    assert refused, "the loop must run past the bound or it proves nothing"
    for response in refused:
        assert response.status_code == 429, response.text
        assert response.json()["detail"] == PICKS_BUSY, (
            "the refusal has to be the budget one, not slowapi's per-member limit — the "
            "member is being told the league is busy, not that they are"
        )


async def test_a_second_league_is_bounded_by_what_the_deployment_has_left(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Batch 161 **inverted this test's premise**, deliberately, and here is why.

    It used to assert that a quiet league still picks while a busy one is spent out —
    the per-league key meaning one league cannot starve another. That property was real,
    and it was being paid for with money the deployment does not have: the bucket bounds
    a league, so five leagues picking flat out is `250/hour` against a hundred and twenty
    is `1,000/hour`, and it is real spend rather than a ceiling because the refusal path
    exempts the pick path.

    There is no allocation that keeps the old property. The plan leaves about **fifty**
    pick requests in an hour once peak browsing is subtracted, so two leagues cannot both
    have fifty. What the installation bucket changes is not whether a league can be
    starved but whether the starvation is bounded by the plan or silently exceeds it.

    The per-league bucket is not redundant: it still bounds a single league to the plan's
    spare hour on its own, which is what holds after a redeploy resets the in-memory
    installation counter, and it is the bucket that refuses first so the log names the
    league that spent it.
    """
    from src.routers.picks import PICK_SUBMIT_LIMIT, PICK_SUBMIT_SHARED_LIMIT, PICKS_BUSY

    per_member = _limit_amount(PICK_SUBMIT_LIMIT, "hour")
    league_hourly = _limit_amount(PICK_SUBMIT_SHARED_LIMIT, "hour")
    members_needed = -(-(league_hourly + 1) // per_member)

    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        spenders, busy = await _seed_league(session, [f"s{i}" for i in range(members_needed)])
        busy_round = await _open_sample_gameweek(session, fake, busy)
        busy_fixtures = await _fixture_ids(session, busy_round.id)

        (quiet_member,), quiet = await _seed_league(session, ["quiet"])
        quiet_round = await _open_sample_gameweek(session, fake, quiet)
        quiet_fixtures = await _fixture_ids(session, quiet_round.id)

    outcomes = ["HOME", "AWAY", "DRAW"]
    events = [busy_fixtures[SAMPLE_EPL_EVENT_ID], busy_fixtures[SAMPLE_SL2_EVENT_ID]]
    last = None
    for index, player in enumerate(spenders):
        event = events[index // len(outcomes)]
        outcome = outcomes[index % len(outcomes)]
        for _ in range(per_member):
            last = await _submit(client, busy.slug, player, event, "MATCH_ODDS", outcome)
    assert last is not None and last.status_code == 429, "the busy league must be spent out"
    assert last.json()["detail"] == PICKS_BUSY

    # The deployment's allowance went with it, so the quiet league is refused too — with
    # the same code, because "the league is busy" is still what the member needs to know.
    quiet_pick = await _submit(
        client, quiet.slug, quiet_member, quiet_fixtures[SAMPLE_EPL_EVENT_ID], "MATCH_ODDS", "HOME"
    )
    assert quiet_pick.status_code == 429, quiet_pick.text
    assert quiet_pick.json()["detail"] == PICKS_BUSY


# ── Batch 114: the price a member clicks is the price they get ────────────────
#
# The card is allowed to be half an hour old and the submit path prices the fixture
# afresh, so what a member tapped had never been quite what they were scored on. These
# drive the real request path with a real cache in front, because "no upstream call" is a
# property of the wrapper and not of the router.


class _CountedOdds(FakeBetfair):
    """The canned provider, counting how many times prices were actually asked for."""

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self.odds_calls = 0

    async def fetch_odds(
        self, event_ids: Sequence[str], *, max_age_seconds: float | None = None
    ) -> list[FixtureOdds]:
        self.odds_calls += 1
        return await super().fetch_odds(event_ids, max_age_seconds=max_age_seconds)


class _ManyPricedOdds(_CountedOdds):
    """A counted provider with one unique priced selection for every requested event."""

    async def fetch_odds(
        self, event_ids: Sequence[str], *, max_age_seconds: float | None = None
    ) -> list[FixtureOdds]:
        self.odds_calls += 1
        return [
            FixtureOdds(
                provider_event_id=event_id,
                home=f"Home {event_id}",
                away=f"Away {event_id}",
                selections=[
                    Selection(
                        market=Market.MATCH_ODDS,
                        outcome=Outcome.HOME,
                        runner_name=f"Home {event_id}",
                        price=Decimal("2.00"),
                    )
                ],
            )
            for event_id in event_ids
        ]


@pytest_asyncio.fixture
async def client_and_many_counted() -> (
    AsyncIterator[tuple[AsyncClient, _ManyPricedOdds, CachingOddsProvider]]
):
    stub = _ManyPricedOdds.with_sample_data()
    assert isinstance(stub, _ManyPricedOdds)
    cached = CachingOddsProvider(stub, ttl_seconds=3600.0)
    app.dependency_overrides[get_odds_provider] = lambda: cached
    app.dependency_overrides[get_optional_odds_provider] = lambda: cached
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, stub, cached
    app.dependency_overrides.pop(get_odds_provider, None)
    app.dependency_overrides.pop(get_optional_odds_provider, None)


async def _open_many_fixture_gameweek(
    session: AsyncSession, league: League, event_ids: Sequence[str]
) -> tuple[Gameweek, list[str]]:
    """Open one round over arbitrary pooled fixtures and return their database ids."""
    gameweek = Gameweek(
        league_id=league.id,
        starts_on=date(2070, 8, 2),
        status=GameweekStatus.open,
        locks_at_utc=_now() + timedelta(hours=2),
    )
    session.add(gameweek)
    await session.flush()

    existing = await session.execute(
        select(Fixture).where(Fixture.provider_event_id.in_(event_ids))
    )
    by_event = {fixture.provider_event_id: fixture for fixture in existing.scalars()}
    for index, event_id in enumerate(event_ids):
        if event_id in by_event:
            continue
        fixture = Fixture(
            provider_event_id=event_id,
            home=f"Home {index}",
            away=f"Away {index}",
            kickoff_utc=datetime(2070, 8, 2, 14, 0),
            competition="Batch 190 League",
            competition_id="batch-190-league",
        )
        session.add(fixture)
        by_event[event_id] = fixture
    await session.flush()

    for event_id in event_ids:
        session.add(GameweekFixture(gameweek_id=gameweek.id, fixture_id=by_event[event_id].id))
    await session.commit()
    return gameweek, [str(by_event[event_id].id) for event_id in event_ids]


async def test_two_thirty_member_leagues_can_pick_from_one_warm_cache(
    client_and_many_counted: tuple[AsyncClient, _ManyPricedOdds, CachingOddsProvider],
) -> None:
    client, stub, cached = client_and_many_counted
    tag = uuid.uuid4().hex[:8]
    events = [f"b190-warm-{tag}-{index}" for index in range(30)]

    async with AsyncSessionLocal() as session:
        first_players, first = await _seed_league(session, [f"warm-a-{i}" for i in range(30)])
        second_players, second = await _seed_league(session, [f"warm-b-{i}" for i in range(30)])
        _, first_fixtures = await _open_many_fixture_gameweek(session, first, events)
        _, second_fixtures = await _open_many_fixture_gameweek(session, second, events)

    await cached.fetch_odds(events)
    calls_after_warm = stub.odds_calls
    responses = [
        await _submit(client, first.slug, player, fixture_id, "MATCH_ODDS", "HOME")
        for player, fixture_id in zip(first_players, first_fixtures, strict=True)
    ]
    responses.extend(
        [
            await _submit(client, second.slug, player, fixture_id, "MATCH_ODDS", "HOME")
            for player, fixture_id in zip(second_players, second_fixtures, strict=True)
        ]
    )

    assert len(responses) == 60
    assert all(response.status_code == 201 for response in responses)
    assert stub.odds_calls == calls_after_warm, "sixty warm picks must spend no provider calls"

    async with AsyncSessionLocal() as session:
        await session.execute(
            update(League).where(League.id.in_([first.id, second.id])).values(deleted_at=_now())
        )
        await session.commit()


async def test_sixty_cold_picks_are_bounded_to_fifty_upstream_calls(
    client_and_many_counted: tuple[AsyncClient, _ManyPricedOdds, CachingOddsProvider],
) -> None:
    from src.routers.picks import PICKS_BUSY

    client, stub, _ = client_and_many_counted
    tag = uuid.uuid4().hex[:8]
    first_events = [f"b190-cold-a-{tag}-{index}" for index in range(30)]
    second_events = [f"b190-cold-b-{tag}-{index}" for index in range(30)]

    async with AsyncSessionLocal() as session:
        first_players, first = await _seed_league(session, [f"cold-a-{i}" for i in range(30)])
        second_players, second = await _seed_league(session, [f"cold-b-{i}" for i in range(30)])
        _, first_fixtures = await _open_many_fixture_gameweek(session, first, first_events)
        _, second_fixtures = await _open_many_fixture_gameweek(session, second, second_events)

    responses = [
        await _submit(client, first.slug, player, fixture_id, "MATCH_ODDS", "HOME")
        for player, fixture_id in zip(first_players, first_fixtures, strict=True)
    ]
    responses.extend(
        [
            await _submit(client, second.slug, player, fixture_id, "MATCH_ODDS", "HOME")
            for player, fixture_id in zip(second_players, second_fixtures, strict=True)
        ]
    )

    admitted = [response for response in responses if response.status_code == 201]
    refused = [response for response in responses if response.status_code == 429]
    assert len(admitted) == 50
    assert len(refused) == 10
    assert all(response.json()["detail"] == PICKS_BUSY for response in refused)
    assert stub.odds_calls == 50, "refused cold picks must never reach upstream"

    async with AsyncSessionLocal() as session:
        await session.execute(
            update(League).where(League.id.in_([first.id, second.id])).values(deleted_at=_now())
        )
        await session.commit()


@pytest_asyncio.fixture
async def client_and_counted() -> AsyncIterator[tuple[AsyncClient, _CountedOdds]]:
    """A client whose provider is the real cache in front of a counting canned one.

    The TTL is generous on purpose: the point of these tests is that the *check* is free,
    which is only visible while the entry the card was built from is still warm.
    """
    stub = _CountedOdds.with_sample_data()
    cached = CachingOddsProvider(stub, ttl_seconds=3600.0)
    app.dependency_overrides[get_odds_provider] = lambda: cached
    app.dependency_overrides[get_optional_odds_provider] = lambda: cached
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, stub
    app.dependency_overrides.pop(get_odds_provider, None)
    app.dependency_overrides.pop(get_optional_odds_provider, None)


async def _priced_selection(
    client: AsyncClient, slug: str, player: Profile
) -> tuple[str, str, str, float]:
    """Read the card the way a member does, and return one selection off it."""
    slate = await client.get(f"/api/v1/leagues/{slug}/gameweek/current", headers=_auth(player))
    assert slate.status_code == 200, slate.text
    for fixture in slate.json()["fixtures"]:
        for selection in fixture["selections"]:
            if selection["taken_by_player_id"] is None:
                return (
                    fixture["fixture_id"],
                    selection["market"],
                    selection["outcome"],
                    selection["odds"],
                )
    raise AssertionError("the canned card offered nothing to pick")


async def test_a_submission_carrying_the_displayed_price_is_accepted(
    client_and_counted: tuple[AsyncClient, _CountedOdds],
) -> None:
    """The ordinary journey: tap what is on screen, get what you tapped."""
    client, stub = client_and_counted
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["shown"])
        await _open_sample_gameweek(session, stub, league)

    fixture_id, market, outcome, price = await _priced_selection(client, league.slug, alice)
    response = await _submit(client, league.slug, alice, fixture_id, market, outcome, odds=price)

    assert response.status_code == 201, response.text
    assert response.json()["odds"] == price


async def test_a_stale_displayed_price_is_refused_with_the_current_one(
    client_and_counted: tuple[AsyncClient, _CountedOdds],
) -> None:
    """And the refusal costs no upstream request — it reads what the card was built from."""
    client, stub = client_and_counted
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["moved"])
        await _open_sample_gameweek(session, stub, league)

    fixture_id, market, outcome, price = await _priced_selection(client, league.slug, alice)
    calls_after_the_card = stub.odds_calls

    response = await _submit(
        client, league.slug, alice, fixture_id, market, outcome, odds=price + 1.5
    )

    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail.startswith("PRICE_MOVED:"), detail
    assert Decimal(detail.split(":", 1)[1]) == Decimal(str(price)).quantize(Decimal("0.01"))
    assert stub.odds_calls == calls_after_the_card, "the check must cost no upstream request"

    async with AsyncSessionLocal() as session:
        held = await session.execute(
            select(func.count()).select_from(Pick).where(Pick.league_id == league.id)
        )
        assert held.scalar() == 0, "a refused submission must not have written a pick"


async def test_a_submission_with_no_displayed_price_is_accepted_as_before(
    client_and_counted: tuple[AsyncClient, _CountedOdds],
) -> None:
    """The web app deploys from `main` while the API waits, so both halves work alone."""
    client, stub = client_and_counted
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["oldweb"])
        await _open_sample_gameweek(session, stub, league)

    fixture_id, market, outcome, _ = await _priced_selection(client, league.slug, alice)
    response = await _submit(client, league.slug, alice, fixture_id, market, outcome)

    assert response.status_code == 201, response.text


# ── Batch 114: fixtures the bookmaker prices nothing on ───────────────────────


@pytest_asyncio.fixture
async def mark_unpriced() -> AsyncIterator[Callable[..., Awaitable[None]]]:
    """Write the marker a real sweep would have written, and take it back afterwards.

    Fixtures are **pooled** — one row per real match, shared by every league — so a marker
    committed here outlives the test that wrote it and would take the same canned fixture
    off every later test's card. The teardown is what keeps these hermetic.
    """
    marked: list[str] = []

    async def mark(event_id: str, *, checked_at: datetime | None) -> None:
        marked.append(event_id)
        async with AsyncSessionLocal() as session:
            await session.execute(
                update(Fixture)
                .where(Fixture.provider_event_id == event_id)
                .values(odds_unpriced_since_utc=_now(), odds_checked_at_utc=checked_at)
            )
            await session.commit()

    yield mark

    async with AsyncSessionLocal() as session:
        await session.execute(
            update(Fixture)
            .where(Fixture.provider_event_id.in_(marked))
            .values(odds_unpriced_since_utc=None, odds_checked_at_utc=None)
        )
        await session.commit()


async def _card_event_ids(client: AsyncClient, slug: str, player: Profile) -> list[str]:
    slate = await client.get(f"/api/v1/leagues/{slug}/gameweek/current", headers=_auth(player))
    assert slate.status_code == 200, slate.text
    return [f["provider_event_id"] for f in slate.json()["fixtures"]]


async def test_a_fixture_the_bookmaker_prices_nothing_on_is_kept_off_the_card(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
    mark_unpriced: Callable[..., Awaitable[None]],
) -> None:
    """Every one of the 103 FA Cup ties rendered as a row no member could ever pick."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["filtered"])
        await _open_sample_gameweek(session, fake, league)

    assert SAMPLE_SL2_EVENT_ID in await _card_event_ids(client, league.slug, alice)
    await mark_unpriced(SAMPLE_SL2_EVENT_ID, checked_at=_now())

    shown = await _card_event_ids(client, league.slug, alice)

    assert SAMPLE_SL2_EVENT_ID not in shown
    assert SAMPLE_EPL_EVENT_ID in shown, "the priced fixture is untouched"


async def test_a_fixture_that_turns_priceable_comes_back_on_the_next_recheck(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
    mark_unpriced: Callable[..., Awaitable[None]],
) -> None:
    """The bound that stops the saving becoming a fixture hidden for good.

    A bookmaker opens a market on a cup tie the morning it draws a Premier League side.
    The marker survives a restart; it must not survive the market opening.
    """
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["recheck"])
        await _open_sample_gameweek(session, fake, league)

    stale = _now() - timedelta(seconds=settings.odds_unpriced_recheck_seconds + 60)
    await mark_unpriced(SAMPLE_SL2_EVENT_ID, checked_at=stale)

    shown = await _card_event_ids(client, league.slug, alice)

    assert SAMPLE_SL2_EVENT_ID in shown, "the re-check found the market and unmarked it"
    async with AsyncSessionLocal() as session:
        row = await session.execute(
            select(Fixture.odds_unpriced_since_utc).where(
                Fixture.provider_event_id == SAMPLE_SL2_EVENT_ID
            )
        )
        assert row.scalar() is None, "and the marker was cleared, not merely bypassed"


async def test_a_degraded_sweep_removes_no_rows(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """A provider we cannot reach is not evidence that a fixture has no price.

    Filtering on a failed sweep would blank the whole card exactly when it is least
    affordable — which is the Batch 48 outage with a new cause.
    """
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["degraded"])
        seed = FakeBetfair.with_sample_data()
        await _open_sample_gameweek(session, seed, league)

    stub = _BrokenOdds.with_sample_data()
    cached = _cached(stub)
    app.dependency_overrides[get_odds_provider] = lambda: cached
    app.dependency_overrides[get_optional_odds_provider] = lambda: cached
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            slate = await client.get(
                f"/api/v1/leagues/{league.slug}/gameweek/current", headers=_auth(alice)
            )
    finally:
        app.dependency_overrides.pop(get_odds_provider, None)
        app.dependency_overrides.pop(get_optional_odds_provider, None)

    assert slate.status_code == 200, slate.text
    body = slate.json()
    assert body["odds_degraded"] is True
    assert len(body["fixtures"]) == 2, "both canned fixtures still render"

    async with AsyncSessionLocal() as session:
        # Scoped to this round's own fixtures: the pool is shared across the module, and
        # other tests here legitimately teach the deployment about events their provider
        # does not price. What this asserts is that *this* failed sweep concluded nothing.
        marked = await session.execute(
            select(func.count())
            .select_from(Fixture)
            .where(
                Fixture.provider_event_id.in_([SAMPLE_EPL_EVENT_ID, SAMPLE_SL2_EVENT_ID]),
                Fixture.odds_unpriced_since_utc.is_not(None),
            )
        )
        assert marked.scalar() == 0, "a failed sweep marked nothing"


async def test_a_round_whose_every_fixture_is_unpriced_still_renders(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
    mark_unpriced: Callable[..., Awaitable[None]],
) -> None:
    """An empty card is a worse answer than an honest one."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["allunpriced"])
        await _open_sample_gameweek(session, fake, league)

    for event_id in (SAMPLE_EPL_EVENT_ID, SAMPLE_SL2_EVENT_ID):
        await mark_unpriced(event_id, checked_at=_now())

    shown = await _card_event_ids(client, league.slug, alice)

    assert sorted(shown) == sorted([SAMPLE_EPL_EVENT_ID, SAMPLE_SL2_EVENT_ID])


async def test_a_fixture_somebody_has_claimed_is_never_hidden(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
    mark_unpriced: Callable[..., Awaitable[None]],
) -> None:
    """A withdrawn market must not take a member's own selection off the screen."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["claimed"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)

    grabbed = await _submit(
        client, league.slug, alice, fixtures[SAMPLE_SL2_EVENT_ID], "MATCH_ODDS", "HOME"
    )
    assert grabbed.status_code == 201, grabbed.text
    await mark_unpriced(SAMPLE_SL2_EVENT_ID, checked_at=_now())

    shown = await _card_event_ids(client, league.slug, alice)

    assert SAMPLE_SL2_EVENT_ID in shown


# ── Batch 162: the fan-out is no longer on the member's request ───────────────
#
# Measured: `notify_pick_made` performed **49 sequential sends taking 8,759 ms** on a
# fifty-member league, about **1.7 seconds at production's twelve** — added to the
# submitting member's own request, on the one action the whole product is built around.
# The event loop was never blocked; the member was.
#
# Under `ASGITransport` a background task still finishes before the response is observed,
# which is why every existing notification test above passes unchanged. What changed is
# *when* the response body is sent, and that is what these measure: the app is wrapped in
# a tiny ASGI middleware that timestamps the final `http.response.body` message.


class _TimedApp:
    """The app, with the moment it finishes sending the response body recorded."""

    def __init__(self, inner: object) -> None:
        self.inner = inner
        self.body_at: float | None = None

    async def __call__(self, scope: dict, receive: object, send: object) -> None:
        async def timed_send(message: dict) -> None:
            if message["type"] == "http.response.body" and not message.get("more_body"):
                self.body_at = time.perf_counter()
            await send(message)  # type: ignore[operator]

        await self.inner(scope, receive, timed_send)  # type: ignore[operator]


SLOW_SEND_SECONDS = 0.02


@pytest.mark.parametrize("members", [12, 50])
async def test_the_member_is_answered_before_the_league_is_told(
    monkeypatch: pytest.MonkeyPatch, members: int
) -> None:
    """The finding, as two timings from one request.

    A deliberately slow send stands in for a webpush round trip. If the fan-out were
    still inline, the response body could not be sent until every one of them finished —
    so comparing "time to the response body" against "time to the end of the request" is
    the whole measurement.
    """
    sends: list[float] = []

    async def _slow_send(*_args: object, **_kwargs: object) -> int:
        await asyncio.sleep(SLOW_SEND_SECONDS)
        sends.append(time.perf_counter())
        return 1

    monkeypatch.setattr("src.services.notification_triggers.send_notification", _slow_send)

    fake = FakeBetfair.with_sample_data()
    app.dependency_overrides[get_odds_provider] = lambda: fake
    app.dependency_overrides[get_optional_odds_provider] = lambda: fake
    timed = _TimedApp(app)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=timed), base_url="http://test"
        ) as client:
            async with AsyncSessionLocal() as session:
                players, league = await _seed_league(session, [f"m{i}" for i in range(members)])
                gameweek = await _open_sample_gameweek(session, fake, league)
                fixtures = await _fixture_ids(session, gameweek.id)

            started = time.perf_counter()
            response = await _submit(
                client,
                league.slug,
                players[0],
                fixtures[SAMPLE_EPL_EVENT_ID],
                "MATCH_ODDS",
                "HOME",
            )
            finished = time.perf_counter()
    finally:
        app.dependency_overrides.pop(get_odds_provider, None)
        app.dependency_overrides.pop(get_optional_odds_provider, None)

    assert response.status_code == 201, response.text
    assert timed.body_at is not None, "the response body was never sent"

    to_response = timed.body_at - started
    fan_out = finished - timed.body_at
    expected_fan_out = (members - 1) * SLOW_SEND_SECONDS

    assert len(sends) == members - 1, "everyone but the picker, exactly once"
    # The fan-out is real and it is slow — that is the premise, not an aside.
    assert (
        fan_out >= expected_fan_out * 0.5
    ), f"the fan-out took {fan_out:.3f}s, which is not the cost this batch is about"
    # And the member did not wait for it.
    assert to_response < fan_out, (
        f"the member waited {to_response:.3f}s while the fan-out took {fan_out:.3f}s — "
        "the sends are still on the request path"
    )


@pytest.mark.parametrize("members", [12, 50])
async def test_every_eligible_member_still_gets_exactly_one_alert(
    monkeypatch: pytest.MonkeyPatch, members: int
) -> None:
    """The scope boundary: when the fan-out runs, not who receives what."""
    told: list[uuid.UUID] = []

    async def _record(_session: object, user_id: uuid.UUID, *_a: object, **_k: object) -> int:
        told.append(user_id)
        return 1

    monkeypatch.setattr("src.services.notification_triggers.send_notification", _record)

    fake = FakeBetfair.with_sample_data()
    app.dependency_overrides[get_odds_provider] = lambda: fake
    app.dependency_overrides[get_optional_odds_provider] = lambda: fake
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            async with AsyncSessionLocal() as session:
                players, league = await _seed_league(session, [f"n{i}" for i in range(members)])
                gameweek = await _open_sample_gameweek(session, fake, league)
                fixtures = await _fixture_ids(session, gameweek.id)

            response = await _submit(
                client,
                league.slug,
                players[0],
                fixtures[SAMPLE_EPL_EVENT_ID],
                "MATCH_ODDS",
                "HOME",
            )
    finally:
        app.dependency_overrides.pop(get_odds_provider, None)
        app.dependency_overrides.pop(get_optional_odds_provider, None)

    assert response.status_code == 201, response.text
    expected = {player.id for player in players[1:]}
    assert set(told) == expected, "the audience changed"
    assert len(told) == len(expected), "somebody was told twice"
    assert players[0].id not in told, "the picker was told about their own pick"


# ── Batch 191: push delivery no longer owns a pooled connection ───────────────


async def _add_push_subscriptions(players: Sequence[Profile]) -> dict[uuid.UUID, str]:
    endpoints = {player.id: f"https://push.test/{player.id}" for player in players}
    async with AsyncSessionLocal() as session:
        session.add_all(
            PushSubscription(
                user_id=player.id,
                subscription={"endpoint": endpoints[player.id], "keys": {}},
                is_active=True,
            )
            for player in players
        )
        await session.commit()
    return endpoints


async def test_twelve_big_league_picks_do_not_exhaust_the_pool_or_drop_alerts(
    client_and_many_counted: tuple[AsyncClient, _ManyPricedOdds, CachingOddsProvider],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The PERF-20 reproduction: 12 fan-outs, 50 members and realistic send latency."""
    client, _, _ = client_and_many_counted
    tag = uuid.uuid4().hex[:8]
    events = [f"b191-burst-{tag}-{index}" for index in range(12)]
    async with AsyncSessionLocal() as session:
        players, league = await _seed_league(session, [f"burst-{i}" for i in range(50)])
        _, fixtures = await _open_many_fixture_gameweek(session, league, events)
    endpoints = await _add_push_subscriptions(players)

    sent: list[str] = []

    def _slow_send(subscription_data: dict[str, Any], _payload: str) -> None:
        time.sleep(0.179)
        sent.append(str(subscription_data["endpoint"]))

    monkeypatch.setattr(settings, "vapid_private_key", "batch-191-private")
    monkeypatch.setattr(settings, "vapid_public_key", "batch-191-public")
    monkeypatch.setattr("src.services.push_notification_service._send_push_sync", _slow_send)

    responses = await asyncio.gather(
        *(
            _submit(client, league.slug, player, fixture_id, "MATCH_ODDS", "HOME")
            for player, fixture_id in zip(players[:12], fixtures, strict=True)
        )
    )

    assert [response.status_code for response in responses] == [201] * 12
    expected = {
        endpoint: 11 if player.id in {picker.id for picker in players[:12]} else 12
        for player, endpoint in ((player, endpoints[player.id]) for player in players)
    }
    assert Counter(sent) == Counter(expected)
    assert len(sent) == 12 * 49
    assert engine.pool.checkedout() == 0

    async with AsyncSessionLocal() as session:
        await session.execute(
            update(League).where(League.id == league.id).values(deleted_at=_now())
        )
        await session.commit()


async def test_a_blocked_push_holds_no_database_connection(
    client_and_many_counted: tuple[AsyncClient, _ManyPricedOdds, CachingOddsProvider],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The phase boundary, independent of timing: the sender blocks while the pool is free."""
    client, _, _ = client_and_many_counted
    tag = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as session:
        players, league = await _seed_league(session, ["blocked-picker", "blocked-recipient"])
        _, (fixture_id,) = await _open_many_fixture_gameweek(
            session, league, [f"b191-blocked-{tag}"]
        )
    await _add_push_subscriptions(players)

    started = threading.Event()
    release = threading.Event()

    def _blocked_send(_subscription_data: dict[str, Any], _payload: str) -> None:
        started.set()
        assert release.wait(timeout=10), "the test never released the push sender"

    monkeypatch.setattr(settings, "vapid_private_key", "batch-191-private")
    monkeypatch.setattr(settings, "vapid_public_key", "batch-191-public")
    monkeypatch.setattr("src.services.push_notification_service._send_push_sync", _blocked_send)

    submission = asyncio.create_task(
        _submit(client, league.slug, players[0], fixture_id, "MATCH_ODDS", "HOME")
    )
    assert await asyncio.to_thread(started.wait, 10), "the push sender never started"
    assert engine.pool.checkedout() == 0, "webpush still owns a pooled connection"
    release.set()
    response = await submission
    assert response.status_code == 201, response.text
    assert engine.pool.checkedout() == 0

    async with AsyncSessionLocal() as session:
        await session.execute(
            update(League).where(League.id == league.id).values(deleted_at=_now())
        )
        await session.commit()


async def test_background_session_acquisition_failure_is_swallowed() -> None:
    """The catch-all starts outside session acquisition, where six PERF-20 tasks died."""
    from src.routers.picks import _announce_after_response

    with (
        patch("src.routers.picks.AsyncSessionLocal", side_effect=RuntimeError("pool unavailable")),
        patch("src.routers.picks.log.exception") as failed,
    ):
        await _announce_after_response(
            league_id=uuid.uuid4(),
            gameweek_id=uuid.uuid4(),
            all_picked=False,
            completed_now=False,
            picker_id=uuid.uuid4(),
            picker_name="Picker",
            selection="Home",
            odds=Decimal("2.00"),
            moved=False,
            progress=RoundProgress(picked_count=1, member_count=2, all_picked=False),
        )

    failed.assert_called_once()


# ── Batch 130: the wiring, not just the rule ─────────────────────────────────
#
# `test_pick_progress_batch_107.py` holds what a roster-change completion records and
# what it is attributed to. This holds that the three doors actually call it — without
# which every one of those tests passes against an app that still announces nothing.


async def test_leaving_a_league_completes_the_round_over_http(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    from src.models.gameweek_completion import GameweekCompletion

    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (picker, leaver), league = await _seed_league(session, ["picker", "leaver"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)

    placed = await _submit(
        client, league.slug, picker, fixtures[SAMPLE_EPL_EVENT_ID], "MATCH_ODDS", "HOME"
    )
    assert placed.status_code == 201, placed.text

    async with AsyncSessionLocal() as session:
        before = (
            (
                await session.execute(
                    select(GameweekCompletion).where(GameweekCompletion.gameweek_id == gameweek.id)
                )
            )
            .scalars()
            .all()
        )
    assert before == [], "the round completed before the leaver had gone"

    gone = await client.delete(f"/api/v1/leagues/{league.slug}/membership", headers=_auth(leaver))
    assert gone.status_code == 204, gone.text

    async with AsyncSessionLocal() as session:
        stored = (
            (
                await session.execute(
                    select(GameweekCompletion).where(GameweekCompletion.gameweek_id == gameweek.id)
                )
            )
            .scalars()
            .all()
        )

    assert len(stored) == 1, "leaving did not complete the round"
    assert stored[0].final_picker_id is None, "the round credited a member who did not pick"
    assert stored[0].member_count == 1


async def test_being_removed_completes_the_round_over_http(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    from src.models.gameweek_completion import GameweekCompletion

    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (admin, removed), league = await _seed_league(session, ["admin", "removed"])
        # The seeder makes everybody a plain member; removal needs a league admin.
        membership = (
            await session.execute(
                select(LeagueMembership).where(
                    LeagueMembership.league_id == league.id,
                    LeagueMembership.player_id == admin.id,
                )
            )
        ).scalar_one()
        membership.role = LeagueMemberRole.admin
        await session.commit()
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)

    placed = await _submit(
        client, league.slug, admin, fixtures[SAMPLE_EPL_EVENT_ID], "MATCH_ODDS", "HOME"
    )
    assert placed.status_code == 201, placed.text

    gone = await client.delete(
        f"/api/v1/leagues/{league.slug}/members/{removed.id}", headers=_auth(admin)
    )
    assert gone.status_code == 204, gone.text

    async with AsyncSessionLocal() as session:
        stored = (
            (
                await session.execute(
                    select(GameweekCompletion).where(GameweekCompletion.gameweek_id == gameweek.id)
                )
            )
            .scalars()
            .all()
        )

    assert len(stored) == 1, "removal did not complete the round"
    assert stored[0].final_picker_id is None


# ── Batch 156: a voided leg is not in the price ──────────────────────────────
#
# `build_coupon` multiplied every pick's frozen odds into the accumulator
# unconditionally — production showed `53.01 = 3.75 x 1.90 x 3.10(void) x 2.40`. A real
# accumulator settles a voided leg at 1.0, and this product's own rule is that a void
# "scores nothing rather than counting as a loss": carrying its price into the product
# is the coupon-level version of counting it. Owner's decision, 2026-09-22.


async def _coupon_with_statuses(
    client: AsyncClient, fake: FakeBetfair, statuses: list[PickStatus]
) -> object:
    """A round of len(statuses) picks, each forced to the status at its index."""
    from src.services import coupon as coupon_svc

    names = [f"p{i}" for i in range(len(statuses))]
    async with AsyncSessionLocal() as session:
        players, league = await _seed_league(session, names)
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)

    events = [SAMPLE_EPL_EVENT_ID, SAMPLE_SL2_EVENT_ID]
    outcomes = ["HOME", "AWAY", "DRAW"]
    for index, player in enumerate(players):
        placed = await _submit(
            client,
            league.slug,
            player,
            fixtures[events[index % len(events)]],
            "MATCH_ODDS",
            outcomes[index // len(events)],
        )
        assert placed.status_code == 201, placed.text

    async with AsyncSessionLocal() as session:
        picks = (
            (
                await session.execute(
                    select(Pick).where(Pick.gameweek_id == gameweek.id).order_by(Pick.created_at)
                )
            )
            .scalars()
            .all()
        )
        assert len(picks) == len(statuses)
        for pick, status_ in zip(picks, statuses, strict=True):
            pick.status = status_
        await session.commit()

    async with AsyncSessionLocal() as session:
        round_ = (
            await session.execute(select(Gameweek).where(Gameweek.id == gameweek.id))
        ).scalar_one()
        return await coupon_svc.build_coupon(session, league.id, round_)


async def test_a_void_leg_is_left_out_of_the_combined_price(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """The finding: the product is over the legs that actually ran."""
    from decimal import Decimal

    from src.services.coupon import combined_odds

    client, fake = client_and_fake
    coupon = await _coupon_with_statuses(
        client, fake, [PickStatus.won, PickStatus.void, PickStatus.lost]
    )

    assert coupon.leg_count == 3, "the voided leg is still on the coupon"
    assert coupon.void_leg_count == 1
    priced = [Decimal(str(leg.odds)) for leg in coupon.legs if leg.status != "void"]
    assert len(priced) == 2
    assert coupon.combined_odds == float(combined_odds(priced))

    everything = [Decimal(str(leg.odds)) for leg in coupon.legs]
    assert coupon.combined_odds != float(
        combined_odds(everything)
    ), "the void's price is still in the product"


async def test_a_round_with_no_voids_is_unchanged(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """The half that must not move."""
    from decimal import Decimal

    from src.services.coupon import combined_odds

    client, fake = client_and_fake
    coupon = await _coupon_with_statuses(
        client, fake, [PickStatus.won, PickStatus.lost, PickStatus.won]
    )

    assert coupon.void_leg_count == 0
    everything = [Decimal(str(leg.odds)) for leg in coupon.legs]
    assert coupon.combined_odds == float(combined_odds(everything))


async def test_a_round_of_nothing_but_voids_prices_at_one(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """The degenerate end, stated rather than discovered.

    Every leg void is an accumulator with no legs, which settles at 1.00 — the same
    answer `combined_odds([])` has always given, reached a different way.
    """
    client, fake = client_and_fake
    coupon = await _coupon_with_statuses(client, fake, [PickStatus.void, PickStatus.void])

    assert coupon.leg_count == 2
    assert coupon.void_leg_count == 2
    assert coupon.combined_odds == 1.00


# ── Batch 184: a round that can never score takes no picks ────────────────────


async def test_a_stray_round_beside_the_weeks_round_refuses_picks(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """CORR-20's first shape, as it already exists in a database: a kept Saturday stray.

    The league plays Friday now; the Saturday round from before the edit is still open.
    The guard will never settle it, so a pick on it is refused at the door — while the
    Friday round beside it, the week's real one, takes picks as before.
    """
    client, fake = client_and_fake
    friday = date(2059, 10, 3)
    async with AsyncSessionLocal() as session:
        (alice,), league = await _seed_league(session, ["friday"])
        league.slate_start_weekday = 4
        league.slate_end_weekday = 4
        await session.commit()
        _, scoring_fixture = await _round_with_one_fixture(
            session,
            league,
            friday,
            locks_at=_now() + timedelta(hours=2),
            event_id=SAMPLE_EPL_EVENT_ID,
            home="Arsenal",
            away="Chelsea",
            competition="English Premier League",
            competition_id="10932509",
        )
        _, stray_fixture = await _round_with_one_fixture(
            session,
            league,
            friday + timedelta(days=1),
            locks_at=_now() + timedelta(hours=3),
            event_id=f"b184-stray-{uuid.uuid4().hex[:8]}",
            home="Forfar Athletic",
            away="Brechin City",
            competition="Scottish League Two",
            competition_id="10932510",
        )
        scoring_id, stray_id = str(scoring_fixture.id), str(stray_fixture.id)

    refused = await _submit(client, league.slug, alice, stray_id, "MATCH_ODDS", "HOME")
    accepted = await _submit(client, league.slug, alice, scoring_id, "MATCH_ODDS", "HOME")

    assert refused.status_code == 409 and refused.json()["detail"] == "ROUND_NOT_SCORING"
    assert accepted.status_code == 201, accepted.text


async def test_a_round_after_its_week_already_scored_refuses_picks(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """CORR-20's second shape: the Friday round settled, then the league moved to Saturday.

    That week's Saturday is on the league's cadence, but an undeclared sibling has already
    scored, so the guard refuses it for ever. Members can no longer pick on it.
    """
    client, fake = client_and_fake
    saturday = date(2059, 10, 11)
    async with AsyncSessionLocal() as session:
        (bob,), league = await _seed_league(session, ["saturday"])
        played, _ = await _round_with_one_fixture(
            session,
            league,
            saturday - timedelta(days=1),
            locks_at=_now() - timedelta(days=1),
            event_id=f"b184-played-{uuid.uuid4().hex[:8]}",
            home="Arbroath",
            away="Montrose",
            competition="Scottish League Two",
            competition_id="10932510",
        )
        played.status = GameweekStatus.settled
        await session.commit()
        _, fixture = await _round_with_one_fixture(
            session,
            league,
            saturday,
            locks_at=_now() + timedelta(hours=2),
            event_id=SAMPLE_EPL_EVENT_ID,
            home="Arsenal",
            away="Chelsea",
            competition="English Premier League",
            competition_id="10932509",
        )
        fixture_id = str(fixture.id)

    r = await _submit(client, league.slug, bob, fixture_id, "MATCH_ODDS", "HOME")

    assert r.status_code == 409 and r.json()["detail"] == "ROUND_NOT_SCORING"


# ── Batch 185: a member who goes gives up their open claims ───────────────────
#
# Owner decision, 2026-09-30 (README decision 2): delete a departed or erased member's
# picks on rounds not yet locked; keep locked and settled picks.

#: Where the hand-built history goes: a season nothing else in the suite plays. These rows
#: commit, and a round label is a deployment-wide read — a round placed in the canned
#: slate's own season moves every week-1 label other modules assert.
_HISTORY_SATURDAY = date(2062, 3, 4)


async def _held_pick(
    session: AsyncSession,
    league: League,
    player: Profile,
    starts_on: date,
    *,
    round_status: GameweekStatus,
    pick_status: PickStatus,
    points: int | None,
    locks_at: datetime,
) -> Pick:
    """A pick already on a round in the given state — history, or a claim the lock froze."""
    gameweek, fixture = await _round_with_one_fixture(
        session,
        league,
        starts_on,
        locks_at=locks_at,
        event_id=f"b185-{uuid.uuid4().hex[:10]}",
        home="Forfar Athletic",
        away="Brechin City",
        competition="Scottish League Two",
        competition_id="10932510",
    )
    gameweek.status = round_status
    pick = Pick(
        league_id=league.id,
        gameweek_id=gameweek.id,
        fixture_id=fixture.id,
        player_id=player.id,
        market=PickMarket.MATCH_ODDS,
        outcome=PickOutcome.HOME,
        runner_name="Forfar Athletic",
        odds_at_pick=Decimal("2.50"),
        status=pick_status,
        points_awarded=points,
        pick_scope=league.pick_scope,
    )
    session.add(pick)
    await session.commit()
    await session.refresh(pick)
    return pick


async def test_deleting_your_own_account_completes_the_round_over_http(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """CORR-19: the Batch 130 leave test, through the self-service door Batch 136 added.

    The last member yet to pick deletes their account: the round completes then, crediting
    nobody — and a later pick change is an ordinary move, not a second completion naming
    whoever touched it.
    """
    from src.models.gameweek_completion import GameweekCompletion

    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (picker, leaver), league = await _seed_league(session, ["picker", "eraser"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)

    placed = await _submit(
        client, league.slug, picker, fixtures[SAMPLE_EPL_EVENT_ID], "MATCH_ODDS", "HOME"
    )
    assert placed.status_code == 201, placed.text

    gone = await client.post("/api/v1/me/delete", json={"pin": "1234"}, headers=_auth(leaver))
    assert gone.status_code == 204, gone.text

    async def completions() -> list[GameweekCompletion]:
        async with AsyncSessionLocal() as session:
            rows = await session.execute(
                select(GameweekCompletion).where(GameweekCompletion.gameweek_id == gameweek.id)
            )
            return list(rows.scalars().all())

    stored = await completions()
    assert len(stored) == 1, "deleting the account did not complete the round"
    assert stored[0].final_picker_id is None, "the round credited a member who did not pick"
    assert stored[0].member_count == 1

    moved = await _submit(
        client, league.slug, picker, fixtures[SAMPLE_EPL_EVENT_ID], "MATCH_ODDS", "AWAY"
    )
    assert moved.status_code == 201, moved.text
    assert len(await completions()) == 1, "a later pick change completed the round again"


async def test_a_leavers_open_claim_is_free_for_everyone_else(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """CORR-27: the selection a leaver held is claimable the moment they go."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (hank, ivy), league = await _seed_league(session, ["hank", "ivy"])
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
    arsenal = fixtures[SAMPLE_EPL_EVENT_ID]

    held = await _submit(client, league.slug, hank, arsenal, "MATCH_ODDS", "HOME")
    blocked = await _submit(client, league.slug, ivy, arsenal, "MATCH_ODDS", "HOME")
    gone = await client.delete(f"/api/v1/leagues/{league.slug}/membership", headers=_auth(hank))
    claimed = await _submit(client, league.slug, ivy, arsenal, "MATCH_ODDS", "HOME")

    assert held.status_code == 201, held.text
    assert blocked.status_code == 409 and blocked.json()["detail"] == "SELECTION_TAKEN"
    assert gone.status_code == 204, gone.text
    assert claimed.status_code == 201, claimed.text


async def test_an_erased_members_open_claim_is_released_and_their_history_kept(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Erasure releases the open claim — the whole game, under fixture scope — and nothing else.

    The settled win and the pick a lock already froze stay on the member's (now anonymous)
    row, and the settled points still sum into the league's table.
    """
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (hank, ivy), league = await _seed_league(session, ["hankfx", "ivyfx"])
        league.pick_scope = PickScope.fixture
        await session.commit()
        settled = await _held_pick(
            session,
            league,
            hank,
            _HISTORY_SATURDAY,
            round_status=GameweekStatus.settled,
            pick_status=PickStatus.won,
            points=25,
            locks_at=_now() - timedelta(days=14),
        )
        frozen = await _held_pick(
            session,
            league,
            hank,
            _HISTORY_SATURDAY + timedelta(weeks=1),
            round_status=GameweekStatus.locked,
            pick_status=PickStatus.pending,
            points=None,
            locks_at=_now() - timedelta(hours=1),
        )
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)
    arsenal = fixtures[SAMPLE_EPL_EVENT_ID]

    held = await _submit(client, league.slug, hank, arsenal, "MATCH_ODDS", "HOME")
    blocked = await _submit(client, league.slug, ivy, arsenal, "MATCH_ODDS", "AWAY")
    gone = await client.post("/api/v1/me/delete", json={"pin": "1234"}, headers=_auth(hank))
    claimed = await _submit(client, league.slug, ivy, arsenal, "MATCH_ODDS", "AWAY")

    assert held.status_code == 201, held.text
    assert blocked.status_code == 409 and blocked.json()["detail"] == "FIXTURE_TAKEN"
    assert gone.status_code == 204, gone.text
    assert claimed.status_code == 201, claimed.text
    async with AsyncSessionLocal() as session:
        kept = {
            pick.gameweek_id: (pick.status, pick.points_awarded)
            for pick in (
                await session.execute(select(Pick).where(Pick.player_id == hank.id))
            ).scalars()
        }
        table = await scoring.standings(session, league.id, season=season_for(_HISTORY_SATURDAY))
    assert kept == {
        settled.gameweek_id: (PickStatus.won, 25),
        frozen.gameweek_id: (PickStatus.pending, None),
    }
    assert {row.player_id: row.total_points for row in table}[str(hank.id)] == 25


async def test_removal_and_a_site_admin_delete_release_open_claims_too(
    client_and_fake: tuple[AsyncClient, FakeBetfair],
) -> None:
    """Every roster exit, not only the two a member chooses: removed and deleted alike."""
    client, fake = client_and_fake
    async with AsyncSessionLocal() as session:
        (admin, removed, deleted), league = await _seed_league(
            session, ["exitadmin", "removed", "deleted"]
        )
        membership = (
            await session.execute(
                select(LeagueMembership).where(
                    LeagueMembership.league_id == league.id,
                    LeagueMembership.player_id == admin.id,
                )
            )
        ).scalar_one()
        membership.role = LeagueMemberRole.admin
        site_admin = Profile(
            display_name=f"site-{uuid.uuid4().hex[:8]}",
            pin_hash=pin_hash_for(UserRole.admin),
            role=UserRole.admin,
        )
        session.add(site_admin)
        await session.commit()
        frozen = await _held_pick(
            session,
            league,
            deleted,
            _HISTORY_SATURDAY + timedelta(weeks=1),
            round_status=GameweekStatus.locked,
            pick_status=PickStatus.pending,
            points=None,
            locks_at=_now() - timedelta(hours=1),
        )
        gameweek = await _open_sample_gameweek(session, fake, league)
        fixtures = await _fixture_ids(session, gameweek.id)

    first = await _submit(
        client, league.slug, removed, fixtures[SAMPLE_EPL_EVENT_ID], "MATCH_ODDS", "HOME"
    )
    second = await _submit(
        client, league.slug, deleted, fixtures[SAMPLE_SL2_EVENT_ID], "MATCH_ODDS", "HOME"
    )
    assert (first.status_code, second.status_code) == (201, 201)

    out = await client.delete(
        f"/api/v1/leagues/{league.slug}/members/{removed.id}", headers=_auth(admin)
    )
    erased = await client.delete(f"/api/v1/admin/players/{deleted.id}", headers=_auth(site_admin))
    assert (out.status_code, erased.status_code) == (204, 204)

    async with AsyncSessionLocal() as session:
        open_round = (
            await session.execute(select(Pick.player_id).where(Pick.gameweek_id == gameweek.id))
        ).scalars()
        still_frozen = await session.get(Pick, frozen.id)
    assert list(open_round) == [], "a departed member still holds a claim on the open round"
    assert still_frozen is not None and still_frozen.status is PickStatus.pending
