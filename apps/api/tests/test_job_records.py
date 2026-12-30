"""Batch 296: job records, the scheduler heartbeat, and the alarms that read them."""

from __future__ import annotations

import io
import logging
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
import structlog
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.database import AsyncSessionLocal
from src.job_context import capture_error_class, current_run, note, start_run
from src.logging_config import configure_logging
from src.main import app
from src.models.job_run import JobRun
from src.models.league import League
from src.models.league_membership import LeagueMembership
from src.models.notification import MemberNotification
from src.models.profile import Profile, UserRole
from src.routers.notifications import _visible_inbox_filters
from src.run_scheduled import JOBS, RECORDED_AS
from src.scheduler import create_scheduler
from src.services import job_records
from src.services.discovery_health import DiscoveryHealth
from src.services.football_provider import CompetitionKey
from src.services.notification_triggers import (
    notify_backup_failed,
    notify_discovery_silence,
    notify_tables_overdue,
)

LONDON = ZoneInfo("Europe/London")


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _job(label: str) -> str:
    return f"t296-{label}-{uuid.uuid4().hex[:8]}"


@pytest_asyncio.fixture
async def db(db_conn) -> AsyncIterator[AsyncSession]:
    async with AsyncSession(
        bind=db_conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
    ) as session:
        yield session


@pytest_asyncio.fixture
async def committed_jobs(db_engine) -> AsyncIterator[list[str]]:
    """Job ids a test commits rows for through the app's own sessions; deleted after."""
    jobs: list[str] = []
    try:
        yield jobs
    finally:
        if jobs:
            async with AsyncSessionLocal() as session:
                await session.execute(delete(JobRun).where(JobRun.job.in_(jobs)))
                await session.commit()


async def _runs(job: str) -> list[JobRun]:
    async with AsyncSessionLocal() as session:
        return list(
            await session.scalars(
                select(JobRun).where(JobRun.job == job).order_by(JobRun.started_at_utc)
            )
        )


async def _admin(db: AsyncSession) -> Profile:
    admin = Profile(
        display_name=f"t296-admin-{uuid.uuid4().hex[:8]}", pin_hash=None, role=UserRole.admin
    )
    db.add(admin)
    await db.flush()
    return admin


async def _inbox(db: AsyncSession, user_id: uuid.UUID) -> list[MemberNotification]:
    await db.flush()
    return list(
        await db.scalars(
            select(MemberNotification)
            .where(MemberNotification.user_id == user_id)
            .order_by(MemberNotification.created_at)
        )
    )


def _run_row(job: str, started: datetime, result: str = "ok") -> JobRun:
    return JobRun(
        job=job,
        started_at_utc=started,
        finished_at_utc=None if result == "running" else started + timedelta(seconds=1),
        result=result,
    )


@contextmanager
def _configured() -> Iterator[io.StringIO]:
    """``configure_logging`` for the duration, as production runs it; restored after."""
    root = logging.getLogger()
    original_handlers = root.handlers
    original_level = root.level
    original_httpx_level = logging.getLogger("httpx").level
    try:
        configure_logging("INFO", ())
        stream = io.StringIO()
        root.handlers[0].setStream(stream)
        yield stream
    finally:
        root.handlers = original_handlers
        root.setLevel(original_level)
        logging.getLogger("httpx").setLevel(original_httpx_level)


# ── The record ───────────────────────────────────────────────────────────────


async def test_a_run_that_works_is_recorded_ok_with_its_counts(committed_jobs) -> None:
    job = _job("ok")
    committed_jobs.append(job)

    async def work() -> bool:
        note(obligations=3)
        return True

    assert await job_records.recorded(job, work)() is True
    [row] = await _runs(job)
    assert row.result == "ok"
    assert row.finished_at_utc is not None and row.finished_at_utc >= row.started_at_utc
    assert row.error_class is None
    assert row.detail == {"obligations": 3}


async def test_a_failed_pass_is_recorded_failed_with_the_class_it_logged(committed_jobs) -> None:
    """Every job swallows its own errors: the logged class is the only way to the row."""
    job = _job("failed")
    committed_jobs.append(job)

    async def work() -> bool:
        log = structlog.get_logger(f"t296.{uuid.uuid4().hex}")
        try:
            raise TimeoutError("provider took too long")
        except TimeoutError:
            log.exception("sweep failed")
        return False

    with _configured():
        assert await job_records.recorded(job, work)() is False
    [row] = await _runs(job)
    assert row.result == "failed"
    assert row.error_class == "TimeoutError"
    assert row.finished_at_utc is not None


