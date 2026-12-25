"""Background scheduler — APScheduler harness.

The skeleton ships one domain-agnostic job:
  - connection_warmup: a cheap ``SELECT 1`` every 10 min so the first request
    after a quiet spell usually lands on a warm pooled connection.

``daily_backup`` used to sit alongside it and was removed in Batch 75 — see
:func:`run_scheduled_backup`, which is still here and still callable on demand.

Add your app's jobs to ``create_scheduler`` following the commented example at
the bottom. Each job function should log and swallow its own errors so a single
failing run never takes the scheduler down; ``run_scheduled.py`` exposes the
same coroutines to an external cron (Railway Cron / GitHub Actions) for when the
in-process scheduler can't be relied on (see docs/runbooks/scheduled-jobs-cron.md).
"""

from __future__ import annotations

import tempfile
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import structlog
from apscheduler.schedulers.asyncio import (  # type: ignore[import-untyped,unused-ignore]
    AsyncIOScheduler,
)
from sqlalchemy import and_, delete, or_, text

from src.config import FootballDataProviderName, FootballTablesProviderName, settings
from src.database import AsyncSessionLocal
from src.job_context import note
from src.models.gameweek import GameweekStatus
from src.models.league import League
from src.models.notification import ActionType, ActorType, AuditLog, MemberNotification
from src.models.rate_limit import RateLimitCounter
from src.models.refresh_token import RefreshToken
from src.services import job_records
from src.services.backup import archive_key, create_archive, create_backup
from src.services.backup_storage import (
    BackupTargetError,
    S3BackupStore,
    backup_target_from_settings,
)
from src.services.competitions import played
from src.services.discovery_health import discovery_health
from src.services.football_data import backfill_season, season_or_default, sync_football_data
from src.services.football_session import football_session
from src.services.fotmob_health import fotmob_health
from src.services.gameweek import (
    active_leagues,
    discover_fixtures,
    gameweeks_due_a_reminder,
    lock_due_gameweeks,
    open_due_gameweeks,
    pooled_competition_ids,
    settleable_gameweeks,
    uk_today,
    warmable_gameweeks,
    window_for,
)
from src.services.live_scores import poll_live_scores
from src.services.notification_triggers import (
    OutageAfterRecovery,
    announce_round_settled,
    deliver_prepared_fanout,
    notify_backup_failed,
    notify_discovery_silence,
    notify_football_provider_recovered,
    notify_football_provider_trouble,
    notify_picks_open,
    notify_tables_overdue,
    record_prepared_fanout,
    send_pick_reminders,
)
from src.services.odds_provider import OddsProvider, SlateFixture, SlateWindow
from src.services.odds_session import odds_session
from src.services.odds_warm import warm_round
from src.services.payment_notices import prepare_payment_notices
from src.services.provider_budget import ProviderBudget, provider_category
from src.services.published_tables import OVERDUE, overdue_tables, sync_published_tables
from src.services.scoring import (
    settle_gameweeks_via_provider,
    standings,
)
from src.services.two_game_discovery import DiscoveryWorker
from src.services.weekly_fees import bill_all
from src.services.wikipedia_tables import WikipediaTables

#: How long a dead refresh token is kept before ``run_prune_refresh_tokens`` removes it.
#: Long enough that a revoked row still serves as evidence for reuse detection in
#: ``/auth/refresh``, short enough that the table does not accumulate a season of them.
REFRESH_TOKEN_RETENTION = timedelta(days=7)
MEMBER_NOTIFICATION_RETENTION = timedelta(days=30)

# APScheduler otherwise drops a job after one second. A briefly busy one-worker event loop
# is normal here, so every registration gets an explicit recovery window: at most half the
# cadence, capped at one hour so a stale provider run cannot replay deep into another window.
_FREQUENT_JOB_GRACE_SECONDS = 5 * 60
_HOURLY_JOB_GRACE_SECONDS = 30 * 60
_INFREQUENT_JOB_GRACE_SECONDS = 60 * 60

log: structlog.stdlib.BoundLogger = structlog.get_logger(__name__)


def _utc_now() -> datetime:
    """Naive-UTC now — matches the ``*_utc`` storage convention used across the schema."""
    return datetime.now(UTC).replace(tzinfo=None)


def _uk_today() -> date:
    """Today's date in UK local time — the anchor for 'this Saturday's' slate.

    Delegates so the rule has one implementation; kept as a module-level name because
    the scheduler tests patch it to drive the clock.
    """
    return uk_today()


async def run_scheduled_backup() -> bool:
    """A database backup, on demand: ``python -m src.run_scheduled backup``.

    **Not scheduled.** Batch 75 removed the 03:00 UTC registration, because nightly it was
    a cost that returned nothing: ``--format=plain`` (``services/backup.py:89``) means the
    dump is uncompressed and larger than the 12 MB database it copies, and it lands in
    ``settings.backup_dir`` — ``/tmp/the_coupon_backups``, on a service with no volume
    mounted, verified 2026-08-25 by a ``df`` showing only ``overlay`` and ``tmpfs`` and a
    directory that no longer existed after that day's two redeploys. The API runs on
    Railway and the database on Supabase, so the whole thing crossed the public internet as
    metered egress to write a file the next deploy destroyed.

    The runbook had already called these "not durable enough for launch recovery". The
    durable copy is :func:`run_offsite_backup` (Batch 95), weekly, off the platform.

    The capability stays because it is genuinely useful *deliberately* — before a risky
    migration, say — and costs nothing on the days nobody runs it. It still raises
    ``backup_failed`` on the audit log, which is why that ``ActionType`` stays too.
    """
    try:
        info = await create_backup(settings.backup_dir, settings.database_url)
        log.info("scheduled backup complete", filename=info.filename, size_bytes=info.size_bytes)
        return True
    except Exception as exc:
        reason = str(exc)
        log.exception("scheduled backup failed")
        async with AsyncSessionLocal() as session:
            session.add(
                AuditLog(
                    actor_id=None,
                    actor_type=ActorType.system,
                    action_type=ActionType.backup_failed,
                    target_table="",
                    target_id=None,
                    changes={"error": reason},
                )
            )
            await session.commit()
        return False


