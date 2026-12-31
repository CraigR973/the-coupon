"""Pay to pick: the organiser's ledger routes, and the member's 18+ confirmation. Batch 205.

ADR 0009. The money moves outside the app — members pay through the league's payment
link, or hand over cash — and these routes are how the organiser writes down what
arrived. Every write is a new, permanent ledger entry recorded with who made it; nothing
here edits or deletes one. A wrong entry is put right with an adjustment.

**Site admins only.** The fee and the link are already theirs alone (a league admin is
refused both), and so is the money: a league admin who could record cash could record
some for themselves. The routes take :data:`~src.auth.AdminUser`, like the console, rather
than a league-membership dependency, so oversight does not depend on having joined.

Two routes are members': the money read (Batch 212), which shows every member the pot,
its targets and who has paid — never a payer's name, a note, a Monzo id or a ledger row —
and the confirmation that they are 18 or over, unused since Batch 209.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from src.auth import AdminUser, CurrentUser
from src.database import get_db
from src.deps import LeagueMemberDep, LeagueMemberWriteDep, get_league_or_404
from src.display_name import public_name
from src.models.league import League
from src.models.league_membership import LeagueMembership
from src.models.ledger import LedgerEntry, LedgerKind, PayerMapping
from src.models.monzo_connection import APPROVAL_LASTS, MonzoConnection
from src.models.notification import ActionType, ActorType, AuditLog
from src.models.profile import Profile, UserRole
from src.rate_limit import limiter, per_user_key
from src.schemas import UtcDatetime
from src.services.dues import (
    league_balances,
    league_money,
    member_balance,
    moved_marker,
    normalise_payer_name,
    reversal_key,
    season_pot,
)
from src.services.football_provider import current_season
from src.services.season_calendar import season_label

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/v1/leagues", tags=["payments"])

Db = Annotated[AsyncSession, Depends(get_db)]

#: The most one entry may move: £1,000. A guard against a mistyped amount, and what keeps
#: an entry inside the column's integer.
MAX_ENTRY_PENCE = 100_000

#: Refusal codes, so the admin screen can say what happened.
PAYMENT_ALREADY_ASSIGNED = "PAYMENT_ALREADY_ASSIGNED"
# Batch 307. Moving a recorded payment to the member whose money it was.
PAYMENT_NOT_ASSIGNED = "PAYMENT_NOT_ASSIGNED"
PAYMENT_ALREADY_THEIRS = "PAYMENT_ALREADY_THEIRS"
PAYMENT_ALREADY_MOVED = "PAYMENT_ALREADY_MOVED"
CASH_OUT_EXCEEDS_CREDIT = "CASH_OUT_EXCEEDS_CREDIT"


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


# ── Schemas ─────────────────────────────────────────────────────────────────────


class LedgerEntryOut(BaseModel):
    id: str
    kind: str
    amount_pence: int
    player_id: str | None
    gameweek_id: str | None
    note: str | None
    occurred_at: UtcDatetime
    created_at: UtcDatetime
    created_by: str | None


class MemberBalance(BaseModel):
    """One member's position: positive is credit, negative is owed."""

    player_id: str
    display_name: str
    #: Still an active member. A former member keeps their balance and stays listed.
    active: bool
    balance_pence: int
    owed_pence: int
    credit_pence: int
    adult_confirmed: bool


class QueuedPayment(BaseModel):
    """Money that arrived through the link from a payer nobody has matched yet."""

    id: str
    amount_pence: int
    payer_name: str | None
    occurred_at: UtcDatetime


class TopUp(BaseModel):
    """A payment booked to a site admin, which may have been a member's money (Batch 307)."""

    id: str
    player_id: str
    display_name: str
    amount_pence: int
    payer_name: str | None
    occurred_at: UtcDatetime
    #: Already moved to the member it was for, so it cannot move again.
    moved: bool


#: How many of the newest payments booked to a site admin the screen lists.
TOP_UPS_LISTED = 20

#: The first moment, in UTC, from which a payment can be moved (Batch 322). Before Batch 307
#: a top-up was put right by hand, with an adjustment that does not name the payment, so
#: nothing here can tell which were done. The last such correction to a site admin was on
#: 25 November 2026: every payment up to that day is neither listed nor movable, because
#: moving one already put right would count its money twice.
MOVABLE_FROM = datetime(2026, 11, 26)


