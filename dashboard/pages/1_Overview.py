"""Overview page: global status banner, KPI cards, and per-target live status grid."""

import streamlit as st
from dashboard.api_client import ApiClientError
from dashboard.ui_common import format_state_badge, get_client, render_sidebar_controls

_, refresh_seconds = render_sidebar_controls()
st.header("Platform Overview")


def _render_overview_body() -> None:
    client = get_client()
    try:
        summary = client.get_summary()
    except ApiClientError as exc:
        st.error(f"Unable to load monitoring summary: {exc.message}")
        return

    overall = summary.get("overall_status", "healthy")
    if overall == "healthy":
        st.success("All Monitored Systems Operational")
    elif overall == "degraded":
        st.warning("Partial System Degradation Detected")
    else:
        st.error("Major Outage In Progress")

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Overall Uptime (24h)", f"{summary.get('overall_uptime_24h', 100.0):.2f}%")
    c2.metric("Avg Response Time (24h)", f"{summary.get('avg_response_time_24h_ms', 0.0):.1f} ms")
    c3.metric("Active Incidents", str(summary.get("active_incidents", 0)))
    c4.metric("Failed Requests (24h)", str(summary.get("failed_requests_24h", 0)))

    st.divider()
    st.subheader("Monitored Targets")

    targets = summary.get("targets", [])
    if not targets:
        st.info("No targets configured yet. Add one on the Targets Management page.")
        return

    cols_per_row = 3
    for idx in range(0, len(targets), cols_per_row):
        row_targets = targets[idx : idx + cols_per_row]
        cols = st.columns(cols_per_row)
        for col, item in zip(cols, row_targets, strict=False):
            with col.container(border=True):
                badge = format_state_badge(
                    str(item.get("current_state", "ok")),
                    enabled=bool(item.get("enabled", True)),
                )
                st.markdown(f"**{item['name']}**  \n{badge}")
                st.caption(item["url"])
                m1, m2 = st.columns(2)
                m1.metric("24h Uptime", f"{item['uptime_24h']:.2f}%")
                m2.metric("Avg Latency", f"{item['avg_response_time_24h_ms']:.1f} ms")
                ssl_days = item.get("ssl_days_remaining")
                ssl_text = f"{ssl_days}d" if ssl_days is not None else "N/A"
                status_text = item.get("last_status_code") or "—"
                st.caption(f"Last HTTP: {status_text} | SSL Expiry: {ssl_text}")


if refresh_seconds is not None:

    @st.fragment(run_every=refresh_seconds)
    def _auto_refresh_overview() -> None:
        _render_overview_body()

    _auto_refresh_overview()
else:
    _render_overview_body()
