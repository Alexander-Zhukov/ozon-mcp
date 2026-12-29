"""Asking the account owner to solve a captcha, in their Telegram chat.

The picture goes straight from the server to the owner and the answer comes
straight back: no tool returns the picture or takes the number, because the
question the captcha asks is whether a person is there. The chat is read only
while a captcha waits.
"""

import json
import logging
import threading
import time
from collections.abc import Callable
from typing import Any, Final, Protocol

import httpx

from ozon_mcp.session.captcha import UnknownCaptchaError

logger = logging.getLogger("ozon_mcp")

_API: Final = "https://api.telegram.org/bot{token}/{method}"
_POLL_SECONDS: Final = 25
_HTTP_TIMEOUT_SECONDS: Final = 40.0
_RETRY_SECONDS: Final = 5.0
# Nobody answered for this long: the picture has expired, the next call asks anew.
_PATIENCE_SECONDS: Final = 1500.0

_RELEASE: Final = "release"
_ANOTHER: Final = "another"
_NUDGES: Final = (-5, -1, 1, 5)

_QUESTION: Final = (
    "Ozon просит подтвердить, что за браузером человек.\n\n"
    "Найди выемку, в которую подходит светлая фигурка, и пришли число под её серединой."
)
_WRONG: Final = "Ozon не принял ответ. Вот новая попытка: пришли число под серединой подходящей выемки."
_PLACED: Final = "Ползунок стоит на {number}. Если фигурка легла ровно, отпускай, если нет, поправь."
_SOLVED: Final = "Готово, Ozon принял ответ. Можно повторить запрос."
_LATE: Final = "Время вышло. Новую картинку пришлю при следующем обращении к Ozon."
_UNKNOWN: Final = "Ozon показал капчу другого вида, числом на неё не ответить. Её можно решить только в окне браузера."
_NOT_A_NUMBER: Final = "Нужно одно число, например 120."


class CaptchaBooth(Protocol):
    """The waiting captcha as seen from the chat. Every call belongs to the session thread."""

    def picture(self, *, another: bool = False) -> bytes | None: ...

    def place(self, number: int) -> tuple[int, bytes]: ...

    def release(self) -> bool: ...


class TelegramError(RuntimeError):
    """Telegram refused a call; the text is its own description, never the address with the token."""


