"""The owner's void rule for a match nobody played. Batch 294.

Owner rule (decision 3 of the December 2026 review, 24 Dec 2026):

    "A match not played by the Monday 00:00 that ends its football week counts as void,
    and a reserve can come in for it. A late result for a match played in time still
    counts."

Before this, a leg turned void only when the provider said a void word or the owner voided
it by hand. odds-api.io has kept a called-off match "pending" for a day (22 Aug) and an
abandoned tie "pending" until the owner acted (24 Oct), and a Fantasy or Group week holding
such a leg never went final. From 9 Jan a reserve would wait with it.

Two passes, both run after each settlement pass:

* :meth:`DeadlineWorker.void_unplayed` — once a two-game week's Monday 00:00 (London) has
  passed, each leg still pending on a match that was not played becomes void at no points,
  the week's games are recomputed (so a reserve comes in and the week can go final), and
  the site admins are pushed once per match.
* :meth:`DeadlineWorker.check_late_results` — a match voided only because the provider
  still called it "not started" is read again every few hours for a week. A result for a
  match the provider says kicked off before the deadline re-scores exactly the legs the
  deadline voided, as a correction, and the admins are pushed.

"Not played" needs evidence, never a guess from silence:

* the match was moved to kick off at or after the deadline; or
* the provider's latest word, read at least ``FIRST_RESULT_READ`` after kick-off, is a void
  word or a not-started word (``pending``, ``not started``, an empty status...).

Any other word (``live``, ``finished`` without a score, a word nobody has seen) means the
match was played, so the leg stays pending for a result: the admins were already told at
+4 h, and members see "A result is late". With no read yet since kick-off (a late Sunday
match), the pass waits for settlement's next read rather than void a match that may have
just finished.

No migration: the deadline's own record, the legs it voided and the late-result watch are
one ``provider_snapshots`` row per match (``deadline-void:v1:<fixture id>``).
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.models.fixture import Fixture
from src.models.gameweek import Gameweek
from src.models.league import League
from src.models.notification import NotificationSend
from src.models.two_game import (
    FantasyPick,
    GroupPick,
    ProviderSnapshot,
    TwoGame,
    TwoGameRollout,
)
from src.services.odds_provider import EventSettlement, OddsProvider, is_void_status
from src.services.provider_budget import (
    ProviderBudgetRefused,
    naive_utc,
    provider_category,
    utc_now,
)
from src.services.two_game_fixture_state import fixture_state_key
from src.services.two_game_results import recompute_game
from src.services.two_game_settlement import (
    FIRST_RESULT_READ,
    Claim,
    active,
    advance_generation,
    resolution,
    result_key,
    result_lock,
    settlement_locks,
)
from src.services.two_game_storage import LONDON, london_utc

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

#: The status a deadline void records, so a leg voided by the rule reads differently in
#: the logs from one the provider or the owner voided.
UNPLAYED_STATUS = "unplayed_by_deadline"

#: Provider words for a match that has not kicked off. Matched exactly after case-folding,
#: like the void words. Anything else, an unknown word included, counts as played, so an
#: unfamiliar status leaves a leg pending for the owner rather than voiding it.
NOT_STARTED_STATUSES: frozenset[str] = frozenset(
    {
        "",
        "pending",
        "not started",
        "notstarted",
        "not_started",
        "ns",
        "scheduled",
        "tbd",
        "tba",
        "timed",
        "upcoming",
    }
)

#: How often a deadline-voided match is read again for a late result, and for how long.
#: At most 56 reads per match, from settlement's share of the provider's hourly budget.
LATE_RESULT_EVERY = timedelta(hours=3)
LATE_RESULT_FOR = timedelta(days=7)
#: Late-result reads in one pass, so a weekend of call-offs cannot drain an hour's budget.
LATE_RESULTS_PER_PASS = 3

DEADLINE_VOID = "deadline_void"
LATE_RESULT = "late_result"


def deadline_key(fixture_id: uuid.UUID) -> str:
    return f"deadline-void:v1:{fixture_id}"


def week_deadline(week_label: date) -> datetime:
    """The Monday 00:00 (London, as naive UTC) that ends the week named by this Saturday."""
    return london_utc(week_label + timedelta(days=2))


def latest_label_past_deadline(now: datetime) -> date:
    """The last Saturday whose Monday 00:00 is at or before ``now``."""
    return now.replace(tzinfo=UTC).astimezone(LONDON).date() - timedelta(days=2)


def is_not_started(status: str) -> bool:
    return status.strip().casefold() in NOT_STARTED_STATUSES


@dataclass(frozen=True)
class Verdict:
    """Whether a match was played by its deadline, as far as the evidence shows."""

    #: ``"unplayed"``, ``"played"`` or ``"undecided"`` (no read since kick-off yet).
    state: str
    #: Why: ``moved``, ``void_word``, ``not_started``, or the played word.
    reason: str
    #: Whether a later read could still show a result for a match played in time.
    watch: bool = False


def judge(
    fixture: Fixture,
    deadline: datetime,
    observations: list[tuple[datetime, str]],
) -> Verdict:
    """Apply the evidence rule to one match. ``observations`` are (read at, status)."""
    if fixture.kickoff_utc >= deadline:
        return Verdict("unplayed", "moved")
    after_kickoff = [
        (observed, status)
        for observed, status in observations
        if observed >= fixture.kickoff_utc + FIRST_RESULT_READ
    ]
    if not after_kickoff:
        return Verdict("undecided", "no_read_since_kickoff")
    status = max(after_kickoff, key=lambda item: item[0])[1]
    if is_void_status(status):
        return Verdict("unplayed", "void_word")
    if is_not_started(status):
        # The provider may simply not have caught up with a match played on time.
        return Verdict("unplayed", "not_started", watch=True)
    return Verdict("played", status.strip().casefold())


async def observations_for(
    db: AsyncSession, fixture: Fixture, source: str
) -> list[tuple[datetime, str]]:
    """The provider's word on a match: its last result read and its last listing."""
    found: list[tuple[datetime, str]] = []
    state = await db.get(ProviderSnapshot, result_key(fixture.id), populate_existing=True)
    if state is not None and state.payload.get("authority") != "manual":
        settlement = state.payload.get("settlement")
        if isinstance(settlement, dict) and state.payload.get("source") in (None, source):
            found.append((state.observed_at, str(settlement.get("status", ""))))
    listing = await db.get(
        ProviderSnapshot,
        fixture_state_key(source, fixture.provider_event_id),
        populate_existing=True,
    )
    if listing is not None:
        found.append((listing.observed_at, str(listing.payload.get("status", ""))))
    return found


