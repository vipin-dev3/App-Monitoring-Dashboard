"""Prometheus metrics for self-observability of PulseWatch."""

from prometheus_client import Counter, Gauge, Histogram

CHECKS_TOTAL = Counter(
    "pulsewatch_checks_total",
    "Total target health checks executed",
    labelnames=("target_id", "target_name", "outcome"),
)

CHECK_DURATION_SECONDS = Histogram(
    "pulsewatch_check_duration_seconds",
    "Duration of target checks in seconds",
    labelnames=("target_id", "target_name"),
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
)

ACTIVE_INCIDENTS_GAUGE = Gauge(
    "pulsewatch_active_incidents",
    "Current number of open incidents",
)

MONITORED_TARGETS_GAUGE = Gauge(
    "pulsewatch_monitored_targets",
    "Current number of targets by state",
    labelnames=("state",),
)

ALERTS_SENT_TOTAL = Counter(
    "pulsewatch_alerts_sent_total",
    "Total alert deliveries attempted",
    labelnames=("channel_type", "event_type", "delivery_status"),
)

API_REQUESTS_TOTAL = Counter(
    "pulsewatch_api_requests_total",
    "Total HTTP requests served by PulseWatch API",
    labelnames=("method", "path", "status_code"),
)
