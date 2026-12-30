"""Batch 303 — the site admin's PIN is 6 to 12 digits; everybody else's stays at four.

What these hold to:

* one rule by role, judged at every door a PIN is set through, and a stored hash that says
  for itself whether it met the longer one (``src.auth.must_choose_longer_pin``);
* until it does, the account is refused everything its role allows. The list of routes is read
  from the app, so an admin route added later is covered without being named here, and every
  other route that writes is named with the reason it is open to any member;
* sign-in answers a wrong PIN identically for every account;
* no member, and no league admin, sees any difference;
* the way back when the PIN is forgotten (``src.set_site_admin_pin``).

Postgres-backed. The HTTP tests commit through the app's own sessions, with unique names; the
recovery ones run inside ``db_conn``'s rolled-back transaction, where no other admin exists.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator, Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

import bcrypt
import pytest
import pytest_asyncio
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, async_sessionmaker
from starlette.routing import BaseRoute

from src import set_site_admin_pin as recovery
from src.auth import (
    MEMBER_PIN_REFUSED,
    SITE_ADMIN_PIN_REFUSED,
    WEAK_PIN_REFUSED,
    WEAK_PINS,
    create_access_token,
    hash_pin,
    hash_pin_for,
    hash_token,
    is_weak_pin,
    must_choose_longer_pin,
    pin_refusal,
    require_admin,
    verify_pin,
)
from src.database import AsyncSessionLocal
from src.main import app
from src.models.league import League
from src.models.league_membership import LeagueMemberRole, LeagueMembership
from src.models.notification import ActionType, AuditLog
from src.models.profile import Profile, UserRole
from src.models.refresh_token import RefreshToken
from src.routers.leagues import require_league_admin
from src.services.credentials import STAGE_RESET, clear_pin, pin_reset_audit
from tests.site_admin_pin import SITE_ADMIN_PIN

SHORT = "8351"
SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "recover-site-admin-pin.py"


@pytest_asyncio.fixture
async def client() -> AsyncIterator[AsyncClient]:
    if not os.environ.get("DATABASE_URL"):
        pytest.fail("DATABASE_URL is not set: these tests need Postgres")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _profile(role: UserRole, pin_hash: str | None) -> Profile:
    async with AsyncSessionLocal() as session:
        profile = Profile(
            display_name=f"b303-{uuid.uuid4().hex[:10]}", pin_hash=pin_hash, role=role
        )
        session.add(profile)
        await session.commit()
        await session.refresh(profile)
        return profile


async def _short_admin() -> Profile:
    return await _profile(UserRole.admin, hash_pin(SHORT))


async def _reload(profile: Profile) -> Profile:
    async with AsyncSessionLocal() as session:
        return (await session.execute(select(Profile).where(Profile.id == profile.id))).scalar_one()


def _auth(profile: Profile) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(profile.id, profile.role)}"}


async def _login(client: AsyncClient, profile: Profile, pin: str) -> Response:
    return await client.post(
        "/api/v1/auth/login", json={"display_name": profile.display_name, "pin": pin}
    )


async def _change(client: AsyncClient, profile: Profile, current: str, new: str) -> Response:
    return await client.put(
        "/api/v1/auth/me/pin",
        json={"current_pin": current, "new_pin": new},
        headers=_auth(profile),
    )


# ── The rule ─────────────────────────────────────────────────────────────────

# `apps/web/src/test/pin.test.ts` holds the same two lists.
COMMON = """
    000000 7777777 999999999999
    121212 1212121 123123 839839 12341234 483920483920
    123456 654321 890123 210987 123456789012 987654321098
    112233 332211 111222 990011 111222333444
