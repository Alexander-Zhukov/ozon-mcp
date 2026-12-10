"""DTOs of raw page inspection."""

from typing import Any

from pydantic import Field

from ozon_mcp.models.base import OzonModel


class WidgetInfo(OzonModel):
    key: str = Field(description="The widget's key in the page, e.g. orderList-123-default-1.")
    size: int = Field(description="Length of its state as JSON, in characters.")


class PageMatch(OzonModel):
    widget: str = Field(description='The widget the string sits in, or "(page)" for the answer\'s own fields.')
    value: str = Field(description="A string in that widget's state holding the text looked for, cut when long.")


class PageInspection(OzonModel):
    """What a page holds, before any parser has an opinion about it."""

    widgets: list[WidgetInfo] = Field(default_factory=list)
    page: dict[str, str] = Field(
        default_factory=dict,
        description="What the answer holds beside its widgets — nextPage, pageInfo, layout — each as JSON, cut when long.",
    )
    matches: list[PageMatch] = Field(default_factory=list)
    state: Any = Field(default=None, description="The parsed state of the widget asked for, when one was.")
    truncated: bool = Field(default=False, description="Whether `state` was cut to fit `max_chars`.")
