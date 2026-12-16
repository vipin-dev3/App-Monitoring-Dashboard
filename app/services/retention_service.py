"""Hourly metric rollup aggregation and raw check result retention service."""

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import delete, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.models import CheckResult, HourlyRollup

logger = get_logger(__name__)


def compute_percentile(sorted_values: list[float], percentile: float) -> float:
    """Compute linear-interpolated percentile (0-100) from a pre-sorted list."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (percentile / 100.0) * (len(sorted_values) - 1)
    lower = int(rank)
    upper = min(lower + 1, len(sorted_values) - 1)
    weight = rank - lower
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * weight


def truncate_to_hour(dt: datetime) -> datetime:
    """Return UTC datetime truncated to the start of its hour."""
    aware = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return aware.replace(minute=0, second=0, microsecond=0)


class RetentionService:
    """Aggregates raw check results into hourly rollups and prunes expired raw records."""

    async def aggregate_hourly_rollups(
        self,
        session: AsyncSession,
        *,
        since: datetime | None = None,
        up_to: datetime | None = None,
    ) -> int:
        """Aggregate completed hourly buckets into ``hourly_rollups``.

        Returns the number of hourly rollup rows inserted or updated.
        """
        current_hour = truncate_to_hour(datetime.now(UTC))
        upper_bound = truncate_to_hour(up_to) if up_to is not None else current_hour

        stmt = select(CheckResult).where(CheckResult.timestamp < upper_bound)
        if since is not None:
            stmt = stmt.where(CheckResult.timestamp >= since)

        results = list((await session.execute(stmt)).scalars().all())
        if not results:
            return 0

        grouped: dict[tuple[int, datetime], list[CheckResult]] = defaultdict(list)
        for row in results:
            bucket = truncate_to_hour(row.timestamp)
            grouped[(row.target_id, bucket)].append(row)

        upserted = 0
        for (target_id, bucket_hour), rows in grouped.items():
            latencies = sorted(r.response_time_ms for r in rows)
            total = len(rows)
            success_count = sum(1 for r in rows if r.success)
            failed_count = total - success_count
            status_counts = Counter(
                str(r.status_code) if r.status_code is not None else "error" for r in rows
            )

            existing = (
                await session.execute(
                    select(HourlyRollup).where(
                        HourlyRollup.target_id == target_id,
                        HourlyRollup.bucket_hour == bucket_hour,
                    )
                )
            ).scalar_one_or_none()

            metrics_kwargs = {
                "total_checks": total,
                "success_count": success_count,
                "failed_count": failed_count,
                "avg_response_time_ms": round(sum(latencies) / total, 2),
                "p50_response_time_ms": round(compute_percentile(latencies, 50.0), 2),
                "p95_response_time_ms": round(compute_percentile(latencies, 95.0), 2),
                "p99_response_time_ms": round(compute_percentile(latencies, 99.0), 2),
                "min_response_time_ms": round(latencies[0], 2),
                "max_response_time_ms": round(latencies[-1], 2),
                "status_code_counts": dict(status_counts),
            }

            if existing is None:
                session.add(
                    HourlyRollup(target_id=target_id, bucket_hour=bucket_hour, **metrics_kwargs)
                )
            else:
                for field_name, value in metrics_kwargs.items():
                    setattr(existing, field_name, value)
            upserted += 1

        await session.flush()
        return upserted

    async def prune_old_results(
        self,
        session: AsyncSession,
        *,
        retention_days: int | None = None,
    ) -> int:
        """Delete raw ``check_results`` older than ``retention_days``."""
        settings = get_settings()
        days = retention_days if retention_days is not None else settings.retention_raw_days
        cutoff = datetime.now(UTC) - timedelta(days=days)

        result = cast(
            CursorResult[Any],
            await session.execute(delete(CheckResult).where(CheckResult.timestamp < cutoff)),
        )
        await session.flush()
        return int(result.rowcount or 0)

    async def run_maintenance(self, session: AsyncSession) -> tuple[int, int]:
        """Roll up recent completed hours and prune expired raw check results."""
        lookback = datetime.now(UTC) - timedelta(hours=24)
        rollups = await self.aggregate_hourly_rollups(session, since=lookback)
        pruned = await self.prune_old_results(session)
        await session.commit()
        logger.info(
            "Retention maintenance completed",
            extra={"rollups_upserted": rollups, "rows_pruned": pruned},
        )
        return rollups, pruned