""".split()
FINE = "835149 8351492 83514926 190784 246813 123457 112234 483920174652".split()


@pytest.mark.parametrize("pin", COMMON)
def test_a_long_pin_that_is_a_run_or_a_repeat_is_too_common(pin: str) -> None:
    assert is_weak_pin(pin)
    assert pin_refusal(UserRole.admin, pin) == WEAK_PIN_REFUSED


@pytest.mark.parametrize("pin", FINE)
def test_other_long_pins_are_fine_for_the_site_admin(pin: str) -> None:
    assert not is_weak_pin(pin)
    assert pin_refusal(UserRole.admin, pin) is None


def test_no_four_digit_answer_changed() -> None:
    """All ten thousand: four digits are still judged by the short list and nothing else."""
    refused = {f"{n:04d}" for n in range(10_000) if is_weak_pin(f"{n:04d}")}
    assert refused == WEAK_PINS
    assert len(refused) == 34


@pytest.mark.parametrize("pin", ["", "8351", "83514", "8351492617305", "83514a", "٨٣٥١٤٩"])
def test_the_site_admin_needs_six_to_twelve_digits(pin: str) -> None:
    assert pin_refusal(UserRole.admin, pin) == SITE_ADMIN_PIN_REFUSED


@pytest.mark.parametrize("pin", ["", "835", "83514", "835149", "835a"])
def test_everybody_else_needs_exactly_four(pin: str) -> None:
    assert pin_refusal(UserRole.player, pin) == MEMBER_PIN_REFUSED


def test_the_approved_words() -> None:
    assert SITE_ADMIN_PIN_REFUSED == "This account's PIN needs 6 to 12 digits."
    assert MEMBER_PIN_REFUSED == "Choose a 4-digit PIN."


# ── The mark on the hash ─────────────────────────────────────────────────────


def _unsaved(role: UserRole, pin_hash: str | None) -> Profile:
    return Profile(id=uuid.uuid4(), display_name="x", role=role, pin_hash=pin_hash)


def test_only_a_long_pin_on_a_site_admin_is_marked_and_the_cost_is_the_same() -> None:
    marked = hash_pin_for(UserRole.admin, "835149")
    unmarked = [
        hash_pin_for(UserRole.admin, SHORT),
        hash_pin_for(UserRole.player, SHORT),
        hash_pin_for(UserRole.player, "835149"),
        hash_pin("835149"),
    ]
    assert marked.startswith("$2a$12$")
    assert all(h.startswith("$2b$12$") for h in unmarked)
    assert {len(h) for h in [marked, *unmarked]} == {60}


def test_an_api_from_before_this_still_verifies_a_marked_hash() -> None:
    """What a rollback relies on: that API's check was exactly this one call."""
    marked = hash_pin_for(UserRole.admin, "835149")
    assert bcrypt.checkpw(b"835149", marked.encode())
    assert not bcrypt.checkpw(b"835148", marked.encode())
    assert verify_pin("835149", marked)


@pytest.mark.parametrize(
    "pin_hash",
    [
        None,
        "",
        "x",
        hash_pin(SHORT),
        hash_pin("835149"),
        "$2a$06$" + "a" * 53,
        "$2y$12$" + "a" * 53,
    ],
)
def test_a_site_admin_without_the_mark_must_choose(pin_hash: str | None) -> None:
    assert must_choose_longer_pin(_unsaved(UserRole.admin, pin_hash))
    assert not must_choose_longer_pin(_unsaved(UserRole.player, pin_hash))


def test_a_site_admin_with_the_mark_need_not() -> None:
    marked = hash_pin_for(UserRole.admin, "835149")
    assert not must_choose_longer_pin(_unsaved(UserRole.admin, marked))


# ── Every door the role opens is shut while the PIN is short ─────────────────


def _api_routes() -> list[APIRoute]:
    """Walked by structure, as ``test_wire_datetimes._api_routes`` explains."""
    found: list[APIRoute] = []
    seen: set[int] = set()

    def walk(routes: Iterable[BaseRoute]) -> None:
        for route in routes:
            if id(route) in seen:
                continue
            seen.add(id(route))
            if isinstance(route, APIRoute):
                found.append(route)
            nested = getattr(route, "routes", None) or getattr(
                getattr(route, "original_router", None), "routes", None
            )
            walk(nested or [])

    walk(app.routes)
    return found


def _calls(route: APIRoute) -> set[object]:
    found: set[object] = set()
    stack = list(route.dependant.dependencies)
    while stack:
        dependency = stack.pop()
        found.add(dependency.call)
        stack.extend(dependency.dependencies)
    return found