async def run_offsite_backup() -> bool:
    """The weekly off-site backup (Batch 95): Monday 04:00 London, once switched on.

    **In this order, and the order is the point.** The target is resolved from settings and
    proved reachable before ``pg_dump`` starts, so a misconfigured or unreachable bucket
    fails in seconds, naming what is wrong, instead of reading the whole database across
    Supabase's metered egress to put it nowhere. Only then is the archive made, in a
    temporary directory that is gone when this returns, and uploaded with its SHA-256
    declared so the store rejects a corrupted body.

    **Failure is loud.** ``backup_failed`` on the audit log, as the on-demand backup has
    always written, and a push to the site admins — because an audit row waits for someone
    to look, and a weekly backup that fails quietly is found out on the day it is needed.

    Run it by hand with ``python -m src.run_scheduled offsite-backup``.
    """
    try:
        target = backup_target_from_settings(settings)
        store = S3BackupStore(target)
        await store.check_reachable()
        created_at = datetime.now(UTC)
        key = archive_key(target.prefix, created_at)
        with tempfile.TemporaryDirectory(prefix="coupon-backup-") as workdir:
            archive = Path(workdir) / "the-coupon.dump"
            size = await create_archive(settings.database_url, archive)
            await store.put(key, archive.read_bytes())
        log.info("offsite backup complete", key=key, size_bytes=size)
        note(key=key, size_bytes=size)
        return True
    except Exception as exc:
        reason = str(exc)[:500] or type(exc).__name__
        log.exception("offsite backup failed", reason=reason)
        async with AsyncSessionLocal() as session:
            session.add(
                AuditLog(
                    actor_id=None,
                    actor_type=ActorType.system,
                    action_type=ActionType.backup_failed,
                    target_table="",
                    target_id=None,
                    changes={"error": reason, "offsite": True},
                )
            )
            await notify_backup_failed(session, reason)
            await session.commit()
        return False


async def run_connection_warmup() -> bool:
    """Keep a pooled DB connection hot so the first open rarely pays a cold connect.

    ``pool_recycle=1800`` recycles a connection idle for 30 min, so the first
    request after a quiet spell re-establishes a pooler connection (TLS + auth)
    before it can even start querying. A cheap ``SELECT 1`` every few minutes
    keeps at least one pooled connection alive.

    Batch 296: it also runs the job watch pass, :func:`job_records.watch` — the silent-job,
    backup and weekly-dues alarms. Inside this job rather than as one of its own, because a
    watch that is itself a scheduled job is one more thing to go quiet, and this one runs
    every ten minutes already. A watch pass that fails makes this run fail.
    """
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
    except Exception:
        log.exception("connection warmup failed")
        return False
    return await job_records.watch()


async def run_prune_refresh_tokens() -> bool:
    """Delete refresh tokens that can no longer be used. Housekeeping, not security.

    ``refresh_tokens`` was append-only: every login and every rotation inserted a row and
    nothing ever removed one. Rotation means a busy member writes a row per refresh, so
    the table grows without bound on a Supabase Free project with 500 MB to spend.

    A row is removable once it can never authenticate again — expired, or revoked. Both
    get a grace period rather than going immediately, because a revoked row is the only
    evidence of a *reuse* attempt: ``/auth/refresh`` distinguishes a replay from an
    unknown token by finding the revoked row, and deleting it too eagerly would turn a
    detected theft back into a silent 401.
    """
    cutoff = datetime.now(UTC).replace(tzinfo=None) - REFRESH_TOKEN_RETENTION
    try:
        async with AsyncSessionLocal() as session:
            result = await session.execute(
                delete(RefreshToken).where(
                    or_(
                        RefreshToken.expires_at < cutoff,
                        and_(
                            RefreshToken.revoked_at.is_not(None),
                            RefreshToken.revoked_at < cutoff,
                        ),
                    )
                )
            )
            await session.commit()
        log.info("pruned refresh tokens", removed=result.rowcount or 0)
        return True
    except Exception:
        log.exception("refresh token prune failed")
        return False


async def run_prune_rate_limit_counters() -> bool:
    """Delete expired counters and member notifications in one daily retention pass.

    Batch 99 moved the login and PIN-reset counters into Postgres so a redeploy stops
    handing out fresh buckets. The cost of that is a table that grows with *distinct
    keys*: ``login:<name>:<ip>`` takes the display name straight from the request body,
    before pydantic has seen it, so a caller varying the name writes a row per attempt.

    That is the same property ``MemoryStorage`` always had — it is now on disk instead of
    in RAM, on a Supabase project with 500 MB to spend. What bounds it in the moment is
    that each such attempt pays a bcrypt hash against the login timing guard before it
    returns; what bounds it over a season is this.

    Deleting a live bucket would hand back the fresh counter the batch exists to prevent,
    so the predicate is ``expires_at``, not an age: a row goes only once its window has
    closed and its count no longer refuses anything.
    """
    try:
        async with AsyncSessionLocal() as session:
            result = await session.execute(
                delete(RateLimitCounter).where(RateLimitCounter.expires_at < _utc_now())
            )
            notification_result = await session.execute(
                delete(MemberNotification).where(
                    MemberNotification.created_at < _utc_now() - MEMBER_NOTIFICATION_RETENTION
                )
            )
            # Batch 296: job records past their week, keeping what the alarms read.
            job_runs_removed = await job_records.prune(session, _utc_now())
            await session.commit()
        log.info("pruned rate limit counters", removed=result.rowcount or 0)
        log.info("pruned member notifications", removed=notification_result.rowcount or 0)
        log.info("pruned job records", removed=job_runs_removed)
        return True
    except Exception:
        log.exception("rate limit counter prune failed")
        return False


async def report_football_provider_health() -> bool:
    """Raise whatever :mod:`src.services.fotmob_health` decided, if anything. Batch 101.

    Called at the end of every job that touches the football data source, because the
    tracker holds the verdict and only a job holds a session. Collecting it clears it, so
    whichever job finishes first reports and the rest find nothing — one alert per
    episode rather than one per job.

    Batch 269: it also collects what worked, which is what ends an outage. Returns whether
    a push or a row went out: an outage opened or ended, or an unreachable row written.

    Swallows its own errors, like every other job here. An alert that fails to send must
    not turn a sweep that worked into a failed run; the ``log.warning`` in
    :meth:`FotMobHealth._raise_alert` has already recorded what happened either way.
    """
    alert = fotmob_health.take_alert()
    recovery = fotmob_health.take_recovery()
    if alert is None and recovery is None:
        return False
    try:
        async with AsyncSessionLocal() as session:
            raised = alert is not None and await notify_football_provider_trouble(session, alert)
            after = (
                await notify_football_provider_recovered(session, recovery)
                if recovery is not None
                else None
            )
            await session.commit()
        if after is not None and after is not OutageAfterRecovery.still_open:
            fotmob_health.mark_clear()
        if alert is not None and raised:
            log.error(
                "football provider degraded — admins alerted"
                if alert.loud
                else "football provider degraded — recorded without a push",
                trouble=str(alert.trouble),
                detail=alert.detail,
            )
        elif alert is not None:
            log.warning(
                "football provider still degraded — already reported",
                trouble=str(alert.trouble),
            )
        if after is OutageAfterRecovery.closed:
            log.warning("football provider recovered — admins told")
        return raised or after is OutageAfterRecovery.closed
    except Exception:
        log.exception("football provider alert failed")
        return False


