"""Keep the session's browser off the screen on macOS, as far as macOS allows.

Ozon's antibot refuses a headless browser, so the session runs a headed one,
and on a desktop its window comes up in front of whoever is working there.
macOS hides an application by its process id, and a hidden application's new
windows are hidden too. The request is repeated from the moment the process
exists until the browser has started, because macOS ignores it while the
application is still registering — under launchd for a second or more — so the
window can show for that long; from a terminal it is gone within a frame.

The browser is found by a switch of its own on the command line, a token made
for this launch: matching the profile path would also match its backup, a
path that extends it, or a relative spelling Playwright resolved differently.
"""

import ctypes
import ctypes.util
import logging
import secrets
import subprocess  # ruff: ignore[suspicious-subprocess-import] - runs /bin/ps only
import sys
import threading
from types import TracebackType
from typing import Final, Self

logger = logging.getLogger("ozon_mcp")

_POLL_SECONDS: Final = 0.05
_PS: Final = "/bin/ps"
_APPKIT: Final = "/System/Library/Frameworks/AppKit.framework/AppKit"
_PS_TIMEOUT_SECONDS: Final = 2.0
_JOIN_TIMEOUT_SECONDS: Final = 3.0
# Chromium ignores a switch it does not know, and does not pass it to its helpers.
_MARK_SWITCH: Final = "--ozon-mcp-session"


def browser_pid(token: str) -> int | None:
    """The browser process launched with ``token``, not one of its helpers."""
    listing = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed binary and arguments
        [_PS, "-axwwo", "pid=,command="], capture_output=True, text=True, check=True, timeout=_PS_TIMEOUT_SECONDS
    ).stdout
    mark = f"{_MARK_SWITCH}={token}"
    for line in listing.splitlines():
        pid, _, command = line.strip().partition(" ")
        if mark in command.split() and "--type=" not in command and pid.isdigit():
            return int(pid)
    return None


class _AppKit:
    """``NSRunningApplication`` through the Objective-C runtime, no PyObjC."""

    def __init__(self) -> None:
        objc = ctypes.CDLL(ctypes.util.find_library("objc"))
        ctypes.CDLL(_APPKIT)
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        objc.objc_autoreleasePoolPush.restype = ctypes.c_void_p
        objc.objc_autoreleasePoolPop.argtypes = [ctypes.c_void_p]
        self._push, self._pop = objc.objc_autoreleasePoolPush, objc.objc_autoreleasePoolPop
        send = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
        if send is None:
            msg = "objc_msgSend not found"
            raise OSError(msg)
        # pid_t is int32; BOOL is a byte on both arm64 and x86_64.
        self._for_pid = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int32)(send)
        self._send = ctypes.CFUNCTYPE(ctypes.c_byte, ctypes.c_void_p, ctypes.c_void_p)(send)
        self._class = objc.objc_getClass(b"NSRunningApplication")
        self._lookup = objc.sel_registerName(b"runningApplicationWithProcessIdentifier:")
        self._hide = objc.sel_registerName(b"hide")

    def hide(self, pid: int) -> None:
        """Ask macOS to hide the application; ignored while it is registering."""
        pool = self._push()
        try:
            app = self._for_pid(self._class, self._lookup, pid)  # borrowed, autoreleased
            if app:
                self._send(app, self._hide)
        finally:
            self._pop(pool)


class WindowHider:
    """Hides the browser launched with :attr:`switch` for as long as it is entered.

    Off macOS it does nothing, and a failure of its own never fails the
    launch: hiding is a convenience, the session is what matters.
    """

    def __init__(self) -> None:
        self._token = secrets.token_hex(8)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def switch(self) -> str:
        """The command-line switch that names this launch's browser."""
        return f"{_MARK_SWITCH}={self._token}"

    def __enter__(self) -> Self:
        if sys.platform != "darwin":
            logger.info("OZON_BROWSER_HIDDEN has effect on macOS only")
            return self
        self._thread = threading.Thread(target=self._watch, name="ozon-hide-browser", daemon=True)
        self._thread.start()
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(_JOIN_TIMEOUT_SECONDS)

    def _watch(self) -> None:
        try:
            self._hide_until_stopped(_AppKit())
        except (OSError, subprocess.SubprocessError):
            logger.warning("could not hide the browser; it stays on screen", exc_info=True)

    def _hide_until_stopped(self, appkit: _AppKit) -> None:
        pid = None
        while not self._stop.wait(_POLL_SECONDS):
            pid = pid or browser_pid(self._token)
            if pid is not None and not self._stop.is_set():
                appkit.hide(pid)
