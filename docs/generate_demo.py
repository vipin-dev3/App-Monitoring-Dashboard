"""Reproducible demo asset generator for PulseWatch.

Boots an isolated FastAPI instance seeded via ``scripts.seed.seed_database``,
captures real REST JSON responses into ``docs/demo_outputs/``, and renders a
visual summary card from those live responses into ``docs/screenshots/``.
"""

import asyncio
import json
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import httpx
from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.session import get_db_session
from app.main import create_app
from PIL import Image, ImageDraw, ImageFont
from scripts.seed import seed_database
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

ROOT_DIR = Path(__file__).resolve().parent.parent
DEMO_OUTPUTS_DIR = ROOT_DIR / "docs" / "demo_outputs"
SCREENSHOTS_DIR = ROOT_DIR / "docs" / "screenshots"


def _load_font(size: int, *, bold: bool = False) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    candidates = (
        ["C:/Windows/Fonts/segoeuib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
        if bold
        else ["C:/Windows/Fonts/segoeui.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    )
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def _render_dashboard_visual(
    summary: dict[str, Any],
    metrics: dict[str, Any],
    incidents: dict[str, Any],
    output_path: Path,
) -> None:
    width, height = 1280, 760
    img = Image.new("RGB", (width, height), "#0f172a")
    draw = ImageDraw.Draw(img)

    f_title = _load_font(28, bold=True)
    f_sub = _load_font(15)
    f_h2 = _load_font(18, bold=True)
    f_kpi = _load_font(26, bold=True)
    f_body = _load_font(14)
    f_small = _load_font(12)

    # Header
    draw.rectangle([0, 0, width, 74], fill="#1e293b")
    draw.text((32, 16), "PulseWatch — Live Platform Overview", fill="#f8fafc", font=f_title)
    draw.text(
        (32, 48),
        "Generated directly from FastAPI /api/v1/summary, /metrics & /incidents",
        fill="#94a3b8",
        font=f_small,
    )

    status_map = {
        "healthy": ("ALL SYSTEMS OPERATIONAL", "#16a34a"),
        "degraded": ("PARTIAL DEGRADATION DETECTED", "#ca8a04"),
        "major_outage": ("MAJOR OUTAGE IN PROGRESS", "#dc2626"),
    }
    banner_txt, banner_color = status_map.get(
        str(summary.get("overall_status", "degraded")), ("MONITORING ACTIVE", "#3b82f6")
    )
    draw.rounded_rectangle([width - 330, 18, width - 32, 56], radius=8, fill=banner_color)
    draw.text((width - 314, 28), banner_txt, fill="#ffffff", font=f_sub)

    # KPI Cards
    kpis = [
        ("Overall Uptime (24h)", f"{summary['overall_uptime_24h']:.2f}%", "#38bdf8"),
        ("Avg Response Time", f"{summary['avg_response_time_24h_ms']:.1f} ms", "#a78bfa"),
        ("Active Incidents", str(summary["active_incidents"]), "#f87171"),
        ("Failed Requests (24h)", str(summary["failed_requests_24h"]), "#fbbf24"),
    ]
    card_w = 285
    for idx, (label, val, accent) in enumerate(kpis):
        x0 = 32 + idx * (card_w + 25)
        draw.rounded_rectangle(
            [x0, 96, x0 + card_w, 186], radius=10, fill="#1e293b", outline="#334155"
        )
        draw.text((x0 + 18, 110), label, fill="#94a3b8", font=f_small)
        draw.text((x0 + 18, 134), val, fill=accent, font=f_kpi)

    # Monitored Targets Grid
    draw.text((32, 206), "Monitored Targets", fill="#e2e8f0", font=f_h2)
    targets = summary.get("targets", [])[:4]
    t_w = 285
    state_colors = {"ok": "#22c55e", "degraded": "#eab308", "down": "#ef4444", "paused": "#64748b"}
    for idx, item in enumerate(targets):
        x0 = 32 + idx * (t_w + 25)
        draw.rounded_rectangle(
            [x0, 238, x0 + t_w, 378], radius=10, fill="#1e293b", outline="#334155"
        )
        state_key = "paused" if not item["enabled"] else str(item["current_state"]).lower()
        badge_color = state_colors.get(state_key, "#64748b")
        draw.ellipse([x0 + 18, 256, x0 + 30, 268], fill=badge_color)
        draw.text((x0 + 38, 252), str(item["name"])[:24], fill="#f8fafc", font=f_sub)
        draw.text((x0 + 18, 278), str(item["url"])[:34], fill="#64748b", font=f_small)
        draw.text((x0 + 18, 308), f"Uptime: {item['uptime_24h']:.2f}%", fill="#cbd5e1", font=f_body)
        draw.text(
            (x0 + 18, 330),
            f"Avg: {item['avg_response_time_24h_ms']:.1f} ms | SSL: {item.get('ssl_days_remaining') or 'N/A'}d",
            fill="#94a3b8",
            font=f_small,
        )
        draw.text((x0 + 18, 350), f"State: {state_key.upper()}", fill=badge_color, font=f_small)

    # Left bottom: Latency Trend chart for selected target
    draw.rounded_rectangle([32, 404, 760, 728], radius=10, fill="#1e293b", outline="#334155")
    t_name = metrics.get("target_name", "Target")
    lat = metrics.get("latency", {})
    draw.text(
        (50, 420),
        f"Response Time Trend — {t_name} (Avg {lat.get('avg_ms', 0):.1f}ms / P95 {lat.get('p95_ms', 0):.1f}ms)",
        fill="#e2e8f0",
        font=f_h2,
    )
    series = metrics.get("series", [])[-20:]
    if series:
        max_ms = max(max(pt["p95_response_time_ms"] for pt in series), 100.0)
        chart_x0, chart_y0, chart_w, chart_h = 64, 466, 668, 224
        draw.line(
            [chart_x0, chart_y0 + chart_h, chart_x0 + chart_w, chart_y0 + chart_h],
            fill="#475569",
            width=1,
        )
        avg_pts: list[tuple[float, float]] = []
        p95_pts: list[tuple[float, float]] = []
        step_x = chart_w / max(1, len(series) - 1)
        for i, pt in enumerate(series):
            px = chart_x0 + i * step_x
            py_avg = chart_y0 + chart_h - (pt["avg_response_time_ms"] / max_ms) * chart_h
            py_p95 = chart_y0 + chart_h - (pt["p95_response_time_ms"] / max_ms) * chart_h
            avg_pts.append((px, py_avg))
            p95_pts.append((px, py_p95))
        if len(p95_pts) > 1:
            draw.line(p95_pts, fill="#f59e0b", width=2)
            draw.line(avg_pts, fill="#38bdf8", width=3)
        draw.text(
            (chart_x0, 700),
            "Blue: Avg Latency (ms)   Amber: P95 Latency (ms)",
            fill="#94a3b8",
            font=f_small,
        )

    # Right bottom: Recent Incidents
    draw.rounded_rectangle([784, 404, 1248, 728], radius=10, fill="#1e293b", outline="#334155")
    draw.text((804, 420), "Recent Incidents", fill="#e2e8f0", font=f_h2)
    inc_items = incidents.get("items", [])[:4]
    for idx, inc in enumerate(inc_items):
        y0 = 462 + idx * 62
        st_color = "#ef4444" if inc["status"] == "open" else "#22c55e"
        draw.rounded_rectangle([804, y0, 1228, y0 + 52], radius=6, fill="#0f172a")
        draw.text(
            (816, y0 + 8),
            f"[{inc['status'].upper()}] {inc['target_name']}",
            fill=st_color,
            font=f_body,
        )
        draw.text(
            (816, y0 + 28),
            f"{inc['cause'][:44]} ({int(inc['duration_seconds'])}s)",
            fill="#94a3b8",
            font=f_small,
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_path)


async def generate_demo_assets() -> None:
    """Seed an isolated DB, query FastAPI endpoints, and write reproducible demo files."""
    DEMO_OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        await seed_database(session, days_of_rollups=7, hours_of_raw=24, seed=42)

    app = create_app()
    demo_settings = Settings(app_env="test", api_key="demo-key")

    async def override_db() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_settings] = lambda: demo_settings

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost:8000") as client:
        summary = (await client.get("/api/v1/summary")).json()
        metrics = (await client.get("/api/v1/targets/2/metrics?window=24h")).json()
        incidents = (await client.get("/api/v1/incidents")).json()

    await engine.dispose()

    (DEMO_OUTPUTS_DIR / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (DEMO_OUTPUTS_DIR / "target_metrics_24h.json").write_text(
        json.dumps(metrics, indent=2), encoding="utf-8"
    )
    (DEMO_OUTPUTS_DIR / "incidents.json").write_text(
        json.dumps(incidents, indent=2), encoding="utf-8"
    )

    _render_dashboard_visual(
        summary=summary,
        metrics=metrics,
        incidents=incidents,
        output_path=SCREENSHOTS_DIR / "pulsewatch_demo.png",
    )


def main() -> None:
    """CLI entrypoint for ``python -m docs.generate_demo``."""
    asyncio.run(generate_demo_assets())


if __name__ == "__main__":
    main()
