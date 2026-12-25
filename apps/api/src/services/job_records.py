"""Job records, the scheduler's heartbeat, and the alarms that read them. Batch 296.

**The record.** :func:`recorded` wraps every scheduled job. It writes a ``job_runs`` row
when the run starts and finishes it with the result: ``ok`` when the job's own success flag
says so, ``failed`` when the flag is false or the job raises. Every job here logs and
swallows its own errors, so the class of a swallowed error reaches the row through the
structlog processor in :mod:`src.job_context`. A failure to write the record is logged and
never stops the job: the record watches the work, it is not part of it.

**The heartbeat.** :func:`scheduler_state` reads the newest run of any job. The scheduler
runs something every ten minutes at the least (``connection_warmup``), so nothing for
:data:`STALE_AFTER` means the scheduler has stopped, whatever the web process says.
``/api/v1/health/scheduler`` answers 503 then, for the owner's uptime monitor.

**The alarms**, checked by :func:`watch` from the ten-minute warmup, each claimed once in
``notification_sends`` and pushed to the site admins with an inbox copy:

- a job silent for twice its interval (never less than :data:`MIN_SILENCE`);
- no off-site backup that worked for :data:`BACKUP_SILENCE` (8 days; it runs weekly);
- an enabled league with members and no weekly dues by Monday 00:30 London.
"""

from __future__ import annotations

import functools
import uuid
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.database import AsyncSessionLocal
from src.job_context import end_run, start_run
from src.models.job_run import JobRun
from src.models.notification import NotificationSend

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)

#: No run of any job for this long means the scheduler has stopped. The warmup alone
#: runs every ten minutes, so this is two of its intervals.
STALE_AFTER = timedelta(minutes=20)
#: The shortest silence that counts as a job gone quiet, so a one-minute job is not
#: called silent by a two-minute pause across a redeploy.
MIN_SILENCE = timedelta(minutes=20)
#: The off-site backup runs weekly; a day's grace on top.
BACKUP_SILENCE = timedelta(days=8)
BACKUP_JOB = "offsite_backup"
#: Monday 00:00 London starts a billing week; the minute catch-up writes its dues at once,
#: so half an hour without any is a fault, not a lag.
DUES_GRACE = timedelta(minutes=30)
#: How long a run's row is kept. Each job's newest row and newest successful row are
#: always kept, whatever their age, because the alarms read them.
RETENTION = timedelta(days=7)

JOB_OVERDUE = "job_overdue"
BACKUP_OVERDUE = "backup_overdue"
DUES_MISSING = "dues_missing"

#: Job id -> how often it is expected to run, set when the scheduler is built.
_schedule: dict[str, timedelta] = {}
#: When this process built its scheduler: the reference for a job that has never run.
_since: datetime | None = None


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


# ── The record ───────────────────────────────────────────────────────────────


async def _open_run(job: str, started: datetime) -> Any:
    try:
        async with AsyncSessionLocal() as session:
            row = JobRun(job=job, started_at_utc=started, result="running")
            session.add(row)
            await session.commit()
            return row.id
    except Exception:
        log.warning("job record could not be opened", job=job, exc_info=False)
        return None


async def _close_run(
    run_id: Any, job: str, *, ok: bool, error_class: str | None, detail: dict[str, Any]
) -> None:
    if run_id is None:
        return
    try:
        async with AsyncSessionLocal() as session:
            row = await session.get(JobRun, run_id)
            if row is None:
                return
            row.finished_at_utc = _utc_now()
            row.result = "ok" if ok else "failed"
            row.error_class = error_class
            row.detail = detail or None
            await session.commit()
    except Exception:
        log.warning("job record could not be closed", job=job, exc_info=False)


def recorded(job: str, fn: Callable[[], Awaitable[Any]]) -> Callable[[], Awaitable[bool]]:
    """``fn``, writing one ``job_runs`` row per run. Returns the job's success flag."""

    @functools.wraps(fn)
    async def run() -> bool:
        notes, token = start_run(job)
        try:
            with structlog.contextvars.bound_contextvars(scheduled_job=job):
                run_id = await _open_run(job, _utc_now())
                try:
                    result = await fn()
                except BaseException as exc:
                    await _close_run(
                        run_id,
                        job,
                        ok=False,
                        error_class=type(exc).__name__,
                        detail=notes.detail,
                    )
                    raise
                ok = bool(result)
                await _close_run(
                    run_id, job, ok=ok, error_class=notes.error_class, detail=notes.detail
                )
                if ok:
                    log.debug("scheduled job ok", job=job)
                else:
                    log.warning("scheduled job failed", job=job, error_class=notes.error_class)
                return ok
        finally:
            end_run(token)

    return run


