"""Dependency-injection factories (no bare module-level singletons)."""

import asyncio
import atexit
import contextlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from typing import TYPE_CHECKING

from ozon_mcp.session.captcha_chat import CaptchaChat
from ozon_mcp.session.transport import OzonSession
from ozon_mcp.settings import get_settings

if TYPE_CHECKING:
    from ozon_mcp.services.index_store import IndexStore
    from ozon_mcp.services.index_sync import IndexSync


@cache
def get_session() -> OzonSession:
    """The process-wide OZON session; disposed via ``get_session.cache_clear()``.

    Closing it at process exit is not housekeeping: Chromium owns the profile
    and only writes its cookie jar out when it shuts down, so a process that
    just dies loses every token rotated during the run — and, once, a login
    that had already succeeded.
    """
    session = OzonSession()
    settings = get_settings()
    if settings.telegram_bot_token is not None and settings.telegram_chat_id is not None:
        chat = CaptchaChat(
            settings.telegram_bot_token.get_secret_value(),
            settings.telegram_chat_id,
            session.captcha,
            lambda work: get_executor().submit(work).result(),
        )
        session.captcha.on_waiting = chat.ask

    def flush() -> None:
        # Interpreter shutdown is a hostile place to raise from.
        with contextlib.suppress(Exception):
            session.close()

    atexit.register(flush)
    return session


@cache
def get_executor() -> ThreadPoolExecutor:
    """The one thread every session operation runs on.

    Two constraints force a single dedicated thread: Playwright's sync API
    refuses to run inside a live asyncio loop (which is where the MCP server
    dispatches tools), and its objects may only be touched from the thread that
    created them — so a pool of interchangeable workers would break browser
    reuse. One worker also serialises access, matching the session's own lock.
    """
    return ThreadPoolExecutor(max_workers=1, thread_name_prefix="ozon-session")


def close_session() -> None:
    """Close the session before the process exits, on the thread that owns the browser.

    Chromium writes its cookie jar out when it shuts down, and Playwright's
    objects answer only to the thread that made them. The exit hook in
    ``get_session`` runs on the main thread, after the worker is gone, so the
    browser it tried to close stayed open and was killed with the process —
    and every token rotated since the browser last closed went with it. A
    server that had been busy for hours lost its login to a routine restart.
    """
    if not get_session.cache_info().currsize:
        return
    with contextlib.suppress(Exception):
        get_executor().submit(get_session().close).result(timeout=get_settings().browser_timeout)


@cache
def get_index_store() -> "IndexStore":
    """The local index file, created on first use."""
    from ozon_mcp.services.index_store import IndexStore  # ruff: ignore[import-outside-top-level] - avoids a cycle

    return IndexStore(get_settings().index_path)


@cache
def get_index_sync() -> "IndexSync":
    """The background sync of the local index; started by the entrypoint."""
    from ozon_mcp.services.index_sync import IndexSync  # ruff: ignore[import-outside-top-level] - avoids a cycle

    return IndexSync(get_index_store())


async def run_blocking[T](work: Callable[[], T]) -> T:
    """Await blocking session work off the event loop."""
    return await asyncio.get_running_loop().run_in_executor(get_executor(), work)
