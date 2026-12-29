"""Runtime configuration (pydantic-settings). Everything tunable is here;
fixed values live in ``constants``.
"""

from functools import cache
from pathlib import Path
from typing import Literal, Self

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Playwright's names for an installed Chrome or Edge. Chromium-family only: the
# session is replayed over HTTP with Chrome's TLS fingerprint and client hints.
BrowserChannel = Literal[
    "chrome",
    "chrome-beta",
    "chrome-dev",
    "chrome-canary",
    "msedge",
    "msedge-beta",
    "msedge-dev",
    "msedge-canary",
]


class OzonSettings(BaseSettings):
    """Session, transport and feature flags, read from ``OZON_*`` env vars."""

    model_config = SettingsConfigDict(env_prefix="OZON_", extra="ignore")

    profile_dir: Path = Path("/data/profile")
    """Persistent Chromium profile holding the session, including OzonID state
    that a storageState snapshot cannot carry (IndexedDB, device trust)."""

    profile_backup: Path = Path("/data/profile.backup")
    """Copy of a known-good profile, restored if the live one gets logged out."""

    state_path: Path = Path("/data/state.json")
    """Legacy storageState, imported once to seed a brand-new profile."""

    browser_channel: BrowserChannel | None = None
    """An installed Chrome or Edge to hold the session instead of the Chromium
    Playwright downloads. The profile belongs to the browser that wrote it."""

    browser_executable: Path | None = None
    """A Chromium-family browser by path, for one without a channel (Brave,
    Yandex Browser, a distribution's Chromium)."""

    browser_hidden: bool = False
    """Hide the browser's window on macOS from the moment it starts. Headless is
    refused by Ozon's antibot; a hidden application is not headless."""

    telegram_bot_token: SecretStr | None = None
    """A Telegram bot that sends a captcha to its owner and takes the answer.
    A bot of its own: Telegram delivers a bot's messages to one reader only."""

    telegram_chat_id: int | None = None
    """The chat the captcha goes to, and the only one answers are taken from."""

    impersonate: str = "chrome124"
    """curl_cffi TLS-impersonation profile for direct HTTP requests."""

    enable_writes: bool = False
    """Allow account-mutating tools (cart / favorites / lists)."""

    enable_orders: bool = False
    """Allow place_order. Separate from enable_writes: this one spends money."""

    monitor_store: Path = Path("/data/price_history.json")
    """Where favorites price-monitoring snapshots are persisted."""

    enable_debug: bool = False
    """Allow inspect_page, which returns a page's raw widget states. For finding
    out what Ozon changed when a tool stops reading a page; off otherwise, since
    it reads any page of the account the caller names."""

    index_enabled: bool = False
    """Keep a local index of orders, purchases and saved lists, synced in the
    background. Off by default: turned on, the server reads the whole account
    once and keeps reading it without being asked."""

    index_path: Path = Path("/data/index.sqlite")
    """SQLite file of the local index."""

    index_refresh_seconds: float = 86400.0
    """How long after a finished sync pass the next one starts."""

    index_retry_seconds: float = 3600.0
    """How long after a failed sync pass the next one starts. Doubled with every
    failure in a row, up to the refresh interval."""

    index_pause_seconds: float = 5.0
    """Average wait between two index requests to Ozon; each wait is between half
    and one and a half of it."""

    index_pass_requests: int = 400
    """How many requests one sync pass may make. What is left waits for the next
    pass, so the first reading of an old account takes several."""

    request_timeout: float = 30.0
    """Seconds to wait for one HTTP call to Ozon."""

    request_attempts: int = 3
    """How many times one call is attempted before it is reported as failed."""

    retry_backoff_seconds: float = 1.0
    """Base wait between attempts; doubled per attempt and jittered."""

    retry_cap_seconds: float = 20.0
    """Longest this server waits before a retry, including a Retry-After Ozon
    asked for — an hour-long Retry-After must not hang a tool call."""

    browser_timeout: float = 60.0
    """Seconds to wait for a browser navigation or a login step."""

    idle_seconds: int = 600
    """Close the idle browser after this long; HTTP session stays alive."""

    transport: Literal["stdio", "http", "sse"] = "stdio"
    """How clients reach the server.

    ``stdio`` for a client that spawns the process. ``http`` serves streamable
    HTTP at /mcp, which is what MCP clients use now. ``sse`` serves the older
    event-stream transport at /sse; it still works and the spec has deprecated
    it, so prefer ``http`` for anything new."""

    # Binds inside the container; what is actually reachable is set by the port mapping.
    host: str = "0.0.0.0"
    """Bind address used by the http and sse transports."""

    port: int = 8084
    """Port serving both the MCP endpoint (/mcp or /sse) and /metrics."""

    allowed_hosts: list[str] = []
    """``Host`` headers the HTTP transports accept, empty meaning any.

    MCP can refuse a request whose Host it does not recognise — protection
    against DNS rebinding — and the check is an exact match, so a server reached
    at anything other than a listed name answers 421 "Invalid Host header".
    Left empty the check stays off, which is the useful default here: the
    transport has no authentication of its own, so the boundary is who can reach
    the port, and a server told to bind 0.0.0.0 is meant to be reached from
    elsewhere. List the names in use ("mcp.example:*" matches any port) when the
    port is exposed more widely.
    """

    @field_validator("browser_channel", "browser_executable", "telegram_bot_token", "telegram_chat_id", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        # An env file's "OZON_BROWSER_EXECUTABLE=" would otherwise be Path(".").
        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_validator(mode="after")
    def _one_browser(self) -> Self:
        if self.browser_channel and self.browser_executable:
            msg = "set OZON_BROWSER_CHANNEL or OZON_BROWSER_EXECUTABLE, not both"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _whole_chat(self) -> Self:
        if (self.telegram_bot_token is None) != (self.telegram_chat_id is None):
            msg = "set OZON_TELEGRAM_BOT_TOKEN and OZON_TELEGRAM_CHAT_ID together"
            raise ValueError(msg)
        return self


@cache
def get_settings() -> OzonSettings:
    return OzonSettings()
