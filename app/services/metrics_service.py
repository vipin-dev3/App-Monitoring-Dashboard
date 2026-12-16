"""Check result querying and SLA/latency metrics computation service."""

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CheckResult, HourlyRollup
from app.schemas.common import TimeWindow
from app.schemas.result import LatencyStats, MetricsPoint, TargetMetricsResponse
from app.services.retention_service import compute_percentile, truncate_to_hour
from app.services.target_service import TargetService

_WINDOW_DELTAS: dict[TimeWindow, timedelta] = {
    TimeWindow.H24: timedelta(hours=24),
    TimeWindow.D7: timedelta(days=7),
    TimeWindow.D30: timedelta(days=30),
}


def compute_latency_stats(latencies_ms: list[float]) -> LatencyStats:
    """Compute avg, p50, p95, p99, min, and max response times from raw latencies."""
    if not latencies_ms:
        return LatencyStats()
    ordered = sorted(latencies_ms)
    return LatencyStats(
        avg_ms=round(sum(ordered) / len(ordered), 2),
        p50_ms=round(compute_percentile(ordered, 50.0), 2),
        p95_ms=round(compute_percentile(ordered, 95.0), 2),
        p99_ms=round(compute_percentile(ordered, 99.0), 2),
        min_ms=round(ordered[0], 2),
        max_ms=round(ordered[-1], 2),
    )


