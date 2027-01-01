"""Entity journal generics shared by all resources that expose history.

`HistoryMixin` needs a handful of members from the `BaseResource` it is mixed
into (`_build_path`, `_build_list_params`, `_parse_list_response`, `_http`,
`_page_content_type`). Those stay defined on `BaseResource`; `_HistoryHost`
below is a structural `Protocol` used only to type `self` inside this mixin's
methods, so mypy strict can check attribute access without a runtime or
import-time dependency on `base.py`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from typing import TYPE_CHECKING, Any, Protocol

from megaplan_sdk.exceptions import MegaplanError
from megaplan_sdk.logging_config import logger
from megaplan_sdk.models.history import (
    BasedOnHistory,
    Changeset,
    FieldChange,
    LinkEvent,
    parse_history_entry,
)
from megaplan_sdk.resources._id_param import IdParamMeta

if TYPE_CHECKING:
    from megaplan_sdk.http_client import HTTPClient

from megaplan_sdk.models.comment import Comment


def _parse_timestamp(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


class _HistoryHost(Protocol):
    """Members `HistoryMixin` requires from the resource it is mixed into."""

    _http: HTTPClient

    @property
    def _page_content_type(self) -> str | None: ...

    def _build_path(self, *parts: str) -> str: ...

    def _build_list_params(
        self,
        filter: Any | None = None,
        limit: int | None = None,
        page_after: Any | None = None,
        page_before: Any | None = None,
        page_with: Any | None = None,
        fields: Any | None = None,
        sort_by: list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
        page_content_type: str | None = None,
        page: Any | None = None,
        list_route: str | None = None,
        fields_strict: bool = False,
        **extra_params: Any,
    ) -> dict[str, Any]: ...

    def _parse_list_response(self, response: dict[str, Any]) -> list[Any]: ...

    async def _get_entity_history(
        self,
        entity_type: str,
        entity_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        *,
        route: str = "history",
    ) -> list[dict[str, Any]]: ...

    def _iterate_entity_history(
        self,
        entity_type: str,
        entity_id: int,
        limit: int = 100,
        raw: bool = False,
    ) -> AsyncIterator[Any]: ...

    async def _get_entity_comments(
        self,
        entity_type: str,
        entity_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
    ) -> list[Comment]: ...

    async def _get_link_events(
        self,
        entity_type: str,
        entity_id: int,
        since_id: int | None = None,
        since_time: str | None = None,
        limit: int = 100,
        entity_content_type: str | None = None,
    ) -> list[LinkEvent]: ...

    async def _search_entity_history(
        self,
        entity_type: str,
        entity_id: int,
        query: str,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]: ...


class _BoundHistoryHost(_HistoryHost, Protocol):
    _history_entity_type: str


class HistoryMixin(metaclass=IdParamMeta):
    """Journal and comment access for resources whose entity exposes them.

    ``_own_id_param_methods`` is this mixin's own set, renamed to a resource's
    id keyword. ``_id_param_methods`` is the accumulated union and is derived
    from it, so a sibling mixin (todos) is not overwritten.
    """

    _own_id_param_methods: tuple[str, ...] = (
        "get_history",
        "iterate_history",
        "get_link_events",
        "search_history",
        "_comments_of_entity",
    )
    """Journal access for resources whose entity has /history in the API."""

    async def _get_entity_history(
        self: _HistoryHost,
        entity_type: str,
        entity_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        *,
        route: str = "history",
    ) -> list[dict[str, Any]]:
        """Generic method to get history log for any entity.

        Args:
            entity_type: API resource type (e.g., "task", "project", "deal").
            entity_id: Entity identifier.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            route: Journal endpoint relative to the entity.

        Returns:
            List of history entries.
        """
        path = self._build_path("api", "v3", entity_type, str(entity_id), route)

        params = self._build_list_params(
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
        )

        response = await self._http.get(path, params=params if params else None)
        return self._parse_list_response(response)

    async def _iterate_entity_history(
        self: _HistoryHost,
        entity_type: str,
        entity_id: int,
        limit: int = 100,
        raw: bool = False,
    ) -> AsyncIterator[Any]:
        """Iterate the whole journal of an entity, page by page.

        Args:
            entity_type: API resource type (e.g. "task", "deal").
            entity_id: Entity identifier.
            limit: Number of entries per page.
            raw: Yield untouched payloads instead of parsed entries.

        Yields:
            Journal entries, newest first — the server's default order for
            `GET .../history` (no `sort_by` is sent). Confirmed empirically
            against a live account's deal journal (monotonically descending
            `timeCreated` across 6 entries, 2026-08-21); not a documented API
            contract, so treat it as an observation, not a guarantee.
        """
        page_after: dict[str, Any] | None = None
        seen: set[tuple[str | None, str]] = set()
        while True:
            page = await self._get_entity_history(entity_type, entity_id, limit, page_after)
            if not page:
                return
            last = page[-1]
            last_id = last.get("id")
            if len(page) >= limit and last_id is not None:
                key = (last.get("contentType"), str(last_id))
                if key in seen:
                    raise MegaplanError("Repeated history pagination cursor")
                seen.add(key)
                page_after = {"contentType": key[0], "id": last_id}
            for payload in page:
                yield payload if raw else parse_history_entry(payload)
            if len(page) < limit:
                return
            if last_id is None:
                logger.warning("History entry without id during pagination; stopping")
                return

    async def _get_link_events(
        self: _HistoryHost,
        entity_type: str,
        entity_id: int,
        since_id: int | None = None,
        since_time: str | None = None,
        limit: int = 100,
        entity_content_type: str | None = None,
    ) -> list[LinkEvent]:
        """Extract link/unlink events for an entity from its journal.

        The journal is the only place where a *single* link change is visible:
        the entity card exposes no list of related entities, so without this
        two states would have to be diffed (#link-tracking). Verified on the
        stand 2026-08-05: BasedOnHistory records appear on both sides of a link
        and carry ``unlink`` for removals.

        Args:
            entity_type: API resource type / path segment (e.g. "deal";
                for contractors this is the concrete subtype segment,
                "contractorCompany"/"contractorHuman" — see
                `ContractorsResource`).
            entity_id: Entity identifier.
            since_id: Return only events with a larger BasedOnHistory id.
            since_time: Return only events created strictly after this
                ISO-8601 timestamp. Mixed timezone awareness or invalid
                timestamps retain the legacy string comparison.
            limit: Number of journal entries per page.
            entity_content_type: contentType to match against
                `BasedOnHistory.based_model.content_type` when deciding which
                side of the link `entity_id` is on. Defaults to
                `self._page_content_type`. Callers whose path segment and
                contentType diverge (contractors: path segment is the
                concrete subtype, but `self._page_content_type` is the
                abstract "Contractor") must pass the concrete contentType
                explicitly here — the journal echoes back the concrete type,
                not the abstract one.

        Returns:
            Link events, newest first — this method just filters the stream
            from `_iterate_entity_history`, in the order that method yields
            it (see its docstring; this description previously said "oldest
            page first", which contradicted every public facade and was
            simply wrong — confirmed newest-first empirically against a live
            account's deal journal on 2026-08-21). No `sort_by` is sent to
            the server for either call, so this is the server's default
            order, not a documented contract — do not rely on it holding
            across accounts or API versions; use `since_id`/`since_time` to
            poll incrementally instead of indexing into the result.
        """
        threshold = _parse_timestamp(since_time) if since_time is not None else None
        events: list[LinkEvent] = []
        async for entry in self._iterate_entity_history(entity_type, entity_id, limit):
            if not isinstance(entry, BasedOnHistory):
                continue
            if since_id is not None and (entry.id is None or entry.id <= since_id):
                continue
            if since_time is not None:
                if entry.time_created is None:
                    continue
                value = entry.time_created.value
                timestamp = _parse_timestamp(value)
                if (
                    timestamp is not None
                    and threshold is not None
                    and (timestamp.tzinfo is None) == (threshold.tzinfo is None)
                ):
                    if timestamp <= threshold:
                        continue
                elif value <= since_time:
                    # Preserve legacy ordering for mixed or unparseable timestamps.
                    continue
            page_content_type = (
                entity_content_type if entity_content_type is not None else self._page_content_type
            )
            is_source = (
                entry.based_model is not None
                and entry.based_model.id == entity_id
                and entry.based_model.content_type == (page_content_type or "")
            )
            other = entry.generated_model if is_source else entry.based_model
            if other is None:
                continue
            events.append(
                LinkEvent(
                    id=entry.id,
                    time=entry.time_created,
                    user=entry.user,
                    unlink=entry.unlink,
                    other=other,
                    is_source=is_source,
                    description=entry.description,
                )
            )
        return events

    async def _search_entity_history(
        self: _HistoryHost,
        entity_type: str,
        entity_id: int,
        query: str,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Generic method to search in entity history log.

        Args:
            entity_type: API resource type (e.g., "task", "project", "deal").
            entity_id: Entity identifier.
            query: Search query.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.

        Returns:
            List of matching history entries.
        """
        path = self._build_path("api", "v3", entity_type, str(entity_id), "history", "search")

        params = self._build_list_params(
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
        )
        params_dict: dict[str, Any] = params if params is not None else {}
        params_dict["q"] = query

        response = await self._http.get(path, params=params_dict)
        return self._parse_list_response(response)

    async def _comments_of_entity(
        self: _BoundHistoryHost,
        entity_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
    ) -> list[Comment]:
        """Comments of this resource's own entity.

        Shared body behind ``get_comments``. A resource exposes it by overriding
        ``get_comments`` with a one-line delegation; the mixin method raises, so
        a resource that never had ``get_comments`` behaves as if it still does
        not.

        Args:
            entity_id: Entity identifier. Bound per resource under its own
                keyword — ``task_id``, ``deal_id``, ``project_id``.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.

        Returns:
            List of comments.
        """
        return await self._get_entity_comments(
            self._history_entity_type, entity_id, limit, page_after, page_before, page_with
        )

    if not TYPE_CHECKING:

        async def get_comments(
            self: _BoundHistoryHost,
            entity_id: int,
            limit: int | None = None,
            page_after: dict[str, Any] | None = None,
            page_before: dict[str, Any] | None = None,
            page_with: dict[str, Any] | None = None,
        ) -> list[Comment]:
            """Get comments for an entity.

            Only the resources that override this method actually have it. For
            every other resource the call fails as a missing attribute, because the
            method is inherited from a mixin shared by all of them.

            Raises:
                AttributeError: This resource does not expose ``get_comments``.
            """
            del entity_id, limit, page_after, page_before, page_with
            raise AttributeError(f"{type(self).__name__} has no attribute 'get_comments'")

    async def get_history(
        self: _BoundHistoryHost,
        entity_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        raw: bool = False,
    ) -> list[Any]:
        """Get the journal of an entity.

        The stream is mixed: ``Changeset`` (field changes), ``BasedOnHistory``
        (link/unlink), comments, trigger logs. Known types are parsed; unknown
        ones are returned as raw dicts, so a new server-side type never breaks
        the call.

        Args:
            task_id: Task identifier.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            raw: Return untouched payloads (pre-0.6.1 behaviour).

        Returns:
            Journal entries, newest first.

        Examples:
            >>> history = await client.tasks.get_history(task_id=123, limit=10)
        """
        entries = await self._get_entity_history(
            self._history_entity_type, entity_id, limit, page_after, page_before, page_with
        )
        if raw:
            return list(entries)
        return [parse_history_entry(entry) for entry in entries]

    async def iterate_history(
        self: _BoundHistoryHost,
        entity_id: int,
        limit: int = 100,
        raw: bool = False,
    ) -> AsyncIterator[Any]:
        """Iterate the entity's journal with automatic pagination.

        Args:
            task_id: Task identifier.
            limit: Number of entries per page.
            raw: Yield untouched payloads instead of parsed entries.

        Yields:
            Journal entries, newest first.
        """
        async for entry in self._iterate_entity_history(
            self._history_entity_type, entity_id, limit, raw
        ):
            yield entry

    async def get_link_events(
        self: _BoundHistoryHost,
        entity_id: int,
        since_id: int | None = None,
        since_time: str | None = None,
        limit: int = 100,
    ) -> list[LinkEvent]:
        """Get link/unlink events for an entity.

        Megaplan has no webhook for linking (the app event streams only carry
        on_after_create/update/drop) and the task card exposes no list of
        related entities — only counters. The journal does record every link
        change, so this is the way to learn *which* link appeared or
        disappeared without diffing two states of the task.

        Args:
            task_id: Task identifier.
            since_id: Return only events newer than this event id — store the
                largest id seen to poll incrementally.
            since_time: Return only events created strictly after this
                ISO-8601 timestamp. Mixed timezone awareness or invalid
                timestamps retain the legacy string comparison.
            limit: Number of journal entries fetched per page.

        Returns:
            Link events, newest first.

        Examples:
            >>> events = await client.tasks.get_link_events(task_id=77, since_id=1096)
            >>> for event in events:
            ...     verb = "отвязал" if event.unlink else "привязал"
            ...     print(verb, event.other.content_type, event.other.id)
        """
        return await self._get_link_events(
            self._history_entity_type, entity_id, since_id, since_time, limit
        )

    async def search_history(
        self: _BoundHistoryHost,
        entity_id: int,
        query: str,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Search in entity history log.

        Args:
            task_id: Task identifier.
            query: Search query.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.

        Returns:
            List of matching history entries.

        Examples:
            >>> results = await client.tasks.search_history(task_id=123, query="status")
        """
        return await self._search_entity_history(
            self._history_entity_type, entity_id, query, limit, page_after, page_before, page_with
        )


async def _field_changes(
    entries: AsyncIterator[Any], field: str | None
) -> AsyncIterator[FieldChange]:
    """Yield only embedded changes, even when changesCount indicates more."""
    async for entry in entries:
        if isinstance(entry, Changeset):
            for change in entry.changes or ():
                if field is None or change.field == field:
                    yield change


class HistoryDataMixin(metaclass=IdParamMeta):
    """Additional journal reads for entities with a history/data route."""

    _own_id_param_methods: tuple[str, ...] = ("get_history_data", "iterate_field_changes")

    async def get_history_data(
        self: _BoundHistoryHost,
        entity_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        raw: bool = False,
    ) -> list[Any]:
        """Read one history/data page with the same decoding as get_history."""
        entries = await self._get_entity_history(
            self._history_entity_type,
            entity_id,
            limit,
            page_after,
            page_before,
            page_with,
            route="history/data",
        )
        return entries if raw else [parse_history_entry(entry) for entry in entries]

    async def iterate_field_changes(
        self: _BoundHistoryHost,
        entity_id: int,
        field: str | None = None,
        limit: int = 100,
    ) -> AsyncIterator[FieldChange]:
        """Yield embedded changes in server order, optionally matching an exact field."""
        entries = self._iterate_entity_history(self._history_entity_type, entity_id, limit)
        async for change in _field_changes(entries, field):
            yield change
