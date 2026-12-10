"""Raw page inspection — a maintenance aid for when Ozon changes a page."""

from typing import Annotated, Literal

from pydantic import Field

from ozon_mcp.dependencies import run_blocking
from ozon_mcp.mcp_server import mcp
from ozon_mcp.models.debug import PageInspection
from ozon_mcp.services import debug


@mcp.tool()
async def inspect_page(
    path: Annotated[
        str,
        Field(description='An on-site path with its query, e.g. "/my/orderlist?selectedTab=archive".'),
    ],
    backend: Annotated[
        Literal["composer", "entrypoint"],
        Field(
            description='Which page-JSON endpoint serves it: "composer" for a page, "entrypoint" for a lazy section.'
        ),
    ] = "composer",
    widget: Annotated[
        str | None,
        Field(description='Return the state of the first widget whose key starts with this, e.g. "orderList".'),
    ] = None,
    find: Annotated[
        str | None,
        Field(description="Return the strings, keys included, that hold this text, with the widget each sits in."),
    ] = None,
    max_chars: Annotated[
        int, Field(ge=200, le=60000, description="Cut the widget state to this many characters of JSON.")
    ] = 6000,
) -> PageInspection:
    """GATED: needs OZON_ENABLE_DEBUG=1, otherwise raises [debug_disabled].
    A page as Ozon serves it, before any parser: the widgets it holds with their
    sizes, what the answer carries beside them (`page`: nextPage, pageInfo,
    layout), the strings containing `find`, and the raw state of one `widget`.
    Not a way to read the account — every other tool exists for that. This is for
    finding out what Ozon renamed when a tool starts answering with nothing: list
    the widgets, look for the text the site shows, read the widget it sits in.
    """
    return await run_blocking(lambda: debug.inspect_page(path, backend, widget, find, max_chars))
