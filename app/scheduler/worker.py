"""Standalone scheduler worker entrypoint."""

import asyncio
import signal

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db.session import async_session_factory
from app.scheduler.jobs import MonitorScheduler

logger = get_logger(__name__)


async def run_worker() -> None:
    """Start the MonitorScheduler and wait until a shutdown signal is received."""
    settings = get_settings()
    configure_logging(settings.log_level)

    scheduler = MonitorScheduler(
        session_factory=async_session_factory,
        settings=settings,
    )
    stop_event = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            # Windows event loops do not support add_signal_handler for all signals
            signal.signal(sig, lambda *_args: stop_event.set())

    await scheduler.start()
    try:
        await stop_event.wait()
    finally:
        await scheduler.shutdown()


def main() -> None:
    """CLI entrypoint for ``python -m app.scheduler.worker``."""
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        logger.info("Scheduler worker interrupted; exiting cleanly")


if __name__ == "__main__":
    main()