def _label(kickoff_utc: datetime, timezone_name: str) -> str:
    try:
        zone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        zone = ZoneInfo("UTC")
    return kickoff_utc.replace(tzinfo=UTC).astimezone(zone).strftime("%a %H:%M")


async def _claim_send(db: AsyncSession, kind: str, subject: str, now: datetime) -> bool:
    claimed = await db.scalar(
        insert(NotificationSend)
        .values(kind=kind, subject=subject, sent_at=now)
        .on_conflict_do_nothing(constraint="uq_notification_sends_kind_subject")
        .returning(NotificationSend.id)
    )
    return claimed is not None


async def _tell_admins(
    db: AsyncSession,
    *,
    kind: str,
    fixture: Fixture,
    now: datetime,
    title: str,
    body: Callable[[str], str],
) -> None:
    from src.services.notification_triggers import _admin_players
    from src.services.push_notification_service import send_notification

    if not await _claim_send(db, kind, str(fixture.id), now):
        return
    for admin in await _admin_players(db):
        await send_notification(
            db,
            admin.id,
            title,
            body(_label(fixture.kickoff_utc, admin.timezone)),
            data={"type": kind, "url": "/admin/results"},
            tag=f"{kind.replace('_', '-')}-{fixture.id}",
            timezone_name=admin.timezone,
            now_utc=now,
        )


