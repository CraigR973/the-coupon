"""Batch 211 — the payments service works through a login that can do nothing else.

Migration 036 writes down what the payments service may touch. Two things are proved here,
both through a real login that belongs only to ``coupon_payments``, on a database whose
tables all have row-level security forced on, as production's do:

* **It is enough.** Every test of the reader in ``test_monzo_payments`` runs again with the
  reader signed in that way, so a query added to the service later is tried with it too.
* **It is no more than that.** What a break-in could want is refused by the database.

The read-only login is held to the same two questions.
"""

from __future__ import annotations

import inspect
import os
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.models.ledger import LedgerEntry, LedgerKind
from src.models.notification import ActionType, ActorType, AuditLog
from src.models.profile import UserRole
from src.payments_service.boot import bundled_head, verify
from src.payments_service.db import session_factory
from src.payments_service.ingest import (
    LinkPayment,
    Recorded,
    record_link_payment,
    reverse_declined_payment,
)
from src.payments_service.monzo import MonzoClient
from src.payments_service.reader import PaymentsReader
from src.services.dues import moved_marker
from tests import test_monzo_payments as service

pytestmark = pytest.mark.asyncio(loop_scope="session")

NOW = datetime(2026, 12, 30, 12, 0)

# The reader's own tests, collected again here, where ``setup`` signs in as the narrow login.
globals().update(
    {
        name: test
        for name, test in vars(service).items()
        if name.startswith("test_") and "setup" in inspect.signature(test).parameters
    }
)
world = service.world
_payments_of_any_date_move = service._payments_of_any_date_move
payments_client = service.payments_client
live_loggers = service.live_loggers


async def _tables(engine: AsyncEngine, where: str = "true") -> list[str]:
    async with engine.connect() as conn:
        return list(
            await conn.scalars(
                text(
                    "SELECT relname::text FROM pg_class WHERE relkind = 'r' "
                    f"AND relnamespace = 'public'::regnamespace AND {where} ORDER BY 1"
                )
            )
        )