GUARDS: set[object] = {require_admin, require_league_admin}
GUARDED = sorted(
    (method, route.path)
    for route in _api_routes()
    if GUARDS & _calls(route)
    for method in route.methods
)

#: Every other route that writes. Each is open to any member (or to anyone at all) on their own
#: account, so a site admin's role adds nothing to it and a short PIN takes nothing away.
OPEN_TO_ANY_MEMBER = {
    # Signing in and out, and choosing a PIN: the way out of being refused.
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/logout"),
    ("POST", "/api/v1/auth/refresh"),
    ("POST", "/api/v1/auth/register"),
    ("PUT", "/api/v1/auth/me/pin"),
    ("POST", "/api/v1/auth/pin/reset-request"),
    ("POST", "/api/v1/auth/pin/set"),
    # Their own profile, picture, notices and account. Deleting it is refused to a site admin.
    ("PATCH", "/api/v1/auth/me"),
    ("POST", "/api/v1/auth/me/avatar"),
    ("DELETE", "/api/v1/auth/me/avatar"),
    ("POST", "/api/v1/me/delete"),
    ("POST", "/api/v1/me/rename-notice/seen"),
    ("POST", "/api/v1/notifications/inbox/read"),
    ("PATCH", "/api/v1/notifications/preferences"),
    ("POST", "/api/v1/push/subscribe"),
    ("DELETE", "/api/v1/push/unsubscribe"),
    ("POST", "/api/v1/push/test"),
    # Starting, joining and leaving a league as themselves.
    ("POST", "/api/v1/leagues"),
    ("POST", "/api/v1/leagues/claim-invite"),
    ("POST", "/api/v1/leagues/join-by-code"),
    ("POST", "/api/v1/leagues/{slug}/join"),
    ("DELETE", "/api/v1/leagues/{slug}/membership"),
    ("POST", "/api/v1/leagues/{slug}/adult-confirmation"),
    # Their own picks.
    ("POST", "/api/v1/leagues/{slug}/picks"),
    ("PUT", "/api/v1/leagues/{league_id}/weeks/{week_id}/games/group/pick"),
    ("DELETE", "/api/v1/leagues/{league_id}/weeks/{week_id}/games/group/pick"),
    ("PUT", "/api/v1/leagues/{league_id}/weeks/{week_id}/games/fantasy/slots/{slot}"),
    ("DELETE", "/api/v1/leagues/{league_id}/weeks/{week_id}/games/fantasy/slots/{slot}"),
    ("POST", "/api/v1/leagues/{league_id}/weeks/{week_id}/games/fantasy/swap"),
}


def test_every_route_that_writes_is_either_guarded_or_listed_as_open_to_any_member() -> None:
    """A new writing route has to be put on one side or the other, by a person."""
    writes = {
        (method, route.path)
        for route in _api_routes()
        for method in route.methods - {"GET", "HEAD", "OPTIONS"}
    }
    assert len(GUARDED) >= 47, "the walk lost routes; the app's shape has changed"
    assert writes - set(GUARDED) == OPEN_TO_ANY_MEMBER


async def test_a_short_pin_site_admin_is_refused_every_admin_and_money_route(
    client: AsyncClient,
) -> None:
    """In the league they run themselves as well: their own membership is no way round it."""
    admin = await _short_admin()
    slug = f"b303-{uuid.uuid4().hex[:10]}"
    async with AsyncSessionLocal() as session:
        league = League(slug=slug, name="Synthetic", created_by=admin.id)
        session.add(league)
        await session.flush()
        session.add(
            LeagueMembership(league_id=league.id, player_id=admin.id, role=LeagueMemberRole.admin)
        )
        await session.commit()

    answers = {}
    for method, path in GUARDED:
        url = re.sub(r"\{(\w+)\}", lambda m: slug if m[1] == "slug" else str(uuid.uuid4()), path)
        response = await client.request(method, url, headers=_auth(admin))
        answers[method, path] = (response.status_code, response.json().get("detail"))

    assert answers == {route: (403, SITE_ADMIN_PIN_REFUSED) for route in GUARDED}