async def _still_void(db: AsyncSession, record: dict[str, Any]) -> bool:
    """Whether any leg this deadline voided is still void, in a league still playing."""
    for model, kind in ((GroupPick, "group"), (FantasyPick, "fantasy")):
        ids = [uuid.UUID(leg["pick_id"]) for leg in record.get("legs", []) if leg["kind"] == kind]
        if not ids:
            continue
        found = await db.scalar(
            select(model.id)
            .join(League, League.id == model.league_id)
            .join(TwoGameRollout, TwoGameRollout.league_id == model.league_id)
            .where(
                model.id.in_(ids),
                model.status == "void",
                League.deleted_at.is_(None),
                TwoGameRollout.enabled.is_(True),
            )
            .limit(1)
        )
        if found is not None:
            return True
    return False


class DeadlineWorker:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        acquire: Callable[[], Awaitable[OddsProvider]],
        *,
        source: str,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.sessions, self.acquire, self.source, self.clock = sessions, acquire, source, clock

    def now(self) -> datetime:
        return naive_utc(self.clock())

    async def _due(
        self, db: AsyncSession, now: datetime, *, fixture_id: uuid.UUID | None = None, lock: bool
    ) -> list[Claim]:
        """Pending two-game legs in locked games whose week's Monday 00:00 has passed."""
        latest = latest_label_past_deadline(now)
        output: list[Claim] = []
        for model, kind in ((GroupPick, "group"), (FantasyPick, "fantasy")):
            stmt = (
                select(model, Gameweek, Fixture)
                .join(Gameweek, Gameweek.id == model.week_id)
                .join(TwoGame, TwoGame.id == model.game_id)
                .join(Fixture, Fixture.id == model.fixture_id)
                .join(League, League.id == model.league_id)
                .join(TwoGameRollout, TwoGameRollout.league_id == model.league_id)
                .where(
                    model.status == "pending",
                    Gameweek.format == "two_game",
                    Gameweek.starts_on <= latest,
                    Gameweek.starts_on >= TwoGameRollout.first_week,
                    TwoGame.locks_at <= now,
                    League.deleted_at.is_(None),
                    TwoGameRollout.enabled.is_(True),
                )
                .order_by(model.id)
            )
            if fixture_id is not None:
                stmt = stmt.where(model.fixture_id == fixture_id)
            if lock:
                stmt = stmt.with_for_update(of=model)
            for pick, parent, fixture in (
                await db.execute(stmt.execution_options(populate_existing=True))
            ).all():
                if week_deadline(parent.starts_on) <= now:
                    output.append(Claim(kind, pick, parent, fixture))
        return output

    async def void_unplayed(self) -> int:
        """Void each pending leg on an unplayed match once its week's deadline is past."""
        now = self.now()
        async with self.sessions() as db:
            if not await active(db):
                return 0
            due = await self._due(db, now, lock=False)
            fixtures = {claim.fixture.id: claim for claim in due}
            fixture_ids = []
            # Judge without a lock first: a played match waiting for its result is seen
            # every minute, and must not take its leagues' locks, which saves share, each time.
            for fixture_id, claim in sorted(fixtures.items(), key=lambda item: str(item[0])):
                deadline = min(
                    week_deadline(row.parent.starts_on)
                    for row in due
                    if row.fixture.id == fixture_id
                )
                observed = await observations_for(db, claim.fixture, self.source)
                if judge(claim.fixture, deadline, observed).state == "unplayed":
                    fixture_ids.append(fixture_id)
        voided = 0
        for fixture_id in fixture_ids:
            try:
                voided += await self._void_fixture(fixture_id)
            except Exception as exc:
                log.warning(
                    "deadline void failed",
                    fixture_id=str(fixture_id),
                    error_type=type(exc).__name__,
                )
        return voided

    async def _void_fixture(self, fixture_id: uuid.UUID) -> int:
        async with self.sessions() as db, db.begin():
            now = self.now()
            picked = await self._due(db, now, fixture_id=fixture_id, lock=False)
            leagues = {claim.pick.league_id for claim in picked}
            if not leagues:
                return 0
            # Settlement's own lock order: league keys, the fixture's result key, a shared
            # lock on the fixture row, then the picks.
            await settlement_locks(db, list(leagues))
            await result_lock(db, fixture_id)
            fixture = await db.scalar(
                select(Fixture).where(Fixture.id == fixture_id).with_for_update(read=True)
            )
            if fixture is None:
                return 0
            picked = await self._due(db, now, fixture_id=fixture_id, lock=True)
            if not picked or not {claim.pick.league_id for claim in picked} <= leagues:
                return 0
            deadline = min(week_deadline(claim.parent.starts_on) for claim in picked)
            verdict = judge(fixture, deadline, await observations_for(db, fixture, self.source))
            if verdict.state != "unplayed":
                return 0
            settlement = EventSettlement(
                provider_event_id=fixture.provider_event_id,
                status=UNPLAYED_STATUS,
                settled=True,
                void=True,
            )
            games: set[uuid.UUID] = set()
            legs: list[dict[str, str]] = []
            for claim in picked:
                verdict_for = resolution(claim, settlement)
                if verdict_for is None:
                    continue
                pick = claim.pick
                assert isinstance(pick, GroupPick | FantasyPick)
                pick.status = verdict_for[0]
                if isinstance(pick, FantasyPick):
                    pick.points_awarded = verdict_for[1]
                games.add(pick.game_id)
                legs.append(dict(kind=claim.kind, pick_id=str(pick.id)))
            if not legs:
                return 0
            await db.flush()
            # Fence any provider read already in flight, as a hand result does.
            await advance_generation(db, fixture_id, now)
            state = await db.get(ProviderSnapshot, result_key(fixture_id))
            generation = int(state.payload.get("generation", 0)) if state else 0
            record: dict[str, Any] = dict(
                source=self.source,
                event_id=fixture.provider_event_id,
                deadline=deadline.isoformat(),
                reason=verdict.reason,
                generation=generation,
                legs=legs,
                state="watching" if verdict.watch else "closed",
                # The provider has only just said "not started": ask again later.
                next_check_at=(now + LATE_RESULT_EVERY).isoformat(),
                until=(deadline + LATE_RESULT_FOR).isoformat(),
                checks=0,
            )
            await db.execute(
                insert(ProviderSnapshot)
                .values(
                    key=deadline_key(fixture_id),
                    fixture_id=fixture_id,
                    payload=record,
                    observed_at=now,
                    expires_at=datetime.max,
                )
                .on_conflict_do_update(
                    index_elements=[ProviderSnapshot.key],
                    set_=dict(payload=record, observed_at=now),
                )
            )
            for game_id in sorted(games):
                await recompute_game(db, game_id, now)
            await _tell_admins(
                db,
                kind=DEADLINE_VOID,
                fixture=fixture,
                now=now,
                title="A match was made void",
                body=lambda kicked: (
                    f"{fixture.home} v {fixture.away} ({kicked}) was not played by Monday "
                    "00:00, so its picks are void and a reserve can come in. If it was "
                    "played on time, a late result will still count."
                ),
            )
            log.info(
                "deadline void",
                fixture_id=str(fixture_id),
                reason=verdict.reason,
                legs=len(legs),
                watching=verdict.watch,
            )
            return len(legs)

    async def check_late_results(self) -> int:
        """Read deadline-voided matches again; a result played in time re-scores them."""
        now = self.now()
        async with self.sessions() as db:
            if not await active(db):
                return 0
            rows = list(
                await db.scalars(
                    select(ProviderSnapshot)
                    .where(
                        ProviderSnapshot.key.startswith("deadline-void:v1:"),
                        ProviderSnapshot.payload["state"].astext == "watching",
                    )
                    .order_by(ProviderSnapshot.key)
                )
            )
            due = sorted(
                (
                    (row.fixture_id, dict(row.payload))
                    for row in rows
                    if row.fixture_id is not None
                    and datetime.fromisoformat(row.payload["next_check_at"]) <= now
                ),
                key=lambda item: (item[1]["next_check_at"], str(item[0])),
            )
            closing: list[tuple[uuid.UUID, str]] = []
            reading: list[tuple[uuid.UUID, dict[str, Any]]] = []
            for fixture_id, record in due:
                if datetime.fromisoformat(record["until"]) <= now:
                    closing.append((fixture_id, "expired"))
                elif record.get("source") != self.source:
                    closing.append((fixture_id, "source_changed"))
                elif not await _still_void(db, record):
                    # Every leg it voided has been re-scored, or its league has gone.
                    closing.append((fixture_id, "nothing_to_correct"))
                else:
                    reading.append((fixture_id, record))
        for fixture_id, state in closing:
            await self._close(fixture_id, state)
        corrected = 0
        for fixture_id, record in reading[:LATE_RESULTS_PER_PASS]:
            try:
                with provider_category("settlement"):
                    provider = await self.acquire()
                    results = await provider.settle([record["event_id"]])
            except ProviderBudgetRefused as exc:
                await self._reschedule(fixture_id, naive_utc(exc.retry_at), read=False)
                break
            except Exception as exc:
                log.warning(
                    "late result read failed",
                    fixture_id=str(fixture_id),
                    error_type=type(exc).__name__,
                )
                await self._reschedule(fixture_id, self.now() + LATE_RESULT_EVERY, read=False)
                continue
            settlement = next(
                (row for row in results if row.provider_event_id == record["event_id"]), None
            )
            if settlement is None or not settlement.settled:
                if settlement is not None and settlement.held:
                    await self._tell_held(fixture_id)
                await self._reschedule(fixture_id, self.now() + LATE_RESULT_EVERY, read=True)
                continue
            if settlement.void:
                await self._close(fixture_id, "confirmed_void")
                continue
            corrected += await self._correct(fixture_id, settlement)
        return corrected

    async def _tell_held(self, fixture_id: uuid.UUID) -> None:
        """Batch 295: a match played in time, but with no score after 90 minutes to correct
        its legs on. They stay void until an admin enters that score; the admins hear once."""
        from src.services.result_holds import tell_admins_held

        async with self.sessions() as db, db.begin():
            fixture = await db.get(Fixture, fixture_id)
            if fixture is not None:
                await tell_admins_held(db, fixture, self.now())

    async def _reschedule(self, fixture_id: uuid.UUID, at: datetime, *, read: bool) -> None:
        async with self.sessions() as db, db.begin():
            row = await db.get(ProviderSnapshot, deadline_key(fixture_id), with_for_update=True)
            if row is None or row.payload.get("state") != "watching":
                return
            payload = dict(row.payload)
            payload["next_check_at"] = at.isoformat()
            payload["checks"] = int(payload.get("checks", 0)) + int(read)
            row.payload = payload

    async def _close(self, fixture_id: uuid.UUID, state: str) -> None:
        async with self.sessions() as db, db.begin():
            row = await db.get(ProviderSnapshot, deadline_key(fixture_id), with_for_update=True)
            if row is None or row.payload.get("state") != "watching":
                return
            row.payload = {**row.payload, "state": state, "closed_at": self.now().isoformat()}
        log.info("late result watch closed", fixture_id=str(fixture_id), state=state)

    async def _correct(self, fixture_id: uuid.UUID, settlement: EventSettlement) -> int:
        """Re-score the legs the deadline voided, from a result for a match played in time."""
        async with self.sessions() as db, db.begin():
            now = self.now()
            row = await db.get(ProviderSnapshot, deadline_key(fixture_id))
            if row is None or row.payload.get("state") != "watching":
                return 0
            record = dict(row.payload)
            legs = list(record.get("legs", []))
            ids = {
                kind: [uuid.UUID(leg["pick_id"]) for leg in legs if leg["kind"] == kind]
                for kind in ("group", "fantasy")
            }
            leagues: set[uuid.UUID] = set()
            for model, kind in ((GroupPick, "group"), (FantasyPick, "fantasy")):
                if ids[kind]:
                    leagues |= set(
                        await db.scalars(select(model.league_id).where(model.id.in_(ids[kind])))
                    )
            await settlement_locks(db, list(leagues))
            await result_lock(db, fixture_id)
            row = await db.get(
                ProviderSnapshot,
                deadline_key(fixture_id),
                with_for_update=True,
                populate_existing=True,
            )
            if row is None or row.payload.get("state") != "watching":
                return 0
            fixture = await db.scalar(
                select(Fixture).where(Fixture.id == fixture_id).with_for_update(read=True)
            )
            if fixture is None:
                return 0
            state = await db.get(ProviderSnapshot, result_key(fixture_id), populate_existing=True)
            generation = int(state.payload.get("generation", 0)) if state else 0

            def close(outcome: str) -> None:
                assert row is not None
                row.payload = {**row.payload, "state": outcome, "closed_at": now.isoformat()}

            if generation != int(record.get("generation", 0)):
                # The owner has entered a result or a correction since: theirs stands.
                close("superseded")
                return 0
            deadline = datetime.fromisoformat(record["deadline"])
            kickoff = settlement.kickoff_utc or fixture.kickoff_utc
            if naive_utc(kickoff) >= deadline:
                close("played_late")
                return 0
            changed = 0
            games: set[uuid.UUID] = set()
            for model, kind in ((GroupPick, "group"), (FantasyPick, "fantasy")):
                if not ids[kind]:
                    continue
                rows = (
                    await db.execute(
                        select(model, Gameweek)
                        .join(Gameweek, Gameweek.id == model.week_id)
                        .where(model.id.in_(ids[kind]), model.status == "void")
                        .order_by(model.id)
                        .with_for_update(of=model)
                        .execution_options(populate_existing=True)
                    )
                ).all()
                for pick, parent in rows:
                    verdict = resolution(Claim(kind, pick, parent, fixture), settlement)
                    if verdict is None:
                        continue
                    pick.status = verdict[0]
                    if isinstance(pick, FantasyPick):
                        pick.points_awarded = verdict[1]
                    games.add(pick.game_id)
                    changed += 1
            values = dict(state.payload) if state else {}
            values.update(
                generation=generation,
                provider_generation=generation,
                authority="provider",
                source=self.source,
                settlement=settlement.model_dump(mode="json"),
            )
            if state is None:
                db.add(
                    ProviderSnapshot(
                        key=result_key(fixture_id),
                        fixture_id=fixture_id,
                        payload=values,
                        observed_at=now,
                        expires_at=datetime.max,
                    )
                )
            else:
                state.payload, state.observed_at = values, now
            close("corrected")
            await db.flush()
            for game_id in sorted(games):
                await recompute_game(db, game_id, now)
            if changed:
                await _tell_admins(
                    db,
                    kind=LATE_RESULT,
                    fixture=fixture,
                    now=now,
                    title="A late result came in",
                    body=lambda kicked: (
                        f"{fixture.home} v {fixture.away} ({kicked}) was played on time, so "
                        "its result now counts and the picks voided at Monday 00:00 have "
                        "been re-scored."
                    ),
                )
            log.info("late result corrected", fixture_id=str(fixture_id), legs=changed)
            return changed