async def test_a_job_that_raises_is_recorded_failed_and_still_raises(committed_jobs) -> None:
    job = _job("raises")
    committed_jobs.append(job)

    async def work() -> bool:
        raise KeyError("missing")

    with pytest.raises(KeyError):
        await job_records.recorded(job, work)()
    [row] = await _runs(job)
    assert row.result == "failed"
    assert row.error_class == "KeyError"


async def test_a_record_that_cannot_be_written_never_stops_the_job() -> None:
    ran: list[bool] = []

    async def work() -> bool:
        ran.append(True)
        return True

    def broken() -> Any:
        raise ConnectionError("database unreachable")

    with patch("src.services.job_records.AsyncSessionLocal", side_effect=broken):
        assert await job_records.recorded(_job("unwritable"), work)() is True
    assert ran == [True]


def test_the_error_class_processor_reads_each_exc_info_shape() -> None:
    notes, token = start_run("t296-processor")
    try:
        capture_error_class(None, "error", {"event": "x", "exc_info": ValueError("v")})
        assert notes.error_class == "ValueError"
        capture_error_class(None, "error", {"event": "x", "exc_info": (None, OSError(), None)})
        assert notes.error_class == "OSError"
        try:
            raise LookupError("l")
        except LookupError:
            capture_error_class(None, "error", {"event": "x", "exc_info": True})
        assert notes.error_class == "LookupError"
        before = notes.error_class
        capture_error_class(None, "info", {"event": "no error here"})
        assert notes.error_class == before
    finally:
        from src.job_context import end_run

        end_run(token)
    assert current_run() is None
    # Outside a run it changes nothing and raises nothing.
    event = {"event": "x", "exc_info": ValueError("v")}
    assert capture_error_class(None, "error", event) is event


def test_every_registered_job_is_wrapped_and_has_a_cadence(monkeypatch) -> None:
    from src.config import settings

    monkeypatch.setattr(settings, "two_games_enabled", True)
    scheduler = create_scheduler()
    try:
        jobs = scheduler.get_jobs()
        assert jobs
        for job in jobs:
            assert getattr(job.func, "__wrapped__", None) is not None, job.id
        assert set(job_records.schedule()) == {job.id for job in jobs}
        assert job_records.schedule()["two_game_settlement"] == timedelta(minutes=1)
        assert job_records.schedule()["connection_warmup"] == timedelta(minutes=10)
    finally:
        if scheduler.running:
            scheduler.shutdown(wait=False)


def test_expected_every_reads_intervals_and_cron_gaps() -> None:
    start = datetime(2026, 12, 21, 12, tzinfo=UTC)
    assert job_records.expected_every(IntervalTrigger(minutes=1), start) == timedelta(minutes=1)
    weekly = CronTrigger(day_of_week="mon", hour=4, minute=0, timezone=LONDON)
    assert job_records.expected_every(weekly, start) == timedelta(days=7)
    # A weekly job whose next two firings are more than eight days apart from the start.
    sundays = CronTrigger(day_of_week="sun", hour=4, minute=5, timezone=LONDON)
    friday = datetime(2026, 12, 25, 5, 21, tzinfo=UTC)
    assert job_records.expected_every(sundays, friday) == timedelta(days=7)
    evenings = CronTrigger(hour="18,20,22", minute=5, timezone=LONDON)
    assert job_records.expected_every(evenings, start) == timedelta(hours=20)
    assert job_records.expected_every(object(), start) is None


def test_manual_runs_are_recorded_under_the_scheduler_ids() -> None:
    scheduler = create_scheduler()
    try:
        scheduled = {job.id for job in scheduler.get_jobs()} | {"offsite_backup"}
    finally:
        if scheduler.running:
            scheduler.shutdown(wait=False)
    assert set(RECORDED_AS) <= set(JOBS)
    assert set(RECORDED_AS.values()) <= scheduled
    assert "backup" not in RECORDED_AS and "football-backfill" not in RECORDED_AS