class CaptchaChat:
    """One conversation at a time about the captcha that is waiting."""

    def __init__(
        self,
        token: str,
        chat_id: int,
        booth: CaptchaBooth,
        on_session: Callable[[Callable[[], Any]], Any],
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._token = token
        self._chat_id = chat_id
        self._booth = booth
        self._on_session = on_session
        self._http = httpx.Client(timeout=_HTTP_TIMEOUT_SECONDS, transport=transport)
        self._offset = 0
        self._number = 0
        self._again = threading.Event()
        self._thread: threading.Thread | None = None

    def ask(self) -> None:
        """Send the captcha that is waiting; returns at once."""
        if self._thread is not None and self._thread.is_alive():
            self._again.set()
            return
        self._thread = threading.Thread(target=self.talk, name="ozon-captcha", daemon=True)
        self._thread.start()

    def talk(self) -> None:
        """The conversation, from the picture to the solution or the end of patience."""
        deadline = time.monotonic() + _PATIENCE_SECONDS
        self._again.set()
        while time.monotonic() < deadline:
            try:
                if self._finished():
                    return
            except UnknownCaptchaError:
                logger.warning("the captcha is not the puzzle the chat can show")
                self._try_to_say(_UNKNOWN)
                return
            except (httpx.HTTPError, TelegramError) as error:
                # The type alone: the address in the text of an httpx error carries the token.
                logger.warning("the captcha chat failed: %s", type(error).__name__)
                time.sleep(_RETRY_SECONDS)
        logger.info("nobody answered the captcha in the Telegram chat")
        self._try_to_say(_LATE)

    # -- the conversation ----------------------------------------------------
    def _finished(self) -> bool:
        """One turn: ask when it is due, then act on what came; True when there is nothing left to solve."""
        if self._again.is_set():
            self._skip_backlog()
            if not self._show(_QUESTION):
                return True
            self._again.clear()
        if any(self._answer(update) for update in self._updates()):
            logger.info("the captcha was solved from the Telegram chat")
            return True
        return False

    def _show(self, caption: str, *, another: bool = False) -> bool:
        """Send the puzzle with its scale; False when there is no captcha any more."""
        picture = self._on_session(lambda: self._booth.picture(another=another))
        if picture is None:
            return False
        self._number = 0
        self._send_picture(picture, caption, [[("Другая картинка", _ANOTHER)]])
        return True

    def _answer(self, update: dict[str, Any]) -> bool:
        """Act on one message or button; True once the captcha is solved."""
        pressed = update.get("callback_query") or {}
        message = pressed.get("message") or update.get("message") or {}
        if (message.get("chat") or {}).get("id") != self._chat_id:
            return False
        if not pressed:
            return self._typed(str(message.get("text") or ""))
        self._call("answerCallbackQuery", callback_query_id=pressed["id"])
        data = str(pressed.get("data") or "")
        if data == _RELEASE:
            return self._release()
        if data == _ANOTHER:
            self._show(_QUESTION, another=True)
        elif data.lstrip("+-").isdigit():
            self._place(self._number + int(data), message.get("message_id"))
        return False

    def _typed(self, text: str) -> bool:
        if text.strip().isdigit():
            self._place(int(text), None)
        elif not text.startswith("/"):
            self._say(_NOT_A_NUMBER)
        return False

    def _place(self, number: int, message_id: int | None) -> None:
        """Put the slider where the person said and show them how the piece lies."""
        self._number, picture = self._on_session(lambda: self._booth.place(number))
        buttons = [[(f"{step:+d}", f"{step:+d}") for step in _NUDGES], [("Отпустить", _RELEASE)]]
        self._send_picture(picture, _PLACED.format(number=self._number), buttons, replace=message_id)

    def _release(self) -> bool:
        if self._on_session(self._booth.release):
            self._say(_SOLVED)
            return True
        return not self._show(_WRONG)

    # -- Telegram ------------------------------------------------------------
    def _skip_backlog(self) -> None:
        """Forget what was written before the question: it cannot be an answer to it."""
        for update in self._call("getUpdates", offset=-1, timeout=0):
            self._offset = update["update_id"] + 1

    def _updates(self) -> list[dict[str, Any]]:
        found = self._call(
            "getUpdates", offset=self._offset, timeout=_POLL_SECONDS, allowed_updates=["message", "callback_query"]
        )
        if found:
            self._offset = found[-1]["update_id"] + 1
        return found

    def _say(self, text: str) -> None:
        self._call("sendMessage", chat_id=self._chat_id, text=text)

    def _try_to_say(self, text: str) -> None:
        try:
            self._say(text)
        except (httpx.HTTPError, TelegramError) as error:
            logger.warning("the captcha chat failed: %s", type(error).__name__)

    def _send_picture(
        self, picture: bytes, caption: str, buttons: list[list[tuple[str, str]]], replace: int | None = None
    ) -> None:
        keyboard = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in buttons]}
        common = {"chat_id": str(self._chat_id), "reply_markup": json.dumps(keyboard)}
        if replace is None:
            files = {"photo": ("captcha.png", picture, "image/png")}
            self._post("sendPhoto", data={**common, "caption": caption}, files=files)
            return
        media = json.dumps({"type": "photo", "media": "attach://photo", "caption": caption})
        files = {"photo": ("captcha.png", picture, "image/png")}
        self._post("editMessageMedia", data={**common, "message_id": str(replace), "media": media}, files=files)

    def _call(self, method: str, **params: Any) -> Any:
        return self._post(method, json=params)

    def _post(self, method: str, **request: Any) -> Any:
        answer = self._http.post(_API.format(token=self._token, method=method), **request)
        body = answer.json() if "json" in answer.headers.get("content-type", "") else {}
        if not body.get("ok"):
            raise TelegramError(f"{method}: {answer.status_code} {body.get('description', '')}")
        return body["result"]