async def report_discovery_silence() -> bool:
    """Log the two silence alarms — and push them. Returns whether either fired.

    In ``finally`` on the discovery job, like the football-provider alert beside it and for
    a sharper version of the same reason: the run that most needs to report is the one that
    threw. But it also reports on the run that *succeeded*, because the week this exists
    for had no successful runs at all and the dashboard read healthy throughout — the
    scheduler was up, its jobs were firing, and every round it held was in the past.

    Two queries, no provider request, no writes. It swallows its own errors like every
    other job here: an alarm that fails to log must not turn a sweep that worked into a
    failed run.
    """
    try:
        async with AsyncSessionLocal() as session:
            health = await discovery_health(
                session,
                datetime.now(UTC).replace(tzinfo=None),
                stale_after_hours=settings.discovery_stale_after_hours,
            )

            if not health.alarm:
                log.info(
                    "discovery health ok",
                    hours_since_newest_round=health.hours_since_newest_round,
                )
                return False

            log.error(
                "discovery has stopped producing",
                stale=health.stale,
                hours_since_newest_round=health.hours_since_newest_round,
                stale_after_hours=health.stale_after_hours,
                leagues_without_open_round=[
                    {"slug": league.slug, "members": league.members}
                    for league in health.leagues_without_open_round
                ],
            )
            # Batch 129. The log and the dashboard both need somebody to go and look, and
            # the week this alarm exists for is the proof that nobody does. The push is
            # cooled down durably, so a broken deployment reminds once a day rather than
            # once a run.
            pushed = await notify_discovery_silence(session, health)
            await session.commit()
        log.info("discovery silence alert", pushed=pushed)
    except Exception:
        log.exception("discovery health check failed")
        return False
    return True


def _two_game_discovery_worker() -> DiscoveryWorker:
    from src.services.two_game_provider import acquire_matching, configured_identity

    identity = configured_identity()

    async def acquire_provider() -> OddsProvider:
        return await acquire_matching(identity)

    async def verify_rows(rows: list[SlateFixture]) -> list[SlateFixture]:
        from src.services.odds_provider import Slate, as_utc
        from src.services.slate_verification import verify_slate
        from src.services.two_game_storage import LONDON

        football = await football_session.acquire()
        dates = sorted({as_utc(row.kickoff_utc).astimezone(LONDON).date() for row in rows})
        verified = []
        for day in dates:
            slate = Slate(
                starts_on=day,
                fixtures=[
                    row for row in rows if as_utc(row.kickoff_utc).astimezone(LONDON).date() == day
                ],
            )
            checked, _ = await verify_slate(slate, football)
            verified.extend(checked.fixtures)
        return verified

    return DiscoveryWorker(
        AsyncSessionLocal,
        acquire_provider,
        source=identity.source,
        bookmaker=identity.bookmaker,
        clock=_utc_now,
        page_size=settings.two_game_census_page_size,
        units_per_pass=settings.two_game_census_pages_per_pass,
        lookahead=settings.two_game_lookahead_saturdays,
        lease_seconds=settings.two_game_work_lease_seconds,
        negative_seconds=settings.two_game_negative_recheck_seconds,
        verify_rows=verify_rows,
        # The same meter and policy the provider charges (Batch 257), so the worker's look
        # before claiming agrees with the admission that follows it.
        budget=ProviderBudget.from_settings(),
    )


async def run_two_game_settlement() -> bool:
    """Independent minute-level lifecycle, fair chunks and provider-free finalisers."""
    from src.services.two_game_events import deliver_events, lifecycle_events
    from src.services.two_game_provider import acquire_matching, configured_identity
    from src.services.two_game_settlement import SettlementWorker

    identity = configured_identity()

    async def acquire_provider() -> OddsProvider:
        return await acquire_matching(identity)

    try:
        worker = SettlementWorker(
            AsyncSessionLocal,
            acquire_provider,
            source=identity.source,
            clock=_utc_now,
            lease_seconds=settings.two_game_work_lease_seconds,
        )
        stats = await worker.run()
        try:
            # Batch 294: the owner's void rule. Monday 00:00 voids a leg on a match nobody
            # played, and a late result for a match played in time comes in as a correction.
            from src.services.two_game_deadline import DeadlineWorker

            deadline = DeadlineWorker(
                AsyncSessionLocal, acquire_provider, source=identity.source, clock=_utc_now
            )
            voided = await deadline.void_unplayed()
            corrected = await deadline.check_late_results()
            if voided or corrected:
                log.info("two-game deadline pass", voided=voided, corrected=corrected)
        except Exception:
            log.exception("two-game deadline pass failed")
        try:
            # Batch 253: once per fixture, after the pass that kept it pending.
            from src.services.result_alerts import report_missing_results

            await report_missing_results(AsyncSessionLocal, _utc_now())
        except Exception:
            log.exception("missing-result alert failed")
        try:
            # Batch 295: a match that went to extra time with no score after 90 minutes
            # waits for a person, and the admins hear of it once, as soon as it is read.
            from src.services.result_holds import report_held_results

            await report_held_results(AsyncSessionLocal, _utc_now())
        except Exception:
            log.exception("held-result alert failed")
        await lifecycle_events(AsyncSessionLocal, _utc_now())
        await deliver_events(AsyncSessionLocal, clock=_utc_now)
        log.info("two-game settlement pass", **stats)
        note(**stats)
        return stats["failures"] == 0
    except Exception:
        log.exception("two-game settlement pass failed")
        return False


async def run_cross_check_results() -> bool:
    """Batch 295: settle last week's two-game legs again from the stored results.

    Each morning after the 06:30 football read, and after the usual quiet hours, so the
    push about a disagreement is not held back by an admin's quiet hours and then lost:
    its claim is taken either way. No provider request (SX289-02).
    """
    try:
        from src.services.result_cross_check import cross_check_results

        await cross_check_results(AsyncSessionLocal, _utc_now())
        return True
    except Exception:
        log.exception("results cross-check failed")
        return False


async def run_weekly_dues() -> bool:
    try:
        charged = await bill_all(AsyncSessionLocal, _utc_now())
        log.info("weekly fee catch-up", obligations=charged)
        note(obligations=charged)
        return True
    except Exception:
        log.exception("weekly fee catch-up failed")
        return False


async def run_two_game_discovery() -> bool:
    """Resumable shared work; exact rollout gates precede provider acquisition."""
    active = False
    try:
        worker = _two_game_discovery_worker()
        if not await worker.enabled():
            return True
        active = True
        completed = await worker.run()
        log.info("two-game discovery pass", completed_units=completed)
        return True
    except Exception:
        log.exception("two-game discovery pass failed")
        return False
    finally:
        if active:
            await report_discovery_silence()
            await report_football_provider_health()