def expected_every(trigger: Any, now: datetime | None = None) -> timedelta | None:
    """How often a trigger fires: an interval's own length, or a cron's longest gap.

    A cron's gap is measured over the next fifteen days, so a weekly job's is seven days
    (an hour more or less across a clock change) and a daily job's about a day.
    """
    interval = getattr(trigger, "interval", None)
    if isinstance(interval, timedelta):
        return interval
    if not hasattr(trigger, "get_next_fire_time"):
        return None
    start = now or datetime.now(UTC)
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    # Fifteen days, so a weekly job always fires at least twice inside the window.
    end = start + timedelta(days=15)
    fires: list[datetime] = []
    moment = trigger.get_next_fire_time(None, start)
    while moment is not None and moment <= end and len(fires) < 20_000:
        fires.append(moment)
        moment = trigger.get_next_fire_time(moment, moment + timedelta(microseconds=1))
    if len(fires) < 2:
        return None
    return max(later - earlier for earlier, later in zip(fires, fires[1:], strict=False))


def register(jobs: Iterable[Any], now: datetime | None = None) -> None:
    """Wrap each scheduled job in :func:`recorded` and learn how often each runs."""
    global _since
    moment = now or datetime.now(UTC)
    _schedule.clear()
    for job in jobs:
        every = expected_every(job.trigger, moment)
        if every is not None:
            _schedule[job.id] = every
        job.modify(func=recorded(job.id, job.func))
    _since = moment.replace(tzinfo=None) if moment.tzinfo else moment


def schedule() -> dict[str, timedelta]:
    return dict(_schedule)


# ── The heartbeat ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class JobSilence:
    job: str
    since: datetime
    every: timedelta


@dataclass(frozen=True)
class SchedulerState:
    newest_start: datetime | None
    stale: bool
    overdue: tuple[JobSilence, ...]
    backup_since: datetime | None

    @property
    def overdue_jobs(self) -> list[str]:
        names = [silence.job for silence in self.overdue]
        if self.backup_since is not None:
            names.append(BACKUP_JOB)
        return sorted(names)


_LATEST = text(
    """
    SELECT j.job,
        (SELECT r.started_at_utc FROM job_runs r WHERE r.job = j.job
            ORDER BY r.started_at_utc DESC LIMIT 1) AS last_start,
        (SELECT r.started_at_utc FROM job_runs r WHERE r.job = j.job AND r.result = 'ok'
            ORDER BY r.started_at_utc DESC LIMIT 1) AS last_ok,
        (SELECT r.started_at_utc FROM job_runs r WHERE r.job = j.job
            ORDER BY r.started_at_utc ASC LIMIT 1) AS first_start
    FROM unnest(CAST(:jobs AS text[])) AS j(job)
    """
)


async def scheduler_state(session: AsyncSession, now: datetime) -> SchedulerState:
    """Whether the scheduler is alive, which jobs are silent, and whether the backup is."""
    newest = await session.scalar(select(func.max(JobRun.started_at_utc)))
    reference = newest or _since
    stale = reference is None or now - reference > STALE_AFTER

    jobs = sorted(_schedule)
    latest: dict[str, tuple[datetime | None, datetime | None, datetime | None]] = {}
    if jobs:
        for row in await session.execute(_LATEST, {"jobs": jobs}):
            latest[row.job] = (row.last_start, row.last_ok, row.first_start)

    overdue: list[JobSilence] = []
    backup_since: datetime | None = None
    for job in jobs:
        last_start, last_ok, first_start = latest.get(job, (None, None, None))
        if job == BACKUP_JOB:
            since = last_ok or _earliest(first_start, _since)
            if since is not None and now - since > BACKUP_SILENCE:
                backup_since = since
            continue
        every = _schedule[job]
        since = last_start or _since
        if since is not None and now - since > max(2 * every, MIN_SILENCE):
            overdue.append(JobSilence(job=job, since=since, every=every))
    return SchedulerState(
        newest_start=newest, stale=stale, overdue=tuple(overdue), backup_since=backup_since
    )


def _earliest(*moments: datetime | None) -> datetime | None:
    present = [moment for moment in moments if moment is not None]
    return min(present) if present else None


# ── The alarms ───────────────────────────────────────────────────────────────


async def _claim(session: AsyncSession, kind: str, subject: str, now: datetime) -> bool:
    claimed = await session.execute(
        insert(NotificationSend)
        .values(id=uuid.uuid4(), kind=kind, subject=subject[:64], sent_at=now)
        .on_conflict_do_nothing(constraint="uq_notification_sends_kind_subject")
        .returning(NotificationSend.id)
    )
    return claimed.scalar_one_or_none() is not None


async def _tell_admins(session: AsyncSession, kind: str, title: str, body: str) -> None:
    from src.services.notification_triggers import _admin_players
    from src.services.push_notification_service import send_notification

    for admin in await _admin_players(session):
        await send_notification(
            session,
            admin.id,
            title,
            body,
            data={"type": kind, "url": "/admin"},
            tag=kind.replace("_", "-"),
            timezone_name=admin.timezone,
        )


def _job_name(job: str) -> str:
    return job.replace("_", " ")