class SeasonPot(BaseModel):
    season: int
    label: str
    #: The dues of the season's rounds that have been paid.
    pot_pence: int


class MonzoLinkHealth(BaseModel):
    """How the payments service's Monzo connection is doing (Batch 208).

    Read from the columns of ``monzo_connections`` that carry no secret; this process never
    holds the key the tokens are sealed under. ``last_error`` is a short code, and is news
    only when ``last_error_at`` is later than ``last_success_at``.
    """

    status: str
    last_success_at: UtcDatetime | None
    last_error: str | None
    last_error_at: UtcDatetime | None
    #: When the current access token lapses unless the service refreshes it first.
    token_expires_at: UtcDatetime | None
    #: Payments before this are the organiser's to record as opening balances.
    counting_since: UtcDatetime | None
    webhook_registered: bool
    #: When Monzo stops honouring the owner's approval in its app, 90 days after it was
    #: given, unless the owner connects again first (Batch 214).
    approval_lapses_at: UtcDatetime | None = None


class PaymentsOverview(BaseModel):
    entry_fee_pence: int | None
    payment_link_url: str | None
    balances: list[MemberBalance]
    queued_payments: list[QueuedPayment]
    season_pot: SeasonPot
    # Batch 208. Defaulted, because the web app deploys ahead of this API.
    monzo_link_id: str | None = None
    #: ``None`` until the owner first connects Monzo.
    monzo_link: MonzoLinkHealth | None = None
    #: This API mints the one-time link every Monzo connect starts from (Batch 293), so the
    #: screen may offer to connect. An older API sends nothing, and the screen keeps pointing
    #: at the payments service, whose start page that API's payments image still serves.
    monzo_connect_link: bool = True
    #: Batch 307. The newest payments booked to a site admin, so the owner can move a top-up
    #: to the member whose money it was. An older API sends nothing, and the screen offers
    #: no move.
    top_ups: list[TopUp] = Field(default_factory=list)


class RecordCash(BaseModel):
    player_id: uuid.UUID
    amount_pence: int = Field(ge=1, le=MAX_ENTRY_PENCE)
    note: str | None = Field(default=None, max_length=500)


class RecordCashOut(BaseModel):
    """Credit repaid outside the app. The amount is what was repaid, as a positive number."""

    player_id: uuid.UUID
    amount_pence: int = Field(ge=1, le=MAX_ENTRY_PENCE)
    note: str | None = Field(default=None, max_length=500)


class RecordAdjustment(BaseModel):
    """A correction or an opening balance: positive credits the member, negative charges."""

    player_id: uuid.UUID
    amount_pence: int = Field(ge=-MAX_ENTRY_PENCE, le=MAX_ENTRY_PENCE)
    note: str = Field(min_length=3, max_length=500)

    @field_validator("amount_pence")
    @classmethod
    def _not_zero(cls, value: int) -> int:
        if value == 0:
            raise ValueError("an adjustment moves money; zero is not one")
        return value


class AssignPayment(BaseModel):
    player_id: uuid.UUID


class MovePayment(BaseModel):
    """Whose money a recorded payment really was (Batch 307)."""

    player_id: uuid.UUID
    note: str | None = Field(default=None, max_length=250)


class MovedPayment(BaseModel):
    """The pair that moves it: off the member it was booked to, onto the one it was for."""

    moved_out: LedgerEntryOut
    moved_in: LedgerEntryOut


class AssignedPayment(LedgerEntryOut):
    #: What the payer map now remembers this payer by: ``"monzo_user"``, ``"name"``, or
    #: ``None`` when the payment carried neither.
    remembered_by: str | None


class MoneyTarget(BaseModel):
    """What the season's dues come to: per member, and for the whole league."""

    rounds: int
    per_person_pence: int
    total_pence: int


class FullSeasonTarget(MoneyTarget):
    #: The last day an estimate counts weekly rounds to; ``None`` when nothing is guessed.
    estimated_through: date | None
    is_estimate: bool


class MemberMoneyStatus(BaseModel):
    """One active member's position, as every member of the league sees it."""

    player_id: str
    display_name: str
    status: Literal["owes", "paid_up", "credit"]
    #: What they owe, or hold in credit; zero when paid up.
    amount_pence: int