async def _two_game_discovery_if_active() -> bool | None:
    try:
        if await _two_game_discovery_worker().enabled():
            return await run_two_game_discovery()
        return None
    except Exception:
        log.exception("two-game rollout lookup failed")
        return False


async def run_discover_full_catalogue() -> bool:
    """Walk the whole played catalogue once a week, in its own hour. Batch 119.

    The release on the daily run's ratchet. :func:`run_discover_fixtures` walks only the
    competitions that have ever carried a fixture, which is free in member terms and would
    slowly starve the catalogue on its own: a competition that is never walked can never be
    discovered, so a division promoted into the provider's coverage next season would never
    appear.

    It costs the untrimmed count — 41 competitions after the product trim, measured
    2026-09-12 — so it gets a slot where that fits, and the cost is cut to exactly one
    catalogue walk by narrowing all three factors to one:

    * **a single date** (``horizon=1``) rather than the daily run's whole horizon, and
    * **a single window**, rotated by ISO week so each is reached in turn.

    One window is enough because **the fixture pool is shared and window-agnostic**. What
    this pass is for is learning that a competition exists and plays; the moment one of its
    fixtures lands in the pool, :func:`~src.services.gameweek.pooled_competition_ids`
    returns it and the *daily* run walks it for every window from then on. Rotating means
    each window's own card also picks up a late-discovered competition directly, within as
    many weeks as the deployment has windows — and a deployment with one window, which is
    what this one is today, has nothing to rotate.

    Sunday, because it is the quietest morning — every league's round has settled and the
    next one is six days out — and at 04:00, clear of the 06:00 daily run so the two never
    share an hour's allowance.
    """
    if settings.two_games_enabled:
        result = await _two_game_discovery_if_active()
        if result is not None:
            return result
    try:
        provider = await odds_session.acquire()
        football = await football_session.acquire()
        async with AsyncSessionLocal() as session:
            leagues = await active_leagues(session)
            walking = _one_window_of(leagues, _uk_today())
            gameweeks = await discover_fixtures(
                session,
                provider,
                walking,
                _uk_today(),
                1,
                football=football,
                competition_ids=None,  # the whole played catalogue — that is the point
                commit_each=True,
            )
            await session.commit()
        log.info(
            "full catalogue walked",
            leagues=len(leagues),
            leagues_on_this_window=len(walking),
            gameweeks=len(gameweeks),
        )
        return True
    except Exception:
        log.exception("full catalogue walk failed")
        return False


def _one_window_of(leagues: Sequence[League], today: date) -> list[League]:
    """The leagues sharing this week's turn of the window rotation.

    Stable order — a window is identified by its own four numbers, not by dictionary
    insertion — so the rotation is a property of the calendar rather than of the order
    rows came back in.
    """
    by_window: dict[SlateWindow, list[League]] = {}
    for league in leagues:
        by_window.setdefault(window_for(league), []).append(league)
    if not by_window:
        return []
    windows = sorted(
        by_window,
        key=lambda w: (w.start_weekday, w.start_minute, w.end_weekday, w.end_minute),
    )
    return by_window[windows[today.isocalendar().week % len(windows)]]


async def run_warm_odds_marker() -> bool:
    """Learn which fixtures the bookmaker prices, before a member pays to. Batch 115/119.

    See :mod:`src.services.odds_warm` for why this exists and what it costs. The job's own
    job is only to choose the rounds and own the transaction: one commit per round, so a
    pass that is rate-limited partway keeps what the earlier rounds taught it — the same
    rule discovery now follows, for the same reason.
    """
    if settings.two_games_enabled:
        result = await _two_game_discovery_if_active()
        if result is not None:
            return result
    try:
        provider = await odds_session.acquire()
        now = datetime.now(UTC).replace(tzinfo=None)
        warmed = 0
        rounds = 0
        async with AsyncSessionLocal() as session:
            for gameweek in await warmable_gameweeks(
                session, now, horizon_weeks=settings.odds_warm_horizon_weeks
            ):
                rounds += 1
                warmed += await warm_round(
                    session,
                    provider,
                    gameweek,
                    now,
                    recheck_seconds=settings.odds_unpriced_recheck_seconds,
                )
                await session.commit()
        log.info("odds marker warm pass", rounds=rounds, fixtures_marked=warmed)
        return True
    except Exception:
        log.exception("odds marker warm pass failed")
        return False


# ── Coupon domain jobs (Batch 4) ────────────────────────────────────────────────
# Each draws the odds provider from the shared ``odds_session`` and owns its DB
# transaction (the domain functions flush; the job commits), and logs+swallows its own
# errors so one bad run never takes the scheduler down.


async def run_discover_fixtures() -> bool:
    """Walk the coming weeks' fixtures into the table, once a day.

    The pre-fetch half of Batch 11's split. Discovery is scheduled, cheap, and ahead of
    time. Pricing is deliberately *not* pre-fetched: a price only matters at the instant a
    member freezes it onto a pick, and sweeping the card for odds is what the provider's
    rate limit cannot afford.

    **It stopped being cheap, and nothing said so** (Batch 119). The cost is
    ``windows x dates x competitions``; the docstring here said "about sixty requests" and
    the live catalogue was 67 competitions, so two windows across a two-week horizon was
    ``2 x 2 x 67 = 268`` against a plan of 100/hour. The run took a ``429`` partway, raised,
    was caught below as a one-line exception, and returned ``False`` — every morning for a
    week, while twelve members had nothing to play.

    Three changes, and each is a different half of that:

    * **it walks less.** ``competition_ids`` is the set that has ever carried a fixture
      (:func:`~src.services.gameweek.pooled_competition_ids`), on top of the product trim
      the provider applies for every caller. Together that is ~20 competitions rather
      than 67.
    * **it keeps what it bought.** ``commit_each`` commits every ``(window, date)`` as it
      lands, so a run that still cannot finish leaves the deployment better off than it
      found it instead of rolling the whole thing back.
    * **it says when it has produced nothing.** The two reads in
      :mod:`src.services.discovery_health` cost one query each and no provider request, and
      are logged at ``error`` whether this run succeeded or failed — a run that "succeeds"
      against a deployment whose newest round is a week old is the exact shape that hid
      this for seven days.

    The horizon is deliberately untouched. It exists so a member picking on Tuesday
    already has a full card.
    """
    if settings.two_games_enabled:
        result = await _two_game_discovery_if_active()
        if result is not None:
            return result
    try:
        provider = await odds_session.acquire()
        football = await football_session.acquire()
        async with AsyncSessionLocal() as session:
            leagues = await active_leagues(session)
            pooled = set(played(await pooled_competition_ids(session)))
            gameweeks = await discover_fixtures(
                session,
                provider,
                leagues,
                _uk_today(),
                settings.slate_horizon_weeks,
                football=football,
                # An empty pool is a deployment with nothing to narrow by — walk
                # everything and bootstrap, which is what the weekly pass does anyway.
                competition_ids=pooled or None,
                commit_each=True,
                # Batch 133. The run's own budget, so a third distinct window degrades it
                # rather than walking it into a 429 that starves the later windows.
                request_budget=settings.discovery_request_budget,
            )
            gameweek_ids = [str(g.id) for g in gameweeks]
            windows = len({window_for(league) for league in leagues})
            await session.commit()
        log.info(
            "fixtures discovered",
            leagues=len(leagues),
            distinct_windows=windows,
            competitions_walked=len(pooled),
            gameweeks=len(gameweek_ids),
        )
        return True
    except Exception:
        log.exception("fixture discovery failed")
        return False
    finally:
        await report_discovery_silence()
        # Batch 101. In `finally` on the one job that runs the void cross-check: a sweep
        # that threw is exactly when the source is in trouble, and reporting only on the
        # happy path would lose the alert precisely when it matters.
        await report_football_provider_health()


