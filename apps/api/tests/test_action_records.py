"""Batch 301 — every money and admin action leaves a record, and a league with money stays.

What these hold to:

* the routes are read from the app. Each one a site admin or a league admin alone may write
  through is listed with the kinds of record it leaves, and the walk follows the route's own
  code to prove it can still leave them. A new route, or one that stops recording, fails;
* the actions that recorded nothing before are each done over HTTP and their row read back;
* no payer's name, note, bank id or member's name goes into a money record, because a league
  admin reads them;
* nobody can delete a league that charges a fee or has a ledger entry, the site admin included.

Postgres-backed. These commit through the app's own sessions, with unique names.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import date, timedelta
from types import CodeType, FunctionType, SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, text

from src.auth import create_access_token
from src.database import AsyncSessionLocal
from src.main import app
from src.models.league import League
from src.models.league_membership import LeagueMemberRole, LeagueMembership
from src.models.ledger import LedgerEntry, LedgerKind
from src.models.monzo_connection import MonzoConnection
from src.models.notification import ActionType, AuditLog
from src.models.profile import Profile, UserRole
from src.models.season_calendar import SeasonCalendar
from src.rate_limit import limiter
from src.routers import admin as admin_router
from src.routers.leagues import LEAGUE_HOLDS_MONEY
from tests.site_admin_pin import pin_hash_for
from tests.test_site_admin_pin import GUARDS, _api_routes, _calls

# ── The walk ─────────────────────────────────────────────────────────────────

A = ActionType
LEAGUE = "/api/v1/leagues/{slug}"
ADMIN = "/api/v1/admin"

#: Every route that writes and that only a site admin or a league admin may use, with every
#: kind of record it leaves. ``league_updated`` also covers settling, voiding and correcting,
#: which name themselves inside the row.
RECORDS: dict[tuple[str, str], set[ActionType]] = {
    # Money.
    ("POST", f"{LEAGUE}/payments/cash"): {A.cash_payment_recorded},
    ("POST", f"{LEAGUE}/payments/cash-outs"): {A.cash_paid_out},
    ("POST", f"{LEAGUE}/payments/adjustments"): {A.balance_adjusted},
    ("POST", f"{LEAGUE}/payments/{{entry_id}}/assign"): {A.payment_matched},
    ("POST", f"{LEAGUE}/payments/{{entry_id}}/move"): {A.balance_adjusted},
    ("POST", f"{ADMIN}/monzo/connect-link"): {A.monzo_connect_started},
    # A league and its settings, the fee and the payment link among them.
    ("PATCH", LEAGUE): {A.league_updated, A.league_privacy_changed},
    ("DELETE", LEAGUE): {A.league_deleted},
    ("POST", f"{LEAGUE}/gameweeks/refresh"): {A.fixtures_refreshed},
    ("POST", f"{LEAGUE}/members/{{target_player_id}}/promote"): {A.member_promoted},
    ("POST", f"{LEAGUE}/members/{{target_player_id}}/demote"): {A.member_demoted},
    ("DELETE", f"{LEAGUE}/members/{{target_player_id}}"): {A.member_removed},
    ("POST", f"{LEAGUE}/invites"): {A.league_invite_created},
    ("DELETE", f"{LEAGUE}/invites/{{invite_id}}"): {A.league_invite_revoked},
    ("POST", f"{LEAGUE}/join-code/rotate"): {A.league_join_code_rotated},
    ("POST", f"{LEAGUE}/join-requests/{{request_id}}/approve"): {A.join_request_approved},
    ("POST", f"{LEAGUE}/join-requests/{{request_id}}/reject"): {A.join_request_rejected},
    # The site console.
    ("PUT", f"{ADMIN}/calendar/anchor"): {A.season_calendar_changed},
    ("POST", f"{ADMIN}/calendar/extra-weeks"): {A.season_calendar_changed},
    ("DELETE", f"{ADMIN}/calendar/extra-weeks"): {A.season_calendar_changed},
    ("POST", f"{ADMIN}/players/{{player_id}}/reset-pin"): {A.player_pin_reset},
    ("POST", f"{ADMIN}/players/{{player_id}}/unlock"): {A.account_unlocked},
    ("DELETE", f"{ADMIN}/players/{{player_id}}"): {A.member_removed},
    ("DELETE", "/api/v1/auth/players/{player_id}/avatar"): {A.avatar_removed},
    ("DELETE", f"{ADMIN}/invites/{{invite_id}}"): {A.league_invite_revoked},
    ("POST", f"{ADMIN}/leagues/{{league_id}}/rotate-join-code"): {A.league_join_code_rotated},
    ("POST", f"{ADMIN}/jobs/{{key}}/run"): {A.job_run_by_hand},
    ("POST", f"{ADMIN}/results/{{gameweek_id}}/settle"): {A.league_updated},
    ("POST", f"{ADMIN}/results/{{gameweek_id}}/void-non-scoring"): {A.league_updated},
    ("POST", f"{ADMIN}/picks/{{pick_id}}/correct"): {A.league_updated},
    ("POST", f"{ADMIN}/fixtures/{{fixture_id}}/correct"): {A.league_updated},
    ("POST", f"{ADMIN}/leagues/{{league_id}}/two-game/activate"): {A.league_updated},
    ("POST", f"{ADMIN}/leagues/{{league_id}}/two-game/suspend"): {A.league_updated},
    ("POST", f"{ADMIN}/leagues/{{league_id}}/two-game/resume"): {A.league_updated},
}


def _names(code: CodeType) -> set[str]:
    """Every global and attribute a function's code uses, nested functions included."""
    found = set(code.co_names)
    for constant in code.co_consts:
        if isinstance(constant, CodeType):
            found |= _names(constant)
    return found


