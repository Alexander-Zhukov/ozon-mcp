"""Ozon's slider puzzle as something a person can answer with a number.

The page shows a picture with several notches and a piece that a slider moves
towards one of them. Which notch, and where exactly, is for a person to say:
this draws a scale under the picture, puts the slider where they said and lets
it go when they agree. It does not look at the picture itself.
"""

import io
import itertools
import logging
import time
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from typing import Any, Final

from PIL import Image, ImageDraw, ImageFont

from ozon_mcp.errors import CaptchaRequiredError
from ozon_mcp.utils.observability import CAPTCHA_PENDING

logger = logging.getLogger("ozon_mcp")

_CAPTCHA_PAGE: Final = "/captcha.html"
# A captcha left unsolved this long is asked for anew by the next call: the page
# may have expired, and Ozon may have dropped the demand itself.
STALE_SECONDS: Final = 1800
_BOXES_JS: Final = """() => ['image', 'puzzle', 'slider', 'slider-container'].map(id => {
  const e = document.getElementById(id); if (!e) return null;
  const b = e.getBoundingClientRect(); return [b.x, b.y, b.width, b.height]; })"""
# The piece does not follow the slider evenly, so its path is measured.
_PATH_POINTS: Final = 12
_SETTLE_MS: Final = 120
_VERDICT_MS: Final = 4_000
_LOAD_MS: Final = 4_000

_ZOOM: Final = 2
_SCALE_HEIGHT: Final = 84
_LABEL_STEP: Final = 20
_TICK_STEP: Final = 10
_FONT_SIZE: Final = 22
_INK: Final = (20, 20, 20)
_GUIDE: Final = (255, 255, 255, 90)


class UnknownCaptchaError(RuntimeError):
    """The captcha on the page is not the slider puzzle this knows how to show."""


class Puzzle:
    """The puzzle open on a page. Every call belongs to the thread that owns the page."""

    def __init__(self, page: Any) -> None:
        self._page = page
        boxes = page.evaluate(_BOXES_JS)
        if not all(boxes):
            raise UnknownCaptchaError
        self._picture, _, slider, track = boxes
        self._x, self._y = slider[0] + slider[2] / 2, slider[1] + slider[3] / 2
        self.travel: int = int(track[2] - slider[2])
        page.mouse.move(self._x, self._y)
        page.mouse.down()
        self._path = [self._measure(round(self.travel * i / _PATH_POINTS)) for i in range(_PATH_POINTS + 1)]
        self.move(0)

    def move(self, number: int) -> int:
        """Put the slider at ``number``, kept within its track; the number it is at."""
        placed: int = min(max(number, 0), self.travel)
        self._page.mouse.move(self._x + placed, self._y, steps=5)
        self._page.wait_for_timeout(_SETTLE_MS)
        return placed

    def release(self) -> None:
        """Let the slider go, which is the answer, and give Ozon time to judge it."""
        self._page.mouse.up()
        self._page.wait_for_timeout(_VERDICT_MS)

    def picture(self, *, scale: bool) -> bytes:
        """The puzzle as it stands, as PNG; with ``scale``, numbered from the piece onwards."""
        x, y, width, height = self._picture
        clip = {"x": x, "y": y, "width": width, "height": height}
        shot = bytes(self._page.screenshot(clip=clip))
        return draw_scale(shot, self._path) if scale else shot

    def _measure(self, number: int) -> tuple[int, float]:
        """Where the middle of the piece is with the slider at ``number``, from the picture's left edge."""
        self.move(number)
        picture, piece, *_ = self._page.evaluate(_BOXES_JS)
        return number, float(piece[0] + piece[2] / 2 - picture[0])


def reload_puzzle(page: Any) -> Puzzle:
    """Another puzzle instead of the one on the page."""
    page.reload(wait_until="domcontentloaded")
    page.wait_for_timeout(_LOAD_MS)
    return Puzzle(page)