async def run_refresh_slate() -> bool:
    """Firm up the imminent card shortly before lock.

    Discovery already walked this round in days ago; this is the late pass that catches
    a postponement or a kick-off change. The horizon is 1 rather than the whole set,
    because the far weeks have not firmed up yet and re-fetching them would spend the
    provider budget on nothing.

    That horizon covers the nearest date of each league's *window* and any still-claimable
    round it already holds inside the same week, which is how an admin's one-off — Boxing
    Day, say — is reached at all: it is off the weekly cadence, so nothing else would ever
    revisit it.

    Odds themselves are snapshotted onto each pick at pick time and served through the
    provider's own TTL cache, so there is nothing to warm here.

    **It is narrowed the same way the daily run is** (Batch 159). It called discovery with
    no competition list, so it walked the full pool — 41 competitions where the daily job
    walks about 20 — and the cost of a walk is `windows x dates x competitions`, one
    `/events` request per competition. Two windows was 82 requests in the hour, twice a
    day, against a 100/hour plan; a third window took that hour to 145 and the day to 527,
    breaking both the hourly and the daily plan. Production runs one window today, so it
    was one league-settings change away and nothing refused it.

    The narrowing is the same ratchet with the same release: an empty pool is a deployment
    with nothing to narrow by, and walks everything so it can bootstrap.

    The refresh shares discovery's per-run budget. Five windows at the measured 23 played
    competitions cannot fit inside a 100-request hour, so the same date-ranked stop keeps
    the job inside the plan instead of relying on the provider's ``429``.
    """
    if settings.two_games_enabled:
        result = await _two_game_discovery_if_active()
        if result is not None:
            return result
    try:
        provider = await odds_session.acquire()
        football = await football_session.acquire()
        async with AsyncSessionLocal() as session:
            leagues = await active_leagues(session)
            pooled = set(played(await pooled_competition_ids(session)))
            # Horizon of 1: only the round about to be played.
            gameweeks = await discover_fixtures(
                session,
                provider,
                leagues,
                _uk_today(),
                1,
                football=football,
                competition_ids=pooled or None,
                commit_each=True,
                request_budget=settings.discovery_request_budget,
            )
            refreshed = len(gameweeks)
            await session.commit()
        if refreshed:
            log.info(
                "slate refreshed",
                leagues=len(leagues),
                gameweeks=refreshed,
                competitions_walked=len(pooled),
            )
        else:
            log.info(
                "slate refresh: no target fixtures",
                leagues=len(leagues),
                competitions_walked=len(pooled),
            )
        return True
    except Exception:
        log.exception("slate refresh failed")
        return False


async def run_open_gameweeks() -> bool:
    """Open any scheduled gameweek whose announced pick-open time has passed.

    Label-keeping only, and deliberately so: the submit endpoint decides on the stored
    instant, so a member is never held out by a job that has not run. This is what makes
    the badge on the screen agree with the rule — which is the whole point of announcing
    an opening rather than letting discovery decide it.
    """
    try:
        async with AsyncSessionLocal() as session:
            opened = await open_due_gameweeks(session, _utc_now())
            gameweek_ids = [str(g.id) for g in opened]
            # Batch 76. The job has returned the rounds it moved since Batch 27 and told
            # nobody; this is the announcement. Inside the same session and before the
            # commit, so a round is never left opened-but-unannounced.
            told = {str(g.id): await notify_picks_open(session, g) for g in opened}
            await session.commit()
        if gameweek_ids:
            log.info(
                "gameweeks opened",
                count=len(gameweek_ids),
                gameweek_ids=gameweek_ids,
                notified=told,
            )
        return True
    except Exception:
        log.exception("gameweek open failed")
        return False


async def run_lock_gameweeks() -> bool:
    """Lock any open gameweek whose 14:30 deadline has passed (fires 14:30 UK, Saturdays)."""
    try:
        async with AsyncSessionLocal() as session:
            locked = await lock_due_gameweeks(session, _utc_now())
            gameweek_ids = [str(g.id) for g in locked]
            await session.commit()
        if gameweek_ids:
            log.info("gameweeks locked", count=len(gameweek_ids), gameweek_ids=gameweek_ids)
        return True
    except Exception:
        log.exception("gameweek lock failed")
        return False


