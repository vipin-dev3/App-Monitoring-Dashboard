"""Streamlit multipage entrypoint for the PulseWatch monitoring dashboard."""

import streamlit as st

st.set_page_config(
    page_title="PulseWatch — Uptime & API Monitor",
    page_icon="📡",
    layout="wide",
    initial_sidebar_state="expanded",
)

pages = [
    st.Page("pages/1_Overview.py", title="Overview", icon="📊", default=True),
    st.Page("pages/2_Target_Detail.py", title="Target Detail", icon="🎯"),
    st.Page("pages/3_Incidents.py", title="Incidents", icon="🚨"),
    st.Page("pages/4_Targets.py", title="Targets Management", icon="⚙️"),
    st.Page("pages/5_Alerts.py", title="Alerts Settings", icon="🔔"),
]

navigation = st.navigation(pages)
navigation.run()
