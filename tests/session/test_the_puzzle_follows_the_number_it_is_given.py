"""The puzzle is moved by a number and drawn with a scale that says what each number does.

The piece does not follow the slider evenly, so the scale is laid out along the
path measured on the page: a number stands where it puts the middle of the piece.
"""

from __future__ import annotations

import io
from typing import Any

import pytest
from PIL import Image

from ozon_mcp.session.captcha import Puzzle, UnknownCaptchaError, draw_scale, position_at

PICTURE = [427.0, 169.0, 512.0, 384.0]


def _png(width: int = 512, height: int = 384) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), "green").save(out, format="PNG")
    return out.getvalue()


class _Page:
    """A puzzle whose piece runs ahead of the slider, as the real one does."""

    def __init__(self, *, known: bool = True) -> None:
        self.mouse = self
        self.known = known
        self.x = 0.0
        self.held = False
        self.presses: list[str] = []

    @staticmethod
    def piece_at(number: float) -> float:
        return 20.0 + number * 1.1

    def move(self, x: float, _: float, **__: Any) -> None:
        self.x = x

    def down(self) -> None:
        self.held = True
        self.presses.append("down")

    def up(self) -> None:
        self.held = False
        self.presses.append("up")

    def wait_for_timeout(self, _: int) -> None: ...

    def evaluate(self, _: str) -> list[list[float] | None]:
        number = self.x - 463.0 if self.held else 0.0
        piece = [427.0 + self.piece_at(number), 402.0, 128.0, 141.0]
        slider = [443.0 + number, 569.0, 40.0, 32.0]
        return [PICTURE, piece if self.known else None, slider, [443.0, 584.0, 480.0, 2.0]]

    def screenshot(self, clip: dict[str, float]) -> bytes:
        return _png(int(clip["width"]), int(clip["height"]))


def test_a_number_puts_the_slider_there_and_holds_it() -> None:
    page = _Page()
    puzzle = Puzzle(page)
    assert puzzle.travel == 440
    assert puzzle.move(120) == 120
    assert round(page.x) == 463 + 120
    assert page.presses == ["down"], "the slider was let go before the person said so"


@pytest.mark.parametrize(("asked", "placed"), [(-5, 0), (440, 440), (9999, 440)])
def test_a_number_off_the_track_stops_at_its_end(asked: int, placed: int) -> None:
    assert Puzzle(_Page()).move(asked) == placed


def test_it_is_let_go_once_told() -> None:
    page = _Page()
    puzzle = Puzzle(page)
    puzzle.move(50)
    puzzle.release()
    assert page.presses == ["down", "up"]


def test_another_kind_of_captcha_is_refused() -> None:
    with pytest.raises(UnknownCaptchaError):
        Puzzle(_Page(known=False))


def test_the_scale_stands_under_the_middle_of_the_piece() -> None:
    path = [(0, 84.0), (100, 200.0), (200, 300.0)]
    assert [position_at(path, number) for number in (0, 50, 100, 150, 200, 500)] == [84, 142, 200, 250, 300, 300]


def test_the_picture_gains_a_scale_below_and_keeps_what_it_shows() -> None:
    puzzle = Puzzle(_Page())
    plain, scaled = (Image.open(io.BytesIO(puzzle.picture(scale=scale))) for scale in (False, True))
    assert plain.size == (512, 384)
    assert scaled.width == 1024
    assert scaled.height > 768
    # A tick is drawn where number 0 puts the piece: its middle is 84 px from the left edge.
    assert scaled.convert("RGB").getpixel((168, 775)) == (20, 20, 20)


def test_a_path_that_leaves_the_picture_is_cut_at_its_edge() -> None:
    drawn = Image.open(io.BytesIO(draw_scale(_png(100, 50), [(0, 10.0), (440, 900.0)])))
    assert drawn.width == 200
