"""Target Detail page: response time chart, uptime trend, status code donut, checks, incidents."""

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from dashboard.api_client import ApiClientError
from dashboard.ui_common import (
    format_duration,
    format_state_badge,
    get_client,
    render_sidebar_controls,
)

window, refresh_seconds = render_sidebar_controls()
st.header("Target Detail & Performance")


def _render_target_detail() -> None:
    client = get_client()
    try:
        targets_resp = client.list_targets(limit=200)
        targets = targets_resp.get("items", [])
    except ApiClientError as exc:
        st.error(f"Failed to fetch targets: {exc.message}")
        return

    if not targets:
        st.info("No targets available yet.")
        return

    target_by_label = {f"{t['name']} ({t['url']})": t for t in targets}
    selected_label = st.selectbox("Select Target", options=list(target_by_label.keys()))
    target = target_by_label[selected_label]
    target_id = int(target["id"])

    badge = format_state_badge(target["current_state"], enabled=bool(target["enabled"]))
    st.markdown(f"### {target['name']} — {badge}")

    try:
        metrics = client.get_target_metrics(target_id, window=window)
        results = client.get_target_results(target_id, limit=50)
        incidents = client.list_incidents(target_id=target_id, limit=25)
    except ApiClientError as exc:
        st.error(f"Failed to load target telemetry: {exc.message}")
        return

    latency = metrics.get("latency", {})
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric(f"Uptime ({window})", f"{metrics['uptime_percentage']:.2f}%")
    k2.metric("Avg Latency", f"{latency.get('avg_ms', 0.0):.1f} ms")
    k3.metric("P95 Latency", f"{latency.get('p95_ms', 0.0):.1f} ms")
    k4.metric("P99 Latency", f"{latency.get('p99_ms', 0.0):.1f} ms")
    k5.metric("Error Rate", f"{metrics['error_rate_percentage']:.2f}%")

    series = metrics.get("series", [])
    col_left, col_right = st.columns([2, 1])

    with col_left:
        if series:
            df_series = pd.DataFrame(series)
            fig_rt = go.Figure()
            fig_rt.add_trace(
                go.Scatter(
                    x=df_series["bucket"],
                    y=df_series["avg_response_time_ms"],
                    mode="lines+markers",
                    name="Avg (ms)",
                )
            )
            fig_rt.add_trace(
                go.Scatter(
                    x=df_series["bucket"],
                    y=df_series["p95_response_time_ms"],
                    mode="lines",
                    name="P95 (ms)",
                    line={"dash": "dot"},
                )
            )
            fig_rt.update_layout(
                title=f"Response Time Trend ({window})",
                xaxis_title="Time (UTC)",
                yaxis_title="Response Time (ms)",
                height=340,
            )
            st.plotly_chart(fig_rt, use_container_width=True)
        else:
            st.info("No time-series data recorded in this window.")

    with col_right:
        dist = metrics.get("status_code_distribution", {})
        if dist:
            df_dist = pd.DataFrame([{"Status": str(k), "Count": int(v)} for k, v in dist.items()])
            fig_donut = px.pie(
                df_dist,
                names="Status",
                values="Count",
                hole=0.55,
                title="HTTP Status Distribution",
            )
            fig_donut.update_layout(height=340)
            st.plotly_chart(fig_donut, use_container_width=True)
        else:
            st.info("No status code counts available.")

    if series:
        df_series = pd.DataFrame(series)
        fig_uptime = px.bar(
            df_series,
            x="bucket",
            y="uptime_percentage",
            title=f"Uptime Trend ({window})",
            labels={"bucket": "Time (UTC)", "uptime_percentage": "Uptime (%)"},
        )
        fig_uptime.update_yaxes(range=[0, 105])
        fig_uptime.update_layout(height=260)
        st.plotly_chart(fig_uptime, use_container_width=True)

    tab_checks, tab_incidents = st.tabs(["Recent Checks", "Incident Timeline"])
    with tab_checks:
        check_items = results.get("items", [])
        if check_items:
            df_checks = pd.DataFrame(check_items)[
                [
                    "timestamp",
                    "success",
                    "status_code",
                    "response_time_ms",
                    "dns_time_ms",
                    "connect_time_ms",
                    "ssl_days_remaining",
                    "error_type",
                    "error_message",
                ]
            ]
            st.dataframe(df_checks, use_container_width=True, hide_index=True)
        else:
            st.info("No check results recorded yet.")

    with tab_incidents:
        inc_items = incidents.get("items", [])
        if inc_items:
            rows = [
                {
                    "ID": inc["id"],
                    "Status": inc["status"].upper(),
                    "Started": inc["started_at"],
                    "Resolved": inc["resolved_at"] or "Ongoing",
                    "Duration": format_duration(inc["duration_seconds"]),
                    "Failures": inc["failure_count"],
                    "Cause": inc["cause"],
                }
                for inc in inc_items
            ]
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        else:
            st.success("No incidents recorded for this target.")


if refresh_seconds is not None:

    @st.fragment(run_every=refresh_seconds)
    def _auto_refresh_detail() -> None:
        _render_target_detail()

    _auto_refresh_detail()
else:
    _render_target_detail()