async def test_a_manual_run_writes_a_row_under_its_scheduler_id(committed_jobs) -> None:
    from src import run_scheduled

    job = _job("manual")
    committed_jobs.append(job)
    work = AsyncMock(return_value=True)
    with (
        patch.dict(run_scheduled.JOBS, {"t296-manual": work}),
        patch.dict(run_scheduled.RECORDED_AS, {"t296-manual": job}),
    ):
        assert await run_scheduled._run("t296-manual") is True
    [row] = await _runs(job)
    assert row.result == "ok"


# ── The heartbeat and silent jobs ────────────────────────────────────────────


async def test_a_job_silent_for_twice_its_interval_alarms_once_with_an_inbox_copy(
    db, monkeypatch
) -> None:
    now = _now()
    job = _job("silent")
    monkeypatch.setattr(job_records, "_schedule", {job: timedelta(minutes=15)})
    monkeypatch.setattr(job_records, "_since", now - timedelta(days=1))
    db.add(_run_row(job, now - timedelta(minutes=29)))
    await db.flush()
    admin = await _admin(db)

    with patch("src.services.notification_triggers._admin_players", return_value=[admin]):
        state = await job_records.scheduler_state(db, now)
        assert state.overdue == ()
        later = now + timedelta(minutes=2)
        state = await job_records.scheduler_state(db, later)
        assert [silence.job for silence in state.overdue] == [job]
        assert await job_records.alarm_silent_jobs(db, state, later) == 1
        assert await job_records.alarm_silent_jobs(db, state, later + timedelta(minutes=10)) == 0

    [copy] = await _inbox(db, admin.id)
    assert copy.kind == "job_overdue"
    assert copy.league_id is None
    assert copy.url == "/admin"
    assert copy.title == "A scheduled job has stopped"
    assert "has not run for 31 minutes" in copy.body
    assert "It should run every 15 minutes." in copy.body


async def test_a_one_minute_job_is_not_called_silent_before_twenty_minutes(db, monkeypatch) -> None:
    now = _now()
    job = _job("minute")
    monkeypatch.setattr(job_records, "_schedule", {job: timedelta(minutes=1)})
    monkeypatch.setattr(job_records, "_since", now - timedelta(days=1))
    db.add(_run_row(job, now - timedelta(minutes=19)))
    await db.flush()
    assert (await job_records.scheduler_state(db, now)).overdue == ()
    later = now + timedelta(minutes=2)
    assert [s.job for s in (await job_records.scheduler_state(db, later)).overdue] == [job]


async def test_a_job_that_never_ran_is_measured_from_the_scheduler_start(db, monkeypatch) -> None:
    now = _now()
    job = _job("never")
    monkeypatch.setattr(job_records, "_schedule", {job: timedelta(hours=1)})
    monkeypatch.setattr(job_records, "_since", now - timedelta(minutes=110))
    assert (await job_records.scheduler_state(db, now)).overdue == ()
    later = now + timedelta(minutes=11)
    [silence] = (await job_records.scheduler_state(db, later)).overdue
    assert silence.since == now - timedelta(minutes=110)


async def test_the_backup_alarms_after_eight_days_without_a_good_run(db, monkeypatch) -> None:
    # Far ahead of any row another test may have left, so this run is the newest.
    good = _now() + timedelta(days=60)
    monkeypatch.setattr(job_records, "_schedule", {"offsite_backup": timedelta(days=7)})
    monkeypatch.setattr(job_records, "_since", good - timedelta(days=30))
    db.add(_run_row("offsite_backup", good))
    db.add(_run_row("offsite_backup", good + timedelta(days=7), result="failed"))
    await db.flush()
    admin = await _admin(db)

    seven = await job_records.scheduler_state(db, good + timedelta(days=7, hours=1))
    assert seven.backup_since is None
    assert seven.overdue_jobs == []

    eight = good + timedelta(days=8, minutes=1)
    state = await job_records.scheduler_state(db, eight)
    assert state.backup_since == good
    assert state.overdue_jobs == ["offsite_backup"]
    with patch("src.services.notification_triggers._admin_players", return_value=[admin]):
        assert await job_records.alarm_backup(db, state, eight) is True
        assert await job_records.alarm_backup(db, state, eight + timedelta(hours=1)) is False
    [copy] = await _inbox(db, admin.id)
    assert copy.kind == "backup_overdue"
    assert copy.league_id is None
    assert copy.title == "No backup for over a week"
    assert copy.body.startswith("No off-site backup has worked for 8 days")


