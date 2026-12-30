"""Responses from grouped and smart CRM search."""

from pydantic import BaseModel, ConfigDict, Field

from megaplan_sdk.models.base import BaseEntity


class _SearchRow(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="allow")
    content_type: str | None = Field(None, alias="contentType")


class SearchGroup(_SearchRow):
    """One type of result and its total across all pages."""

    type: str | None = None
    items: list[BaseEntity] = Field(default_factory=list)
    total_items_count: int | None = Field(None, alias="totalItemsCount")


class SearchFoundField(_SearchRow):
    """Field that matched the query, possibly on a related model."""

    value: str | None = None
    hr_name: str | None = Field(None, alias="hrName")
    sub_model: BaseEntity | None = Field(None, alias="subModel")


class SearchResult(_SearchRow):
    """Smart search match with the original entity and matching fields."""

    model: BaseEntity | None = None
    title: str | None = None
    fields: list[SearchFoundField] = Field(default_factory=list)


class SearchGroupCounter(_SearchRow):
    """Number of smart search matches for one entity type."""

    type: str | None = None
    count: int | None = None
