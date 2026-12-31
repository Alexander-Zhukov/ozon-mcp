"""A payload carries text from outside: it parses to what it says, or raises ``ValueError``."""

import pytest

from ozon_mcp.utils.serde import dumps, loads


def test_russian_text_stays_readable_and_compact() -> None:
    assert dumps({"title": "Чай «Ё»", "prices": [1, 2.5]}) == '{"title":"Чай «Ё»","prices":[1,2.5]}'


def test_a_file_for_a_person_is_indented() -> None:
    assert dumps({"a": [1]}, indent=True) == '{\n  "a": [\n    1\n  ]\n}'


def test_a_number_json_cannot_hold_is_null() -> None:
    assert dumps([float("nan"), float("inf")]) == "[null,null]"


def test_many_nested_arrays_come_back_whole() -> None:
    nested: list[object] = []
    for _ in range(100):
        nested = [nested, "строка" * 20, 2**63]
    assert loads(dumps([nested] * 50)) == [nested] * 50


@pytest.mark.parametrize(
    "text",
    ["", "<html></html>", "{} tail", "[NaN]", r'"\ud800"', b'"\xff"', "[" * 100_000],
    ids=["empty", "html", "tail", "nan", "lone surrogate", "not utf-8", "bottomless"],
)
def test_bad_input_is_a_value_error(text: str | bytes) -> None:
    with pytest.raises(ValueError, match="line 1 column"):
        loads(text)