# ── Weekly dues ──────────────────────────────────────────────────────────────


async def test_missing_weekly_dues_alarm_from_monday_0030_and_not_once_written(
    db, monkeypatch
) -> None:
    from src.config import settings
    from src.models.two_game import TwoGameRollout
    from src.services.two_game_storage import london_utc
    from src.services.weekly_fees import materialize_dues, track_join

    monkeypatch.setattr(settings, "two_games_enabled", True)
    label = datetime(2026, 11, 28).date()  # the week Mon 23 - Sun 29 Nov
    player = Profile(display_name=f"t296-dues-{uuid.uuid4().hex[:8]}", pin_hash="x")
    db.add(player)
    await db.flush()
    league = League(
        slug=f"t296-dues-{uuid.uuid4().hex[:8]}",
        name="Synthetic dues",
        created_by=player.id,
        entry_fee_pence=None,
        monzo_link_id=f"unipaylink_{uuid.uuid4().hex}",
        payment_link_url="https://synthetic.invalid/pay",
    )
    db.add(league)
    await db.flush()
    member = LeagueMembership(
        league_id=league.id, player_id=player.id, joined_at=london_utc(label - timedelta(days=14))
    )
    db.add(member)
    db.add(
        TwoGameRollout(
            league_id=league.id,
            first_week=label - timedelta(days=7),
            enabled=True,
            effective_opening=london_utc(label - timedelta(days=14), 12),
        )
    )
    await db.flush()
    await track_join(db, member)
    await db.flush()
    admin = await _admin(db)
    monday = london_utc(label - timedelta(days=5))

    _, early = await job_records.leagues_missing_dues(db, monday + timedelta(minutes=29))
    assert league.id not in {row.id for row in early}
    _, late = await job_records.leagues_missing_dues(db, monday + timedelta(minutes=30))
    assert league.id in {row.id for row in late}

    with patch("src.services.notification_triggers._admin_players", return_value=[admin]):
        assert await job_records.alarm_missing_dues(db, monday + timedelta(minutes=30)) >= 1
        assert await job_records.alarm_missing_dues(db, monday + timedelta(minutes=40)) == 0
    copies = [c for c in await _inbox(db, admin.id) if league.name in c.body]
    assert len(copies) == 1
    assert copies[0].kind == "dues_missing"
    assert copies[0].league_id is None
    assert copies[0].body == "Synthetic dues: no dues for the week of 28 Nov by Monday 00:30."

    await materialize_dues(db, league.id, player.id, monday + timedelta(minutes=31))
    await db.flush()
    _, after = await job_records.leagues_missing_dues(db, monday + timedelta(minutes=32))
    assert league.id not in {row.id for row in after}


async def test_no_dues_alarm_while_the_two_games_are_off(db, monkeypatch) -> None:
    from src.config import settings

    monkeypatch.setattr(settings, "two_games_enabled", False)
    _, leagues = await job_records.leagues_missing_dues(db, datetime(2026, 11, 23, 9))
    assert leagues == []


# ── The health route ─────────────────────────────────────────────────────────


@pytest_asyncio.fixture
async def client(db_engine) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_the_scheduler_route_is_ok_while_jobs_run(
    client, committed_jobs, monkeypatch
) -> None:
    now = _now()
    job = _job("route-fresh")
    committed_jobs.append(job)
    async with AsyncSessionLocal() as session:
        session.add(_run_row(job, now - timedelta(minutes=1)))
        await session.commit()
    monkeypatch.setattr(job_records, "_schedule", {job: timedelta(minutes=10)})
    monkeypatch.setattr(job_records, "_utc_now", lambda: now)

    response = await client.get("/api/v1/health/scheduler")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["overdue"] == []
    assert body["newest_run_age_seconds"] <= 60


async def test_the_scheduler_route_reports_a_stale_scheduler(
    client, committed_jobs, monkeypatch
) -> None:
    job = _job("route-stale")
    committed_jobs.append(job)
    async with AsyncSessionLocal() as session:
        session.add(_run_row(job, _now()))
        await session.commit()
    # A day past anything in the table: nothing has started for twenty minutes.
    later = _now() + timedelta(days=1)
    monkeypatch.setattr(job_records, "_schedule", {})
    monkeypatch.setattr(job_records, "_since", later - timedelta(hours=2))
    monkeypatch.setattr(job_records, "_utc_now", lambda: later)

    response = await client.get("/api/v1/health/scheduler")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "stale"
    assert body["newest_run_age_seconds"] >= 24 * 60 * 60 - 120