class LeagueMoneyOut(BaseModel):
    """``GET /leagues/{slug}/money``: the prize fund, its targets and who has paid."""

    season: int
    label: str
    entry_fee_pence: int
    pot_pence: int
    target_to_date: MoneyTarget
    target_full_season: FullSeasonTarget
    #: How far the pot is short of the to-date target: what is unpaid so far.
    short_of_target_pence: int
    #: Owes first, most owed first; then paid up; then credit; by name within each.
    members: list[MemberMoneyStatus]


class AdultConfirmation(BaseModel):
    adult_confirmed_at: UtcDatetime


def _entry_out(entry: LedgerEntry) -> LedgerEntryOut:
    return LedgerEntryOut(
        id=str(entry.id),
        kind=LedgerKind(entry.kind).value,
        amount_pence=entry.amount_pence,
        player_id=str(entry.player_id) if entry.player_id else None,
        gameweek_id=str(entry.gameweek_id) if entry.gameweek_id else None,
        note=entry.note,
        occurred_at=entry.occurred_at,
        created_at=entry.created_at,
        created_by=str(entry.created_by) if entry.created_by else None,
    )


async def _require_member_row(db: AsyncSession, league: League, player_id: uuid.UUID) -> None:
    """Entries are for people who are, or were, members of this league — nobody else."""
    found = await db.scalar(
        select(LeagueMembership.id).where(
            LeagueMembership.league_id == league.id,
            LeagueMembership.player_id == player_id,
        )
    )
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found")


def _audit_money(
    admin: Profile, action: ActionType, entry: LedgerEntry, **details: str | bool
) -> AuditLog:
    """The record of one money action, kept against its league (Batch 301, SP286-06).

    In the same transaction as the entry it is about, so neither exists without the other.
    A league admin reads these on the Activity screen, and a payer's name, a note and a
    Monzo id are the site admin's alone: none of them goes in. Nor does the member's name,
    which would outlive the member deleting their account; the reader looks it up by id.
    """
    return AuditLog(
        actor_id=admin.id,
        actor_type=ActorType.admin,
        action_type=action,
        target_table="ledger_entries",
        target_id=entry.league_id,
        changes={
            "entry_id": str(entry.id),
            "player_id": str(entry.player_id),
            "amount_pence": entry.amount_pence,
            **details,
        },
    )


async def _write(
    db: AsyncSession, admin: Profile, action: ActionType, entry: LedgerEntry
) -> LedgerEntryOut:
    db.add(entry)
    # The entry's id is made by the database side of the flush, and the record names it.
    await db.flush()
    db.add(_audit_money(admin, action, entry))
    await db.commit()
    await db.refresh(entry)
    log.info(
        "ledger entry recorded",
        league_id=str(entry.league_id),
        player_id=str(entry.player_id),
        kind=LedgerKind(entry.kind).value,
        amount_pence=entry.amount_pence,
        by=str(entry.created_by),
    )
    return _entry_out(entry)


async def _monzo_link_health(db: AsyncSession) -> MonzoLinkHealth | None:
    """The connection's health columns only; the sealed tokens are never selected."""
    row = (
        await db.execute(
            select(
                MonzoConnection.status,
                MonzoConnection.last_success_at,
                MonzoConnection.last_error,
                MonzoConnection.last_error_at,
                MonzoConnection.access_expires_at,
                MonzoConnection.counting_since,
                MonzoConnection.webhook_registered_at,
                MonzoConnection.approved_at,
            )
        )
    ).one_or_none()
    if row is None:
        return None
    return MonzoLinkHealth(
        status=str(row.status),
        last_success_at=row.last_success_at,
        last_error=row.last_error,
        last_error_at=row.last_error_at,
        token_expires_at=row.access_expires_at,
        counting_since=row.counting_since,
        webhook_registered=row.webhook_registered_at is not None,
        approval_lapses_at=(
            row.approved_at + APPROVAL_LASTS if row.approved_at is not None else None
        ),
    )


# ── The organiser's routes ──────────────────────────────────────────────────────


