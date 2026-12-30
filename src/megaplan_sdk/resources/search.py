"""Search CRM groups, smart matches and individual entity collections."""

from typing import Any

from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.search import SearchGroup, SearchGroupCounter, SearchResult
from megaplan_sdk.pagination import Page
from megaplan_sdk.resources.base import BaseResource


def _query(q: str) -> str:
    if not isinstance(q, str) or not q.strip():
        raise ValueError("q must contain search text")
    return q


class SearchableResource(BaseResource):
    """Entity collections supporting a dedicated search route."""

    _search_route: str

    async def search(
        self,
        q: str,
        *,
        limit: int | None = None,
        page: Page | None = None,
        fields: Any = None,
        sort_by: list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
    ) -> list[BaseEntity]:
        """Find one page of entity references. The server may repeat cursor results."""
        params = self._build_list_params(
            q=_query(q),
            limit=limit,
            page=page,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
        )
        path = self._build_path("api", "v3", self._search_route, "search")
        return await self._get_list(path, BaseEntity, params)


class SearchResource(BaseResource):
    """Global and smart CRM search."""

    async def groups(
        self,
        q: str,
        *,
        content_types: list[str] | None = None,
        limit: int | None = None,
        fields: Any = None,
    ) -> list[SearchGroup]:
        """Return groups of matching entities. The limit applies within each group."""
        params = self._build_list_params(
            q=_query(q), contentTypes=content_types, limit=limit, fields=fields
        )
        return await self._get_list(self._build_path("api", "v3", "search"), SearchGroup, params)

    def _smart_params(
        self,
        q: str,
        content_types: list[str] | None,
        limit: int | None,
        offset: int | None,
        sort: str | None,
        group_by_parent: bool | None,
    ) -> dict[str, Any]:
        if offset is not None and (type(offset) is not int or offset < 0):
            raise ValueError("offset must be a non-negative integer")
        return self._build_list_params(
            q=_query(q),
            contentTypes=content_types,
            limit=limit,
            offset=offset,
            sort=sort,
            groupByParent=group_by_parent,
        )

    async def smart(
        self,
        q: str,
        *,
        content_types: list[str] | None = None,
        limit: int | None = None,
        offset: int | None = None,
        sort: str | None = None,
        group_by_parent: bool | None = None,
    ) -> list[SearchResult]:
        """Return matches with field details, starting at the zero-based offset."""
        params = self._smart_params(q, content_types, limit, offset, sort, group_by_parent)
        return await self._get_list(
            self._build_path("api", "v3", "smartsearch"), SearchResult, params
        )

    async def total(
        self,
        q: str,
        *,
        content_types: list[str] | None = None,
        limit: int | None = None,
        offset: int | None = None,
        sort: str | None = None,
        group_by_parent: bool | None = None,
    ) -> list[SearchGroupCounter]:
        """Return smart search counts by type for the given query."""
        params = self._smart_params(q, content_types, limit, offset, sort, group_by_parent)
        return await self._get_list(
            self._build_path("api", "v3", "smartsearch", "total"), SearchGroupCounter, params
        )
