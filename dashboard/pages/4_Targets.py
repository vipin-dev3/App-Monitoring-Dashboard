"""Targets Management page: create, edit, pause/resume, and delete monitored targets."""

import json

import streamlit as st
from dashboard.api_client import ApiClientError
from dashboard.ui_common import format_state_badge, get_client, render_sidebar_controls

render_sidebar_controls()
st.header("Targets Management")

client = get_client()

with st.expander("Add New Monitored Target", expanded=False):
    with st.form("create_target_form"):
        c1, c2 = st.columns(2)
        name = c1.text_input("Target Name", placeholder="e.g. Auth Service Health")
        url = c2.text_input("URL", placeholder="https://api.example.com/health")

        c3, c4, c5 = st.columns(3)
        method = c3.selectbox("HTTP Method", options=["GET", "POST", "HEAD", "PUT", "PATCH"])
        expected_status = int(
            c4.number_input("Expected Status", min_value=100, max_value=599, value=200)
        )
        keyword = c5.text_input("Response Keyword (optional)", placeholder="ok")

        c6, c7, c8 = st.columns(3)
        interval_seconds = int(
            c6.number_input("Interval (seconds)", min_value=5, max_value=86400, value=60)
        )
        timeout_seconds = float(
            c7.number_input("Timeout (seconds)", min_value=0.5, max_value=120.0, value=10.0)
        )
        tags_raw = c8.text_input("Tags (comma-separated)", placeholder="prod, core")

        headers_raw = st.text_area("Custom Headers (JSON object)", value="{}")
        submitted = st.form_submit_button("Create Target", type="primary")

    if submitted:
        try:
            parsed_headers = json.loads(headers_raw) if headers_raw.strip() else {}
            if not isinstance(parsed_headers, dict):
                raise ValueError("Headers must be a JSON object")
            tags = [t.strip() for t in tags_raw.split(",") if t.strip()]
            client.create_target(
                {
                    "name": name,
                    "url": url,
                    "method": method,
                    "headers": parsed_headers,
                    "expected_status": expected_status,
                    "keyword": keyword or None,
                    "interval_seconds": interval_seconds,
                    "timeout_seconds": timeout_seconds,
                    "tags": tags,
                }
            )
            st.success(f"Created target '{name}'")
            st.rerun()
        except (ValueError, ApiClientError) as exc:
            st.error(f"Could not create target: {exc}")

st.divider()

try:
    targets = client.list_targets(limit=200).get("items", [])
except ApiClientError as exc:
    st.error(f"Failed to load targets: {exc.message}")
    targets = []

if not targets:
    st.info("No monitored targets found.")
else:
    for target in targets:
        tid = int(target["id"])
        badge = format_state_badge(target["current_state"], enabled=bool(target["enabled"]))
        with st.container(border=True):
            top_left, top_right = st.columns([3, 2])
            top_left.markdown(
                f"**{target['name']}** — {badge}  \n`{target['method']}` {target['url']}"
            )
            top_left.caption(
                f"Interval: {target['interval_seconds']}s | Timeout: {target['timeout_seconds']}s | "
                f"Expected: HTTP {target['expected_status']} | Tags: {', '.join(target['tags']) or 'none'}"
            )

            b1, b2 = top_right.columns(2)
            if target["enabled"]:
                if b1.button("Pause", key=f"pause_{tid}", use_container_width=True):
                    try:
                        client.pause_target(tid)
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(exc.message)
            else:
                if b1.button("Resume", key=f"resume_{tid}", use_container_width=True):
                    try:
                        client.resume_target(tid)
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(exc.message)

            if b2.button("Delete", key=f"delete_{tid}", use_container_width=True):
                try:
                    client.delete_target(tid)
                    st.rerun()
                except ApiClientError as exc:
                    st.error(exc.message)

            with st.expander("Edit Target"), st.form(f"edit_form_{tid}"):
                ec1, ec2 = st.columns(2)
                new_name = ec1.text_input("Name", value=target["name"])
                new_url = ec2.text_input("URL", value=target["url"])
                ec3, ec4 = st.columns(2)
                new_interval = int(
                    ec3.number_input(
                        "Interval (s)",
                        min_value=5,
                        max_value=86400,
                        value=int(target["interval_seconds"]),
                    )
                )
                new_timeout = float(
                    ec4.number_input(
                        "Timeout (s)",
                        min_value=0.5,
                        max_value=120.0,
                        value=float(target["timeout_seconds"]),
                    )
                )
                if st.form_submit_button("Save Changes"):
                    try:
                        client.update_target(
                            tid,
                            {
                                "name": new_name,
                                "url": new_url,
                                "interval_seconds": new_interval,
                                "timeout_seconds": new_timeout,
                            },
                        )
                        st.success("Target updated")
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(exc.message)