async def alarm_silent_jobs(session: AsyncSession, state: SchedulerState, now: datetime) -> int:
    """Push each silent job once per silence. Returns how many were pushed."""
    from src.services.notification_triggers import _how_long

    told = 0
    for silence in state.overdue:
        subject = f"{silence.job}:{silence.since.isoformat(timespec='seconds')}"
        if not await _claim(session, JOB_OVERDUE, subject, now):
            continue
        await _tell_admins(
            session,
            JOB_OVERDUE,
            "A scheduled job has stopped",
            f"{_job_name(silence.job).capitalize()} has not run for "
            f"{_how_long(now - silence.since)}. It should run every "
            f"{_how_long(silence.every)}.",
        )
        told += 1
    return told


async def alarm_backup(session: AsyncSession, state: SchedulerState, now: datetime) -> bool:
    """Push a backup silent for 8 days, once per silence."""
    from src.services.notification_triggers import _how_long

    since = state.backup_since
    if since is None:
        return False
    subject = f"{BACKUP_JOB}:{since.isoformat(timespec='seconds')}"
    if not await _claim(session, BACKUP_OVERDUE, subject, now):
        return False
    await _tell_admins(
        session,
        BACKUP_OVERDUE,
        "No backup for over a week",
        f"No off-site backup has worked for {_how_long(now - since)}. "
        "It should run every Monday at 04:00.",
    )
    return True


_DUES_MISSING = text(
    """
    SELECT l.id, l.name
    FROM two_game_rollouts r
    JOIN leagues l ON l.id = r.league_id
    WHERE r.enabled
      AND l.deleted_at IS NULL
      AND r.first_week <= :label
      AND EXISTS (
          SELECT 1 FROM membership_intervals i
          JOIN league_memberships m
            ON m.league_id = i.league_id AND m.player_id = i.player_id
           AND m.deleted_at IS NULL
          JOIN profiles p ON p.id = i.player_id AND p.deleted_at IS NULL AND p.is_active
          WHERE i.league_id = r.league_id AND i.left_at IS NULL AND i.joined_at < :week_start
      )
      AND NOT EXISTS (
          SELECT 1 FROM weekly_fee_obligations o
          WHERE o.league_id = r.league_id AND o.week_label = :label
      )
    ORDER BY l.name
    """
)


async def leagues_missing_dues(session: AsyncSession, now: datetime) -> tuple[date, list[Any]]:
    """Enabled leagues with members since before Monday and no dues this week, after 00:30."""
    from src.config import settings
    from src.services.weekly_fees import billing_bounds, billing_label

    label = billing_label(now)
    week_start, _ = billing_bounds(label)
    if not settings.two_games_enabled or now < week_start + DUES_GRACE:
        return label, []
    rows = await session.execute(_DUES_MISSING, {"label": label, "week_start": week_start})
    return label, list(rows.all())


async def alarm_missing_dues(session: AsyncSession, now: datetime) -> int:
    """Push each league with no weekly dues by Monday 00:30, once per league and week."""
    label, leagues = await leagues_missing_dues(session, now)
    told = 0
    for league in leagues:
        if not await _claim(session, DUES_MISSING, f"{league.id}:{label.isoformat()}", now):
            continue
        await _tell_admins(
            session,
            DUES_MISSING,
            "Weekly dues not written",
            f"{league.name}: no dues for the week of {label.day} {label:%b} by Monday 00:30.",
        )
        told += 1
    return told


async def watch(now: datetime | None = None) -> bool:
    """Run every alarm once. Returns whether the pass itself worked."""
    moment = now or _utc_now()
    try:
        async with AsyncSessionLocal() as session:
            state = await scheduler_state(session, moment)
            jobs = await alarm_silent_jobs(session, state, moment)
            backup = await alarm_backup(session, state, moment)
            dues = await alarm_missing_dues(session, moment)
            await session.commit()
        if state.stale:
            log.error("scheduler heartbeat is stale", newest_start=str(state.newest_start))
        if jobs or backup or dues:
            log.warning("job alarms sent", silent_jobs=jobs, backup=backup, missing_dues=dues)
        return True
    except Exception:
        log.exception("job watch pass failed")
        return False


async def prune(session: AsyncSession, now: datetime) -> int:
    """Delete rows past :data:`RETENTION`, keeping each job's newest and newest-ok row."""
    keep = text(
        """
        SELECT id FROM (
            SELECT DISTINCT ON (job) id FROM job_runs ORDER BY job, started_at_utc DESC
        ) newest
        UNION
        SELECT id FROM (
            SELECT DISTINCT ON (job) id FROM job_runs WHERE result = 'ok'
            ORDER BY job, started_at_utc DESC
        ) newest_ok
        """
    )
    kept = list((await session.execute(keep)).scalars())
    statement = delete(JobRun).where(JobRun.started_at_utc < now - RETENTION)
    if kept:
        statement = statement.where(JobRun.id.not_in(kept))
    result = await session.execute(statement)
    return int(getattr(result, "rowcount", 0) or 0)
