"""Alerts Settings page: manage notification channels, send test alerts, view delivery log."""

import pandas as pd
import streamlit as st
from dashboard.api_client import ApiClientError
from dashboard.ui_common import get_client, render_sidebar_controls

render_sidebar_controls()
st.header("Alerts & Notification Channels")

client = get_client()

with st.expander("Add Alert Channel", expanded=False):
    channel_type = st.selectbox("Channel Type", options=["slack", "webhook", "email"])
    with st.form("create_channel_form"):
        ch_name = st.text_input("Channel Name", placeholder="e.g. Ops Slack")
        enabled = st.checkbox("Enabled", value=True)
        config: dict[str, object] = {}

        if channel_type == "slack":
            slack_url = st.text_input(
                "Slack Webhook URL", placeholder="https://hooks.slack.com/services/..."
            )
            config = {"webhook_url": slack_url}
        elif channel_type == "webhook":
            webhook_url = st.text_input("Webhook URL", placeholder="https://example.com/webhook")
            config = {"url": webhook_url}
        else:
            recipients_raw = st.text_input(
                "Recipient Emails (comma-separated)", placeholder="oncall@example.com"
            )
            config = {"recipients": [r.strip() for r in recipients_raw.split(",") if r.strip()]}

        if st.form_submit_button("Create Channel", type="primary"):
            try:
                client.create_alert_channel(
                    {
                        "name": ch_name,
                        "channel_type": channel_type,
                        "config": config,
                        "enabled": enabled,
                    }
                )
                st.success(f"Created alert channel '{ch_name}'")
                st.rerun()
            except ApiClientError as exc:
                st.error(f"Could not create channel: {exc.message}")

st.subheader("Configured Channels")
try:
    channels = client.list_alert_channels().get("items", [])
except ApiClientError as exc:
    st.error(f"Failed to load alert channels: {exc.message}")
    channels = []

if not channels:
    st.info("No alert channels configured yet.")
else:
    for ch in channels:
        cid = int(ch["id"])
        with st.container(border=True):
            c_info, c_actions = st.columns([3, 2])
            state_txt = "Enabled" if ch["enabled"] else "Disabled"
            c_info.markdown(f"**{ch['name']}** (`{ch['channel_type']}` — {state_txt})")
            c_info.caption(str(ch["config"]))

            b1, b2, b3 = c_actions.columns(3)
            if b1.button("Send Test", key=f"test_ch_{cid}", use_container_width=True):
                try:
                    res = client.send_test_alert(cid)
                    if res["delivery_status"] == "sent":
                        st.success("Test alert delivered")
                    else:
                        st.warning(f"Delivery failed: {res.get('error_message')}")
                except ApiClientError as exc:
                    st.error(exc.message)

            toggle_label = "Disable" if ch["enabled"] else "Enable"
            if b2.button(toggle_label, key=f"toggle_ch_{cid}", use_container_width=True):
                try:
                    client.update_alert_channel(cid, {"enabled": not ch["enabled"]})
                    st.rerun()
                except ApiClientError as exc:
                    st.error(exc.message)

            if b3.button("Delete", key=f"del_ch_{cid}", use_container_width=True):
                try:
                    client.delete_alert_channel(cid)
                    st.rerun()
                except ApiClientError as exc:
                    st.error(exc.message)

st.divider()
st.subheader("Recent Alert Events")
try:
    events = client.list_alert_events(limit=50).get("items", [])
except ApiClientError as exc:
    st.error(f"Failed to load alert events: {exc.message}")
    events = []

if events:
    df_events = pd.DataFrame(
        [
            {
                "ID": ev["id"],
                "Sent At (UTC)": ev["sent_at"],
                "Channel ID": ev["channel_id"],
                "Incident ID": ev["incident_id"] or "—",
                "Type": ev["event_type"],
                "Status": ev["delivery_status"],
                "Error": ev["error_message"] or "",
            }
            for ev in events
        ]
    )
    st.dataframe(df_events, use_container_width=True, hide_index=True)
else:
    st.info("No alert events sent yet.")
