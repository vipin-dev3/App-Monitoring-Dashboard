"""Incidents page: filterable incident history by status, target, and date range."""

from datetime import UTC, datetime, time

import pandas as pd
import streamlit as st
from dashboard.api_client import ApiClientError
from dashboard.ui_common import format_duration, get_client, render_sidebar_controls

render_sidebar_controls()
st.header("Incidents")

client = get_client()

try:
    targets = client.list_targets(limit=200).get("items", [])
except ApiClientError as exc:
    st.error(f"Failed to load targets: {exc.message}")
    targets = []

f1, f2, f3, f4 = st.columns(4)
status_filter = f1.selectbox("Status", options=["All", "open", "resolved"])
target_options = {"All Targets": None} | {t["name"]: int(t["id"]) for t in targets}
selected_target_name = f2.selectbox("Target", options=list(target_options.keys()))
use_date_filter = f3.checkbox("Filter by Start Date", value=False)
start_date_val = f4.date_input("From Date", disabled=not use_date_filter)

start_iso: str | None = None
if use_date_filter and start_date_val is not None:
    start_dt = datetime.combine(start_date_val, time.min, tzinfo=UTC)
    start_iso = start_dt.isoformat()

try:
    resp = client.list_incidents(
        status=None if status_filter == "All" else status_filter,
        target_id=target_options[selected_target_name],
        start_date=start_iso,
        limit=200,
    )
    items = resp.get("items", [])
except ApiClientError as exc:
    st.error(f"Failed to load incidents: {exc.message}")
    items = []

if not items:
    st.success("No incidents match the current filters.")
else:
    df = pd.DataFrame(
        [
            {
                "ID": inc["id"],
                "Target": inc["target_name"],
                "Status": "🔴 OPEN" if inc["status"] == "open" else "🟢 RESOLVED",
                "Started (UTC)": inc["started_at"],
                "Resolved (UTC)": inc["resolved_at"] or "Ongoing",
                "Duration": format_duration(inc["duration_seconds"]),
                "Failures": inc["failure_count"],
                "Cause": inc["cause"],
            }
            for inc in items
        ]
    )
    st.dataframe(df, use_container_width=True, hide_index=True)
