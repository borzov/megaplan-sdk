"""Base resource class for Megaplan API resources."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar

from megaplan_sdk.cache import invalidate_after_write
from megaplan_sdk.constants import ContentType
from megaplan_sdk.exceptions import AuthorizationError, MegaplanError, NotFoundError
from megaplan_sdk.http_client import HTTPClient
from megaplan_sdk.logging_config import logger
from megaplan_sdk.models.bulk import ApiCall, BulkCallResult
from megaplan_sdk.registry import content_type_for
from megaplan_sdk.resources._expand import ExpandRule
from megaplan_sdk.resources._history import HistoryMixin
from megaplan_sdk.resources._id_param import IdParamMeta
from megaplan_sdk.resources._list_params import ListParamsMixin
from megaplan_sdk.resources._related import RelatedMixin
from megaplan_sdk.resources._todos import EntityTodosMixin

if TYPE_CHECKING:
    from megaplan_sdk.cache import EntityCache
    from megaplan_sdk.models.comment import Comment
    from megaplan_sdk.models.contractor import Contractor
    from megaplan_sdk.models.milestone import Milestone

T = TypeVar("T")
_EMPLOYEE_CONCURRENCY = 8


def positive_id(value: int) -> int:
    """Validate an integer identifier before interpolating it into an API path."""
    if type(value) is not int or value < 1:
        raise ValueError("Expected a positive integer ID")
    return value


class BaseResource(
    HistoryMixin, EntityTodosMixin, ListParamsMixin, RelatedMixin, metaclass=IdParamMeta
):
    """Base class for all API resources.

    Provides common functionality for making API requests.
    """

    def __init__(
        self,
        http_client: HTTPClient,
        cache: "EntityCache | None" = None,
        default_comments_limit: int | None = None,
        default_history_limit: int | None = None,
    ) -> None:
        """Initialize base resource.

        Args:
            http_client: HTTP client for making requests.
            cache: Optional entity cache for caching related entities.
            default_comments_limit: Default limit for comments in get_full_details().
                None = use API default (no explicit limit).
            default_history_limit: Default limit for history in get_full_details().
                None = use API default (no explicit limit).
        """
        self._http = http_client
        self._cache = cache
        self._default_comments_limit = default_comments_limit
        self._default_history_limit = default_history_limit

    # Default contentType for pagination refs (page_after/before/with). Resource
    # subclasses override this so a bare int id can be wrapped into the entity
    # link {contentType, id} the server requires (#23). None = unknown.
    _page_content_type: str | None = None

    # Declarative expand pipeline (see _expand.py). Subclasses fill
    # _expand_rules with field name -> ExpandRule; the engine loads the
    # referenced entities and replaces the reference fields on immutable
    # copies, so expand never changes the listed entity's type (#BUG-2).
    _expand_rules: ClassVar[dict[str, ExpandRule]] = {}

    def _backfill_deduplicated_refs(self, data: list[Any]) -> list[Any]:
        """Fill bare entity references from their full form elsewhere in the page.

        The server embeds a repeated entity fully only once per response; every
        later mention — in another field, another item, or nested inside another
        entity — arrives as a bare ``{contentType, id}`` (#36). The full object
        is already in the payload, so the repeats are repaired locally, without
        an extra request (#BUG-4). Verified on the stand: for a page of 30 deals
        every bare ``manager`` had a full form somewhere in the same response,
        which is why the whole payload is scanned and not just the top level.

        Args:
            data: Raw list payload as returned by the API.

        Returns:
            The payload with bare references replaced by their full form.
        """
        full_forms: dict[tuple[str, str], dict[str, Any]] = {}

        def collect(node: Any) -> None:
            if isinstance(node, dict):
                key = self._ref_key(node)
                if key is not None and not self._is_bare_ref(node):
                    known = full_forms.get(key)
                    if known is None or len(node) > len(known):
                        full_forms[key] = node
                for value in node.values():
                    collect(value)
            elif isinstance(node, list):
                for value in node:
                    collect(value)

        def repair(node: Any) -> Any:
            if isinstance(node, dict):
                key = self._ref_key(node)
                if key is not None and self._is_bare_ref(node):
                    return full_forms.get(key, node)
                return {name: repair(value) for name, value in node.items()}
            if isinstance(node, list):
                return [repair(value) for value in node]
            return node

        collect(data)
        if not full_forms:
            return data
        return [repair(item) for item in data]

    @staticmethod
    def _ref_key(node: dict[str, Any]) -> tuple[str, str] | None:
        """Identity of an entity reference: (contentType, id), or None."""
        content_type, entity_id = node.get("contentType"), node.get("id")
        if isinstance(content_type, str) and isinstance(entity_id, str | int):
            return content_type, str(entity_id)
        return None

    @staticmethod
    def _is_bare_ref(node: dict[str, Any]) -> bool:
        """Whether the node carries nothing but contentType and id."""
        return set(node) <= {"contentType", "id"}

    def _build_path(self, *parts: str) -> str:
        """Build API path from parts.

        Args:
            *parts: Path parts.

        Returns:
            Combined path.
        """
        return "/" + "/".join(str(part).strip("/") for part in parts if part)

    def _normalize_base_entity(self, entity: Any) -> Any:
        """Normalize BaseEntity to ensure correct format.

        Ensures BaseEntity objects have contentType and id in correct format.
        Converts Pydantic models to dicts and ensures id is int (not string).

        Args:
            entity: BaseEntity as dict, Pydantic model, or other object.

        Returns:
            Normalized BaseEntity as dict.
        """
        # Handle dict - normalize id field
        if isinstance(entity, dict):
            normalized = dict(entity)
            if "id" in normalized and isinstance(normalized["id"], str):
                try:
                    normalized["id"] = int(normalized["id"])
                except (ValueError, TypeError):
                    pass
            return normalized

        # Handle Pydantic models
        if hasattr(entity, "model_dump"):
            payload: dict[str, Any] = entity.model_dump(by_alias=True)
            return payload

        # Handle objects with id attribute
        if hasattr(entity, "id"):
            content_type = getattr(entity, "contentType", None) or getattr(
                entity, "content_type", None
            )
            return {"contentType": content_type, "id": entity.id}

        return entity

    async def _iterate_generic(
        self,
        content_type: str,
        list_method: Callable[..., Awaitable[list[T]]],
        limit: int = 100,
        **kwargs: Any,
    ) -> AsyncIterator[T]:
        """Generic iterator for paginating through resources.

        Args:
            content_type: Entity type for pageAfter (e.g. "Task", "Deal").
            list_method: The list() method to call for pagination.
            limit: Items per page.
            **kwargs: Additional parameters to pass to list_method.

        Yields:
            Individual items from the paginated results.
        """
        page_after = kwargs.pop("page_after", None)
        cursors: set[tuple[str, int]] = set()

        while True:
            items: list[T] = await list_method(limit=limit, page_after=page_after, **kwargs)
            # The caller's starting position applies only to the first request.
            # All subsequent requests continue from the last raw item.
            for position in ("page", "page_before", "page_with"):
                kwargs.pop(position, None)
            if not items:
                break

            last_item = items[-1]
            item_id = getattr(last_item, "id", None)
            if len(items) >= limit and item_id is not None:
                item_type = getattr(last_item, "content_type", None) or content_type
                key = (item_type, item_id)
                if key in cursors:
                    raise MegaplanError(f"Repeated pagination cursor for {content_type}")
                cursors.add(key)
                page_after = {"contentType": item_type, "id": item_id}

            for item in items:
                yield item

            if len(items) < limit:
                break
            if item_id is None:
                logger.warning(f"Entity without id during pagination: {type(last_item).__name__}")
                break

    async def _get_entity_comments(
        self,
        entity_type: str,
        entity_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
    ) -> list["Comment"]:
        """Generic method to get comments for any entity.

        Args:
            entity_type: API path segment (e.g. "task", "todo", "project", "deal", "contractor").
            entity_id: Entity identifier.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.

        Returns:
            List of comments.
        """
        from megaplan_sdk.models.comment import Comment

        path = self._build_path("api", "v3", entity_type, str(entity_id), "comments")

        params = self._build_list_params(
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
        )

        response = await self._http.get(path, params=params if params else None)
        data = self._parse_list_response(response)

        return [Comment(**item) if isinstance(item, dict) else item for item in data]

    async def _iterate_collection(
        self, path: str, model: type[T], *, limit: int = 100, **query: Any
    ) -> AsyncIterator[T]:
        """Follow pagination metadata even when the server ignores the page size."""
        if isinstance(limit, bool) or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        params = self._build_list_params(limit=limit, **query)
        seen: set[tuple[str, str]] = set()
        count = 0
        while True:
            response = await self._http.get(path, params=params)
            rows = response.get("data")
            if not isinstance(rows, list):
                raise MegaplanError("Expected collection data")
            page = (response.get("meta") or {}).get("pagination") or {}
            if not rows:
                if page.get("hasMoreNext"):
                    raise MegaplanError("Empty page with more results")
                return
            last = rows[-1]
            key = (last["contentType"], str(last["id"]))
            if key in seen:
                raise MegaplanError("Repeated pagination cursor")
            seen.add(key)
            for row in self._backfill_deduplicated_refs(rows):
                yield model(**row)
            count += len(rows)
            more = page.get("hasMoreNext")
            if more is None:
                total = page.get("count")
                more = count < total if isinstance(total, int) else len(rows) == limit
            if not more:
                return
            params["pageAfter"] = {"contentType": key[0], "id": last["id"]}

    async def _collection(self, path: str, model: type[T], **query: Any) -> list[T]:
        """Collect every page of a related list."""
        return [item async for item in self._iterate_collection(path, model, **query)]

    async def _get_list(
        self,
        path: str,
        model_class: type[T],
        params: dict[str, Any] | None = None,
    ) -> list[T]:
        """Generic method to fetch and parse list response.

        Args:
            path: API endpoint path.
            model_class: Pydantic model class for items.
            params: Query parameters.

        Returns:
            List of model instances.
        """
        response = await self._http.get(path, params=params)
        data = self._backfill_deduplicated_refs(self._parse_list_response(response))

        return [model_class(**item) if isinstance(item, dict) else item for item in data]

    async def _create_entity(
        self,
        entity_type: str,
        data: dict[str, Any],
        model_class: type[T],
    ) -> T:
        """Generic create method.

        Args:
            entity_type: API resource type (e.g. "task", "project").
            data: Entity data.
            model_class: Pydantic model class.

        Returns:
            Created entity instance.
        """
        path = self._build_path("api", "v3", entity_type)
        response = await self._http.post(path, json_data=data)
        return model_class(**response["data"])

    async def _get_entity(
        self,
        entity_type: str,
        entity_id: int | str,
        model_class: type[T],
        fields: list[str] | None = None,
    ) -> T:
        """Generic get method.

        Args:
            entity_type: API resource type.
            entity_id: Entity identifier.
            model_class: Pydantic model class.
            fields: Extra fields to request on the card (additive; the same
                mechanism ``_get_milestones_generic`` relies on).

        Returns:
            Entity instance.
        """
        path = self._build_path("api", "v3", entity_type, str(entity_id))
        params = {"fields": fields} if fields else None
        response = await self._http.get(path, params=params)
        return model_class(**response["data"])

    async def _update_entity(
        self,
        entity_type: str,
        entity_id: int,
        data: dict[str, Any],
        model_class: type[T],
    ) -> T:
        """Generic update method.

        Args:
            entity_type: API resource type.
            entity_id: Entity identifier.
            data: Updated entity data.
            model_class: Pydantic model class.

        Returns:
            Updated entity instance.
        """
        path = self._build_path("api", "v3", entity_type, str(entity_id))
        with invalidate_after_write(self._cache, entity_type):
            response = await self._http.post(path, json_data=data)
        return model_class(**response["data"])

    async def _delete_entity(
        self,
        entity_type: str,
        entity_id: int,
    ) -> None:
        """Generic delete method.

        Args:
            entity_type: API resource type.
            entity_id: Entity identifier.
        """
        path = self._build_path("api", "v3", entity_type, str(entity_id))
        with invalidate_after_write(self._cache, entity_type):
            await self._http.delete(path)

    async def _get_entity_cached(
        self,
        entity_type: str,
        entity_id: int,
        model_class: type[T],
        use_cache: bool = True,
    ) -> T:
        """Get entity with optional caching.

        Fetches entity from cache if available and not expired,
        otherwise fetches from API and caches result.

        Args:
            entity_type: API resource type (e.g., "employee", "task").
            entity_id: Entity identifier.
            model_class: Pydantic model class for parsing.
            use_cache: Whether to use cache (default: True).

        Returns:
            Entity instance.

        Examples:
            >>> employee = await resource._get_entity_cached(
            ...     "employee", 123, Employee
            ... )
        """
        # Determine contentType from entity_type
        content_type = self._entity_type_to_content_type(entity_type)

        if use_cache:
            cached = self._cache_get(content_type, entity_id, model_class)
            if cached is not None:
                return cached

        generation = self._cache.invalidation_version if self._cache else None
        entity = await self._get_entity(entity_type, entity_id, model_class)

        if use_cache and self._cache and generation == self._cache.invalidation_version:
            self._cache_put(content_type, entity_id, entity)

        return entity

    def _cache_get(self, content_type: str, entity_id: int, model_class: type[T]) -> T | None:
        """Read an entity from cache, parsing the stored payload into a model.

        The cache storage format is decided here and in _cache_put ONLY —
        no other code may interpret cached payloads.
        """
        if not self._cache:
            return None
        cached = self._cache.get(content_type, entity_id)
        if cached is None:
            return None
        return model_class(**cached) if isinstance(cached, dict) else cached

    def _cache_put(self, content_type: str, entity_id: int, entity: Any) -> None:
        """Store an entity in cache as a by-alias dict (the storage format)."""
        if self._cache:
            self._cache.set(content_type, entity_id, entity.model_dump(by_alias=True))

    async def _load_related_entities(
        self,
        entities: list[Any],
        entity_type: str,
        model_class: type[T],
    ) -> dict[int, T]:
        """Batch load related entities with caching.

        Collects unique entity IDs, checks cache for each,
        then fetches missing ones in parallel.

        Args:
            entities: List of BaseEntity references to load (can contain None).
            entity_type: API resource type (e.g., "employee", "contractor").
            model_class: Pydantic model class.

        Returns:
            Dict mapping entity ID to loaded entity.

        Examples:
            >>> # Load all unique responsible employees from tasks
            >>> responsible_refs = [task.responsible for task in tasks]
            >>> employees = await resource._load_related_entities(
            ...     responsible_refs, "employee", Employee
            ... )
            >>> # employees = {123: Employee(...), 456: Employee(...)}
        """
        ids = [entity.id for entity in entities if hasattr(entity, "id")]
        return await self._get_many_individual(entity_type, ids, model_class, best_effort=True)

    async def _bulk_get_entities_by_links(
        self, links: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """POST /api/v3/bulk/getEntitiesByLinks (raw, internal).

        Body is a plain JSON array of ``{"contentType", "id"}`` links.
        The endpoint silently drops inaccessible entities and does NOT
        preserve order. Do NOT use for Employee — the server 500s (#FR-1).
        """
        path = self._build_path("api", "v3", "bulk", "getEntitiesByLinks")
        response = await self._http.post(path, json_data=links, retry_on_error=True)
        data: list[dict[str, Any]] = response.get("data", [])
        return data

    async def _get_many_via_bulk(
        self,
        content_type: str,
        ids: list[int],
        model_class: type[T],
        use_cache: bool = True,
    ) -> dict[int, T]:
        """Batch-fetch entities by id via the bulk endpoint, keyed by id.

        Missing/inaccessible ids are absent from the result. Cache is read
        and populated. Order is irrelevant since the result is a dict.
        """
        result: dict[int, T] = {}
        missing: list[int] = []
        for entity_id in dict.fromkeys(ids):  # de-dupe, preserve order
            if use_cache:
                cached = self._cache_get(content_type, entity_id, model_class)
                if cached is not None:
                    result[entity_id] = cached
                    continue
            missing.append(entity_id)

        if missing:
            links = [{"contentType": content_type, "id": str(i)} for i in missing]
            generation = self._cache.invalidation_version if self._cache else None
            for item in await self._bulk_get_entities_by_links(links):
                entity = model_class(**item)
                entity_id = int(item["id"])
                result[entity_id] = entity
                if use_cache and self._cache and generation == self._cache.invalidation_version:
                    self._cache_put(content_type, entity_id, entity)
        return result

    async def _get_many_individual(
        self,
        entity_type: str,
        ids: list[int],
        model_class: type[T],
        use_cache: bool = True,
        *,
        best_effort: bool = False,
    ) -> dict[int, T]:
        """Fetch entities by id via parallel single gets, keyed by id.

        Fallback for entity types the bulk endpoint cannot handle (Employee
        500s — #FR-1). Inaccessible ids are dropped.
        """
        unique = list(dict.fromkeys(ids))
        result: dict[int, T] = {}
        for start in range(0, len(unique), _EMPLOYEE_CONCURRENCY):
            batch = unique[start : start + _EMPLOYEE_CONCURRENCY]
            fetched = await asyncio.gather(
                *(
                    self._get_entity_cached(entity_type, i, model_class, use_cache=use_cache)
                    for i in batch
                ),
                return_exceptions=True,
            )
            for entity_id, entity in zip(batch, fetched, strict=True):
                if isinstance(entity, (NotFoundError, AuthorizationError)):
                    continue
                if best_effort and isinstance(entity, Exception):
                    continue
                if isinstance(entity, BaseException):
                    raise entity
                result[entity_id] = entity
        return result

    @staticmethod
    def _entity_type_to_content_type(entity_type: str) -> str:
        """Convert API entity type to contentType.

        Uses explicit mapping to avoid issues with capitalize() on CamelCase names.
        For example, "contractorCompany" would become "Contractorcompany" with capitalize(),
        but API expects "ContractorCompany".

        Args:
            entity_type: API resource type (e.g., "employee", "task", "todo", "contractorCompany").

        Returns:
            ContentType string (e.g., "Employee", "Task", "ContractorCompany").

        Examples:
            >>> BaseResource._entity_type_to_content_type("employee")
            'Employee'
            >>> BaseResource._entity_type_to_content_type("task")
            'Task'
            >>> BaseResource._entity_type_to_content_type("todo")
            'Todo'
            >>> BaseResource._entity_type_to_content_type("contractorCompany")
            'ContractorCompany'
        """
        return content_type_for(entity_type)

    @staticmethod
    def _parse_contractor_response(data: dict[str, Any]) -> "Contractor":
        """Parse contractor response and return appropriate type.

        Args:
            data: Contractor data dictionary.

        Returns:
            Contractor, ContractorCompany, or ContractorHuman instance.
        """
        from megaplan_sdk.models.contractor import Contractor, ContractorCompany, ContractorHuman

        content_type = data.get("contentType", ContentType.CONTRACTOR)
        if content_type == ContentType.CONTRACTOR_COMPANY:
            return ContractorCompany(**data)
        elif content_type == ContentType.CONTRACTOR_HUMAN:
            return ContractorHuman(**data)
        return Contractor(**data)

    async def _bulk_calls(self, calls: list[Any]) -> list[BulkCallResult]:
        """Send several API calls in one request to ``POST /api/v3/bulk``.

        Results keep the order of ``calls`` and each carries its own status, so
        a failing call does not sink the batch (verified 2026-08-07).

        Args:
            calls: ApiCall models or dicts with method/url[/body].

        Returns:
            One result per call, in the same order.
        """
        payload: dict[str, Any] = {
            "contentType": "BulkApiCall",
            "calls": [
                (call if isinstance(call, ApiCall) else ApiCall(**call)).to_payload()
                for call in calls
            ],
        }
        writes = [
            call["url"]
            for call in payload["calls"]
            if call["method"] not in {"GET", "HEAD", "OPTIONS"}
        ]
        with invalidate_after_write(self._cache, *writes):
            response = await self._http.post(
                self._build_path("api", "v3", "bulk"), json_data=payload, retry_on_error=not writes
            )
        rows = response.get("data")
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise MegaplanError("Expected a list of bulk results")
        expected = len(payload["calls"])
        if len(rows) != expected:
            raise MegaplanError(
                f"Bulk response length mismatch: expected {expected}, got {len(rows)}"
            )
        return [BulkCallResult.from_payload(item) for item in rows]

    async def _get_linked_entities(
        self,
        entity_id: int,
        subresource: str,
        model_class: type[T],
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        fields: Any | None = None,
        sort_by: list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
    ) -> list[T]:
        """Fetch a related-entity subresource of this resource's entity.

        Args:
            entity_id: Identifier of the owning entity.
            subresource: Subresource name, e.g. "linkedDeals".
            model_class: Model the returned entities are parsed into.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            fields: Additional fields to request from the API.
            sort_by: Sort fields.
            only_requested_fields: Return only requested fields.

        Returns:
            Parsed related entities.
        """
        entity_type = (self._page_content_type or "").lower()
        path = self._build_path("api", "v3", entity_type, str(entity_id), subresource)
        params = self._build_list_params(
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
        )
        return await self._get_list(path, model_class, params)

    async def _fetch_details_parallel(
        self,
        fetch_map: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute fetch tasks in parallel safely.

        Uses return_exceptions=True to prevent one failed fetch
        from breaking the entire request. Errors are logged but
        don't stop execution.

        Args:
            fetch_map: Dictionary of task_name -> coroutine.

        Returns:
            Dictionary of task_name -> result (None on error).
        """
        if not fetch_map:
            return {}

        results = await asyncio.gather(*fetch_map.values(), return_exceptions=True)

        final_data: dict[str, Any] = {}
        for key, result in zip(fetch_map.keys(), results, strict=True):
            if isinstance(result, NotImplementedError):
                # A knowingly unsupported feature must fail loudly,
                # not degrade to None
                raise result
            if isinstance(result, Exception):
                logger.warning(f"Failed to fetch {key}: {result}")
                final_data[key] = None
            else:
                final_data[key] = result

        return final_data

    def _parse_list_response(self, response: dict[str, Any]) -> list[Any]:
        """Parse list response from API.

        Args:
            response: API response dictionary.

        Returns:
            List of items from response data.
        """
        data = response.get("data", [])
        return data if isinstance(data, list) else []

    def _parse_single_response(self, response: dict[str, Any]) -> dict[str, Any]:
        """Parse single entity response from API.

        Args:
            response: API response dictionary.

        Returns:
            Entity data dictionary.
        """
        data = response.get("data", {})
        return data if isinstance(data, dict) else {}

    async def _expand_references(
        self,
        entities: list[Any],
        expand: list[str] | None,
    ) -> list[Any]:
        """Run the declarative expand pipeline over listed entities.

        Loads the reference fields requested in ``expand`` per ``_expand_rules``
        (cache-first, batched), then replaces those references with the loaded
        entities on immutable copies. The listed entity keeps its type, so
        ``list(expand=[...])`` returns the same model as ``list()`` (#BUG-2).

        Args:
            entities: Listed entities to expand.
            expand: Requested field names (unknown names are ignored).
                None or empty list returns ``entities`` unchanged.

        Returns:
            Copies of the entities with the requested references loaded.
        """
        if not expand or not entities:
            return entities

        loaded_maps: dict[str, dict[int, Any]] = {}
        for field_name in expand:
            rule = self._expand_rules.get(field_name)
            if rule is None:
                continue
            refs = [
                ref
                for entity in entities
                if (ref := getattr(entity, field_name, None)) is not None and hasattr(ref, "id")
            ]
            if refs:
                loaded_maps[field_name] = await self._load_related_entities(
                    refs, rule.entity_type, rule.model
                )

        return self._replace_references(entities, loaded_maps)

    def _replace_references(
        self,
        entities: list[Any],
        loaded_maps: dict[str, dict[int, Any]],
    ) -> list[Any]:
        """Replace reference fields with loaded entities on immutable copies."""
        results: list[Any] = []
        for entity in entities:
            updates: dict[str, Any] = {}
            for field_name, loaded in loaded_maps.items():
                ref = getattr(entity, field_name, None)
                if ref is not None and hasattr(ref, "id") and ref.id in loaded:
                    updates[field_name] = loaded[ref.id]
            results.append(entity.model_copy(update=updates) if updates else entity)
        return results

    async def _get_milestones_generic(
        self,
        entity_type: str,
        entity_id: int,
    ) -> list[Any]:
        """Generic method to get milestones for any entity (task or project).

        Note: Direct endpoint /{entity_type}/{id}/milestones returns 500 error.
        This method uses /{entity_type}/{id} with fields parameter to get milestones.

        Args:
            entity_type: API resource type ("task" or "project").
            entity_id: Entity identifier.

        Returns:
            List of Milestone objects.
        """
        from megaplan_sdk.exceptions import ServerError
        from megaplan_sdk.models.milestone import Milestone

        try:
            path = self._build_path("api", "v3", entity_type, str(entity_id))
            response = await self._http.get(path, params={"fields": ["milestones"]})
            entity_data = response.get("data", {})

            milestones_data = entity_data.get("milestones", [])
            if not milestones_data:
                return []

            if not isinstance(milestones_data, list):
                milestones_data = [milestones_data]

            return [
                Milestone(**item) if isinstance(item, dict) else item for item in milestones_data
            ]
        except ServerError:
            # Return empty list if server error occurs
            return []

    @staticmethod
    def _normalize_datetime_field(
        data_dict: dict[str, Any],
        field_name: str = "date",
    ) -> dict[str, Any]:
        """Normalize DateTime field by converting string to DateTime object.

        Returns a new dictionary with normalized field. Does not mutate the input.

        Args:
            data_dict: Data dictionary to normalize.
            field_name: Name of the field to normalize (default: "date").

        Returns:
            New dictionary with normalized DateTime field.

        Examples:
            >>> data = {"date": "2026-03-15T10:00:00Z"}
            >>> normalized = _normalize_datetime_field(data)
            >>> normalized
            {"date": {"contentType": "DateTime", "value": "2026-03-15T10:00:00Z"}}
        """
        if field_name in data_dict and isinstance(data_dict[field_name], str):
            # API expects DateTime object with contentType and value
            return {
                **data_dict,
                field_name: {"contentType": ContentType.DATE_TIME, "value": data_dict[field_name]},
            }
        return data_dict

    async def _add_milestone_generic(
        self,
        entity_type: str,
        entity_id: int,
        milestone_data: Any,
    ) -> "Milestone":
        """Generic method to add milestone to any entity (task or project).

        Args:
            entity_type: API resource type ("task" or "project").
            entity_id: Entity identifier.
            milestone_data: Milestone data as Milestone object or dict.
                Required fields: description, type, date.
                Type must be one of: "report", "reminder", "note".
                Date can be ISO 8601 string, DateTime object, or dict.

        Returns:
            Created Milestone object.
        """
        from megaplan_sdk.models.milestone import Milestone

        # 1. Convert to dict
        if isinstance(milestone_data, Milestone):
            data_dict = milestone_data.model_dump(by_alias=True, exclude_none=True, exclude={"id"})
        else:
            data_dict = dict(milestone_data)
            data_dict.pop("id", None)
            if "contentType" not in data_dict:
                data_dict["contentType"] = "Milestone"

        # 2. Normalize date field (unified for both cases)
        data_dict = self._normalize_datetime_field(data_dict, "date")

        # 3. Send request
        path = self._build_path("api", "v3", entity_type, str(entity_id), "milestones")
        response = await self._http.post(path, json_data=data_dict)
        data = response.get("data", response)
        return Milestone(**data) if isinstance(data, dict) else data

    @staticmethod
    def _parse_mixed_task_project_response(
        data: list[Any],
    ) -> list[Any]:
        """Parse response containing mixed Task/Project entities.

        Determines entity type by contentType field and creates appropriate model.

        Args:
            data: List of entity dictionaries from API response.

        Returns:
            List of Task or Project instances.

        Examples:
            >>> data = [
            ...     {"contentType": "Task", "id": 1, "name": "Task 1"},
            ...     {"contentType": "Project", "id": 2, "name": "Project 1"},
            ... ]
            >>> entities = BaseResource._parse_mixed_task_project_response(data)
            >>> type(entities[0]).__name__
            'Task'
            >>> type(entities[1]).__name__
            'Project'
        """
        from megaplan_sdk.models.project import Project
        from megaplan_sdk.models.task import Task

        result: list[Any] = []
        for item in data:
            if not isinstance(item, dict):
                result.append(item)
                continue

            content_type = item.get("contentType", "")
            if content_type == ContentType.TASK:
                result.append(Task(**item))
            elif content_type == ContentType.PROJECT:
                result.append(Project(**item))
            else:
                # Unknown type - try Task first, then Project
                try:
                    result.append(Task(**item))
                except Exception:
                    try:
                        result.append(Project(**item))
                    except Exception:
                        # If both fail, append raw dict
                        result.append(item)

        return result