async def test_the_scheduler_route_reports_an_overdue_job(
    client, committed_jobs, monkeypatch
) -> None:
    now = _now()
    fresh, quiet = _job("route-alive"), _job("route-quiet")
    committed_jobs.extend([fresh, quiet])
    async with AsyncSessionLocal() as session:
        session.add(_run_row(fresh, now - timedelta(minutes=1)))
        session.add(_run_row(quiet, now - timedelta(hours=3)))
        await session.commit()
    monkeypatch.setattr(
        job_records, "_schedule", {fresh: timedelta(minutes=1), quiet: timedelta(hours=1)}
    )
    monkeypatch.setattr(job_records, "_utc_now", lambda: now)

    response = await client.get("/api/v1/health/scheduler")
    assert response.status_code == 503
    assert response.json()["status"] == "stale"
    assert response.json()["overdue"] == [quiet]


# ── Retention ────────────────────────────────────────────────────────────────


async def test_prune_keeps_each_jobs_newest_row_and_newest_good_row(db) -> None:
    now = _now() + timedelta(days=90)
    job = _job("prune")
    oldest_ok = _run_row(job, now - timedelta(days=12))
    newest_ok = _run_row(job, now - timedelta(days=10))
    newest = _run_row(job, now - timedelta(days=9), result="failed")
    db.add_all([oldest_ok, newest_ok, newest])
    await db.flush()

    await job_records.prune(db, now)
    kept = set(await db.scalars(select(JobRun.id).where(JobRun.job == job)))
    assert kept == {newest_ok.id, newest.id}


# ── Inbox copies of the existing alarms ──────────────────────────────────────


async def test_the_backup_discovery_and_table_alarms_leave_inbox_copies(db) -> None:
    admin = await _admin(db)
    health = DiscoveryHealth(
        newest_round_created_at=None,
        hours_since_newest_round=None,
        stale_after_hours=36.0,
        leagues_without_open_round=(),
    )
    overdue = [CompetitionKey(slug="t296-league", name="Synthetic League")]
    with patch("src.services.notification_triggers._admin_players", return_value=[admin]):
        assert await notify_backup_failed(db, "bucket unreachable") is True
        assert await notify_discovery_silence(db, health) is True
        await notify_tables_overdue(db, overdue, after=timedelta(days=3))

    copies = {copy.kind: copy for copy in await _inbox(db, admin.id)}
    assert set(copies) == {"backup_failed", "discovery_silence", "tables_overdue"}
    assert all(copy.league_id is None and copy.url == "/admin" for copy in copies.values())
    assert copies["backup_failed"].title == "The weekly backup failed"
    assert copies["discovery_silence"].title == "The Coupon has stopped building rounds"
    assert copies["tables_overdue"].title == "League tables not updating"


async def test_a_league_event_still_needs_its_league_for_an_inbox_copy(db) -> None:
    from src.services.push_notification_service import send_notification

    admin = await _admin(db)
    await send_notification(
        db, admin.id, "Picks open", "x", data={"type": "picks_open", "url": "/leagues/x"}
    )
    assert await _inbox(db, admin.id) == []


async def test_a_muted_league_never_hides_a_site_wide_alarm(db) -> None:
    admin = await _admin(db)
    league = League(slug=f"t296-mute-{uuid.uuid4().hex[:8]}", name="Muted", created_by=admin.id)
    db.add(league)
    await db.flush()
    db.add(LeagueMembership(league_id=league.id, player_id=admin.id, notification_muted=True))
    now = _now()
    db.add_all(
        [
            MemberNotification(
                user_id=admin.id,
                league_id=league.id,
                kind="picks_open",
                title="t",
                body="b",
                url="/leagues/x",
                created_at=now,
            ),
            MemberNotification(
                user_id=admin.id,
                league_id=None,
                kind="job_overdue",
                title="t",
                body="b",
                url="/admin",
                created_at=now,
            ),
        ]
    )
    await db.flush()
    filters = await _visible_inbox_filters(db, admin.id, now - timedelta(days=1))
    visible = list(await db.scalars(select(MemberNotification.kind).where(*filters)))
    assert visible == ["job_overdue"]