@pytest_asyncio.fixture(loop_scope="session", scope="module", autouse=True)
async def rows_locked_as_in_production(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """Most tables have row security only where Supabase is; production has it on all of them."""
    opened = await _tables(db_engine, "NOT relforcerowsecurity")
    enabled = set(await _tables(db_engine, "relrowsecurity"))
    async with db_engine.begin() as conn:
        for table in opened:
            await conn.execute(text(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY"))
            await conn.execute(text(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY"))
    try:
        yield
    finally:
        async with db_engine.begin() as conn:
            for table in opened:
                await conn.execute(text(f"ALTER TABLE public.{table} NO FORCE ROW LEVEL SECURITY"))
                if table not in enabled:
                    await conn.execute(
                        text(f"ALTER TABLE public.{table} DISABLE ROW LEVEL SECURITY")
                    )


async def _login(db_engine: AsyncEngine, role: str) -> tuple[str, str]:
    """A login made the way the runbook makes one. Returns its name and its database URL."""
    name, password = f"{role}_{uuid.uuid4().hex[:8]}", uuid.uuid4().hex
    async with db_engine.begin() as conn:
        await conn.execute(
            text(f"CREATE ROLE {name} LOGIN PASSWORD '{password}' NOBYPASSRLS IN ROLE {role}")
        )
    url = make_url(os.environ["DATABASE_URL"]).set(username=name, password=password)
    return name, url.render_as_string(hide_password=False)


@pytest_asyncio.fixture(loop_scope="session", scope="module")
async def payments_url(db_engine: AsyncEngine) -> AsyncIterator[str]:
    name, url = await _login(db_engine, "coupon_payments")
    yield url
    async with db_engine.begin() as conn:
        await conn.execute(text(f"DROP ROLE {name}"))


@pytest_asyncio.fixture(loop_scope="session")
async def payments(payments_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    sessions = session_factory(payments_url)
    yield sessions
    await sessions.kw["bind"].dispose()


@pytest_asyncio.fixture(loop_scope="session")
async def readonly(db_engine: AsyncEngine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    name, url = await _login(db_engine, "coupon_readonly")
    sessions = session_factory(url)
    yield sessions
    await sessions.kw["bind"].dispose()
    async with db_engine.begin() as conn:
        await conn.execute(text(f"DROP ROLE {name}"))


@pytest_asyncio.fixture
async def setup(world: service.World, payments: async_sessionmaker[AsyncSession]) -> service.Setup:
    """``test_monzo_payments``'s own, with the reader on the narrow login."""
    fake, clock = service.FakeMonzo(), service.Clock()
    reader = PaymentsReader(
        service._settings(), payments, MonzoClient(httpx.MockTransport(fake)), now=clock
    )
    members = [await service._profile(world, "runner"), await service._profile(world, "jamie")]
    admin = await service._profile(world, "site-admin", UserRole.admin)
    league = await service._league(world, members, service._link())
    return service.Setup(world, fake, clock, reader, league, members, admin)


async def _refused(sessions: async_sessionmaker[AsyncSession], statement: str) -> bool:
    """Whether the database turns the statement down for want of a right to it."""
    async with sessions() as db:
        try:
            await db.execute(text(statement))
        except DBAPIError as refused:
            return getattr(refused.orig, "sqlstate", None) == "42501"
    return False


# ── It is enough ────────────────────────────────────────────────────────────────


async def test_the_readers_own_tests_are_all_here() -> None:
    again = [name for name in globals() if name in vars(service) and name.startswith("test_")]
    assert len(again) >= 30


async def test_the_service_starts_on_it(payments_url: str) -> None:
    assert await verify({"DATABASE_URL": payments_url}) == bundled_head()


async def test_it_is_not_quietly_the_owner(payments: async_sessionmaker[AsyncSession]) -> None:
    async with payments() as db:
        rights = (
            await db.execute(
                text(
                    "SELECT current_user, rolsuper, rolbypassrls, rolcreaterole "
                    "FROM pg_roles WHERE rolname = current_user"
                )
            )
        ).one()
    assert rights[0].startswith("coupon_payments_")
    assert tuple(rights[1:]) == (False, False, False)


def _paid(link: str) -> LinkPayment:
    return LinkPayment(
        transaction_id=f"tx_{uuid.uuid4().hex}",
        link_id=link,
        amount_pence=100,
        occurred_at=NOW,
        payer_user_id=None,
        payer_name="Somebody Unknown",
        pots=(),
    )


async def _queued(setup: service.Setup, payments: async_sessionmaker[AsyncSession]) -> LinkPayment:
    """A payment nobody has been matched to, written through the narrow login."""
    payment = _paid(str(setup.league.monzo_link_id))
    async with payments() as db:
        written = await record_link_payment(db, payment, counting_since=NOW - timedelta(days=1))
        await db.commit()
    assert written == Recorded.queued
    return payment


async def _decline(
    payments: async_sessionmaker[AsyncSession], transaction_id: str
) -> Recorded | None:
    async with payments() as db:
        done = await reverse_declined_payment(db, transaction_id, "declined", now=NOW)
        await db.commit()
    return done


async def test_a_payment_through_an_earlier_link_is_found_in_the_audit_log(
    setup: service.Setup, payments: async_sessionmaker[AsyncSession]
) -> None:
    async with setup.world.sessions() as db:
        db.add(
            AuditLog(
                actor_type=ActorType.admin,
                action_type=ActionType.league_updated,
                target_table="leagues",
                target_id=setup.league.id,
                changes={
                    "monzo_link_id": {"from": "earlier-link", "to": setup.league.monzo_link_id}
                },
            )
        )
        await db.commit()
    async with payments() as db:
        written = await record_link_payment(
            db, _paid("earlier-link"), counting_since=NOW - timedelta(days=1)
        )
        await db.commit()
    assert written == Recorded.earlier_link
    assert len(await service._entries(setup)) == 1


async def test_a_declined_payment_still_waiting_leaves_the_queue(
    setup: service.Setup, payments: async_sessionmaker[AsyncSession]
) -> None:
    payment = await _queued(setup, payments)
    assert await _decline(payments, payment.transaction_id) == Recorded.reversed
    assert await service._entries(setup) == []


async def test_a_declined_payment_comes_off_whoever_it_was_moved_to(
    setup: service.Setup, payments: async_sessionmaker[AsyncSession]
) -> None:
    payment = await _queued(setup, payments)
    first, second = setup.members
    async with setup.world.sessions() as db:
        original = (
            await db.scalars(
                select(LedgerEntry).where(
                    LedgerEntry.monzo_transaction_id == payment.transaction_id
                )
            )
        ).one()
        original.player_id = first.id
        db.add(
            LedgerEntry(
                league_id=setup.league.id,
                player_id=second.id,
                kind=LedgerKind.payment,
                amount_pence=100,
                note=f"Moved. {moved_marker(original.id)}",
                occurred_at=NOW,
            )
        )
        await db.commit()
    assert await _decline(payments, payment.transaction_id) == Recorded.reversed
    (taken_back,) = (e for e in await service._entries(setup) if e.amount_pence < 0)
    assert (taken_back.player_id, taken_back.kind) == (second.id, LedgerKind.adjustment)


# ── It is no more than that ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT display_name FROM profiles",
        "SELECT pin_hash FROM profiles",
        "UPDATE profiles SET role = 'admin'",
        "SELECT token_hash FROM refresh_tokens",
        "SELECT subscription FROM push_subscriptions",
        "SELECT join_code FROM leagues",
        "UPDATE leagues SET entry_fee_pence = 0",
        "SELECT * FROM picks",
        "SELECT * FROM fantasy_picks",
        "UPDATE picks SET points_awarded = 100",
        "SELECT actor_id FROM audit_log",
        "DELETE FROM audit_log",
        "INSERT INTO payer_mappings (id) VALUES (gen_random_uuid())",
        "DELETE FROM monzo_connections",
        "DELETE FROM monzo_pots",
        "UPDATE monzo_pots SET league_id = league_id",
        "UPDATE ledger_entries SET amount_pence = 100",
        "UPDATE ledger_entries SET player_id = NULL",
        "SELECT amount_pence FROM weekly_fee_obligations",
        "UPDATE alembic_version SET version_num = '000'",
        "CREATE TABLE public.mine (id int)",
        "ALTER TABLE ledger_entries DISABLE ROW LEVEL SECURITY",
        "SET ROLE coupon_readonly",
    ],
)
async def test_what_a_break_in_could_want_is_refused(
    payments: async_sessionmaker[AsyncSession], statement: str
) -> None:
    assert await _refused(payments, statement)


async def test_it_writes_only_money_from_monzo_and_changes_none(
    setup: service.Setup, payments: async_sessionmaker[AsyncSession]
) -> None:
    payment = await _queued(setup, payments)
    league, member = setup.league.id, setup.members[0].id
    entry = (
        "INSERT INTO ledger_entries (id, league_id, player_id, kind, amount_pence{extra}) "
        "VALUES (gen_random_uuid(), '{league}', '{member}', '{kind}', {pence}{value})"
    )
    for kind, pence, extra, value in (
        ("payment", 100, "", ""),  # cash
        ("adjustment", 100, "", ""),
        ("cash_out", -100, "", ""),
        ("round_due", -100, ", monzo_transaction_id", ", 'tx_made_up'"),
    ):
        statement = entry.format(
            league=league, member=member, kind=kind, pence=pence, extra=extra, value=value
        )
        assert await _refused(payments, statement)
    # Its own payment by name: an owed fee left by another test has an older refusal of its own,
    # with another code, and which row is met first depends on when the table was last vacuumed.
    own = f"monzo_transaction_id = '{payment.transaction_id}'"
    assert await _refused(payments, f"UPDATE ledger_entries SET note = 'changed' WHERE {own}")
    (kept,) = await service._entries(setup)
    assert kept.note != "changed"


async def test_it_cannot_delete_a_payment_that_is_somebodys(
    setup: service.Setup, payments: async_sessionmaker[AsyncSession]
) -> None:
    payment = await _queued(setup, payments)
    async with setup.world.sessions() as db:
        entry = (
            await db.scalars(
                select(LedgerEntry).where(
                    LedgerEntry.monzo_transaction_id == payment.transaction_id
                )
            )
        ).one()
        entry.player_id = setup.members[0].id
        await db.commit()
    async with payments() as db:
        await db.execute(text("DELETE FROM ledger_entries"))
        await db.commit()
    assert len(await service._entries(setup)) == 1


async def test_the_audit_log_shows_it_only_link_changes(
    setup: service.Setup, payments: async_sessionmaker[AsyncSession]
) -> None:
    async with setup.world.sessions() as db:
        for changes in ({"name": {"from": "a", "to": "b"}}, {"monzo_link_id": {"from": None}}):
            db.add(
                AuditLog(
                    actor_type=ActorType.admin,
                    action_type=ActionType.league_updated,
                    target_table="leagues",
                    target_id=setup.league.id,
                    changes=changes,
                )
            )
        await db.commit()
    async with payments() as db:
        seen = await db.scalars(
            text("SELECT changes FROM audit_log WHERE target_id = :league"),
            {"league": setup.league.id},
        )
        assert seen.all() == [{"monzo_link_id": {"from": None}}]


# ── The read-only login ─────────────────────────────────────────────────────────

#: The columns it cannot see: whatever signs somebody in, or lets them join.
WITHHELD = {
    ("profiles", "pin_hash"),
    ("refresh_tokens", "token_hash"),
    ("push_subscriptions", "subscription"),
    ("monzo_connections", "access_token_encrypted"),
    ("monzo_connections", "refresh_token_encrypted"),
    ("monzo_connections", "oauth_state_hash"),
    ("invites", "token"),
    ("leagues", "join_code"),
}


async def test_the_read_only_login_sees_every_table_but_no_secret(
    db_engine: AsyncEngine, readonly: async_sessionmaker[AsyncSession]
) -> None:
    """A migration that adds a table or a column has to say whether this login reads it."""
    async with db_engine.connect() as conn:
        columns = {
            tuple(row)
            for row in await conn.execute(
                text(
                    "SELECT table_name::text, column_name::text "
                    "FROM information_schema.columns WHERE table_schema = 'public'"
                )
            )
        }
        ruled = set(
            await conn.scalars(
                text("SELECT tablename::text FROM pg_policies WHERE policyname = 'readonly_select'")
            )
        )
    assert ruled == {table for table, _ in columns}
    async with readonly() as db:
        readable = {
            tuple(row)
            for row in await db.execute(
                text(
                    "SELECT table_name::text, column_name::text FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND has_column_privilege("
                    "format('public.%I', table_name)::regclass, column_name, 'SELECT')"
                )
            )
        }
    assert columns - readable == WITHHELD


async def test_the_read_only_login_reads_rows_and_writes_none(
    setup: service.Setup, db_engine: AsyncEngine, readonly: async_sessionmaker[AsyncSession]
) -> None:
    async with readonly() as db:
        name = await db.scalar(
            text("SELECT name FROM leagues WHERE id = :id"), {"id": setup.league.id}
        )
    assert name == setup.league.name
    for table in await _tables(db_engine):
        assert await _refused(readonly, f"DELETE FROM public.{table}"), table
        assert await _refused(readonly, f"INSERT INTO public.{table} DEFAULT VALUES"), table
    assert await _refused(readonly, "UPDATE leagues SET name = 'changed'")
    assert await _refused(readonly, "SELECT pin_hash FROM profiles")
    assert await _refused(readonly, "SET ROLE coupon_payments")
