"""Console entrypoint: ``python -m ozon_mcp``.

Three transports: stdio for a client that spawns the process itself, and two
long-lived HTTP ones for a remote agent — streamable HTTP at /mcp, which is what
clients use now, and the deprecated event stream at /sse. Either way the same
port serves ``/metrics``, so one published port covers both the protocol and
scraping.
"""

import logging
import signal
from types import FrameType
from typing import Final, NoReturn

import uvicorn
from starlette.routing import Route

from ozon_mcp.dependencies import close_session, get_index_sync
from ozon_mcp.main import mcp
from ozon_mcp.settings import get_settings
from ozon_mcp.utils.observability import METRICS_PATH, metrics_endpoint

logger = logging.getLogger("ozon_mcp")


def _configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    for noisy in ("httpx", "httpcore", "curl_cffi"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


# How long open connections get to finish once the server is told to stop. A
# client holds its event stream open indefinitely, and waiting for it would
# outlast the container's stop timeout — the process would be killed before the
# session was closed.
_SHUTDOWN_GRACE_SECONDS: Final = 5


def _terminate(_signal: int, _frame: FrameType | None) -> NoReturn:
    raise SystemExit(0)


def main() -> None:
    _configure_logging()
    settings = get_settings()
    # SIGTERM is how a container is stopped, and by default it ends the process
    # on the spot. uvicorn handles it while serving and then raises it again for
    # whoever was listening before — with nobody listening, the process died on
    # the line after the server returned, before the session was closed. Turned
    # into an exit, it unwinds through the cleanup below instead.
    signal.signal(signal.SIGTERM, _terminate)
    if settings.index_enabled:
        get_index_sync().start()
    try:
        _serve()
    finally:
        if settings.index_enabled:
            get_index_sync().stop()
        close_session()
        logger.info("session closed")


def _serve() -> None:
    settings = get_settings()
    if settings.transport == "stdio":
        mcp.run()
        return

    # /mcp is streamable HTTP, what clients use now; /sse is the older transport
    # the spec has deprecated, kept for clients that still speak only that.
    streaming = settings.transport == "http"
    app = mcp.streamable_http_app() if streaming else mcp.sse_app()
    app.routes.append(Route(METRICS_PATH, metrics_endpoint))
    logger.info(
        "serving mcp on http://%s:%s%s (metrics at %s)",
        settings.host,
        settings.port,
        "/mcp" if streaming else "/sse",
        METRICS_PATH,
    )
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level="info",
        timeout_graceful_shutdown=_SHUTDOWN_GRACE_SECONDS,
    )


if __name__ == "__main__":
    main()