class MetricsService:
    """Queries check history and computes SLA, latency percentiles, and trend charts."""

    def __init__(self, target_service: TargetService | None = None) -> None:
        self._target_service = target_service or TargetService()

    async def list_results(
        self,
        session: AsyncSession,
        target_id: int,
        *,
        success: bool | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[CheckResult], int]:
        """Return paginated check results for a target ordered newest-first."""
        await self._target_service.get_target(session, target_id)

        base = select(CheckResult).where(CheckResult.target_id == target_id)
        count_stmt = (
            select(func.count()).select_from(CheckResult).where(CheckResult.target_id == target_id)
        )

        if success is not None:
            base = base.where(CheckResult.success.is_(success))
            count_stmt = count_stmt.where(CheckResult.success.is_(success))
        if start_time is not None:
            base = base.where(CheckResult.timestamp >= start_time)
            count_stmt = count_stmt.where(CheckResult.timestamp >= start_time)
        if end_time is not None:
            base = base.where(CheckResult.timestamp <= end_time)
            count_stmt = count_stmt.where(CheckResult.timestamp <= end_time)

        total = int((await session.execute(count_stmt)).scalar_one())
        rows = list(
            (
                await session.execute(
                    base.order_by(CheckResult.timestamp.desc(), CheckResult.id.desc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return rows, total

    async def get_target_metrics(
        self,
        session: AsyncSession,
        target_id: int,
        *,
        window: TimeWindow = TimeWindow.H24,
    ) -> TargetMetricsResponse:
        """Compute uptime %, latency percentiles, status distribution, and time series."""
        target = await self._target_service.get_target(session, target_id)
        now = datetime.now(UTC)
        since = now - _WINDOW_DELTAS[window]

        if window == TimeWindow.H24:
            return await self._metrics_from_raw(
                session, target_id=target.id, target_name=target.name, window=window, since=since
            )
        return await self._metrics_from_rollups_and_raw(
            session, target_id=target.id, target_name=target.name, window=window, since=since
        )

    async def _metrics_from_raw(
        self,
        session: AsyncSession,
        *,
        target_id: int,
        target_name: str,
        window: TimeWindow,
        since: datetime,
    ) -> TargetMetricsResponse:
        rows = list(
            (
                await session.execute(
                    select(CheckResult)
                    .where(CheckResult.target_id == target_id, CheckResult.timestamp >= since)
                    .order_by(CheckResult.timestamp.asc())
                )
            )
            .scalars()
            .all()
        )
        return self._build_response_from_rows(
            target_id=target_id, target_name=target_name, window=window, rows=rows
        )

    async def _metrics_from_rollups_and_raw(
        self,
        session: AsyncSession,
        *,
        target_id: int,
        target_name: str,
        window: TimeWindow,
        since: datetime,
    ) -> TargetMetricsResponse:
        rollups = list(
            (
                await session.execute(
                    select(HourlyRollup)
                    .where(
                        HourlyRollup.target_id == target_id,
                        HourlyRollup.bucket_hour >= truncate_to_hour(since),
                    )
                    .order_by(HourlyRollup.bucket_hour.asc())
                )
            )
            .scalars()
            .all()
        )
        rolled_hours = {truncate_to_hour(r.bucket_hour) for r in rollups}

        raw_rows = list(
            (
                await session.execute(
                    select(CheckResult)
                    .where(CheckResult.target_id == target_id, CheckResult.timestamp >= since)
                    .order_by(CheckResult.timestamp.asc())
                )
            )
            .scalars()
            .all()
        )

        # If no rollups exist yet, compute everything straight from raw rows
        if not rollups:
            return self._build_response_from_rows(
                target_id=target_id, target_name=target_name, window=window, rows=raw_rows
            )

        # Combine historical rollups with unrolled raw buckets
        unrolled_by_hour: dict[datetime, list[CheckResult]] = defaultdict(list)
        for row in raw_rows:
            hour = truncate_to_hour(row.timestamp)
            if hour not in rolled_hours:
                unrolled_by_hour[hour].append(row)

        total_checks = 0
        successful_checks = 0
        status_dist: Counter[str] = Counter()
        series: list[MetricsPoint] = []
        weighted_avg_sum = 0.0
        p50_values: list[float] = []
        p95_values: list[float] = []
        p99_values: list[float] = []
        min_values: list[float] = []
        max_values: list[float] = []

        for r in rollups:
            total_checks += r.total_checks
            successful_checks += r.success_count
            weighted_avg_sum += r.avg_response_time_ms * r.total_checks
            p50_values.append(r.p50_response_time_ms)
            p95_values.append(r.p95_response_time_ms)
            p99_values.append(r.p99_response_time_ms)
            min_values.append(r.min_response_time_ms)
            max_values.append(r.max_response_time_ms)
            for code, cnt in r.status_code_counts.items():
                status_dist[str(code)] += int(cnt)
            uptime = round((r.success_count / r.total_checks) * 100.0, 2) if r.total_checks else 0.0
            series.append(
                MetricsPoint(
                    bucket=truncate_to_hour(r.bucket_hour),
                    total_checks=r.total_checks,
                    successful_checks=r.success_count,
                    failed_checks=r.failed_count,
                    uptime_percentage=uptime,
                    avg_response_time_ms=r.avg_response_time_ms,
                    p95_response_time_ms=r.p95_response_time_ms,
                )
            )

        for bucket, bucket_rows in sorted(unrolled_by_hour.items()):
            stats = compute_latency_stats([row.response_time_ms for row in bucket_rows])
            cnt = len(bucket_rows)
            ok_cnt = sum(1 for row in bucket_rows if row.success)
            fail_cnt = cnt - ok_cnt
            total_checks += cnt
            successful_checks += ok_cnt
            weighted_avg_sum += stats.avg_ms * cnt
            p50_values.append(stats.p50_ms)
            p95_values.append(stats.p95_ms)
            p99_values.append(stats.p99_ms)
            min_values.append(stats.min_ms)
            max_values.append(stats.max_ms)
            for row in bucket_rows:
                key = str(row.status_code) if row.status_code is not None else "error"
                status_dist[key] += 1
            series.append(
                MetricsPoint(
                    bucket=bucket,
                    total_checks=cnt,
                    successful_checks=ok_cnt,
                    failed_checks=fail_cnt,
                    uptime_percentage=round((ok_cnt / cnt) * 100.0, 2),
                    avg_response_time_ms=stats.avg_ms,
                    p95_response_time_ms=stats.p95_ms,
                )
            )

        series.sort(key=lambda pt: pt.bucket)
        failed_checks = total_checks - successful_checks
        uptime_pct = round((successful_checks / total_checks) * 100.0, 2) if total_checks else 100.0
        error_rate = round((failed_checks / total_checks) * 100.0, 2) if total_checks else 0.0
        latest_ssl = next(
            (r.ssl_days_remaining for r in reversed(raw_rows) if r.ssl_days_remaining is not None),
            None,
        )

        # If raw rows exist in the window, compute exact percentiles from them when available
        if len(raw_rows) >= total_checks and raw_rows:
            latency = compute_latency_stats([r.response_time_ms for r in raw_rows])
        else:
            latency = LatencyStats(
                avg_ms=round(weighted_avg_sum / total_checks, 2) if total_checks else 0.0,
                p50_ms=round(compute_percentile(sorted(p50_values), 50.0), 2),
                p95_ms=round(compute_percentile(sorted(p95_values), 95.0), 2),
                p99_ms=round(compute_percentile(sorted(p99_values), 99.0), 2),
                min_ms=round(min(min_values), 2) if min_values else 0.0,
                max_ms=round(max(max_values), 2) if max_values else 0.0,
            )

        return TargetMetricsResponse(
            target_id=target_id,
            target_name=target_name,
            window=window,
            uptime_percentage=uptime_pct,
            error_rate_percentage=error_rate,
            total_checks=total_checks,
            successful_checks=successful_checks,
            failed_checks=failed_checks,
            latency=latency,
            status_code_distribution=dict(status_dist),
            latest_ssl_days_remaining=latest_ssl,
            series=series,
        )

    @staticmethod
    def _build_response_from_rows(
        *,
        target_id: int,
        target_name: str,
        window: TimeWindow,
        rows: list[CheckResult],
    ) -> TargetMetricsResponse:
        total = len(rows)
        successful = sum(1 for r in rows if r.success)
        failed = total - successful
        uptime_pct = round((successful / total) * 100.0, 2) if total else 100.0
        error_rate = round((failed / total) * 100.0, 2) if total else 0.0

        status_dist = Counter(
            str(r.status_code) if r.status_code is not None else "error" for r in rows
        )
        latency = compute_latency_stats([r.response_time_ms for r in rows])

        by_hour: dict[datetime, list[CheckResult]] = defaultdict(list)
        for row in rows:
            by_hour[truncate_to_hour(row.timestamp)].append(row)

        series: list[MetricsPoint] = []
        for bucket, bucket_rows in sorted(by_hour.items()):
            cnt = len(bucket_rows)
            ok_cnt = sum(1 for r in bucket_rows if r.success)
            stats = compute_latency_stats([r.response_time_ms for r in bucket_rows])
            series.append(
                MetricsPoint(
                    bucket=bucket,
                    total_checks=cnt,
                    successful_checks=ok_cnt,
                    failed_checks=cnt - ok_cnt,
                    uptime_percentage=round((ok_cnt / cnt) * 100.0, 2),
                    avg_response_time_ms=stats.avg_ms,
                    p95_response_time_ms=stats.p95_ms,
                )
            )

        latest_ssl = next(
            (r.ssl_days_remaining for r in reversed(rows) if r.ssl_days_remaining is not None),
            None,
        )

        return TargetMetricsResponse(
            target_id=target_id,
            target_name=target_name,
            window=window,
            uptime_percentage=uptime_pct,
            error_rate_percentage=error_rate,
            total_checks=total,
            successful_checks=successful,
            failed_checks=failed,
            latency=latency,
            status_code_distribution=dict(status_dist),
            latest_ssl_days_remaining=latest_ssl,
            series=series,
        )
