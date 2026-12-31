"""JSON in and out.

Ozon's payloads are large and read on every call, so they go through
pydantic-core, the compiled parser pydantic already brings along. Not orjson:
its releases up to 3.13.0 can write past their buffer on nested arrays and take
one object key for another, and what is parsed here is text sellers wrote.

Russian text stays readable without being asked, and these wrappers hand back
``str``, which is what every caller wants.
"""

from typing import Any

from pydantic_core import from_json, to_json


def dumps(value: Any, *, indent: bool = False) -> str:
    """Compact JSON text; ``indent`` only for files a person may open."""
    return to_json(value, indent=2 if indent else None, inf_nan_mode="null").decode()


def loads(text: str | bytes) -> Any:
    """Parse JSON, raising ``ValueError`` on bad input as the stdlib does."""
    return from_json(text, allow_inf_nan=False)
