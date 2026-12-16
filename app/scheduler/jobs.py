"""Scheduled target check execution, target sync, and retention maintenance jobs."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.alerting.dispatcher import AlertDispatcher
from app.checker.client import CheckOutput, HttpChecker, TargetProbe
from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.db.models import CheckResult, Target
from app.services.incident_service import IncidentStateMachine
from app.services.retention_service import RetentionService

logger = get_logger(__name__)

ResultHook = Callable[[AsyncSession, Target, CheckOutput], Awaitable[None]]


@dataclass(slots=True, frozen=True)
class _ScheduledTargetMeta:
    interval_seconds: int


class MonitorScheduler:
    """Manages per-target interval jobs with jitter and non-blocking concurrency."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        checker: HttpChecker | None = None,
        retention_service: RetentionService | None = None,
        settings: Settings | None = None,
        result_hook: ResultHook | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings or get_settings()
        self._checker = checker or HttpChecker(
            retries=self._settings.check_default_retries,
            backoff_seconds=self._settings.check_retry_backoff_seconds,
        )
        self._retention_service = retention_service or RetentionService()
        self._incident_sm = IncidentStateMachine(settings=self._settings)
        self._alert_dispatcher = AlertDispatcher(settings=self._settings)
        self._result_hook = result_hook or self._default_result_hook
        self._semaphore = asyncio.Semaphore(self._settings.check_concurrency)
        self._scheduled_targets: dict[int, _ScheduledTargetMeta] = {}
        self._scheduler = AsyncIOScheduler(
            timezone=UTC,
            job_defaults={
                "coalesce": True,
                "max_instances": 1,
                "misfire_grace_time": 30,
            },
        )

    @property
    def scheduled_target_ids(self) -> set[int]:
        """Return currently scheduled target IDs."""
        return set(self._scheduled_targets.keys())

    async def start(self) -> None:
        """Start APScheduler, sync active targets, and register maintenance jobs."""
        self._scheduler.add_job(
            self.sync_targets,
            trigger=IntervalTrigger(seconds=self._settings.scheduler_sync_interval_seconds),
            id="system:sync_targets",
            replace_existing=True,
        )
        self._scheduler.add_job(
            self.run_retention,
            trigger=IntervalTrigger(minutes=self._settings.retention_rollup_interval_minutes),
            id="system:retention",
            replace_existing=True,
        )
        self._scheduler.start()
        await self.sync_targets()
        logger.info("MonitorScheduler started")

    async def shutdown(self) -> None:
        """Gracefully shut down the scheduler."""
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            logger.info("MonitorScheduler stopped")

    async def sync_targets(self) -> None:
        """Synchronize APScheduler jobs with enabled targets in the database."""
        try:
            async with self._session_factory() as session:
                rows = list(
                    (await session.execute(select(Target).where(Target.enabled.is_(True))))
                    .scalars()
                    .all()
                )
        except Exception as exc:
            logger.exception("Failed to sync targets from database", extra={"error": str(exc)})
            return

        active_by_id = {t.id: t for t in rows}

        # Remove jobs for deleted or paused targets
        for target_id in list(self._scheduled_targets.keys()):
            if target_id not in active_by_id:
                self._remove_target_job(target_id)

        # Add new jobs or reschedule updated intervals
        for target_id, target in active_by_id.items():
            current_meta = self._scheduled_targets.get(target_id)
            if current_meta is None or current_meta.interval_seconds != target.interval_seconds:
                self._upsert_target_job(target)

    def _upsert_target_job(self, target: Target) -> None:
        job_id = f"target:{target.id}"
        jitter = min(self._settings.scheduler_jitter_seconds, max(0, target.interval_seconds // 2))
        self._scheduler.add_job(
            self.execute_target_check,
            trigger=IntervalTrigger(seconds=target.interval_seconds, jitter=jitter),
            args=[target.id],
            id=job_id,
            replace_existing=True,
            next_run_time=datetime.now(UTC),
        )
        self._scheduled_targets[target.id] = _ScheduledTargetMeta(
            interval_seconds=target.interval_seconds
        )
        logger.info(
            "Scheduled target check job",
            extra={
                "target_id": target.id,
                "target_name": target.name,
                "interval_seconds": target.interval_seconds,
                "jitter_seconds": jitter,
            },
        )

    def _remove_target_job(self, target_id: int) -> None:
        job_id = f"target:{target_id}"
        if self._scheduler.get_job(job_id) is not None:
            self._scheduler.remove_job(job_id)
        self._scheduled_targets.pop(target_id, None)
        logger.info("Removed target check job", extra={"target_id": target_id})

    async def execute_target_check(self, target_id: int) -> CheckOutput | None:
        """Run a single check for ``target_id`` under the concurrency semaphore."""
        async with self._semaphore:
            try:
                async with self._session_factory() as session:
                    target = (
                        await session.execute(select(Target).where(Target.id == target_id))
                    ).scalar_one_or_none()
                    if target is None or not target.enabled:
                        return None

                    probe = TargetProbe(
                        id=target.id,
                        name=target.name,
                        url=target.url,
                        method=target.method,
                        headers=dict(target.headers),
                        expected_status=target.expected_status,
                        keyword=target.keyword,
                        timeout_seconds=target.timeout_seconds,
                    )

                # Execute network probe outside open DB transaction so slow checks never hold locks
                output = await self._checker.check(probe)

                async with self._session_factory() as session:
                    target = (
                        await session.execute(select(Target).where(Target.id == target_id))
                    ).scalar_one_or_none()
                    if target is None:
                        return output

                    db_result = CheckResult(
                        target_id=target.id,
                        timestamp=output.timestamp,
                        status_code=output.status_code,
                        response_time_ms=output.response_time_ms,
                        dns_time_ms=output.dns_time_ms,
                        connect_time_ms=output.connect_time_ms,
                        success=output.success,
                        error_type=output.error_type,
                        error_message=output.error_message,
                        ssl_days_remaining=output.ssl_days_remaining,
                    )
                    session.add(db_result)
                    target.last_checked_at = output.timestamp

                    if self._result_hook is not None:
                        await self._result_hook(session, target, output)

                    await session.commit()

                logger.info(
                    "Target check completed",
                    extra={
                        "target_id": target_id,
                        "success": output.success,
                        "status_code": output.status_code,
                        "response_time_ms": output.response_time_ms,
                    },
                )
                return output
            except Exception as exc:
                logger.exception(
                    "Unhandled error while executing target check",
                    extra={"target_id": target_id, "error": str(exc)},
                )
                return None

    async def _default_result_hook(
        self,
        session: AsyncSession,
        target: Target,
        output: CheckOutput,
    ) -> None:
        outcome = await self._incident_sm.process_check_result(session, target, output)
        await self._alert_dispatcher.dispatch_for_transition(session, target, outcome)

    async def run_retention(self) -> None:
        """Execute hourly rollup aggregation and old raw result pruning."""
        try:
            async with self._session_factory() as session:
                await self._retention_service.run_maintenance(session)
        except Exception as exc:
            logger.exception("Retention job failed", extra={"error": str(exc)})