async def run_settle_gameweeks() -> bool:
    """Settle locked gameweeks against the provider's results and recompute standings.

    Every settleable round is settled from **one** provider read, not one read per round:
    :func:`~src.services.scoring.settle_gameweeks_via_provider` de-duplicates the
    outstanding fixtures across the whole run first, so leagues sharing a Saturday share
    the requests it costs rather than each buying the same fixtures again (Batch 31).

    Idempotent: it resolves only picks whose fixture has a final result, so the
    Saturday-evening re-runs pick up late results and flip a gameweek to ``settled`` once
    nothing is pending. That retry window matters more under odds-api.io than it did on the
    Exchange, because a result is derived from a published score rather than pushed by a
    settlement feed. Standings are then recomputed per participating league and logged
    (they are read on demand — this surfaces the outcome).

    A round that finished settling in this run is then announced to its league, once and
    after the commit (Batch 135); ``announce_round_settled`` says why that cannot repeat.
    """
    if settings.two_games_enabled:
        from src.services.two_game_settlement import active

        async with AsyncSessionLocal() as session:
            mixed = await active(session)
        if mixed:
            return await run_two_game_settlement()
    try:
        with provider_category("settlement"):
            provider = await odds_session.acquire()
        async with AsyncSessionLocal() as session:
            gameweeks = await settleable_gameweeks(session, _utc_now())
            with provider_category("settlement"):
                resolved = await settle_gameweeks_via_provider(session, provider, gameweeks)
            # Keyed over every settleable round, so the log still names the rounds this
            # run considered and not only the ones that moved.
            resolved_by_gameweek = {str(g.id): resolved.get(g.id, 0) for g in gameweeks}
            # Every round here was unsettled when it was selected, so one that is settled
            # now flipped in this run — the one moment its league is told about (Batch 135).
            newly_settled = [g.id for g in gameweeks if g.status is GameweekStatus.settled]
            await session.commit()

            # A round belongs to one league since Batch 14, so its league is the
            # only table a settlement can move — no lookup of "who played this
            # round" is needed any more.
            for gameweek in gameweeks:
                table = await standings(session, gameweek.league_id)
                leader = table[0] if table else None
                log.info(
                    "standings recomputed",
                    gameweek_id=str(gameweek.id),
                    league_id=str(gameweek.league_id),
                    leader_present=leader is not None,
                    leader_points=leader.total_points if leader else None,
                )

            # After the commit, so nobody is told about points a failed commit took back.
            # Each announcement commits or discards itself and never raises.
            told = {str(gid): await announce_round_settled(session, gid) for gid in newly_settled}
        if resolved_by_gameweek:
            log.info("gameweeks settled", resolved=resolved_by_gameweek, notified=told)
        return True
    except Exception:
        log.exception("settle failed")
        return False


async def _renew_league_tables() -> bool:
    """Take today's league tables from Wikipedia, and say so when one is being left behind.

    Batch 277, ADR 0010. The second half of :func:`run_sync_football_data`, because a table is
    only taken when it agrees with the results that job has just read. Each half commits on its
    own, so neither undoes the other. A table that is refused keeps its last good version, and
    the run still passes unless every one of them was refused, like the results sweep.

    The check for tables that have stopped being renewed runs even when Wikipedia could not be
    read, because that is one of the ways they stop.
    """
    if FootballTablesProviderName.none is settings.football_tables_provider:
        return True
    if FootballDataProviderName.none is settings.football_data_provider:
        log.warning("league tables skipped: no results are being read to check them against")
        return True
    season, today = season_or_default(settings.football_season), _uk_today()
    renewed = False
    reader = WikipediaTables()
    try:
        async with AsyncSessionLocal() as session:
            sweep = await sync_published_tables(
                session,
                reader,
                season=season,
                since=today - timedelta(days=settings.football_results_lookback_days),
            )
            await session.commit()
        renewed = not sweep.carried_nothing
        log.info(
            "league tables renewed" if renewed else "league tables: none could be taken",
            taken=len(sweep.taken),
            not_started=sweep.not_started,
            refused=sweep.refused,
        )
    except Exception:
        log.exception("league table sync failed")
    finally:
        await reader.close()
    try:
        async with AsyncSessionLocal() as session:
            overdue = await overdue_tables(session, season=season, since=today)
            await notify_tables_overdue(session, overdue, after=OVERDUE)
            await session.commit()
    except Exception:
        log.exception("league table alert failed")
        return False
    return renewed


async def run_sync_football_data() -> bool:
    """Top up league tables, results and form for the competitions on the card.

    On the same daily rhythm as fixture discovery and half an hour behind it, so the
    fixture pool it takes its competition list from is the one discovery just refreshed.

    Bounded on purpose. API-Football's free plan allows 100 requests a *day* and 10 a
    minute, so a run covers ``football_competitions_per_run`` competitions,
    least-recently-synced first, spaces each competition attempt, and asks for results
    over a window rather than a season. Nothing here is in the request path; the screens
    read what this job stores.

    A run with no provider configured is a success that did nothing: ``none`` is the
    default, and Batch 16 must not turn a deployment that has not opted in into a failing
    job every morning. A run over an empty fixture pool is a success for the same reason.

    **A run that attempted a non-empty card and carried none of it is a failure** (Batch
    45). It did not used to be: this returned ``True`` on any run that reached the
    provider, so on 2026-08-20 a sweep that failed all 21 competitions — 18 rejected at
    ``/standings`` because the free plan carries no part of the current season, 3 cups
    that resolve no id — logged ``football data synced`` and exited 0, and had been doing
    so every morning while ingesting nothing. The summary line carried the truth the
    whole time; nothing was reading it.

    The sweep's own tolerance is untouched. One division the provider dropped must not
    cost the other twenty-nine their tables, and it still does not — the verdict is the
    caller's job, not the sweep's.

    Batch 277: then the league tables, when they come from somewhere else
    (:func:`_renew_league_tables`). They are tried whatever became of the results, because a
    table can be checked against results up to a week old.
    """
    results = await _sync_football_results()
    tables = await _renew_league_tables()
    return results and tables


async def _sync_football_results() -> bool:
    """Everything the configured football-data source itself has: the first half of the job."""
    try:
        provider = await football_session.acquire()
        if provider is None:
            log.info("football data sync skipped: no provider configured")
            return True
        async with AsyncSessionLocal() as session:
            sweep = await sync_football_data(
                session,
                provider,
                season=season_or_default(settings.football_season),
                limit=settings.football_competitions_per_run,
                lookback_days=settings.football_results_lookback_days,
                today=_uk_today(),
                competition_spacing_seconds=settings.football_competition_spacing_seconds,
            )
            await session.commit()
        if sweep.carried_nothing:
            log.error("football data sync carried nothing", **sweep.summary())
            return False
        log.info("football data synced", **sweep.summary())
        return True
    except Exception:
        log.exception("football data sync failed")
        return False
    finally:
        await report_football_provider_health()


async def run_live_scores() -> bool:
    """Refresh the running score for any round being played right now (Batch 72).

    **Costs nothing when nothing is on**, which is most hours of most weeks:
    :func:`~src.services.live_scores.competitions_in_play` answers from the database and
    the job returns before touching a provider. That is what makes a ten-minute cadence
    affordable rather than rude.

    Bounded the other way too. "In play" is Batch 65's definition, so a round the odds
    provider never settles stops being polled once it passes the grace measured from its
    own window closing — without that, Batch 64's phantom Premiership round would have
    kept a competition being fetched every ten minutes until May.

    **Writes only to ``teams`` and ``matches``. Never to ``picks``.** Settlement has one
    authority and it is the odds provider; a live score that moved a pick's status would
    be a member watching points awarded and then withdrawn.

    No provider, or a provider that cannot answer, is a success that did nothing — the
    round simply renders without scores, which is the degradation this feature is
    supposed to have.
    """
    try:
        provider = await football_session.acquire()
        if provider is None:
            return True
        async with AsyncSessionLocal() as session:
            sweep = await poll_live_scores(
                session,
                provider,
                season=season_or_default(settings.football_season),
                now=_utc_now(),
                limit=settings.live_scores_competitions_per_run,
            )
            await session.commit()
        if sweep.rounds_in_play:
            log.info("live scores polled", **sweep.summary())
        return True
    except Exception:
        log.exception("live score poll failed")
        return False
    finally:
        await report_football_provider_health()