async def test_the_same_account_is_let_in_once_its_pin_is_longer(client: AsyncClient) -> None:
    """From a phone that was signed in before any of this, through to signing in again."""
    admin = await _short_admin()
    before = _auth(admin)
    member = await _profile(UserRole.player, hash_pin(SHORT))
    unlock = f"/api/v1/admin/players/{member.id}/unlock"

    assert (await client.get("/api/v1/auth/me", headers=before)).json()["must_choose_longer_pin"]
    assert (await client.post(unlock, headers=before)).status_code == 403

    changed = await _change(client, admin, SHORT, SITE_ADMIN_PIN)
    assert changed.status_code == 204, changed.text
    assert (await _login(client, admin, SHORT)).status_code == 401
    signed_in = await _login(client, admin, SITE_ADMIN_PIN)
    assert signed_in.status_code == 200, signed_in.text
    assert signed_in.json()["player"]["must_choose_longer_pin"] is False

    headers = {"Authorization": f"Bearer {signed_in.json()['access_token']}"}
    assert (await client.post(unlock, headers=headers)).is_success
    assert (await client.get("/api/v1/admin/players", headers=headers)).status_code == 200


async def test_a_league_admin_who_is_a_member_keeps_four_digits_and_their_league(
    client: AsyncClient,
) -> None:
    organiser = await _profile(UserRole.player, hash_pin(SHORT))
    created = await client.post(
        "/api/v1/leagues", json={"name": f"B303 {uuid.uuid4().hex[:8]}"}, headers=_auth(organiser)
    )
    assert created.status_code == 201, created.text
    slug = created.json()["slug"]
    renamed = await client.patch(
        f"/api/v1/leagues/{slug}", json={"name": "Renamed"}, headers=_auth(organiser)
    )
    assert renamed.status_code == 200, renamed.text
    me = await client.get("/api/v1/auth/me", headers=_auth(organiser))
    assert me.json()["must_choose_longer_pin"] is False


# ── Setting a PIN, by role, at each door ─────────────────────────────────────


@pytest.mark.parametrize(
    ("new", "refused"),
    [
        ("8352", SITE_ADMIN_PIN_REFUSED),
        ("83514", SITE_ADMIN_PIN_REFUSED),
        ("123456", WEAK_PIN_REFUSED),
    ],
)
async def test_changing_the_site_admins_pin_needs_a_longer_one(
    client: AsyncClient, new: str, refused: str
) -> None:
    admin = await _short_admin()
    response = await _change(client, admin, SHORT, new)
    assert (response.status_code, response.json()["detail"]) == (422, refused)
    assert verify_pin(SHORT, (await _reload(admin)).pin_hash)


async def test_a_long_pin_can_be_changed_for_another(client: AsyncClient) -> None:
    admin = await _profile(UserRole.admin, hash_pin_for(UserRole.admin, "835149261730"))
    assert (await _change(client, admin, "835149261730", "190784")).status_code == 204
    stored = await _reload(admin)
    assert verify_pin("190784", stored.pin_hash)
    assert not must_choose_longer_pin(stored)


async def test_changing_a_members_pin_still_needs_four_digits(client: AsyncClient) -> None:
    member = await _profile(UserRole.player, hash_pin(SHORT))
    response = await _change(client, member, SHORT, "835149")
    assert (response.status_code, response.json()["detail"]) == (422, MEMBER_PIN_REFUSED)
    assert (await _change(client, member, SHORT, "4072")).status_code == 204


async def test_the_length_rule_is_not_given_away_by_a_wrong_current_pin(
    client: AsyncClient,
) -> None:
    answers = [
        await _change(client, who, "0000", new)
        for who in (await _short_admin(), await _profile(UserRole.player, hash_pin(SHORT)))
        for new in ("8352", "835149")
    ]
    assert {(a.status_code, a.json()["detail"]) for a in answers} == {
        (401, "Current PIN is incorrect")
    }


async def _reset(target: Profile) -> None:
    async with AsyncSessionLocal() as session:
        stored = await session.merge(target)
        await clear_pin(session, stored)
        session.add(pin_reset_audit(stored, stored, STAGE_RESET))
        await session.commit()