def _builds_a_record(code: CodeType) -> bool:
    """Whether it calls ``AuditLog(actor_id=..., action_type=...)``, not merely reads one."""
    keywords = {
        word
        for constant in code.co_consts
        if isinstance(constant, tuple)
        for word in constant
        if isinstance(word, str)
    }
    return "AuditLog" in code.co_names and {"actor_id", "action_type"} <= keywords


def recorded_kinds(endpoint: Callable[..., Any]) -> set[ActionType]:
    """The kinds of record named by a route's own code and the app code it calls.

    Empty unless something in that code builds a record at all. It proves the route has not
    lost its record, not that every path through it writes one; the tests below do that for
    the actions this batch added.
    """
    seen: set[FunctionType] = set()
    builds = False
    kinds: set[ActionType] = set()
    stack: list[Any] = [endpoint]
    while stack:
        function = stack.pop()
        function = getattr(function, "__wrapped__", function)
        if not isinstance(function, FunctionType) or function in seen:
            continue
        seen.add(function)
        builds = builds or _builds_a_record(function.__code__)
        names = _names(function.__code__)
        if "ActionType" in names:
            kinds |= {kind for kind in ActionType if kind.name in names}
        for name in names:
            target = function.__globals__.get(name)
            if getattr(target, "__module__", "").startswith("src."):
                stack.append(target)
    return kinds if builds else set()


GUARDED_WRITES = {
    (method, route.path): route.endpoint
    for route in _api_routes()
    if GUARDS & _calls(route)
    for method in route.methods - {"GET", "HEAD", "OPTIONS"}
}


def test_every_money_and_admin_route_is_listed_with_the_record_it_leaves() -> None:
    assert GUARDED_WRITES.keys() == RECORDS.keys()


@pytest.mark.parametrize("route", sorted(RECORDS), ids=" ".join)
def test_the_routes_own_code_leaves_that_record(route: tuple[str, str]) -> None:
    assert RECORDS[route] <= recorded_kinds(GUARDED_WRITES[route])


# ── A league with an admin of each kind and two members, removed afterwards ──