async def run_backfill_football_season() -> bool:
    """Pull a whole season of results and tables in one pass — the Batch 16 backfill.

    Deliberately **not** on the scheduler: it is a one-off run for a new deployment, a
    newly added competition, or a season change, and it is unbounded in date, so putting
    it on a clock would spend the daily allowance on history that cannot change. Invoked
    through ``python -m src.run_scheduled football-backfill``.

    Set ``FOOTBALL_SEASON`` to backfill a season other than the current one.
    """
    try:
        provider = await football_session.acquire()
        if provider is None:
            log.info("football backfill skipped: no provider configured")
            return True
        season = season_or_default(settings.football_season)
        async with AsyncSessionLocal() as session:
            sweep = await backfill_season(session, provider, season=season)
            await session.commit()
        if sweep.carried_nothing:
            # Same verdict as the daily job, for the same reason. A human runs this one
            # and reads its output, which makes a silent total failure more likely to be
            # believed rather than less.
            log.error("football backfill carried nothing", season=season, **sweep.summary())
            return False
        log.info("football season backfilled", season=season, **sweep.summary())
        return True
    except Exception:
        log.exception("football season backfill failed")
        return False


async def run_pick_reminders() -> bool:
    """Nudge members who still owe a pick, about three hours before their round locks.

    Iterates rather than taking "the" open round: since Batch 14 each league has its
    own, so reminding only one would silently leave every other league unreminded.

    **Hourly since Batch 76, and it reminds once rather than daily.** It ran at 11:00
    every day against "every open round with a future lock", so a round open from
    discovery nudged the same member on five consecutive days. The predicate now selects
    on the deadline (``gameweeks_due_a_reminder``), and the cadence is hourly because a
    three-hour offset cannot be hit by a job that runs once a day. Most runs match nothing
    and log at debug — that is the expected shape, not a fault.
    """
    try:
        async with AsyncSessionLocal() as session:
            gameweeks = await gameweeks_due_a_reminder(session, _utc_now())
            if not gameweeks:
                log.debug("pick reminder: nothing locking in about three hours")
                return True
            reminded = {
                str(gameweek.id): await send_pick_reminders(session, gameweek)
                for gameweek in gameweeks
            }
            await session.commit()
        log.info("pick reminders sent", gameweeks=len(reminded), by_gameweek=reminded)
        return True
    except Exception:
        log.exception("pick reminder failed")
        return False


async def run_payment_notices() -> bool:
    """Tell the site admins and members about the league's money. Batch 213.

    The payments service holds no push keys (ADR 0009 option B), so it only writes the
    ledger and the Monzo link's health; this reads both. Every ten minutes, so a queued
    payment reaches the organiser well inside the hour (owner, 2026-10-18).

    The claims and inbox rows commit before any push is sent, which is what makes a
    notice go out once even when a run overlaps the next or a redeploy: the second run
    finds the claims already taken. Most runs find nothing.
    """
    try:
        async with AsyncSessionLocal() as session:
            prepared = await prepare_payment_notices(session, _utc_now())
            await session.commit()
        if prepared.targeted == 0:
            log.debug("payment notices: nothing new")
            return True
        delivered = await deliver_prepared_fanout(prepared)
        async with AsyncSessionLocal() as session:
            await record_prepared_fanout(session, delivered)
            await session.commit()
        log.info("payment notices sent", targeted=prepared.targeted)
        return True
    except Exception:
        log.exception("payment notices failed")
        return False