class WaitingCaptcha:
    """The captcha Ozon asks a session for, from the refusal to a person's answer.

    ``page`` gives the session's page and ``on_solved`` is called once the browser
    has left the captcha. Everything here runs under the session's lock, on the
    thread that owns the page.
    """

    def __init__(
        self, lock: AbstractContextManager[Any], page: Callable[[], Any], on_solved: Callable[[], None]
    ) -> None:
        self._lock = lock
        self._page = page
        self._on_solved = on_solved
        self._since: float | None = None
        self._puzzle: Puzzle | None = None
        # Told when one starts waiting; must return at once.
        self.on_waiting: Callable[[], None] | None = None

    @property
    def pending(self) -> bool:
        return self._since is not None

    def wait(self) -> CaptchaRequiredError:
        """Start waiting for a person; the error that says so."""
        self._since = time.monotonic()
        self._puzzle = None
        CAPTCHA_PENDING.set(1)
        logger.warning("Ozon asks for a captcha; it is open in the browser and has to be solved by hand")
        if self.on_waiting is not None:
            self.on_waiting()
        return self._error()

    def hold(self) -> None:
        """Let nothing through while one waits; go on once a person has solved it."""
        if self._since is None or self._solved():
            return
        if time.monotonic() - self._since < STALE_SECONDS:
            raise self._error()
        self._forget()

    def picture(self, *, another: bool = False) -> bytes | None:
        """The puzzle with its scale, for a person; None when none is waiting."""
        with self._lock:
            if self._since is None or self._solved():
                return None
            self._since = time.monotonic()
            self._puzzle = reload_puzzle(self._page()) if another else Puzzle(self._page())
            return self._puzzle.picture(scale=True)

    def place(self, number: int) -> tuple[int, bytes]:
        """Put the slider where a person said; the number it is at and how it looks."""
        with self._lock:
            if self._puzzle is None:
                self._puzzle = Puzzle(self._page())
            self._since = time.monotonic()
            return self._puzzle.move(number), self._puzzle.picture(scale=True)

    def release(self) -> bool:
        """Let the slider go at a person's word; whether Ozon accepted it."""
        with self._lock:
            if self._puzzle is not None:
                self._puzzle.release()
                self._puzzle = None
            return self._since is None or self._solved()

    def _solved(self) -> bool:
        """Whether the browser has left the captcha page."""
        page = self._page()
        if page is None or _CAPTCHA_PAGE in str(page.url):
            return False
        logger.info("the captcha is solved, going on")
        self._forget()
        self._on_solved()
        return True

    def _forget(self) -> None:
        self._since = None
        self._puzzle = None
        CAPTCHA_PENDING.set(0)

    def _error(self) -> CaptchaRequiredError:
        return CaptchaRequiredError(sent=self.on_waiting is not None)


def position_at(path: Sequence[tuple[int, float]], number: int) -> float:
    """Where the middle of the piece will be for a number, between the measured points."""
    for (low, start), (high, end) in itertools.pairwise(path):
        if number <= high:
            return float(start + (end - start) * (number - low) / (high - low))
    return path[-1][1]


def draw_scale(picture: bytes, path: Sequence[tuple[int, float]]) -> bytes:
    """The picture with a scale under it: a number stands where it would put the middle of the piece."""
    with Image.open(io.BytesIO(picture)) as opened:
        shot = opened.convert("RGB")
    width, height = shot.width * _ZOOM, shot.height * _ZOOM
    sheet = Image.new("RGB", (width, height + _SCALE_HEIGHT), "white")
    sheet.paste(shot.resize((width, height), Image.Resampling.LANCZOS), (0, 0))
    draw = ImageDraw.Draw(sheet, "RGBA")
    font = ImageFont.load_default(_FONT_SIZE)
    for number in range(0, path[-1][0] + 1, _TICK_STEP):
        x = position_at(path, number) * _ZOOM
        if x >= width:
            break
        labelled = number % _LABEL_STEP == 0
        draw.line([(x, height), (x, height + (22 if labelled else 12))], fill=_INK, width=2)
        if labelled:
            draw.line([(x, 0), (x, height)], fill=_GUIDE, width=1)
            # Two rows, so that neighbours do not run into each other.
            row = (number // _LABEL_STEP) % 2
            draw.text((x, height + 24 + row * 26), str(number), fill=_INK, font=font, anchor="ma")
    out = io.BytesIO()
    sheet.save(out, format="PNG")
    return out.getvalue()