async def test_a_pin_chosen_after_a_reset_is_judged_by_role_inside_the_window_only(
    client: AsyncClient,
) -> None:
    async def choose(who: Profile, pin: str) -> tuple[int, object]:
        response = await client.post(
            "/api/v1/auth/pin/set", json={"display_name": who.display_name, "pin": pin}
        )
        return response.status_code, response.json()["detail"] if response.content else None

    admin = await _short_admin()
    member = await _profile(UserRole.player, hash_pin(SHORT))
    # Nobody has been reset: the two answer alike, whatever the length.
    outside = {await choose(who, pin) for who in (admin, member) for pin in ("4072", "190784")}
    assert len(outside) == 1

    await _reset(admin)
    await _reset(member)
    assert await choose(admin, "4072") == (422, SITE_ADMIN_PIN_REFUSED)
    assert await choose(member, "190784") == (422, MEMBER_PIN_REFUSED)
    assert await choose(admin, "190784") == (204, None)
    assert await choose(member, "4072") == (204, None)
    assert not must_choose_longer_pin(await _reload(admin))


async def test_registration_still_takes_exactly_four_digits(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={"display_name": f"b303-{uuid.uuid4().hex[:8]}", "pin": "835149", "invite_token": "x"},
    )
    assert response.status_code == 422
    assert "pin" in json.dumps(response.json())


async def test_a_site_admin_still_cannot_delete_their_account(client: AsyncClient) -> None:
    admin = await _profile(UserRole.admin, hash_pin_for(UserRole.admin, SITE_ADMIN_PIN))
    response = await client.post(
        "/api/v1/me/delete", json={"pin": SITE_ADMIN_PIN}, headers=_auth(admin)
    )
    assert response.status_code == 409, response.text
    assert (await _reload(admin)).deleted_at is None


# ── Sign-in tells a stranger nothing ─────────────────────────────────────────


