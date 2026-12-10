"""Looking at a page the way Ozon serves it.

Every parser here reads a widget by name and a field by key, and Ozon renames
both without notice: a tool then answers with nothing, and nothing in its
answer says why. This reads the page raw — which widgets it holds, where a
given text sits — so the change can be found from the running server, with the
session it already has.
"""

from typing import Any, Final

from ozon_mcp.dependencies import get_session
from ozon_mcp.errors import DebugDisabledError
from ozon_mcp.models.debug import PageInspection, PageMatch, WidgetInfo
from ozon_mcp.settings import get_settings
from ozon_mcp.utils.serde import dumps, loads

_MAX_MATCHES: Final = 40
_MATCH_CHARS: Final = 400
_PAGE_FIELD_CHARS: Final = 600
_PAGE_SCOPE: Final = "(page)"


def _strings(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [text for key, value in node.items() for text in [str(key), *_strings(value)]]
    if isinstance(node, list):
        return [text for value in node for text in _strings(value)]
    return []


def _parsed(raw: Any) -> Any:
    if not isinstance(raw, str):
        return raw
    try:
        return loads(raw)
    except ValueError:
        return raw


def inspect_page(
    path: str, backend: str = "composer", widget: str | None = None, find: str | None = None, max_chars: int = 6000
) -> PageInspection:
    """The widgets of a page, the strings holding ``find``, and one widget's state."""
    if not get_settings().enable_debug:
        raise DebugDisabledError
    answer = get_session().fetch(path, backend=backend)
    states: dict[str, Any] = answer.get("widgetStates") or {}
    # A list's cursor is as often a field of the answer as a widget of the page.
    beside = {key: value for key, value in answer.items() if key != "widgetStates"}
    inspection = PageInspection(
        widgets=[WidgetInfo(key=key, size=len(str(raw))) for key, raw in states.items()],
        page={key: dumps(value)[:_PAGE_FIELD_CHARS] for key, value in beside.items()},
    )
    if find:
        needle = find.casefold()
        for key, raw in [*states.items(), (_PAGE_SCOPE, beside)]:
            for text in dict.fromkeys(_strings(_parsed(raw))):
                if needle in text.casefold() and len(inspection.matches) < _MAX_MATCHES:
                    inspection.matches.append(PageMatch(widget=key, value=text[:_MATCH_CHARS]))
    if widget:
        key = next((key for key in states if key.startswith(widget)), None)
        if key is not None:
            rendered = dumps(_parsed(states[key]))
            inspection.truncated = len(rendered) > max_chars
            inspection.state = rendered[:max_chars] if inspection.truncated else _parsed(states[key])
    return inspection