@pytest_asyncio.fixture
async def client() -> AsyncIterator[AsyncClient]:
    if not os.environ.get("DATABASE_URL"):
        pytest.fail("DATABASE_URL is not set: these tests need Postgres")
    limiter._storage.reset()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def setup(client: AsyncClient) -> AsyncIterator[SimpleNamespace]:
    tag = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as db:
        site = Profile(
            display_name=f"b301-site-{tag}",
            pin_hash=pin_hash_for(UserRole.admin),
            role=UserRole.admin,
        )
        people = [
            Profile(display_name=f"b301-{name}-{tag}", pin_hash=pin_hash_for(UserRole.player))
            for name in ("organiser", "alice", "bob")
        ]
        db.add_all([site, *people])
        await db.flush()
        organiser, alice, bob = people
        league = League(slug=f"b301-{tag}", name=f"B301 {tag}", created_by=organiser.id)
        db.add(league)
        await db.flush()
        db.add(
            LeagueMembership(
                league_id=league.id, player_id=organiser.id, role=LeagueMemberRole.admin
            )
        )
        db.add_all(
            LeagueMembership(league_id=league.id, player_id=person.id)
            for person in (site, alice, bob)
        )
        await db.commit()
    ids = [site.id, *(person.id for person in people)]
    yield SimpleNamespace(site=site, organiser=organiser, alice=alice, bob=bob, league=league)
    async with AsyncSessionLocal() as db:
        await db.execute(delete(AuditLog).where(AuditLog.actor_id.in_(ids)))
        await db.execute(
            text("DELETE FROM payer_mappings WHERE league_id = :league"), {"league": league.id}
        )
        await db.execute(delete(LedgerEntry).where(LedgerEntry.league_id == league.id))
        await db.execute(delete(LeagueMembership).where(LeagueMembership.league_id == league.id))
        await db.execute(delete(League).where(League.id == league.id))
        await db.execute(delete(Profile).where(Profile.id.in_(ids)))
        await db.commit()


def _auth(profile: Profile) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(profile.id, profile.role)}"}


async def _records(actor: Profile) -> list[AuditLog]:
    async with AsyncSessionLocal() as db:
        rows = await db.scalars(
            select(AuditLog)
            .where(AuditLog.actor_id == actor.id)
            .order_by(AuditLog.timestamp, AuditLog.id)
        )
        return list(rows)


async def _link_payment(setup: SimpleNamespace, player: Profile | None) -> LedgerEntry:
    """£1 through the league's link: waiting to be matched, or already ``player``'s."""
    async with AsyncSessionLocal() as db:
        entry = LedgerEntry(
            league_id=setup.league.id,
            player_id=player.id if player else None,
            kind=LedgerKind.payment,
            amount_pence=100,
            monzo_transaction_id=f"tx_{uuid.uuid4().hex}",
            payer_name="Somebody Private",
        )
        db.add(entry)
        await db.commit()
        return entry


# ── Money ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("path", "amount", "kind", "recorded"),
    [
        ("cash", 300, A.cash_payment_recorded, 300),
        ("cash-outs", 200, A.cash_paid_out, -200),
        ("adjustments", -150, A.balance_adjusted, -150),
    ],
)
async def test_an_entry_written_by_hand_is_recorded_against_its_league(
    client: AsyncClient,
    setup: SimpleNamespace,
    path: str,
    amount: int,
    kind: ActionType,
    recorded: int,
) -> None:
    if path == "cash-outs":
        async with AsyncSessionLocal() as db:
            db.add(
                LedgerEntry(
                    league_id=setup.league.id,
                    player_id=setup.alice.id,
                    kind=LedgerKind.payment,
                    amount_pence=500,
                )
            )
            await db.commit()

    written = await client.post(
        f"/api/v1/leagues/{setup.league.slug}/payments/{path}",
        json={"player_id": str(setup.alice.id), "amount_pence": amount, "note": "a private note"},
        headers=_auth(setup.site),
    )
    assert written.status_code == 201, written.text

    [row] = await _records(setup.site)
    assert (row.action_type, row.actor_type.value) == (kind, "admin")
    assert (row.target_table, row.target_id) == ("ledger_entries", setup.league.id)
    # Exactly this: no note, no name and no bank id, because a league admin reads it.
    assert row.changes == {
        "entry_id": written.json()["id"],
        "player_id": str(setup.alice.id),
        "amount_pence": recorded,
    }


async def test_a_refused_cash_out_records_nothing(
    client: AsyncClient, setup: SimpleNamespace
) -> None:
    refused = await client.post(
        f"/api/v1/leagues/{setup.league.slug}/payments/cash-outs",
        json={"player_id": str(setup.alice.id), "amount_pence": 100, "note": "too much"},
        headers=_auth(setup.site),
    )
    assert refused.status_code == 409, refused.text
    assert await _records(setup.site) == []


