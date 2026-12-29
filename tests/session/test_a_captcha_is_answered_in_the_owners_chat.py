"""The owner gets the captcha in their chat, answers with a number, and lets go when it fits.

Only the configured chat is listened to, only what is written after the
question counts, and the slider is let go by the owner's button alone.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
import pytest

from ozon_mcp.session import captcha_chat
from ozon_mcp.session.captcha import UnknownCaptchaError
from ozon_mcp.session.captcha_chat import CaptchaChat

OWNER = 672512
TOKEN = "123:secret-token"  # ruff: ignore[hardcoded-password-string] - a stand-in


class _Booth:
    """The session: accepts the slider at one place and remembers what it was told."""

    def __init__(self, *accepted: int, waiting: bool = True, known: bool = True) -> None:
        self.accepted = accepted
        self.waiting = waiting
        self.known = known
        self.at = 0
        self.steps: list[str] = []

    def picture(self, *, another: bool = False) -> bytes | None:
        if not self.known:
            raise UnknownCaptchaError
        self.steps.append("another" if another else "shown")
        return b"png" if self.waiting else None

    def place(self, number: int) -> tuple[int, bytes]:
        self.at = max(0, min(number, 440))
        self.steps.append(f"at {self.at}")
        return self.at, b"png"

    def release(self) -> bool:
        self.steps.append("released")
        return self.at in self.accepted


class _Telegram:
    """Hands out scripted updates one poll at a time and records what was sent."""

    def __init__(self, *polls: list[dict[str, Any]], backlog: int | None = None, failures: int = 0) -> None:
        self.polls = list(polls)
        self.backlog = backlog
        self.failures = failures
        self.sent: list[tuple[str, str]] = []
        self.offsets: list[int] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[1]
        body = request.read()
        if method != "getUpdates":
            self.sent.append((method, body.decode("utf-8", "replace")))
            return httpx.Response(200, json={"ok": True, "result": {}})
        if self.failures:
            self.failures -= 1
            return httpx.Response(502, json={"ok": False, "description": "Bad Gateway"})
        offset = json.loads(body)["offset"]
        if offset == -1:
            old = [] if self.backlog is None else [{"update_id": self.backlog}]
            return httpx.Response(200, json={"ok": True, "result": old})
        self.offsets.append(offset)
        return httpx.Response(200, json={"ok": True, "result": self.polls.pop(0) if self.polls else []})

    def methods(self) -> list[str]:
        return [method for method, _ in self.sent]


def _typed(text: str, chat: int = OWNER, update: int = 1) -> list[dict[str, Any]]:
    return [{"update_id": update, "message": {"chat": {"id": chat}, "text": text}}]


def _pressed(data: str, chat: int = OWNER) -> list[dict[str, Any]]:
    message = {"chat": {"id": chat}, "message_id": 7}
    return [{"update_id": 2, "callback_query": {"id": "q", "data": data, "message": message}}]


def _talk(booth: _Booth, telegram: _Telegram, monkeypatch: pytest.MonkeyPatch) -> CaptchaChat:
    # A conversation that is not finished by the script runs out of patience at once.
    clock = iter(range(100_000))
    monkeypatch.setattr(captcha_chat, "_PATIENCE_SECONDS", 12.0)
    monkeypatch.setattr(captcha_chat.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(captcha_chat.time, "sleep", lambda _: None)
    chat = CaptchaChat(TOKEN, OWNER, booth, lambda work: work(), httpx.MockTransport(telegram))
    chat.talk()
    return chat


def test_a_number_is_placed_shown_and_let_go_on_the_button(monkeypatch: pytest.MonkeyPatch) -> None:
    booth, telegram = _Booth(212), _Telegram(_typed("212"), _pressed("release"))
    _talk(booth, telegram, monkeypatch)
    assert booth.steps == ["shown", "at 212", "released"]
    assert telegram.methods() == ["sendPhoto", "sendPhoto", "answerCallbackQuery", "sendMessage"]
    assert captcha_chat._SOLVED in json.loads(telegram.sent[-1][1])["text"]


def test_the_buttons_adjust_the_place_in_the_same_message(monkeypatch: pytest.MonkeyPatch) -> None:
    booth, telegram = _Booth(206), _Telegram(_typed(" 210 "), _pressed("-5"), _pressed("+1"), _pressed("release"))
    _talk(booth, telegram, monkeypatch)
    assert booth.steps == ["shown", "at 210", "at 205", "at 206", "released"]
    assert telegram.methods().count("editMessageMedia") == 2


def test_a_wrong_answer_brings_the_next_picture(monkeypatch: pytest.MonkeyPatch) -> None:
    script = [_typed("50"), _pressed("release"), _typed("212"), _pressed("release")]
    booth = _Booth(212)
    _talk(booth, _Telegram(*script), monkeypatch)
    assert booth.steps == ["shown", "at 50", "released", "shown", "at 212", "released"]


def test_another_picture_can_be_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    booth = _Booth(9)
    _talk(booth, _Telegram(_pressed("another"), _typed("9"), _pressed("release")), monkeypatch)
    assert booth.steps == ["shown", "another", "at 9", "released"]


@pytest.mark.parametrize("update", [_typed("212", chat=666), _pressed("release", chat=666)])
def test_another_chat_is_not_listened_to(monkeypatch: pytest.MonkeyPatch, update: list[dict[str, Any]]) -> None:
    booth, telegram = _Booth(0, 212), _Telegram(update)
    _talk(booth, telegram, monkeypatch)
    assert booth.steps == ["shown"]
    assert "answerCallbackQuery" not in telegram.methods()


def test_what_was_written_before_the_question_is_not_an_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    telegram = _Telegram(_typed("1", update=42), backlog=41)
    _talk(_Booth(1), telegram, monkeypatch)
    assert telegram.offsets[:2] == [42, 43]


def test_words_get_a_hint_and_move_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    booth, telegram = _Booth(), _Telegram(_typed("где-то справа"), _typed("/start"))
    _talk(booth, telegram, monkeypatch)
    assert booth.steps == ["shown"]
    said = [json.loads(body)["text"] for method, body in telegram.sent if method == "sendMessage"]
    assert said == [captcha_chat._NOT_A_NUMBER, captcha_chat._LATE]


def test_a_captcha_solved_in_the_window_ends_the_conversation(monkeypatch: pytest.MonkeyPatch) -> None:
    telegram = _Telegram()
    _talk(_Booth(waiting=False), telegram, monkeypatch)
    assert telegram.sent == []


def test_a_captcha_it_cannot_show_is_said_to_be_one(monkeypatch: pytest.MonkeyPatch) -> None:
    telegram = _Telegram()
    _talk(_Booth(known=False), telegram, monkeypatch)
    assert [json.loads(body)["text"] for _, body in telegram.sent] == [captcha_chat._UNKNOWN]


def test_a_telegram_hiccup_is_retried_and_the_token_stays_out_of_the_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="ozon_mcp")
    booth = _Booth(5)
    _talk(booth, _Telegram(_typed("5"), _pressed("release"), failures=2), monkeypatch)
    assert booth.steps == ["shown", "at 5", "released"]
    assert "TelegramError" in caplog.text
    assert "secret-token" not in caplog.text


def test_asking_twice_keeps_one_conversation() -> None:
    chat = CaptchaChat(TOKEN, OWNER, _Booth(), lambda work: work(), httpx.MockTransport(_Telegram()))

    class _Alive:
        def is_alive(self) -> bool:
            return True

    alive: Any = _Alive()
    chat._thread = alive
    chat.ask()
    assert chat._thread is alive
    assert chat._again.is_set()
