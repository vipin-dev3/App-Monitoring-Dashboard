# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-16

### Added
- Async SQLAlchemy 2.0 data model (`targets`, `check_results`, `hourly_rollups`, `incidents`, `alert_channels`, `alert_events`) with composite `(target_id, timestamp)` index and async Alembic initial migration.
- Async `HttpChecker` using `httpx` with per-target timeouts, exponential backoff retries, status & body keyword assertions, DNS/TCP/total latency capture, and non-blocking TLS certificate expiry inspection.
- `MonitorScheduler` powered by `AsyncIOScheduler` with per-target intervals, jitter, bounded concurrency, dynamic target synchronization, and automated hourly rollup & retention maintenance.
- Versioned FastAPI `/api/v1` REST backend with target CRUD + pause/resume, results & hybrid `24h`/`7d`/`30d` metrics, incident filtering, global summary, alert channels + test endpoint, `X-API-Key` write auth, structured JSON logs, `/health`, `/ready`, and Prometheus `/metrics`.
- `IncidentStateMachine` (`OK -> DEGRADED -> DOWN -> RECOVERED`) preventing transient flapping and `AlertDispatcher` with cooldown enforcement and recovery notifications for Email (SMTP), Slack webhooks, and generic HTTP webhooks.
- Multipage Streamlit + Plotly monitoring dashboard talking exclusively to FastAPI (`Overview`, `Target Detail`, `Incidents`, `Targets Management`, `Alerts Settings`) with auto-refresh.
- Idempotent seed script (`scripts/seed.py`), reproducible demo generator (`docs/generate_demo.py`), multi-stage Dockerfile, Docker Compose stack, Makefile, Dependabot, security scan (`pip-audit`), multi-OS CI matrix, and release workflow.
