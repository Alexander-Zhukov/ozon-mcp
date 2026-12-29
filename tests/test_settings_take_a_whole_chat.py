"""The captcha chat is a bot and a chat id; half of it is a mistake worth stopping for."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from ozon_mcp.settings import OzonSettings

TOKEN, CHAT = "OZON_TELEGRAM_BOT_TOKEN", "OZON_TELEGRAM_CHAT_ID"


@pytest.fixture
def unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(TOKEN, raising=False)
    monkeypatch.delenv(CHAT, raising=False)


@pytest.mark.usefixtures("unset")
def test_unset_or_blank_is_no_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    assert OzonSettings().telegram_bot_token is None
    monkeypatch.setenv(TOKEN, "")
    monkeypatch.setenv(CHAT, " ")
    assert OzonSettings().telegram_chat_id is None


@pytest.mark.usefixtures("unset")
def test_both_are_read_and_the_token_is_not_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(TOKEN, "123:abc")
    monkeypatch.setenv(CHAT, "-100200")
    settings = OzonSettings()
    assert settings.telegram_chat_id == -100200
    assert "123:abc" not in repr(settings)


@pytest.mark.usefixtures("unset")
@pytest.mark.parametrize(("name", "value"), [(TOKEN, "123:abc"), (CHAT, "1")])
def test_one_without_the_other_is_refused(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError, match="together"):
        OzonSettings()