@router.get("/{slug}/payments", response_model=PaymentsOverview)
@limiter.limit("60/minute", key_func=per_user_key)
async def payments_overview(
    request: Request,
    slug: str,
    admin: AdminUser,
    db: Db,
    season: Annotated[int | None, Query(ge=2000, le=2100)] = None,
) -> PaymentsOverview:
    """Every member's balance, the payments waiting to be matched, and the season pot."""
    league = await get_league_or_404(slug, db)
    balances = await league_balances(db, league.id)

    members = (
        await db.execute(
            select(LeagueMembership, Profile)
            .join(Profile, Profile.id == LeagueMembership.player_id)
            .where(LeagueMembership.league_id == league.id)
        )
    ).all()
    listed: list[MemberBalance] = []
    for membership, profile in members:
        active = membership.deleted_at is None and profile.deleted_at is None and profile.is_active
        balance = balances.get(profile.id, 0)
        # A former member is listed only while something is still owed or held.
        if not active and balance == 0:
            continue
        listed.append(
            MemberBalance(
                player_id=str(profile.id),
                display_name=public_name(profile.display_name),
                active=active,
                balance_pence=balance,
                owed_pence=max(0, -balance),
                credit_pence=max(0, balance),
                adult_confirmed=membership.adult_confirmed_at is not None,
            )
        )
    listed.sort(key=lambda row: (not row.active, row.display_name.casefold()))

    queued = (
        (
            await db.execute(
                select(LedgerEntry)
                .where(
                    LedgerEntry.league_id == league.id,
                    LedgerEntry.player_id.is_(None),
                    LedgerEntry.kind == LedgerKind.payment,
                )
                .order_by(LedgerEntry.occurred_at)
            )
        )
        .scalars()
        .all()
    )
    wanted = current_season() if season is None else season
    return PaymentsOverview(
        top_ups=await _top_ups(db, league),
        entry_fee_pence=league.entry_fee_pence,
        payment_link_url=league.payment_link_url,
        monzo_link_id=league.monzo_link_id,
        monzo_link=await _monzo_link_health(db),
        balances=listed,
        queued_payments=[
            QueuedPayment(
                id=str(entry.id),
                amount_pence=entry.amount_pence,
                payer_name=entry.payer_name,
                occurred_at=entry.occurred_at,
            )
            for entry in queued
        ],
        season_pot=SeasonPot(
            season=wanted,
            label=season_label(wanted),
            pot_pence=await season_pot(db, league.id, wanted),
        ),
    )


async def _top_ups(db: AsyncSession, league: League) -> list[TopUp]:
    """The newest payments booked to a site admin, and whether each has been moved.

    One Monzo has since declined is left out: its money never arrived, so nobody is owed it.
    So is one from before `MOVABLE_FROM`, which may have been put right by hand.
    """
    reversing = aliased(LedgerEntry)
    reversed_since = exists().where(
        reversing.monzo_transaction_id
        == func.left(reversal_key("") + LedgerEntry.monzo_transaction_id, 64)
    )
    rows = (
        await db.execute(
            select(LedgerEntry, Profile)
            .join(Profile, Profile.id == LedgerEntry.player_id)
            .where(
                LedgerEntry.league_id == league.id,
                LedgerEntry.kind == LedgerKind.payment,
                Profile.role == UserRole.admin,
                LedgerEntry.occurred_at >= MOVABLE_FROM,
                ~reversed_since,
            )
            .order_by(LedgerEntry.occurred_at.desc(), LedgerEntry.id)
            .limit(TOP_UPS_LISTED)
        )
    ).all()
    markers = {moved_marker(entry.id): entry.id for entry, _ in rows}
    moved: set[uuid.UUID] = set()
    if markers:
        notes = await db.scalars(
            select(LedgerEntry.note).where(
                LedgerEntry.league_id == league.id,
                LedgerEntry.kind == LedgerKind.adjustment,
                or_(*(LedgerEntry.note.contains(marker) for marker in markers)),
            )
        )
        for note in notes:
            moved.update(entry_id for marker, entry_id in markers.items() if marker in (note or ""))
    return [
        TopUp(
            id=str(entry.id),
            player_id=str(profile.id),
            display_name=public_name(profile.display_name),
            amount_pence=entry.amount_pence,
            payer_name=entry.payer_name,
            occurred_at=entry.occurred_at,
            moved=entry.id in moved,
        )
        for entry, profile in rows
    ]


