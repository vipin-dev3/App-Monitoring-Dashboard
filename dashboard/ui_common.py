"""Shared Streamlit sidebar controls, styling helpers, and API client factory."""

import os

import streamlit as st

from dashboard.api_client import PulseWatchClient

STATE_BADGES: dict[str, tuple[str, str]] = {
    "ok": ("🟢 OK", "#16a34a"),
    "degraded": ("🟡 DEGRADED", "#ca8a04"),
    "down": ("🔴 DOWN", "#dc2626"),
    "paused": ("⚪ PAUSED", "#6b7280"),
}


def get_client() -> PulseWatchClient:
    """Build a PulseWatchClient configured from sidebar state or environment variables."""
    default_url = os.getenv("API_BASE_URL", "http://localhost:8000")
    default_key = os.getenv("API_KEY", "change-me-in-production")

    api_url = str(st.session_state.get("api_base_url", default_url))
    api_key = str(st.session_state.get("api_key", default_key))
    return PulseWatchClient(base_url=api_url, api_key=api_key)


def render_sidebar_controls() -> tuple[str, int | None]:
    """Render shared sidebar settings: window selector, auto-refresh, and API settings."""
    default_url = os.getenv("API_BASE_URL", "http://localhost:8000")
    default_key = os.getenv("API_KEY", "change-me-in-production")
    default_refresh = int(os.getenv("DASHBOARD_REFRESH_SECONDS", "30"))

    with st.sidebar:
        st.title("PulseWatch")
        st.caption("Uptime & API Monitoring")

        window = st.selectbox(
            "Time Range",
            options=["24h", "7d", "30d"],
            index=0,
            key="selected_window",
        )

        refresh_options = {"Off": None, "15s": 15, "30s": 30, "60s": 60}
        default_label = next(
            (lbl for lbl, sec in refresh_options.items() if sec == default_refresh),
            "30s",
        )
        refresh_label = st.selectbox(
            "Auto-Refresh",
            options=list(refresh_options.keys()),
            index=list(refresh_options.keys()).index(default_label),
            key="refresh_label",
        )
        refresh_seconds = refresh_options[refresh_label]

        with st.expander("API Connection", expanded=False):
            st.text_input("API Base URL", value=default_url, key="api_base_url")
            st.text_input("Write API Key", value=default_key, type="password", key="api_key")

        if st.button("Refresh Now", use_container_width=True):
            st.rerun()

    return str(window), refresh_seconds


def format_state_badge(state: str, *, enabled: bool = True) -> str:
    """Return an emoji-prefixed status label for display."""
    key = "paused" if not enabled else state.lower()
    label, _ = STATE_BADGES.get(key, ("⚪ UNKNOWN", "#6b7280"))
    return label


def format_duration(seconds: float) -> str:
    """Format duration in seconds into a human-readable string."""
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h {minutes}m {secs}s"
    if minutes > 0:
        return f"{minutes}m {secs}s"
    return f"{secs}s"