async def test_matching_a_payment_is_recorded_without_the_payers_name(
    client: AsyncClient, setup: SimpleNamespace
) -> None:
    entry = await _link_payment(setup, None)
    matched = await client.post(
        f"/api/v1/leagues/{setup.league.slug}/payments/{entry.id}/assign",
        json={"player_id": str(setup.bob.id)},
        headers=_auth(setup.site),
    )
    assert matched.status_code == 200, matched.text

    [row] = await _records(setup.site)
    assert row.action_type is A.payment_matched
    assert row.changes == {
        "entry_id": str(entry.id),
        "player_id": str(setup.bob.id),
        "amount_pence": 100,
    }


async def test_moving_a_top_up_is_one_record_naming_both_members(
    client: AsyncClient, setup: SimpleNamespace
) -> None:
    entry = await _link_payment(setup, setup.site)
    moved = await client.post(
        f"/api/v1/leagues/{setup.league.slug}/payments/{entry.id}/move",
        json={"player_id": str(setup.alice.id)},
        headers=_auth(setup.site),
    )
    assert moved.status_code == 201, moved.text

    [row] = await _records(setup.site)
    assert row.action_type is A.balance_adjusted
    assert row.changes == {
        "entry_id": moved.json()["moved_in"]["id"],
        "player_id": str(setup.alice.id),
        "amount_pence": 100,
        "operation": "payment_moved",
        "moved_entry_id": str(entry.id),
        "from_player_id": str(setup.site.id),
    }


async def test_a_league_admin_reads_who_and_how_much_and_nothing_private(
    client: AsyncClient, setup: SimpleNamespace
) -> None:
    entry = await _link_payment(setup, setup.site)
    base = f"/api/v1/leagues/{setup.league.slug}"
    for path, body in (
        ("cash", {"amount_pence": 300, "note": "a private note"}),
        (f"{entry.id}/move", {"note": "a private note"}),
    ):
        done = await client.post(
            f"{base}/payments/{path}",
            json={"player_id": str(setup.alice.id), **body},
            headers=_auth(setup.site),
        )
        assert done.status_code == 201, done.text

    answer = await client.get(f"{base}/audit-log", headers=_auth(setup.organiser))
    assert answer.status_code == 200, answer.text
    assert [(e["action_type"], e["member_names"]) for e in answer.json()["entries"]] == [
        ("balance_adjusted", [setup.site.display_name, setup.alice.display_name]),
        ("cash_payment_recorded", [setup.alice.display_name]),
    ]
    assert "private" not in answer.text.lower()
    assert "tx_" not in answer.text

    # Once she has gone, nothing here says who she was.
    gone = setup.alice.display_name
    async with AsyncSessionLocal() as db:
        alice = await db.get(Profile, setup.alice.id)
        assert alice is not None
        alice.display_name = f"former-member-{uuid.uuid4().hex[:8]}"
        await db.commit()
    after = await client.get(f"{base}/audit-log", headers=_auth(setup.organiser))
    assert gone not in after.text


# ── The site console, and a league's fixtures ────────────────────────────────


async def test_unlocking_an_account_is_recorded(
    client: AsyncClient, setup: SimpleNamespace
) -> None:
    for was_locked in (True, False):
        if was_locked:
            async with AsyncSessionLocal() as db:
                alice = await db.get(Profile, setup.alice.id)
                assert alice is not None
                alice.locked_until = admin_router._now() + timedelta(minutes=10)
                await db.commit()
        done = await client.post(
            f"/api/v1/admin/players/{setup.alice.id}/unlock", headers=_auth(setup.site)
        )
        assert done.status_code == 204, done.text
    rows = await _records(setup.site)
    assert [(row.action_type, row.target_id) for row in rows] == [
        (A.account_unlocked, setup.alice.id)
    ] * 2
    assert sorted(row.changes["was_locked"] for row in rows if row.changes) == [False, True]