def create_scheduler() -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(
        run_connection_warmup,
        trigger="interval",
        minutes=10,
        id="connection_warmup",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=_FREQUENT_JOB_GRACE_SECONDS,
        next_run_time=datetime.now(UTC) + timedelta(seconds=30),
    )
    scheduler.add_job(
        run_prune_refresh_tokens,
        trigger="cron",
        hour=4,
        # 04:30 UTC: a quiet hour, and comfortably before the 06:05 London jobs below.
        #
        # Batch 58 chose it to land *after* the 03:00 `pg_dump`, so a pruned row was still
        # in last night's copy. Batch 75 deleted that job, and there is no PITR to stand in
        # for it — Supabase's Free plan has none. Nothing is lost by the hour: a refresh
        # token pruned here was already expired, and the weekly off-site archive (Batch 95)
        # is taken on Mondays at 04:00 London, before this runs.
        minute=30,
        id="prune_refresh_tokens",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=_INFREQUENT_JOB_GRACE_SECONDS,
    )
    scheduler.add_job(
        run_prune_rate_limit_counters,
        trigger="cron",
        hour=4,
        # Batch 99. Beside the refresh-token prune for the same reason it is at 04:30 —
        # a quiet hour, before the 06:05 London jobs — and five minutes later so the two
        # deletes do not contend for the same quiet window.
        minute=35,
        id="prune_rate_limit_counters",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=_INFREQUENT_JOB_GRACE_SECONDS,
    )
    # --- Coupon domain jobs (Batch 4) ---
    # Wall-clock schedules in Europe/London — APScheduler handles the BST/GMT shift, so a
    # league's lock stays aligned with its window across the season.
    #
    # None of these filter on a weekday any more. They did when every league played the
    # same Saturday; since Batch 14 a league may play any day, and a Saturday-only lock
    # job would simply never lock a Friday league's round. The per-round predicates
    # (``locks_at_utc <= now``, ``status != settled``) are the real source of truth, so
    # firing more often costs a cheap query and firing late still self-heals.
    scheduler.add_job(
        run_discover_fixtures,
        trigger="cron",
        hour=6,
        minute=5,
        timezone="Europe/London",
        id="discover_fixtures",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=_INFREQUENT_JOB_GRACE_SECONDS,
    )
    scheduler.add_job(
        run_discover_full_catalogue,
        trigger="cron",
        # Sunday 04:05 London — Batch 119. Its own hour, clear of the 06:05 daily run: it
        # walks the whole played catalogue rather than the pooled subset, so the two
        # sharing an hour would put both back over the 100/hour plan that caused this.
        day_of_week="sun",
        hour=4,
        minute=5,
        timezone="Europe/London",
        id="discover_full_catalogue",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=_INFREQUENT_JOB_GRACE_SECONDS,
    )
    scheduler.add_job(
        run_warm_odds_marker,
        trigger="cron",
        # 07:05 London — an hour after discovery, so the card it warms is the one just
        # walked in, and well clear of any default 14:30 lock. Batch 114 moved the late
        # slate pass off 13:00 precisely to stop a scheduled job spending the hour members
        # are hardest to serve; this is the same shape and keeps the same distance.
        hour=7,
        minute=5,
        timezone="Europe/London",
        id="warm_odds_marker",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=_INFREQUENT_JOB_GRACE_SECONDS,
    )
    scheduler.add_job(
        run_refresh_slate,
        trigger="cron",
        # Twice daily: leagues may play any day, so no day_of_week filter. The hours come
        # from `ODDS_REFRESH_SLATE_HOURS` rather than from here (Batch 114) — they were
        # `9,13`, and 13:00 London is ninety minutes before the default 14:30 lock, so the
        # pass spent ~30 requests in the hour members are hardest to serve. A cron a
        # deployment cannot change without a release is one nobody can move mid-incident.
        hour=settings.odds_refresh_slate_hours,
        minute=5,
        timezone="Europe/London",
        id="refresh_slate",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=_INFREQUENT_JOB_GRACE_SECONDS,
    )
    # Every ten minutes, and almost always free: the job reads the database first and
    # returns without a request unless some league has a round in play. Ten minutes is
    # chosen against what it is for — a member glancing at a score during the round —
    # rather than against a rate limit, because FotMob has none to protect.
    scheduler.add_job(
        run_live_scores,
        trigger="cron",
        # Two minutes clear of hourly lock/discovery/settlement work and of the :30
        # football sync, while preserving the ten-minute cadence.
        minute="2,12,22,32,42,52",
        id="live_scores",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=_FREQUENT_JOB_GRACE_SECONDS,
    )

    scheduler.add_job(
        run_sync_football_data,
        trigger="cron",
        hour=6,
        minute=30,  # twenty-five minutes behind discovery, so the fixture pool is already fresh
        timezone="Europe/London",
        id="sync_football_data",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=_INFREQUENT_JOB_GRACE_SECONDS,
    )
    scheduler.add_job(
        run_pick_reminders,
        trigger="cron",
        # Hourly at :15 — Batch 76. Clear of `open_gameweeks` at :01 and the lock sweep at
        # :00 so the three never interleave. Daily at 11:00 could not deliver a reminder
        # three hours before a deadline that moves with each league's window.
        minute=15,
        # **UTC, alone among the domain jobs** (Batch 147). On an hourly Europe/London
        # cron the October fall-back skips an hour: firing goes 23:15 UTC straight to
        # 01:15 UTC, because 00:15 occurs twice in local time and the trigger takes it
        # once. Every other job recovers from a skipped hour — a round locks an hour
        # late, discovery runs an hour late — but a reminder does not: its predicate is
        # a narrow window around a deadline three hours out, so a round locking roughly
        # 03:15-04:15 UTC that morning is simply never reminded.
        #
        # `gameweeks_due_a_reminder` already selects on the UTC lock instant, so the
        # wall clock was never load-bearing here; it only had to fire once an hour, and
        # UTC is the only zone in which "once an hour" is always true. The minute is
        # unchanged, and London's offsets are whole hours, so the :15/:01/:00 separation
        # from the other two hourly jobs holds exactly as before.
        timezone="UTC",
        id="pick_reminders",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=_HOURLY_JOB_GRACE_SECONDS,
    )
    scheduler.add_job(
        run_payment_notices,
        trigger="cron",
        # Every ten minutes — Batch 213. :07 and its tens are free: live scores take :x2,
        # and the hourly and daily jobs sit on :00, :01, :05, :15, :30 and :35.
        minute="7,17,27,37,47,57",
        timezone="UTC",
        id="payment_notices",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=_FREQUENT_JOB_GRACE_SECONDS,
    )
    scheduler.add_job(
        run_open_gameweeks,
        trigger="cron",
        minute=1,  # hourly, a minute clear of the lock sweep so the two never interleave
        timezone="Europe/London",
        id="open_gameweeks",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=_HOURLY_JOB_GRACE_SECONDS,
    )
    scheduler.add_job(
        run_lock_gameweeks,
        trigger="cron",
        minute=0,  # hourly: each round carries its own lock, this only decides when to look
        timezone="Europe/London",
        id="lock_gameweeks",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=_HOURLY_JOB_GRACE_SECONDS,
    )
    scheduler.add_job(
        run_settle_gameweeks,
        trigger="cron",
        hour="18,20,22",  # evening sweeps, every day — leagues may finish on any of them
        minute=5,  # after the hourly lock/open sweep, so a just-finished round is eligible
        timezone="Europe/London",
        id="settle_gameweeks",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=_INFREQUENT_JOB_GRACE_SECONDS,
    )
    # Batch 95. Registered only once the owner has switched it on, so a deployment without
    # a bucket schedules nothing and spends no egress. Monday 04:00 London is the owner's
    # choice (2026-09-25): clear of Sunday's 04:00 catalogue walk and of the 06:00 jobs, and
    # after the weekend's rounds have settled. A misfire grace of an hour, because a weekly
    # job that misses its second loses a week.
    if settings.backup_storage != "none":
        try:
            backup_target_from_settings(settings)
        except BackupTargetError as exc:
            # Said at boot as well as on Monday: a typo in a variable should surface on the
            # deploy that introduced it, not six days later.
            log.error("offsite backup is switched on but misconfigured", reason=str(exc))
        scheduler.add_job(
            run_offsite_backup,
            trigger="cron",
            day_of_week="mon",
            hour=4,
            minute=0,
            timezone="Europe/London",
            id="offsite_backup",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=_INFREQUENT_JOB_GRACE_SECONDS,
        )
    if settings.two_games_enabled:
        # A short catch-up pass covers Monday and missed runs without relying on
        # discovery or a fixture existing. Only exact enabled rollouts accrue.
        scheduler.add_job(
            run_weekly_dues,
            trigger="interval",
            minutes=1,
            id="weekly_dues",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=_FREQUENT_JOB_GRACE_SECONDS,
        )
        scheduler.add_job(
            run_two_game_settlement,
            trigger="interval",
            minutes=1,
            id="two_game_settlement",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=_FREQUENT_JOB_GRACE_SECONDS,
        )
        scheduler.add_job(
            run_two_game_discovery,
            trigger="interval",
            minutes=1,
            id="two_game_discovery",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=_FREQUENT_JOB_GRACE_SECONDS,
        )
        # Batch 295: after the 06:30 football read and outside common quiet hours, on a
        # minute no other cron job uses.
        scheduler.add_job(
            run_cross_check_results,
            trigger="cron",
            hour=9,
            minute=45,
            timezone="Europe/London",
            id="cross_check_results",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=_INFREQUENT_JOB_GRACE_SECONDS,
        )
    # Batch 296: every job writes a row per run, and the watch learns each one's cadence.
    job_records.register(scheduler.get_jobs())
    return scheduler