@pytest.fixture
def checks(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The cost of every hash a request checks: the work done, without timing it."""
    spent: list[str] = []
    real: Callable[[bytes, bytes], bool] = bcrypt.checkpw

    def _checkpw(password: bytes, hashed: bytes) -> bool:
        spent.append(hashed.decode().split("$")[2])
        return real(password, hashed)

    monkeypatch.setattr("src.auth.bcrypt.checkpw", _checkpw)
    return spent


async def test_a_wrong_pin_is_answered_identically_for_every_account(
    client: AsyncClient, checks: list[str]
) -> None:
    accounts = [
        await _profile(UserRole.player, hash_pin(SHORT)),
        await _short_admin(),
        await _profile(UserRole.admin, hash_pin_for(UserRole.admin, SITE_ADMIN_PIN)),
        _unsaved(UserRole.player, None),
    ]
    accounts[-1].display_name = f"nobody-{uuid.uuid4().hex[:8]}"
    seen = []
    for account in accounts:
        answers = []
        for pin in ("4072", "190784", "190784265173"):
            checks.clear()
            response = await _login(client, account, pin)
            kept = {k: v for k, v in response.headers.items() if k != "x-correlation-id"}
            answers.append((response.status_code, response.content, kept, list(checks)))
        seen.append(answers)
    assert all(answers == seen[0] for answers in seen)
    assert {(status, tuple(work)) for status, _, _, work in seen[0]} == {(401, ("12",))}


async def test_wrong_pins_of_either_length_lock_every_account_alike(client: AsyncClient) -> None:
    histories = []
    for account in (await _profile(UserRole.player, hash_pin(SHORT)), await _short_admin()):
        statuses = [
            (await _login(client, account, pin)).status_code
            for pin in ("4072", "190784", "4072", "190784", "4072", SHORT)
        ]
        stored = await _reload(account)
        histories.append((statuses, stored.failed_login_count, stored.locked_until is not None))
    assert histories[0] == histories[1]
    assert histories[0][2]


@pytest.mark.parametrize("pin", ["", "835", "8351492617305", "83a1", " 8351"])
async def test_a_pin_of_no_possible_shape_is_refused_alike(client: AsyncClient, pin: str) -> None:
    admin = await _login(client, await _short_admin(), pin)
    member = await _login(client, await _profile(UserRole.player, hash_pin(SHORT)), pin)
    assert admin.status_code == member.status_code == 422
    assert admin.content == member.content


# ── Who is told ──────────────────────────────────────────────────────────────


async def test_the_account_is_told_everywhere_its_own_details_are_sent(client: AsyncClient) -> None:
    for role, expected in ((UserRole.admin, True), (UserRole.player, False)):
        who = await _profile(role, hash_pin(SHORT))
        signed_in = await _login(client, who, SHORT)
        me = await client.get("/api/v1/auth/me", headers=_auth(who))
        patched = await client.patch(
            "/api/v1/auth/me", json={"timezone": "Europe/London"}, headers=_auth(who)
        )
        told = [signed_in.json()["player"], me.json(), patched.json()]
        assert [body["must_choose_longer_pin"] for body in told] == [expected] * 3


def test_nobody_else_is_told() -> None:
    """Only a route that sends the caller their own details carries the flag."""
    schemas = app.openapi()["components"]["schemas"]
    carrying = {
        n for n, s in schemas.items() if "must_choose_longer_pin" in s.get("properties", {})
    }
    assert carrying == {"PlayerInfo"}
    holders = {n for n, s in schemas.items() if "schemas/PlayerInfo" in json.dumps(s)}
    assert holders == {"TokenResponse", "RegisterResponse"}
    routes = {
        route.path
        for route in _api_routes()
        if getattr(route.response_model, "__name__", "") in {"PlayerInfo", *holders}
    }
    assert routes == {
        "/api/v1/auth/login",
        "/api/v1/auth/register",
        "/api/v1/auth/me",
        "/api/v1/auth/me/avatar",
    }


# ── The way back when it is forgotten ────────────────────────────────────────


@pytest_asyncio.fixture(loop_scope="session")
async def alone(
    db_conn: AsyncConnection, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncSession]:
    """A session where no other profile is active, which the command's commit cannot leave.

    ``db_conn`` soft-deletes every other profile and rolls the lot back; savepoints keep the
    command's own ``commit`` inside that.
    """
    sessions = async_sessionmaker(
        bind=db_conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    monkeypatch.setattr("src.database.AsyncSessionLocal", sessions)
    async with sessions() as session:
        yield session


async def _forgetful_admin(session: AsyncSession) -> Profile:
    later = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=15)
    admin = Profile(
        display_name=f"b303-{uuid.uuid4().hex[:8]}",
        pin_hash=hash_pin(SHORT),
        role=UserRole.admin,
        failed_login_count=5,
        locked_until=later,
    )
    session.add(admin)
    await session.flush()
    session.add(
        RefreshToken(
            user_id=admin.id,
            token_hash=hash_token(uuid.uuid4().hex),
            expires_at=later,
        )
    )
    await session.commit()
    return admin


def _typing(*answers: str) -> Callable[[str], str]:
    left = iter(answers)
    return lambda _prompt: next(left)


@pytest.mark.asyncio(loop_scope="session")
@pytest.mark.parametrize(
    ("after_rollback", "pin", "still_short"), [(False, "190784", False), (True, "4072", True)]
)
async def test_the_command_does_what_choosing_a_pin_after_a_reset_does(
    alone: AsyncSession, after_rollback: bool, pin: str, still_short: bool
) -> None:
    admin = await _forgetful_admin(alone)

    ended = await recovery.run(after_rollback=after_rollback, ask=_typing(pin, pin))

    await alone.refresh(admin)
    assert ended == 1
    assert verify_pin(pin, admin.pin_hash)
    assert must_choose_longer_pin(admin) is still_short
    assert (admin.failed_login_count, admin.locked_until) == (0, None)
    tokens = select(RefreshToken.revoked_at).where(RefreshToken.user_id == admin.id)
    assert None not in (await alone.scalars(tokens)).all()
    rows = (await alone.scalars(select(AuditLog).where(AuditLog.target_id == admin.id))).all()
    assert [(row.action_type, row.actor_id, row.changes) for row in rows] == [
        (
            ActionType.player_pin_reset,
            admin.id,
            {"stage": "set", "display_name": admin.display_name},
        )
    ]


@pytest.mark.asyncio(loop_scope="session")
@pytest.mark.parametrize("admins", [0, 2])
async def test_the_command_refuses_unless_there_is_exactly_one(
    alone: AsyncSession, admins: int
) -> None:
    made = [await _forgetful_admin(alone) for _ in range(admins)]
    with pytest.raises(recovery.Refused, match=f"There are {admins} active site admins"):
        await recovery.run(after_rollback=False, ask=_typing("190784", "190784"))
    for admin in made:
        await alone.refresh(admin)
        assert verify_pin(SHORT, admin.pin_hash)


@pytest.mark.parametrize(
    ("after_rollback", "typed", "why"),
    [
        (False, ["4072"], SITE_ADMIN_PIN_REFUSED),
        (False, ["123123"], WEAK_PIN_REFUSED),
        (False, ["190784", "190785"], "Those two PINs are different."),
        (True, ["190784"], MEMBER_PIN_REFUSED),
        (True, ["1234"], WEAK_PIN_REFUSED),
    ],
)
def test_the_command_judges_the_pin_before_it_opens_the_database(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    after_rollback: bool,
    typed: list[str],
    why: str,
) -> None:
    monkeypatch.setattr("src.database.AsyncSessionLocal", None)
    argv = ["--after-rollback"] if after_rollback else []
    assert recovery.main(argv, _typing(*typed)) == 2
    printed = capsys.readouterr()
    assert printed.out == f"Nothing was changed. {why}\n"
    assert printed.err == ""


def test_the_command_prints_no_part_of_a_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def _fails() -> None:
        raise RuntimeError("postgresql://someone:secret@somewhere")

    monkeypatch.setattr("src.database.AsyncSessionLocal", _fails)
    assert recovery.main([], _typing("190784", "190784")) == 1
    printed = capsys.readouterr()
    assert "RuntimeError" in printed.out
    assert not re.search("someone|secret|somewhere|190784", printed.out + printed.err)


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("recover_site_admin_pin", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("given", "user"),
    [
        ("postgresql+asyncpg://postgres:p%40ss@db.example:5432/postgres", "postgres"),
        ("postgresql+asyncpg://postgres.{ref}:p%40ss@db.example:6543/postgres", "postgres"),
    ],
)
def test_the_script_reaches_the_pooler_as_the_projects_user(given: str, user: str) -> None:
    script = _script()
    assert script.through_pooler(given.format(ref=script.PROJECT_REF)) == (
        f"postgresql+asyncpg://{user}.{script.PROJECT_REF}:p%40ss@{script.POOLER}/postgres"
    )
    with pytest.raises(ValueError, match="unexpected DATABASE_URL shape"):
        script.through_pooler("postgresql+asyncpg://db.example/postgres")


async def test_the_script_starts_on_the_database_address_alone(client: AsyncClient) -> None:
    """The whole path in its own process, as the owner runs it, against this test database.

    Two active site admins are committed first, so it gets as far as counting them and then
    refuses. Production's settings reach it with the sealed ones blank, which would stop the
    app itself from starting.
    """
    await _short_admin()
    await _short_admin()
    driver = (
        "import getpass, importlib.util, sys\n"
        "spec = importlib.util.spec_from_file_location('script', sys.argv[1])\n"
        "script = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(script)\n"
        "script.through_pooler = lambda url: url\n"
        "getpass.getpass = lambda prompt: '190784'\n"
        "sys.exit(script.main([]))\n"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", driver, str(SCRIPT)],
        env={
            "PATH": os.environ["PATH"],
            "DATABASE_URL": os.environ["DATABASE_URL"],
            "ENVIRONMENT": "production",
            "JWT_ACCESS_SECRET": "",
            "JWT_REFRESH_SECRET": "",
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert re.fullmatch(
        r"Nothing was changed\. There are \d+ active site admins; this needs exactly one\.\n",
        done.stdout,
    ), done.stdout + done.stderr
    assert done.returncode == 2