async def test_taking_a_picture_down_is_recorded(
    client: AsyncClient, setup: SimpleNamespace
) -> None:
    class Storage:
        async def delete(self, *, player_id: str) -> None:
            assert player_id == str(setup.alice.id)

    from src.services.avatar_storage import avatar_storage

    app.dependency_overrides[avatar_storage] = Storage
    try:
        done = await client.delete(
            f"/api/v1/auth/players/{setup.alice.id}/avatar", headers=_auth(setup.site)
        )
    finally:
        app.dependency_overrides.pop(avatar_storage, None)
    assert done.status_code == 204, done.text
    [row] = await _records(setup.site)
    assert (row.action_type, row.target_id) == (A.avatar_removed, setup.alice.id)
    assert row.changes == {"scope": "site", "had_picture": False}


async def test_changing_the_seasons_dates_is_recorded(
    client: AsyncClient, setup: SimpleNamespace
) -> None:
    season = 3900
    first = date(season, 8, 7)
    first += timedelta(days=(5 - first.weekday()) % 7)
    extra = first + timedelta(days=4)
    calls: list[tuple[str, str, dict[str, object]]] = [
        ("PUT", "anchor", {"week_one_anchor": first.isoformat()}),
        ("PUT", "anchor", {"week_one_anchor": (first + timedelta(days=7)).isoformat()}),
        ("POST", "extra-weeks", {"starts_on": extra.isoformat()}),
        ("DELETE", "extra-weeks", {"starts_on": extra.isoformat()}),
    ]
    try:
        for method, path, body in calls:
            done = await client.request(
                method,
                f"/api/v1/admin/calendar/{path}",
                json={"season": season, **body},
                headers=_auth(setup.site),
            )
            assert done.status_code == 200, done.text
        rows = await _records(setup.site)
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(SeasonCalendar).where(SeasonCalendar.season == season))
            await db.commit()
    assert {row.action_type for row in rows} == {A.season_calendar_changed}
    moved = (first + timedelta(days=7)).isoformat()
    assert [row.changes for row in rows] == [
        {"operation": "anchor_set", "season": season, "from": None, "to": first.isoformat()},
        {"operation": "anchor_set", "season": season, "from": first.isoformat(), "to": moved},
        {"operation": "extra_week_added", "season": season, "starts_on": extra.isoformat()},
        {"operation": "extra_week_withdrawn", "season": season, "starts_on": extra.isoformat()},
    ]


@pytest.mark.parametrize("ends", [True, False, None], ids=["worked", "failed", "died"])
async def test_a_job_run_by_hand_is_recorded_before_it_starts(
    client: AsyncClient,
    setup: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    ends: bool | None,
) -> None:
    during: list[AuditLog] = []

    async def run() -> bool:
        during.extend(await _records(setup.site))
        if ends is None:
            raise RuntimeError("the container went away")
        return ends

    job = SimpleNamespace(run=run, spends_budget=False, budget_units=0)
    monkeypatch.setattr(admin_router, "job_by_key", lambda key: job)
    call = client.post("/api/v1/admin/jobs/synthetic/run", headers=_auth(setup.site))
    if ends is None:
        with pytest.raises(RuntimeError, match="went away"):
            await call
    else:
        assert (await call).json() == {"key": "synthetic", "ok": ends}

    assert [(row.action_type, row.changes) for row in during] == [
        (A.job_run_by_hand, {"job": "synthetic"})
    ]
    [row] = await _records(setup.site)
    assert row.changes == ({"job": "synthetic"} | ({} if ends is None else {"ok": ends}))


async def test_starting_a_monzo_connect_is_recorded_without_its_token(
    client: AsyncClient, setup: SimpleNamespace
) -> None:
    async with AsyncSessionLocal() as db:
        before = await db.scalar(select(MonzoConnection.id))
    try:
        minted = await client.post("/api/v1/admin/monzo/connect-link", headers=_auth(setup.site))
        assert minted.status_code == 200, minted.text
        [row] = await _records(setup.site)
    finally:
        if before is None:
            async with AsyncSessionLocal() as db:
                await db.execute(delete(MonzoConnection))
                await db.commit()
    assert (row.action_type, row.target_id) == (A.monzo_connect_started, None)
    assert row.changes == {"scope": "site"}


