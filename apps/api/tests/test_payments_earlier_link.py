"""Batch 300 (MN288-02): a payment through a league's earlier link is queued, not dropped.

The earlier links come from the audit row a site admin's link change already writes, so no
column is needed. Every case runs in one rolled-back transaction.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.league import League
from src.models.ledger import LedgerEntry, LedgerKind
from src.models.notification import ActionType, ActorType, AuditLog, NotificationSend
from src.models.profile import Profile, UserRole
from src.payments_service.ingest import (
    LinkPayment,
    Recorded,
    earlier_links,
    record_link_payment,
)
from src.payments_service.reader import PaymentsReader
from src.services.payment_notices import PAYMENT_QUEUED, notify_queued_payments

COUNTING = datetime(2059, 1, 1)


@pytest_asyncio.fixture
async def db(db_conn) -> AsyncIterator[AsyncSession]:
    async with AsyncSession(
        bind=db_conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
    ) as session:
        yield session


def _link() -> str:
    return f"unipaylink_{uuid.uuid4().hex}"


async def _league(db: AsyncSession, link: str | None) -> League:
    owner = Profile(display_name=f"t300-{uuid.uuid4().hex[:8]}", pin_hash="x", role=UserRole.admin)
    db.add(owner)
    await db.flush()
    league = League(
        slug=f"t300-{uuid.uuid4().hex[:8]}",
        name="Synthetic pay league",
        created_by=owner.id,
        entry_fee_pence=None,
        monzo_link_id=link,
        payment_link_url="https://synthetic.invalid/pay",
    )
    db.add(league)
    await db.flush()
    return league


async def _changed_link(db: AsyncSession, league: League, old: str, new: str) -> None:
    """What PATCH /leagues/{id} writes when a site admin changes the link."""
    league.monzo_link_id = new
    db.add(
        AuditLog(
            actor_id=league.created_by,
            actor_type=ActorType.admin,
            action_type=ActionType.league_updated,
            target_table="leagues",
            target_id=league.id,
            changes={"monzo_link_id": {"from": old, "to": new}},
        )
    )
    await db.flush()


def _payment(link: str) -> LinkPayment:
    return LinkPayment(
        transaction_id=f"tx_{uuid.uuid4().hex}",
        link_id=link,
        amount_pence=100,
        occurred_at=COUNTING + timedelta(days=1),
        payer_user_id=f"user_{uuid.uuid4().hex[:12]}",
        payer_name="Synthetic Payer",
        pots=(),
    )


async def _entry(db: AsyncSession, transaction_id: str) -> LedgerEntry | None:
    return await db.scalar(
        select(LedgerEntry).where(LedgerEntry.monzo_transaction_id == transaction_id)
    )


async def test_a_payment_through_an_earlier_link_waits_for_the_owner(db) -> None:
    old, new = _link(), _link()
    league = await _league(db, old)
    await _changed_link(db, league, old, new)
    payment = _payment(old)

    assert await record_link_payment(db, payment, counting_since=COUNTING) == Recorded.earlier_link
    entry = await _entry(db, payment.transaction_id)
    assert entry is not None
    assert entry.league_id == league.id
    assert entry.player_id is None, "never matched by itself: the owner confirms it"
    assert entry.kind == LedgerKind.payment and entry.amount_pence == 100
    assert await record_link_payment(db, payment, counting_since=COUNTING) == Recorded.duplicate


async def test_the_owner_is_told_once_through_the_payment_queue_notice(db) -> None:
    old, new = _link(), _link()
    league = await _league(db, old)
    await _changed_link(db, league, old, new)
    payment = _payment(old)
    await record_link_payment(db, payment, counting_since=COUNTING)
    entry = await _entry(db, payment.transaction_id)
    assert entry is not None
    admin = await db.get(Profile, league.created_by)

    now = entry.created_at + timedelta(minutes=1)
    with patch("src.services.payment_notices._admin_players", return_value=[admin]):
        assert await notify_queued_payments(db, now) >= 1
        claim = await db.scalar(
            select(NotificationSend).where(
                NotificationSend.kind == PAYMENT_QUEUED, NotificationSend.subject == str(entry.id)
            )
        )
        assert claim is not None
        assert await notify_queued_payments(db, now + timedelta(minutes=10)) == 0


async def test_a_link_nobody_has_used_is_still_not_counted(db) -> None:
    await _league(db, _link())
    payment = _payment(_link())
    outcome = await record_link_payment(db, payment, counting_since=COUNTING)
    assert outcome == Recorded.not_a_league_link
    assert await _entry(db, payment.transaction_id) is None


async def test_a_link_now_another_leagues_counts_for_that_league(db) -> None:
    shared, newer = _link(), _link()
    first = await _league(db, shared)
    await _changed_link(db, first, shared, newer)
    second = await _league(db, shared)
    payment = _payment(shared)

    assert shared not in await earlier_links(db)
    assert await record_link_payment(db, payment, counting_since=COUNTING) != Recorded.earlier_link
    entry = await _entry(db, payment.transaction_id)
    assert entry is not None and entry.league_id == second.id


async def test_a_deleted_leagues_earlier_link_is_not_counted(db) -> None:
    old, new = _link(), _link()
    league = await _league(db, old)
    await _changed_link(db, league, old, new)
    league.deleted_at = datetime(2058, 12, 1)
    await db.flush()
    assert old not in await earlier_links(db)
    payment = _payment(old)
    assert (
        await record_link_payment(db, payment, counting_since=COUNTING)
        == Recorded.not_a_league_link
    )


async def test_the_reader_reads_payments_through_earlier_links_too(db) -> None:
    old, new = _link(), _link()
    league = await _league(db, old)
    await _changed_link(db, league, old, new)
    links = await PaymentsReader._league_links(db)
    assert {old, new} <= links


# ── Batch 300 (MN288-03): a recorded payment Monzo later declines ────────────


async def _member(db: AsyncSession, league: League) -> Profile:
    from src.models.league_membership import LeagueMembership

    member = Profile(display_name=f"t300-m-{uuid.uuid4().hex[:8]}", pin_hash="x")
    db.add(member)
    await db.flush()
    db.add(LeagueMembership(league_id=league.id, player_id=member.id))
    await db.flush()
    return member


async def _recorded(db: AsyncSession, league: League, player: Profile | None) -> LedgerEntry:
    entry = LedgerEntry(
        league_id=league.id,
        player_id=player.id if player else None,
        kind=LedgerKind.payment,
        amount_pence=100,
        monzo_transaction_id=f"tx_{uuid.uuid4().hex}",
        payer_name="Synthetic Payer",
        occurred_at=COUNTING + timedelta(days=1),
    )
    db.add(entry)
    await db.flush()
    return entry


def _declined(transaction_id: str) -> dict:
    return {"id": transaction_id, "decline_reason": "INSUFFICIENT_FUNDS", "amount": 100}


async def test_a_declined_update_writes_exactly_one_reversing_entry(db) -> None:
    from src.payments_service.ingest import declined_update, reverse_declined_payment

    league = await _league(db, _link())
    member = await _member(db, league)
    original = await _recorded(db, league, member)
    declined = declined_update(_declined(original.monzo_transaction_id))
    assert declined == (original.monzo_transaction_id, "INSUFFICIENT_FUNDS")

    now = COUNTING + timedelta(days=2)
    assert await reverse_declined_payment(db, *declined, now=now) == Recorded.reversed
    assert await reverse_declined_payment(db, *declined, now=now) == Recorded.duplicate
    entries = list(
        await db.scalars(
            select(LedgerEntry).where(
                LedgerEntry.league_id == league.id, LedgerEntry.player_id == member.id
            )
        )
    )
    reversals = [entry for entry in entries if entry.kind == LedgerKind.adjustment]
    assert len(reversals) == 1
    assert reversals[0].amount_pence == -100
    assert "declined" in (reversals[0].note or "")
    assert sum(entry.amount_pence for entry in entries) == 0


async def test_a_declined_payment_still_waiting_leaves_the_queue(db) -> None:
    from src.payments_service.ingest import reverse_declined_payment

    league = await _league(db, _link())
    queued = await _recorded(db, league, None)
    transaction_id = queued.monzo_transaction_id
    outcome = await reverse_declined_payment(db, transaction_id, "X", now=COUNTING)
    assert outcome == Recorded.reversed
    await db.flush()
    assert await _entry(db, transaction_id) is None


async def test_a_declined_transaction_never_recorded_changes_nothing(db) -> None:
    from src.payments_service.ingest import declined_update, reverse_declined_payment

    assert declined_update({"id": "tx_x", "amount": 100}) is None
    assert await reverse_declined_payment(db, f"tx_{uuid.uuid4().hex}", "X", now=COUNTING) is None


async def test_the_site_admins_are_told_once_about_a_reversal(db) -> None:
    from src.payments_service.ingest import reverse_declined_payment
    from src.services.payment_notices import PAYMENT_REVERSED, notify_reversed_payments

    league = await _league(db, _link())
    member = await _member(db, league)
    original = await _recorded(db, league, member)
    await reverse_declined_payment(db, original.monzo_transaction_id, "X", now=COUNTING)
    await db.flush()
    reversal = await _entry(db, f"rev_{original.monzo_transaction_id}"[:64])
    assert reversal is not None
    admin = await db.get(Profile, league.created_by)

    now = reversal.created_at + timedelta(minutes=1)
    with patch("src.services.payment_notices._admin_players", return_value=[admin]):
        assert await notify_reversed_payments(db, now) == 1
        assert await notify_reversed_payments(db, now + timedelta(minutes=10)) == 0
    claim = await db.scalar(
        select(NotificationSend).where(
            NotificationSend.kind == PAYMENT_REVERSED, NotificationSend.subject == str(reversal.id)
        )
    )
    assert claim is not None