@router.post(
    "/{slug}/payments/cash", response_model=LedgerEntryOut, status_code=status.HTTP_201_CREATED
)
@limiter.limit("120/hour", key_func=per_user_key)
async def record_cash(
    request: Request, slug: str, body: RecordCash, admin: AdminUser, db: Db
) -> LedgerEntryOut:
    """Cash handed to the organiser: a payment, recorded against the member who paid."""
    league = await get_league_or_404(slug, db)
    await _require_member_row(db, league, body.player_id)
    return await _write(
        db,
        admin,
        ActionType.cash_payment_recorded,
        LedgerEntry(
            league_id=league.id,
            player_id=body.player_id,
            kind=LedgerKind.payment,
            amount_pence=body.amount_pence,
            note=body.note,
            occurred_at=_now(),
            created_by=admin.id,
        ),
    )


@router.post(
    "/{slug}/payments/cash-outs",
    response_model=LedgerEntryOut,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("120/hour", key_func=per_user_key)
async def record_cash_out(
    request: Request, slug: str, body: RecordCashOut, admin: AdminUser, db: Db
) -> LedgerEntryOut:
    """Credit repaid outside the app. Never more than the member is owed back."""
    league = await get_league_or_404(slug, db)
    await _require_member_row(db, league, body.player_id)
    if body.amount_pence > max(0, await member_balance(db, league.id, body.player_id)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=CASH_OUT_EXCEEDS_CREDIT)
    return await _write(
        db,
        admin,
        ActionType.cash_paid_out,
        LedgerEntry(
            league_id=league.id,
            player_id=body.player_id,
            kind=LedgerKind.cash_out,
            amount_pence=-body.amount_pence,
            note=body.note,
            occurred_at=_now(),
            created_by=admin.id,
        ),
    )


@router.post(
    "/{slug}/payments/adjustments",
    response_model=LedgerEntryOut,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("120/hour", key_func=per_user_key)
async def record_adjustment(
    request: Request, slug: str, body: RecordAdjustment, admin: AdminUser, db: Db
) -> LedgerEntryOut:
    """A correction or an opening balance, always with the reason written down."""
    league = await get_league_or_404(slug, db)
    await _require_member_row(db, league, body.player_id)
    return await _write(
        db,
        admin,
        ActionType.balance_adjusted,
        LedgerEntry(
            league_id=league.id,
            player_id=body.player_id,
            kind=LedgerKind.adjustment,
            amount_pence=body.amount_pence,
            note=body.note,
            occurred_at=_now(),
            created_by=admin.id,
        ),
    )


@router.post("/{slug}/payments/{entry_id}/assign", response_model=AssignedPayment)
@limiter.limit("120/hour", key_func=per_user_key)
async def assign_payment(
    request: Request,
    slug: str,
    entry_id: uuid.UUID,
    body: AssignPayment,
    admin: AdminUser,
    db: Db,
) -> AssignedPayment:
    """Say whose a queued payment was, and remember the payer for next time.

    The payer map keys an app payer by their stable user id and a card payer by their
    normalised name. Assigning again re-points the key, which is how a wrong match is
    corrected for the future; the payment already assigned is corrected with adjustments,
    because its member, once set, is never changed.
    """
    league = await get_league_or_404(slug, db)
    entry = (
        await db.execute(
            select(LedgerEntry)
            .where(
                LedgerEntry.id == entry_id,
                LedgerEntry.league_id == league.id,
                LedgerEntry.kind == LedgerKind.payment,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found")
    if entry.player_id is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=PAYMENT_ALREADY_ASSIGNED)
    await _require_member_row(db, league, body.player_id)

    now = _now()
    entry.player_id = body.player_id
    entry.assigned_by = admin.id
    entry.assigned_at = now

    remembered_by: str | None = None
    key: dict[str, str] = {}
    if entry.payer_monzo_user_id:
        remembered_by, key = "monzo_user", {"monzo_user_id": entry.payer_monzo_user_id}
    elif entry.payer_name and normalise_payer_name(entry.payer_name):
        remembered_by = "name"
        key = {"normalised_name": normalise_payer_name(entry.payer_name)}
    if key:
        column = next(iter(key))
        await db.execute(
            insert(PayerMapping)
            .values(
                id=uuid.uuid4(),
                league_id=league.id,
                player_id=body.player_id,
                created_by=admin.id,
                **key,
            )
            .on_conflict_do_update(
                index_elements=["league_id", column],
                index_where=PayerMapping.__table__.c[column].is_not(None),
                set_={"player_id": body.player_id, "updated_at": now},
            )
        )
    db.add(_audit_money(admin, ActionType.payment_matched, entry))
    await db.commit()
    await db.refresh(entry)
    log.info(
        "queued payment assigned",
        league_id=str(league.id),
        entry_id=str(entry.id),
        player_id=str(body.player_id),
        remembered_by=remembered_by,
        by=str(admin.id),
    )
    return AssignedPayment(**_entry_out(entry).model_dump(), remembered_by=remembered_by)


# ── The members' routes ─────────────────────────────────────────────────────────


_STATUS_ORDER = {"owes": 0, "paid_up": 1, "credit": 2}


def _move_note(lead: str, entry_id: uuid.UUID, note: str | None) -> str:
    text = f"{lead}, {moved_marker(entry_id)}"
    return (f"{text}: {note}" if note else text)[:500]


@router.post(
    "/{slug}/payments/{entry_id}/move",
    response_model=MovedPayment,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("120/hour", key_func=per_user_key)
async def move_payment(
    request: Request,
    slug: str,
    entry_id: uuid.UUID,
    body: MovePayment,
    admin: AdminUser,
    db: Db,
) -> MovedPayment:
    """Say that a recorded payment was another member's money (Batch 307, MN288-04).

    The owner tops up for members through the link, and the payer map books every top-up to
    whoever moved the money, so it lands as the owner's own. Nothing recorded is edited: a
    pair of entries moves it, an adjustment taking it off the member it was booked to and a
    cash payment crediting the member it was for, both dated when the money moved. That is
    the repair built by hand three times before this. The pair sums to nothing, so only those
    two balances change.

    A payment moves once, and the row lock makes a second press wait for the first and then
    be refused. Moving the same money on again acts on the payment this writes. One Monzo has
    since declined cannot move: its money never arrived, and it is already taken off. Nor can
    one from before `MOVABLE_FROM`, which may have been put right by hand.
    """
    league = await get_league_or_404(slug, db)
    entry = (
        await db.execute(
            select(LedgerEntry)
            .where(
                LedgerEntry.id == entry_id,
                LedgerEntry.league_id == league.id,
                LedgerEntry.kind == LedgerKind.payment,
                LedgerEntry.occurred_at >= MOVABLE_FROM,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found")
    if entry.player_id is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=PAYMENT_NOT_ASSIGNED)
    if entry.player_id == body.player_id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=PAYMENT_ALREADY_THEIRS)
    if entry.monzo_transaction_id is not None and await db.scalar(
        select(LedgerEntry.id).where(
            LedgerEntry.monzo_transaction_id == reversal_key(entry.monzo_transaction_id)
        )
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found")
    await _require_member_row(db, league, body.player_id)
    already = await db.scalar(
        select(LedgerEntry.id)
        .where(
            LedgerEntry.league_id == league.id,
            LedgerEntry.kind == LedgerKind.adjustment,
            LedgerEntry.note.contains(moved_marker(entry.id)),
        )
        .limit(1)
    )
    if already is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=PAYMENT_ALREADY_MOVED)
    names = {
        profile.id: public_name(profile.display_name)
        for profile in (
            await db.scalars(
                select(Profile).where(Profile.id.in_([entry.player_id, body.player_id]))
            )
        ).all()
    }
    from_id = entry.player_id
    moved_out = LedgerEntry(
        league_id=league.id,
        player_id=from_id,
        kind=LedgerKind.adjustment,
        amount_pence=-entry.amount_pence,
        note=_move_note(f"Moved to {names[body.player_id]}", entry.id, body.note),
        occurred_at=entry.occurred_at,
        created_by=admin.id,
    )
    moved_in = LedgerEntry(
        league_id=league.id,
        player_id=body.player_id,
        kind=LedgerKind.payment,
        amount_pence=entry.amount_pence,
        note=_move_note(f"Moved from {names[from_id]}", entry.id, body.note),
        occurred_at=entry.occurred_at,
        created_by=admin.id,
    )
    db.add_all([moved_out, moved_in])
    await db.flush()
    db.add(
        _audit_money(
            admin,
            ActionType.balance_adjusted,
            moved_in,
            operation="payment_moved",
            moved_entry_id=str(entry.id),
            from_player_id=str(from_id),
        )
    )
    await db.commit()
    await db.refresh(moved_out)
    await db.refresh(moved_in)
    log.info(
        "payment moved",
        league_id=str(league.id),
        entry_id=str(entry.id),
        from_player=str(from_id),
        to_player=str(body.player_id),
        amount_pence=moved_in.amount_pence,
        by=str(admin.id),
    )
    return MovedPayment(moved_out=_entry_out(moved_out), moved_in=_entry_out(moved_in))


@router.get("/{slug}/money", response_model=LeagueMoneyOut)
@limiter.limit("60/minute", key_func=per_user_key)
async def league_money_read(
    request: Request,
    slug: str,
    league: LeagueMemberDep,
    db: Db,
) -> LeagueMoneyOut:
    """Every member's view of the league's money. Batch 212.

    Owner decision (2026-10-17): in a friends' league every member sees every member's
    status, because the nudge is the point. A league without a fee has no money to show
    and answers ``404``, like a route that does not exist. Site admins read it too, through
    the membership dependency's read-only bypass.
    """
    if league.entry_fee_pence is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No entry fee")
    money = await league_money(db, league)
    names: dict[uuid.UUID, str] = {
        player_id: name
        for player_id, name in (
            await db.execute(
                select(Profile.id, Profile.display_name).where(Profile.id.in_(list(money.balances)))
            )
        ).all()
    }
    members: list[MemberMoneyStatus] = []
    for player_id, balance in money.balances.items():
        state: Literal["owes", "paid_up", "credit"] = (
            "owes" if balance < 0 else "credit" if balance > 0 else "paid_up"
        )
        members.append(
            MemberMoneyStatus(
                player_id=str(player_id),
                display_name=public_name(names[player_id]),
                status=state,
                amount_pence=abs(balance),
            )
        )
    members.sort(
        key=lambda row: (
            _STATUS_ORDER[row.status],
            -row.amount_pence if row.status == "owes" else 0,
            row.display_name.casefold(),
        )
    )
    return LeagueMoneyOut(
        season=money.season,
        label=season_label(money.season),
        entry_fee_pence=league.entry_fee_pence,
        pot_pence=money.pot_pence,
        target_to_date=MoneyTarget(
            rounds=money.rounds_to_date,
            per_person_pence=money.per_person_to_date_pence,
            total_pence=money.total_to_date_pence,
        ),
        target_full_season=FullSeasonTarget(
            rounds=money.rounds_full_season,
            per_person_pence=money.per_person_full_season_pence,
            total_pence=money.total_full_season_pence,
            estimated_through=money.estimated_through,
            is_estimate=money.estimated_through is not None,
        ),
        short_of_target_pence=max(0, money.total_to_date_pence - money.pot_pence),
        members=members,
    )


@router.post("/{slug}/adult-confirmation", response_model=AdultConfirmation)
@limiter.limit("30/hour", key_func=per_user_key)
async def confirm_adult(
    request: Request,
    slug: str,
    player: CurrentUser,
    league: LeagueMemberWriteDep,
    db: Db,
) -> AdultConfirmation:
    """The member confirms, once, that they are 18 or over.

    Unused since Batch 209: ADR 0009's amended fourth rule leaves members' ages to the
    owner, and the link no longer waits for this. Kept, with its column, so nothing is
    migrated away.

    Idempotent: confirming again keeps the first time. The write variant of the
    membership dependency, so only a member — not a site admin looking in — can confirm.
    """
    membership = (
        await db.execute(
            select(LeagueMembership)
            .where(
                LeagueMembership.league_id == league.id,
                LeagueMembership.player_id == player.id,
                LeagueMembership.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one()
    confirmed_at = membership.adult_confirmed_at
    if confirmed_at is None:
        confirmed_at = membership.adult_confirmed_at = _now()
        await db.commit()
        log.info("member confirmed they are an adult", league_id=str(league.id))
    return AdultConfirmation(adult_confirmed_at=confirmed_at)