async def test_refreshing_a_leagues_fixtures_is_recorded(
    client: AsyncClient, setup: SimpleNamespace
) -> None:
    from src.deps import get_optional_odds_provider

    app.dependency_overrides[get_optional_odds_provider] = lambda: None
    try:
        done = await client.post(
            f"/api/v1/leagues/{setup.league.slug}/gameweeks/refresh",
            headers=_auth(setup.organiser),
        )
        assert done.status_code == 200, done.text
    finally:
        app.dependency_overrides.pop(get_optional_odds_provider, None)
        async with AsyncSessionLocal() as db:
            await db.execute(
                text("DELETE FROM gameweeks WHERE league_id = :league"),
                {"league": setup.league.id},
            )
            await db.commit()
    [row] = await _records(setup.organiser)
    assert (row.action_type, row.actor_type.value) == (A.fixtures_refreshed, "player")
    assert (row.target_table, row.target_id) == ("gameweeks", setup.league.id)
    assert row.changes is not None
    assert row.changes["rounds"] == len(done.json()["rounds"])


# ── A league that holds money cannot be deleted ──────────────────────────────


async def _delete(client: AsyncClient, setup: SimpleNamespace, who: Profile) -> tuple[int, Any]:
    answer = await client.request(
        "DELETE",
        f"/api/v1/leagues/{setup.league.slug}",
        json={"confirm_name": setup.league.name},
        headers=_auth(who),
    )
    return answer.status_code, answer.json().get("detail") if answer.content else None


async def _change(setup: SimpleNamespace, **values: Any) -> None:
    async with AsyncSessionLocal() as db:
        league = await db.get(League, setup.league.id)
        assert league is not None
        for name, value in values.items():
            setattr(league, name, value)
        await db.commit()


async def test_the_refusal_is_the_owners_sentence() -> None:
    assert LEAGUE_HOLDS_MONEY == (
        "This league has a weekly fee or payments on record, so it can't be deleted."
    )


@pytest.mark.parametrize("holding", ["a fee", "a payment", "a payment since repaid"])
async def test_nobody_can_delete_a_league_that_holds_money(
    client: AsyncClient, setup: SimpleNamespace, holding: str
) -> None:
    async with AsyncSessionLocal() as db:
        membership = await db.scalar(
            select(LeagueMembership).where(
                LeagueMembership.league_id == setup.league.id,
                LeagueMembership.player_id == setup.site.id,
            )
        )
        assert membership is not None
        # The site admin as this league's admin too: the account with every right there is.
        membership.role = LeagueMemberRole.admin
        amounts = {"a payment": [100], "a payment since repaid": [100, -100]}.get(holding, [])
        db.add_all(
            LedgerEntry(
                league_id=setup.league.id,
                player_id=setup.alice.id,
                kind=LedgerKind.payment if amount > 0 else LedgerKind.cash_out,
                amount_pence=amount,
            )
            for amount in amounts
        )
        await db.commit()
    if holding == "a fee":
        await _change(setup, entry_fee_pence=100)

    for who in (setup.organiser, setup.site):
        assert await _delete(client, setup, who) == (409, LEAGUE_HOLDS_MONEY)

    async with AsyncSessionLocal() as db:
        league = await db.get(League, setup.league.id)
        assert league is not None and league.deleted_at is None
        members = await db.scalars(
            select(LeagueMembership.deleted_at).where(LeagueMembership.league_id == setup.league.id)
        )
        assert set(members) == {None}
    assert await _records(setup.organiser) == []


async def test_a_league_with_no_money_is_still_deleted_by_its_admin(
    client: AsyncClient, setup: SimpleNamespace
) -> None:
    assert await _delete(client, setup, setup.organiser) == (204, None)
    [row] = await _records(setup.organiser)
    assert row.action_type is A.league_deleted


async def test_a_payment_arriving_during_the_delete_is_waited_for(
    client: AsyncClient, setup: SimpleNamespace
) -> None:
    async with AsyncSessionLocal() as db:
        db.add(
            LedgerEntry(
                league_id=setup.league.id,
                player_id=setup.alice.id,
                kind=LedgerKind.payment,
                amount_pence=100,
            )
        )
        await db.flush()
        deleting = asyncio.create_task(_delete(client, setup, setup.organiser))
        await asyncio.sleep(0.5)
        assert not deleting.done()
        await db.commit()
    assert await deleting == (409, LEAGUE_HOLDS_MONEY)
