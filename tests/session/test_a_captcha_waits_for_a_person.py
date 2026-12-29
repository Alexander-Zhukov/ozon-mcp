"""A captcha is left on the screen for a person, and nothing is sent until it is solved.

Every request made while Ozon waits for one is refused the same way, and the
server used to answer each refusal with a new browser and two more requests —
the behaviour the captcha was asked for in the first place.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, override

import pytest

from ozon_mcp.errors import CaptchaRequiredError
from ozon_mcp.session import captcha
from ozon_mcp.session.transport import OzonSession
from ozon_mcp.utils.serde import dumps

if TYPE_CHECKING:
    from pathlib import Path

CAPTCHA_URL = "https://www.ozon.ru/captcha.html?captcha=abc"
CAPTCHA = (403, dumps({"incidentId": "fab_cp_1", "captchaURL": CAPTCHA_URL}))
CHALLENGE = (403, "<html>abt-challenge</html>")
PAGE = (200, dumps({"widgetStates": {}}))


class _Http:
    def __init__(self, *answers: tuple[int, str]) -> None:
        self.answers = list(answers)
        self.calls = 0

    def request(self, *_: Any, **__: Any) -> SimpleNamespace:
        self.calls += 1
        status, text = self.answers.pop(0)
        return SimpleNamespace(status_code=status, text=text, headers={})


class _Page:
    def __init__(self) -> None:
        self.url = "https://www.ozon.ru/"

    def goto(self, url: str, **_: Any) -> None:
        self.url = url

    def wait_for_timeout(self, _: int) -> None: ...

    def evaluate(self, _: str) -> str:
        return "Завтра"


class _Session(OzonSession):
    def __init__(self, profile: Path, *answers: tuple[int, str]) -> None:
        super().__init__(profile)
        self.http = _Http(*answers)
        self._http = self.http
        self._headers = {"user-agent": "test"}
        self._page = _Page()
        self.harvested = 0
        self.rebootstraps = 0

    @override
    def save_state(self) -> None: ...

    @override
    def _harvest(self) -> None:
        self.harvested += 1

    @override
    def _rebootstrap(self) -> None:
        self.rebootstraps += 1


def test_a_captcha_is_opened_on_the_screen_and_not_retried(tmp_path: Path) -> None:
    session = _Session(tmp_path, CAPTCHA)
    with pytest.raises(CaptchaRequiredError, match=r"^\[captcha_required\]"):
        session.fetch("/my/orderlist")
    assert (session.http.calls, session.rebootstraps) == (1, 0)
    assert session._page.url == CAPTCHA_URL
    assert session.captcha.pending is True


def test_nothing_is_sent_while_it_waits(tmp_path: Path) -> None:
    session = _Session(tmp_path, CAPTCHA)
    for _ in range(3):
        with pytest.raises(CaptchaRequiredError):
            session.fetch("/my/orderlist")
    assert session.http.calls == 1


def test_the_page_is_not_navigated_away_from_it(tmp_path: Path) -> None:
    session = _Session(tmp_path, CAPTCHA)
    with pytest.raises(CaptchaRequiredError):
        session.fetch("/my/orderlist")
    with pytest.raises(CaptchaRequiredError):
        session.page_extract("/product/1/", "() => null")
    assert session._page.url == CAPTCHA_URL


def test_work_goes_on_once_it_is_solved(tmp_path: Path) -> None:
    session = _Session(tmp_path, CAPTCHA, PAGE)
    with pytest.raises(CaptchaRequiredError):
        session.fetch("/my/orderlist")
    session._page.url = "https://www.ozon.ru/"  # solving it leads back to the site
    assert session.fetch("/my/orderlist")["_httpStatus"] == 200
    assert session.harvested == 1, "the cookies the captcha was traded for were not taken"
    assert session.captcha.pending is False


def test_one_left_for_long_is_asked_for_anew(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    session = _Session(tmp_path, CAPTCHA, PAGE)
    with pytest.raises(CaptchaRequiredError):
        session.fetch("/my/orderlist")
    shown = session.captcha._since or 0.0
    clock = SimpleNamespace(now=shown + captcha.STALE_SECONDS - 1)
    monkeypatch.setattr(captcha.time, "monotonic", lambda: clock.now)
    with pytest.raises(CaptchaRequiredError):
        session.fetch("/my/orderlist")
    clock.now += 2
    assert session.fetch("/my/orderlist")["_httpStatus"] == 200
    assert session.http.calls == 2


@pytest.mark.parametrize(("told", "where"), [(True, "Telegram"), (False, "window")])
def test_the_owner_is_told_where_it_waits(tmp_path: Path, *, told: bool, where: str) -> None:
    session = _Session(tmp_path, CAPTCHA)
    calls: list[str] = []
    if told:
        session.captcha.on_waiting = lambda: calls.append("asked")
    for _ in range(2):
        with pytest.raises(CaptchaRequiredError, match=where):
            session.fetch("/my/orderlist")
    assert calls == (["asked"] if told else []), "the owner is asked once per captcha"


def test_letting_go_reports_whether_ozon_accepted_it(tmp_path: Path) -> None:
    session = _Session(tmp_path, CAPTCHA)
    with pytest.raises(CaptchaRequiredError):
        session.fetch("/my/orderlist")
    assert session.captcha.release() is False
    session._page.url = "https://www.ozon.ru/"
    assert session.captcha.release() is True
    assert (session.captcha.pending, session.harvested) == (False, 1)
    assert session.captcha.picture() is None


def test_a_plain_challenge_is_still_the_browsers_to_pass(tmp_path: Path) -> None:
    session = _Session(tmp_path, CHALLENGE, PAGE)
    assert session.fetch("/my/orderlist")["_httpStatus"] == 200
    assert session.rebootstraps == 1
    assert session.captcha.pending is False
