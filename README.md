# PulseWatch

**End-to-end uptime & API monitoring platform with async probing, incident state-machine alerting, PostgreSQL rollups, FastAPI REST API, and a live Streamlit + Plotly dashboard.**

[![CI](https://github.com/vipin-dev3/App-Monitoring-Dashboard/actions/workflows/ci.yml/badge.svg)](https://github.com/vipin-dev3/App-Monitoring-Dashboard/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-v0.1.0-blue.svg)
![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13-blue.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)

PulseWatch solves the operational blind spot between basic ping tools and heavy SaaS APM suites: it monitors your HTTP/HTTPS APIs on independent intervals, filters transient network blips before paging on-call engineers, stores both high-resolution checks and hourly rollups in PostgreSQL, and serves live SLA telemetry over a clean REST API and interactive dashboard.

![PulseWatch Live Overview](docs/screenshots/pulsewatch_demo.png)

> Regenerate the demo visual and JSON transcripts anytime with `python -m docs.generate_demo`.

---

## Features

- **Async HTTP & TLS Probing**: Per-target timeout, retries with exponential backoff, expected HTTP status, optional response-body keyword assertion, custom headers, DNS/TCP connect/total latency capture, and HTTPS certificate expiry days remaining.
- **Non-Blocking Scheduler**: Independent per-target APScheduler jobs with jitter, bounded concurrency (`asyncio.Semaphore`), dynamic DB target syncing, and an automated hourly rollup + retention job.
- **Incident State Machine**: `OK -> DEGRADED -> DOWN -> RECOVERED` transitions requiring `N` consecutive failures before opening an incident (anti-flapping), plus cooldown-enforced `DOWN` alerts and immediate `RECOVERED` notifications.
- **Multi-Channel Alerting**: Email (SMTP via `aiosmtplib`), Slack webhooks, and generic JSON HTTP webhooks with delivery audit logging.
- **Versioned REST API (`/api/v1`)**: Full CRUD, pause/resume, pagination, filtering, uniform error envelopes, OpenAPI docs, `X-API-Key` write protection, `/health`, `/ready`, and Prometheus `/metrics`.
- **API-Only Streamlit Dashboard**: Overview grid, Target Detail Plotly charts (latency, uptime trend, status donut), Incidents explorer, Targets management, and Alerts configuration with auto-refresh.

---

## How It Works

```mermaid
flowchart LR
    S[APScheduler Worker] --> C[Async httpx + TLS Checker]
    C --> SM[Incident State Machine]
    SM --> A[Alert Dispatcher]
    A --> CH[SMTP / Slack / Webhook]
    C --> DB[(PostgreSQL\nchecks + hourly_rollups)]
    SM --> DB
    R[Retention & Rollup Job] --> DB
    API[FastAPI /api/v1] --> DB
    UI[Streamlit + Plotly Dashboard] --> API
    PROM[Prometheus Scraper] --> API
```

1. **Scheduler (`app/scheduler/worker.py`)** polls enabled targets on independent intervals with jitter so a slow target never blocks other checks.
2. **Checker (`app/checker/client.py`)** executes async `httpx` requests, validates status codes and optional body keywords, and inspects TLS certificates (`app/checker/ssl_check.py`).
3. **Incident State Machine (`app/services/incident_service.py`)** evaluates each check result: failures below threshold `N` mark a target `DEGRADED`; reaching `N` opens an `Incident` (`DOWN`) and triggers `AlertDispatcher`; recovery resolves the incident and sends a recovery alert.
4. **FastAPI (`app/main.py`)** exposes `/api/v1` endpoints backed by async SQLAlchemy services, while **Streamlit (`dashboard/app.py`)** consumes the REST API exclusively.

For deeper trade-offs (process separation, hybrid raw + rollup queries, state machine rules), see [docs/architecture.md](docs/architecture.md).

---

## Quick Start (< 60 Seconds)

### Option A: Docker Compose (Recommended)

```bash
git clone https://github.com/vipin-dev3/App-Monitoring-Dashboard.git
cd App-Monitoring-Dashboard
cp .env.example .env
docker compose up --build -d

# Seed realistic 14-day historical metrics, rollups, targets, and incidents
docker compose exec api python -m scripts.seed
```

Open:
- **Dashboard**: http://localhost:8501
- **Swagger / OpenAPI Docs**: http://localhost:8000/docs
- **Prometheus Metrics**: http://localhost:8000/metrics

### Option B: From Source (Python 3.12+)

```bash
git clone https://github.com/vipin-dev3/App-Monitoring-Dashboard.git
cd App-Monitoring-Dashboard
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env

# Apply Alembic migrations & seed sample data (requires PostgreSQL running)
alembic upgrade head
python -m scripts.seed

# Run API, scheduler worker, and dashboard in separate terminals
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
python -m app.scheduler.worker
streamlit run dashboard/app.py
```

---

## Sample API Usage

Read endpoints are open; write operations (`POST`, `PATCH`, `DELETE`) require `X-API-Key: <API_KEY>`.

### Create a Target

```bash
curl -s -X POST http://localhost:8000/api/v1/targets \
  -H "Content-Type: application/json" \
  -H "X-API-Key: change-me-in-production" \
  -d '{
    "name": "Core Auth API",
    "url": "https://auth.example.com/health",
    "expected_status": 200,
    "keyword": "ok",
    "interval_seconds": 30,
    "timeout_seconds": 5.0,
    "tags": ["prod", "auth"]
  }'
```

### Query Global Summary (`GET /api/v1/summary`)

Real captured output (see [docs/demo_outputs/summary.json](docs/demo_outputs/summary.json)):

```json
{
  "overall_status": "degraded",
  "total_targets": 5,
  "enabled_targets": 4,
  "ok_targets": 2,
  "degraded_targets": 1,
  "down_targets": 1,
  "paused_targets": 1,
  "active_incidents": 1,
  "overall_uptime_24h": 98.95,
  "avg_response_time_24h_ms": 129.22,
  "total_checks_24h": 475,
  "failed_requests_24h": 5
}
```

### Query Target Metrics (`GET /api/v1/targets/2/metrics?window=24h`)

Real captured output (see [docs/demo_outputs/target_metrics_24h.json](docs/demo_outputs/target_metrics_24h.json)):

```json
{
  "target_id": 2,
  "target_name": "Payments Gateway",
  "window": "24h",
  "uptime_percentage": 95.79,
  "error_rate_percentage": 4.21,
  "total_checks": 95,
  "successful_checks": 91,
  "failed_checks": 4,
  "latency": {
    "avg_ms": 122.3,
    "p50_ms": 110.4,
    "p95_ms": 136.23,
    "p99_ms": 427.61,
    "min_ms": 82.6,
    "max_ms": 436.67
  },
  "status_code_distribution": {
    "200": 91,
    "503": 4
  },
  "latest_ssl_days_remaining": 78
}
```

---

## API Endpoint Reference

| Method & Path | Auth | Description |
| --- | --- | --- |
| `GET /api/v1/targets` | Public | List targets (filter by `enabled`, `state`, `tag`, `search`) |
| `POST /api/v1/targets` | `X-API-Key` | Create a monitored target |
| `GET /api/v1/targets/{id}` | Public | Get target configuration and live state |
| `PATCH /api/v1/targets/{id}` | `X-API-Key` | Update target configuration |
| `DELETE /api/v1/targets/{id}` | `X-API-Key` | Delete target and cascaded history |
| `POST /api/v1/targets/{id}/pause` | `X-API-Key` | Pause scheduled checks |
| `POST /api/v1/targets/{id}/resume` | `X-API-Key` | Resume scheduled checks |
| `GET /api/v1/targets/{id}/results` | Public | Paginated raw check results |
| `GET /api/v1/targets/{id}/metrics?window=24h\|7d\|30d` | Public | SLA uptime, percentiles, status counts, and series |
| `GET /api/v1/incidents` | Public | Filter incidents by `status`, `target_id`, `start_date`, `end_date` |
| `GET /api/v1/summary` | Public | Global status banner, KPIs, and target cards |
| `GET /api/v1/alerts/channels` | Public | List notification channels |
| `POST /api/v1/alerts/channels` | `X-API-Key` | Create email, Slack, or webhook channel |
| `POST /api/v1/alerts/channels/{id}/test` | `X-API-Key` | Send test alert notification |
| `GET /api/v1/alerts/events` | Public | Alert delivery audit log |
| `GET /health`, `GET /ready`, `GET /metrics` | Public | Liveness, DB readiness, and Prometheus metrics |

---

## Configuration Reference

All variables are documented in [.env.example](.env.example):

| Variable | Default | Description |
| --- | --- | --- |
| `APP_ENV` | `development` | Environment (`development`, `staging`, `production`, `test`) |
| `LOG_LEVEL` | `INFO` | Structured JSON logging level |
| `API_KEY` | `change-me-in-production` | Required `X-API-Key` header for write endpoints |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | `pulsewatch` | PostgreSQL container credentials |
| `DATABASE_URL` | `postgresql+asyncpg://...` | Async SQLAlchemy database URL |
| `CHECK_CONCURRENCY` | `50` | Maximum concurrent probe coroutines |
| `CHECK_DEFAULT_RETRIES` | `2` | Retries on transport or 5xx errors |
| `CHECK_RETRY_BACKOFF_SECONDS` | `0.5` | Base exponential backoff delay between retries |
| `SCHEDULER_JITTER_SECONDS` | `3` | Random trigger jitter per target job |
| `INCIDENT_FAILURE_THRESHOLD` | `3` | Consecutive failures before `DOWN` & alert |
| `ALERT_COOLDOWN_SECONDS` | `300` | Cooldown window between repeat `DOWN` alerts |
| `RETENTION_RAW_DAYS` | `30` | Days before raw `check_results` rows are pruned |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USE_TLS` | `localhost` / `587` / `true` | Default SMTP settings for email alerts |
| `API_BASE_URL` | `http://localhost:8000` | FastAPI URL consumed by the Streamlit UI |
| `DASHBOARD_REFRESH_SECONDS` | `30` | Default UI auto-refresh cadence |

---

## Project Structure

```text
├── .github/                  # CI matrix, release workflow, Dependabot, issue & PR templates
├── app/
│   ├── alerting/             # Notification channel senders (SMTP, Slack, Webhook) & cooldown dispatcher
│   ├── api/                  # FastAPI dependencies, /api/v1 router, and thin route handlers
│   ├── checker/              # Async httpx probe engine (retries, keyword check, timings) & SSL inspector
│   ├── core/                 # Settings, structured JSON logging, Prometheus metrics, API-key auth, errors
│   ├── db/                   # SQLAlchemy 2.0 DeclarativeBase, async engine/session, ORM models
│   ├── scheduler/            # APScheduler job manager & standalone worker process
│   ├── schemas/              # Pydantic v2 request/response DTOs & OpenAPI examples
│   ├── services/             # Business logic (targets, metrics, incidents, summary, retention, alerts)
│   └── main.py               # FastAPI factory, middleware, /health, /ready, /metrics
├── dashboard/
│   ├── api_client.py         # HTTP-only client talking to FastAPI
│   ├── app.py                # Streamlit multipage navigation entrypoint
│   ├── ui_common.py          # Shared sidebar controls & formatters
│   └── pages/                # Overview, Target Detail, Incidents, Targets Management, Alerts Settings
├── docs/
│   ├── architecture.md       # Design decisions, state machine semantics & trade-offs
│   ├── generate_demo.py      # Reproducible script that generates demo JSONs and screenshots
│   ├── demo_outputs/         # Real captured JSON responses from FastAPI
│   └── screenshots/          # Generated overview visual from live API responses
├── migrations/               # Async Alembic migration environment & initial schema
├── scripts/
│   ├── entrypoint.sh         # Docker entrypoint for api / scheduler / dashboard roles
│   └── seed.py               # Idempotent realistic data seeder
├── tests/
│   ├── unit/                 # Unit tests for checker, state machine, metrics, alerting, scheduler, seed
│   └── integration/          # End-to-end API integration tests
├── .env.example              # Documented environment template
├── .editorconfig             # Cross-editor formatting rules
├── .pre-commit-config.yaml   # Ruff + mypy pre-commit hooks
├── docker-compose.yml        # Postgres, API, scheduler, and dashboard stack
├── Dockerfile                # Multi-stage non-root Python 3.12 image
├── Makefile                  # Developer workflow shortcuts
├── pyproject.toml            # Packaging, Ruff, mypy, pytest & coverage config
└── requirements.txt          # Pinned runtime dependencies
```

---

## Tech Stack & Dependencies

Pinned runtime versions are tracked in [requirements.txt](requirements.txt):

| Dependency | Version | Why It Was Chosen |
| --- | --- | --- |
| `fastapi` / `starlette` | `0.168.1` / `1.10.0` | High-performance async REST framework with automatic OpenAPI 3.1 docs |
| `uvicorn` | `0.58.0` | ASGI server for FastAPI with graceful lifespan handling |
| `pydantic` / `pydantic-settings` | `2.14.4` / `2.16.4` | Strict request/response validation and typed `.env` configuration |
| `SQLAlchemy` / `asyncpg` | `2.0.59` / `0.32.0` | Modern typed async ORM paired with high-throughput PostgreSQL driver |
| `alembic` | `1.20.1` | Versioned schema migrations with async engine support |
| `httpx` | `0.29.0` | Async HTTP client with granular timeouts, custom transports, and trace hooks |
| `APScheduler` | `3.11.3` | Per-target interval scheduling with jitter and max-instance safeguards |
| `aiosmtplib` | `5.1.3` | Non-blocking async SMTP delivery for email alerts |
| `prometheus_client` | `0.27.0` | Native `/metrics` exposition for self-monitoring the monitor |
| `streamlit` / `plotly` / `pandas` | `1.68.0` / `5.24.1` / `2.3.3` | Rapid multipage monitoring UI and interactive time-series/donut charts |

---

## Testing & Quality

```bash
make lint        # ruff check . && ruff format --check .
make typecheck   # mypy app dashboard scripts tests
make test        # pytest --cov=app --cov-report=term-missing --cov-fail-under=80
pip-audit        # dependency vulnerability scan
```

Latest verified test run: **28/28 passed**, **83.01% statement coverage** across `app/`, `0` Ruff errors, `0` mypy errors across 69 files.

---

## Roadmap

- Public read-only status page
- Multi-step synthetic API workflows (authenticate -> call endpoint)
- Scheduled maintenance windows that suppress alerts
- Rolling z-score anomaly detection on response latency

---

## Contributing & License

Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md) for setup, coding standards, and Conventional Commit guidelines, and [SECURITY.md](SECURITY.md) for responsible vulnerability reporting.

Released under the [MIT License](LICENSE).
