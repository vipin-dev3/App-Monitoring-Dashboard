# PulseWatch Architecture

## Overview

PulseWatch separates ingestion/probing, persistence, REST serving, alerting, and UI rendering into cleanly decoupled layers so each component can be scaled, tested, and restarted independently.

```
APScheduler Worker ──▶ Async HTTP/TLS Checker ──▶ Incident State Machine ──▶ Alert Dispatcher
                                │                                                  │
                                ▼                                                  ▼
                           PostgreSQL ◀── FastAPI REST API ◀── Streamlit Dashboard  Slack / Email / Webhook
```

## Key Design Decisions & Trade-offs

### 1. Dedicated Scheduler Worker Process
- **Decision**: Run `MonitorScheduler` (`app/scheduler/worker.py`) as a dedicated container/process separate from the Uvicorn API server.
- **Trade-off**: Slightly more deployment topology (one extra service in `docker-compose.yml`), but prevents duplicate check execution when scaling the FastAPI API across multiple Uvicorn/Gunicorn workers.
- **Non-blocking Execution**: Each target is scheduled as an independent `AsyncIOScheduler` job with `max_instances=1`, `coalesce=True`, and configurable jitter (`SCHEDULER_JITTER_SECONDS`). Probing runs under a bounded `asyncio.Semaphore` outside open DB transactions so slow or timing-out targets never hold database locks or stall other checks.

### 2. Hybrid Raw + Hourly Rollup Metrics
- **Decision**: Keep high-resolution raw results in `check_results` (indexed on `(target_id, timestamp)`) while a periodic `RetentionService` job aggregates completed hours into `hourly_rollups` and prunes raw data older than `RETENTION_RAW_DAYS`.
- **Trade-off**: Long-range queries (`7d`, `30d`) combine pre-aggregated `hourly_rollups` with any unrolled raw rows from the current partial hour. This avoids full-table scans over millions of raw rows while keeping dashboards fresh down to the latest check.

### 3. Incident State Machine & Anti-Flapping
- **Decision**: Targets follow `OK -> DEGRADED -> DOWN -> RECOVERED -> OK`:
  - `1 .. (N - 1)` consecutive failures move the target to `DEGRADED` without creating an incident or paging operators.
  - Reaching `N` consecutive failures transitions the target to `DOWN`, opens an `Incident`, and dispatches `DOWN` alerts.
  - `AlertDispatcher` enforces `ALERT_COOLDOWN_SECONDS` per incident so sustained outages do not flood Slack or SMTP.
  - First success after `DOWN` resolves the incident, sets `resolved_at`, returns the target to `OK`, and sends a `RECOVERED` notification immediately (bypassing down-alert cooldown).

### 4. API-Only Dashboard Boundary
- **Decision**: `dashboard/` communicates strictly with FastAPI via `PulseWatchClient` (`dashboard/api_client.py`) and never imports `app.db` or opens SQLAlchemy sessions.
- **Trade-off**: Adds an HTTP hop for UI refreshes, in exchange for a single source of truth for validation, authentication (`X-API-Key`), metrics computation, and clean network/container isolation.

### 5. Observability & Resilience
- Structured single-line JSON logs (`app/core/logging.py`) with `X-Request-ID` correlation across requests.
- Self-monitoring Prometheus metrics exposed at `GET /metrics` (`pulsewatch_checks_total`, `pulsewatch_check_duration_seconds`, `pulsewatch_active_incidents`, `pulsewatch_monitored_targets`, `pulsewatch_alerts_sent_total`, `pulsewatch_api_requests_total`).
- Separate `/health` (liveness) and `/ready` (DB connectivity) probes for container orchestrators.
