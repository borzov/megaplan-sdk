"""Deals resource for Megaplan API."""

from __future__ import annotations

import builtins
from collections.abc import AsyncIterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import quote

from megaplan_sdk.cache import EntityCache, invalidate_after_write
from megaplan_sdk.constants import (
    DEFAULT_SORT_RECENT,
    ContentType,
)
from megaplan_sdk.exceptions import MegaplanError
from megaplan_sdk.extra_fields import CLEAR, extract_extra_fields
from megaplan_sdk.helpers import normalize_state_name
from megaplan_sdk.http_client import HTTPClient
from megaplan_sdk.logging_config import logger
from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.comment import Comment
from megaplan_sdk.models.commerce import Invoice
from megaplan_sdk.models.contractor import Contractor
from megaplan_sdk.models.deal import Deal, DealFullDetails, OfferRow, PreparedDeal, ProgramState
from megaplan_sdk.models.employee import Employee
from megaplan_sdk.models.finance import FinOperation, embedded_operations
from megaplan_sdk.models.payer import Payer
from megaplan_sdk.models.program import ExtraField, ProgramTrigger
from megaplan_sdk.models.stock import Consignment
from megaplan_sdk.models.task import Task
from megaplan_sdk.models.todo import Todo
from megaplan_sdk.pagination import Page
from megaplan_sdk.registry import filter_content_type_for
from megaplan_sdk.resources._expand import ExpandRule
from megaplan_sdk.resources._extra_fields import _ExtraFieldValuesMixin
from megaplan_sdk.resources._history import HistoryDataMixin
from megaplan_sdk.resources.base import positive_id
from megaplan_sdk.resources.full_details import FullDetailsMixin, RelatedDataConfig
from megaplan_sdk.resources.search import SearchableResource
from megaplan_sdk.types import FilterType

if TYPE_CHECKING:
    from megaplan_sdk.models.history import FieldChange, LinkEvent


class DealsResource(HistoryDataMixin, _ExtraFieldValuesMixin, SearchableResource, FullDetailsMixin):
    """Deal milestones are available through linked tasks or projects on the verified account."""

    _search_route = "deal"
    _page_content_type = ContentType.DEAL
    _history_entity_type = "deal"
    _history_id_param = "deal_id"

    if TYPE_CHECKING:
        # IdParamMeta binds these keywords at runtime.
        async def get_history(
            self,
            deal_id: int,
            limit: int | None = None,
            page_after: dict[str, Any] | None = None,
            page_before: dict[str, Any] | None = None,
            page_with: dict[str, Any] | None = None,
            raw: bool = False,
        ) -> list[Any]: ...
        async def get_history_data(
            self,
            deal_id: int,
            limit: int | None = None,
            page_after: dict[str, Any] | None = None,
            page_before: dict[str, Any] | None = None,
            page_with: dict[str, Any] | None = None,
            raw: bool = False,
        ) -> list[Any]: ...
        def iterate_field_changes(
            self,
            deal_id: int,
            field: str | None = None,
            limit: int = 100,
        ) -> AsyncIterator[FieldChange]: ...
        def iterate_history(
            self,
            deal_id: int,
            limit: int = 100,
            raw: bool = False,
        ) -> AsyncIterator[Any]: ...
        async def get_link_events(
            self,
            deal_id: int,
            since_id: int | None = None,
            since_time: str | None = None,
            limit: int = 100,
        ) -> list[LinkEvent]: ...
        async def search_history(
            self,
            deal_id: int,
            query: str,
            limit: int | None = None,
            page_after: dict[str, Any] | None = None,
            page_before: dict[str, Any] | None = None,
            page_with: dict[str, Any] | None = None,
        ) -> list[dict[str, Any]]: ...

    _filter_content_type = filter_content_type_for("deal")
    _default_sort = list(DEFAULT_SORT_RECENT)

    _expand_rules = {
        "manager": ExpandRule("employee", Employee),
        "contractor": ExpandRule("contractor", Contractor),
    }

    def __init__(
        self,
        http_client: HTTPClient,
        cache: EntityCache | None = None,
        default_comments_limit: int | None = None,
        default_history_limit: int | None = None,
    ) -> None:
        """Initialize deals resource.

        Args:
            http_client: HTTP client for making requests.
            cache: Optional entity cache.
            default_comments_limit: Default limit for comments in get_full_details().
            default_history_limit: Default limit for history in get_full_details().
        """
        super().__init__(
            http_client,
            cache=cache,
            default_comments_limit=default_comments_limit,
            default_history_limit=default_history_limit,
        )
        # Define config after __init__ to avoid circular import
        self._full_details_config = [
            RelatedDataConfig("linked_invoices", "include_invoices", "get_invoices"),
            RelatedDataConfig("assigned_tags", "include_tags", "get_tags"),
            RelatedDataConfig("contacts", "include_contacts", "get_contacts"),
            RelatedDataConfig("payers", "include_payers", "get_payers"),
            RelatedDataConfig("offer_rows", "include_offer_rows", "get_offer_rows"),
            RelatedDataConfig(
                "possible_triggers", "include_possible_triggers", "get_possible_triggers"
            ),
            RelatedDataConfig(
                "comments", "include_comments", "get_comments", limit_param="comments_limit"
            ),
            RelatedDataConfig(
                "history", "include_history", "get_history", limit_param="history_limit"
            ),
            RelatedDataConfig("status_history", "include_status_history", "get_status_history"),
            RelatedDataConfig("auditors", "include_auditors", "get_auditors"),
            RelatedDataConfig(
                "manager_details",
                "include_manager_details",
                None,
                entity_field="manager",
                entity_type="employee",
            ),
            RelatedDataConfig(
                "contractor_details",
                "include_contractor_details",
                None,
                entity_field="contractor",
                entity_type="contractor",
            ),
            RelatedDataConfig(
                "related_tasks",
                "include_related_tasks",
                None,
                custom_fetcher=self._fetch_related_tasks,
            ),
        ]

    async def _fetch_related_tasks(self, deal_id: int, **kwargs: Any) -> list[Task]:
        """Load the deal's tasks from the dedicated ``linkedTasks`` subresource.

        There is still no tasks-by-deal *filter* (every baseOn wire format is
        either silently ignored or rejected with 422, verified 2026-07-02), so
        the list endpoint cannot answer this. The subresource can: verified on
        the stand 2026-08-05, ``/deal/{id}/linkedTasks`` returns exactly the
        tasks counted by ``tasksCount``.
        """
        return await self.get_linked_tasks(deal_id)

    async def create(self, deal_data: dict[str, Any]) -> Deal:
        """Create a new deal.

        Args:
            deal_data: Deal data dictionary.

        Returns:
            Created deal.
        """
        return await self._create_entity("deal", deal_data, Deal)

    async def list(
        self,
        filter: FilterType | None = None,
        status: ProgramState | None = None,
        q: str | None = None,
        q_in: list[str] | None = None,
        base_on: dict[str, Any] | None = None,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        page: Page | None = None,
        fields: Any | None = None,
        sort_by: list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
        expand: list[str] | None = None,
        *,
        state_in: list[str] | None = None,
        fields_strict: bool = False,
    ) -> list[Deal]:
        """Get list of deals.

        Args:
            filter: Trade filter (ID or config).
            state_in: Keep deals on this page whose normalized state name matches.
                Use iterate(state_in=...) to check all pages.
            status: Program state to filter by.
            q: Text search by name (converted to a server-side name filter; #11).
                Use q_in=["name", "statement"] to also match statement.
                Other fields are silently ignored by the API.
                Cannot be combined with ``filter`` — raises ValueError.
            q_in: Fields to search within when ``q`` is provided (default: ["name"]).
                Allowed values: "name", "statement".
                Other values raise NotImplementedError (silently ignored by server).
            base_on: Base entity for filtering.
                Warning: This parameter may return 422 ValidationError due to API limitations.
                Format: {"contentType": "Contractor", "id": 123} (id should be int, not string).
                BaseEntity objects are automatically normalized to ensure correct format.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            page: Page position (replaces page_after/page_before/page_with).
            fields_strict: Require fields confirmed on this list route.
            fields: Additional fields to request from the API.
                Must use actual API field names: ``manager``, ``price``,
                ``timeCreated``, ``timeUpdated``, ``number``, ``cost``, ``debt``,
                ``result``, ``shortDescription``, ``stateTimeUpdated``.

                **Linked entities** (owner/responsible/manager/contractor):
                the server embeds a repeated entity fully only at its first
                occurrence per response (#36); the SDK fills the repeats from
                it, so every reference on the page carries its ``name``
                (#BUG-4). Use ``expand=`` to load the entities in full.
            sort_by: Defaults to timeCreated descending. Pass [] for server order.
            only_requested_fields: Return only requested fields.
            expand: List of fields to expand (e.g., ["manager", "contractor"]).
                Supported values: "manager", "contractor".
                The loaded entities replace the bare references on the
                returned Deal objects — the type never changes (#BUG-2).

        Returns:
            List of Deal objects, with expanded references loaded in place.

        Examples:
            >>> # Get deals without expansion
            >>> deals = await client.deals.list(limit=10)
            >>>
            >>> # Get deals with manager and contractor loaded in place
            >>> deals = await client.deals.list(
            ...     limit=10, expand=["manager", "contractor"]
            ... )
            >>> for deal in deals:
            ...     if deal.manager:
            ...         print(deal.manager.display_name())
            ...     if deal.contractor:
            ...         print(deal.contractor.display_name())
        """
        path = self._build_path("api", "v3", "deal")

        if state_in is not None:
            fields = self._fields_for_state_filter(fields)

        # #14 newest-first default and #11 q→filter conversion live in the base.
        filter, q, sort_by = self._apply_list_defaults(filter, q, q_in, sort_by)

        # Convert filter ID to object format if needed
        processed_filter = filter
        if isinstance(filter, int | str):
            # Convert ID to filter object format
            processed_filter = {"contentType": self._filter_content_type, "id": str(filter)}

        # Prepare deal-specific parameters
        extra_params: dict[str, Any] = {}
        if status:
            extra_params["status"] = (
                status.model_dump(by_alias=True) if hasattr(status, "model_dump") else status
            )
        if base_on:
            extra_params["baseOn"] = base_on

        # Use base method to build params (DRY)
        params = self._build_list_params(
            list_route="deal",
            fields_strict=fields_strict,
            filter=processed_filter,
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
            page=page,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
            **extra_params,
        )

        deals = await self._get_list(path, Deal, params)
        if state_in is not None:
            names = {normalize_state_name(s) for s in state_in}
            deals = [
                d
                for d in deals
                if d.state and d.state.name and normalize_state_name(d.state.name) in names
            ]
        return await self._expand_references(deals, expand)

    @staticmethod
    def _fields_for_state_filter(fields: Any) -> builtins.list[Any]:
        if fields is not None and not isinstance(fields, (list, tuple)):
            raise ValueError("state_in requires fields to be a list or tuple")
        values = list(fields or [])
        if "state" not in values:
            values.append("state")
        return values

    async def get(self, deal_id: int, fields: builtins.list[str] | None = None) -> Deal:
        """Get deal by ID.

        Args:
            deal_id: Deal identifier.
            fields: Extra fields to request (e.g. ``["commentsCount"]``).

        Returns:
            Deal details.
        """
        return await self._get_entity("deal", deal_id, Deal, fields=fields)

    async def get_many(self, ids: builtins.list[int], use_cache: bool = True) -> dict[int, Deal]:
        """Batch-fetch deals by id via the bulk endpoint (#FR-1).

        Args:
            ids: Deal ids to load (duplicates ignored).
            use_cache: Read/populate the entity cache (default: True).

        Returns:
            Dict mapping id -> Deal. Inaccessible ids are absent.
        """
        return await self._get_many_via_bulk(ContentType.DEAL, ids, Deal, use_cache)

    async def update(self, deal_id: int, deal_data: dict[str, Any]) -> Deal:
        """Update deal.

        Args:
            deal_id: Deal identifier.
            deal_data: Updated deal data.

        Returns:
            Updated deal.
        """
        return await self._update_entity("deal", deal_id, deal_data, Deal)

    async def delete(self, deal_id: int) -> None:
        """Delete deal.

        Args:
            deal_id: Deal identifier.
        """
        await self._delete_entity("deal", deal_id)

    async def apply_transition(self, deal_id: int, transition_id: int) -> Deal:
        """Apply transition to deal (change status).

        Args:
            deal_id: Deal identifier.
            transition_id: Transition identifier.

        Returns:
            Updated deal.
        """
        path = self._build_path("api", "v3", "deal", str(deal_id), "applyTransition")
        with invalidate_after_write(self._cache, "deal"):
            response = await self._http.post(path, json_data={"transition": transition_id})
        return Deal(**response["data"])

    async def apply_trigger(self, deal_id: int, trigger_id: int) -> Deal:
        """Apply trigger to deal.

        Args:
            deal_id: Deal identifier.
            trigger_id: Trigger identifier.

        Returns:
            Updated deal.
        """
        path = self._build_path("api", "v3", "deal", str(deal_id), "applyTrigger")
        with invalidate_after_write(self._cache, "deal"):
            response = await self._http.post(path, json_data={"trigger": trigger_id})
        return Deal(**response["data"])

    async def get_status_history(self, deal_id: int) -> builtins.list[dict[str, Any]]:
        """Get status change history for deal.

        Args:
            deal_id: Deal identifier.

        Returns:
            List of status history entries.
        """
        path = self._build_path("api", "v3", "deal", str(deal_id), "statusHistory")
        response = await self._http.get(path)
        data: builtins.list[dict[str, Any]] = response.get("data", [])
        return data

    async def check_exists(
        self,
        filter: FilterType | None = None,
        status: ProgramState | dict[str, Any] | None = None,
        query: str | None = None,
        deal: dict[str, Any] | Deal | None = None,
    ) -> bool:
        """Check if deal exists.

        Uses GET request with parameters in query string as per API documentation.

        Warning: This endpoint may return 500 Internal Server Error due to API limitations.
        The error is handled gracefully and False is returned.

        Args:
            filter: Trade filter (ID or config).
                If ID (int/str), will be converted to BaseEntity format.
            status: Program state to filter by (ProgramState object or dict).
            query: Search query string.
            deal: Deal object with fields to match.
                Nested BaseEntity objects (e.g., contractor) are automatically normalized.
                Format: {"name": "Deal name", "contractor": {"contentType": "Contractor", "id": 123}}

        Returns:
            True if deal exists, False otherwise (or if API returns 500 error).

        Examples:
            >>> # Check by query
            >>> exists = await client.deals.check_exists(query="Deal name")
            >>>
            >>> # Check by deal object
            >>> exists = await client.deals.check_exists(
            ...     deal={"name": "Deal name", "contractor": {"contentType": "Contractor", "id": 123}}
            ... )
            >>>
            >>> # Check by filter ID
            >>> exists = await client.deals.check_exists(filter=123)
            >>>
            >>> # Check by filter object
            >>> exists = await client.deals.check_exists(
            ...     filter={"contentType": "TradeFilter", "id": "my_filter"}
            ... )
        """
        path = self._build_path("api", "v3", "deal", "checkDealExist")
        params: dict[str, Any] = {}

        # Normalize filter parameter
        if filter is not None:
            if isinstance(filter, int | str):
                params["filter"] = {
                    "contentType": self._filter_content_type,
                    "id": int(filter) if str(filter).isdigit() else str(filter),
                }
            else:
                params["filter"] = filter

        # Normalize status parameter
        if status:
            params["status"] = (
                status.model_dump(by_alias=True) if hasattr(status, "model_dump") else status
            )

        # Add query parameter
        if query:
            params["query"] = query

        # Normalize deal parameter
        if deal:
            params["deal"] = deal
            if hasattr(deal, "model_dump"):
                params["deal"] = deal.model_dump(by_alias=True)
            elif isinstance(deal, dict):
                normalized_deal = {
                    key: self._normalize_base_entity(value)
                    if isinstance(value, dict) and "contentType" in value
                    else value
                    for key, value in deal.items()
                }
                params["deal"] = normalized_deal

        # Execute API call with error handling
        try:
            response = await self._http.get(path, params=params if params else None)
            exists: bool = response.get("data", {}).get("exists", False)
            return exists
        except Exception as e:
            from megaplan_sdk.exceptions import ServerError
            from megaplan_sdk.logging_config import logger

            if isinstance(e, ServerError) and "500" in str(e):
                logger.warning(
                    "check_exists endpoint returned 500. "
                    "This is a known API limitation. Returning False."
                )
                return False
            raise

    async def iterate(
        self,
        limit: int = 100,
        **kwargs: Any,
    ) -> AsyncIterator[Deal]:
        """Iterate over all deals with automatic pagination.

        Args:
            limit: Number of items per page.
            **kwargs: Additional parameters to pass to list().

        Yields:
            Deal objects.
        """
        state_in = kwargs.pop("state_in", None)
        names = None
        if state_in is not None:
            names = {normalize_state_name(s) for s in state_in}
            kwargs["fields"] = self._fields_for_state_filter(kwargs.get("fields"))
        deal: Deal
        async for deal in self._iterate_generic(
            ContentType.DEAL,
            self.list,
            limit,
            **kwargs,
        ):
            if names is None or (
                deal.state and deal.state.name and normalize_state_name(deal.state.name) in names
            ):
                yield deal

    async def get_comments(
        self,
        deal_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
    ) -> builtins.list[Comment]:
        """Get comments for a deal. See ``HistoryMixin._comments_of_entity``."""
        return await self._comments_of_entity(deal_id, limit, page_after, page_before, page_with)

    async def get_todos(
        self,
        deal_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
    ) -> builtins.list[Todo]:
        """Get todos attached to this deal. See ``EntityTodosMixin._todos_of_entity``."""
        return await self._todos_of_entity(deal_id, limit, page_after)

    async def get_auditors(
        self,
        deal_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
    ) -> builtins.list[Any]:
        """Get auditors for a deal.

        Args:
            deal_id: Deal identifier.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.

        Returns:
            List of auditors.

        Examples:
            >>> auditors = await client.deals.get_auditors(deal_id=123)
        """
        return await self._get_entity_related_list(
            "deal", deal_id, "auditors", limit, page_after, page_before, page_with
        )

    async def add_auditor(
        self,
        deal_id: int,
        auditor_id: int,
        auditor_content_type: str = ContentType.EMPLOYEE,
    ) -> Any:
        """Add auditor to the deal.

        Args:
            deal_id: Deal identifier.
            auditor_id: Auditor ID (Employee ID).
            auditor_content_type: Content type (usually "Employee").

        Returns:
            Added auditor.

        Examples:
            >>> auditor = await client.deals.add_auditor(
            ...     deal_id=123,
            ...     auditor_id=456
            ... )
        """
        return await self._add_entity_related(
            "deal", deal_id, "auditors", auditor_id, auditor_content_type
        )

    async def remove_auditor(
        self,
        deal_id: int,
        auditor_id: int,
        auditor_content_type: str = ContentType.EMPLOYEE,
    ) -> None:
        """Remove auditor from the deal.

        Args:
            deal_id: Deal identifier.
            auditor_id: Auditor ID.
            auditor_content_type: Content type (usually "Employee").

        Examples:
            >>> await client.deals.remove_auditor(deal_id=123, auditor_id=456)
        """
        await self._remove_entity_related(
            "deal",
            deal_id,
            "auditors",
            auditor_id,
            auditor_content_type,
            # API irregularity: /deal/{id}/auditors/{auditorId} — no contentType
            content_type_in_path=False,
        )

    async def get_linked_deals(
        self,
        deal_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        fields: Any | None = None,
        sort_by: builtins.list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
    ) -> builtins.list[Deal]:
        """Get deals currently linked to this deal.

        Args:
            deal_id: Deal identifier.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            fields: Additional fields to request from the API.
            sort_by: Sort fields.
            only_requested_fields: Return only requested fields.

        Returns:
            Linked deals.
        """
        return await self._get_linked_entities(
            deal_id,
            "linkedDeals",
            Deal,
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
        )

    async def get_linked_tasks(
        self,
        deal_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        fields: Any | None = None,
        sort_by: builtins.list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
    ) -> builtins.list[Task]:
        """Get tasks linked to this deal.

        The task list endpoint cannot answer this — there is no tasks-by-deal
        filter (every baseOn wire format is ignored or 422s) — but this
        subresource returns exactly the tasks counted by ``tasksCount``.

        Args:
            deal_id: Deal identifier.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            fields: Additional fields to request from the API.
            sort_by: Sort fields.
            only_requested_fields: Return only requested fields.

        Returns:
            Linked tasks.
        """
        return await self._get_linked_entities(
            deal_id,
            "linkedTasks",
            Task,
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
        )

    async def get_actual_linked_tasks(
        self,
        deal_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        fields: Any | None = None,
        sort_by: builtins.list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
    ) -> builtins.list[Task]:
        """Get the deal's actual (not finished/dropped) linked tasks.

        Args:
            deal_id: Deal identifier.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            fields: Additional fields to request from the API.
            sort_by: Sort fields.
            only_requested_fields: Return only requested fields.

        Returns:
            Actual linked tasks.
        """
        return await self._get_linked_entities(
            deal_id,
            "actualLinkedTasks",
            Task,
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
        )

    async def get_linked_deals_many(
        self, deal_ids: builtins.list[int]
    ) -> dict[int, builtins.list[Deal]]:
        """Get linked deals for several deals in one HTTP request.

        Removes the N+1 pattern when walking a portfolio or a link graph: the
        API has no server-side join, but ``POST /api/v3/bulk`` batches the N
        subresource calls into one round trip. Deals whose call failed (no
        access, deleted) are omitted rather than reported as unlinked.

        Args:
            deal_ids: Deal identifiers.

        Returns:
            Mapping of deal id to its linked deals.

        Examples:
            >>> links = await client.deals.get_linked_deals_many([86, 219])
            >>> len(links[86])
            1
        """
        if not deal_ids:
            return {}
        requested_ids = tuple(deal_ids)
        results = await self._bulk_calls(
            [
                {"method": "GET", "url": f"/api/v3/deal/{deal_id}/linkedDeals"}
                for deal_id in requested_ids
            ]
        )
        linked: dict[int, builtins.list[Deal]] = {}
        for deal_id, result in zip(requested_ids, results, strict=True):
            if not result.is_success or not isinstance(result.data, list):
                logger.warning(
                    f"Invalid linkedDeals response for deal {deal_id} (status {result.status})"
                )
                continue
            linked[deal_id] = [Deal(**item) for item in result.data]
        return linked

    async def get_based_on_linked_deals(self, deal_id: int) -> builtins.list[int]:
        """Get ids of deals created on the basis of this deal.

        Args:
            deal_id: Deal identifier.

        Returns:
            Deal ids, in the order returned by the server.
        """
        path = self._build_path("api", "v3", "deal", str(deal_id), "basedOnLinkedDeals")
        response = await self._http.get(path)
        data = response.get("data") or {}
        return [int(value) for value in data.get("value", [])]

    async def get_full_details(
        self,
        deal_id: int,
        include_comments: bool = False,
        include_history: bool = False,
        include_status_history: bool = False,
        include_auditors: bool = False,
        include_manager_details: bool = False,
        include_contractor_details: bool = False,
        include_related_tasks: bool = False,
        resolve_participants: bool = True,
        comments_limit: int | None = None,
        history_limit: int | None = None,
        *,
        include_contacts: bool = False,
        include_payers: bool = False,
        include_offer_rows: bool = False,
        include_possible_triggers: bool = False,
        include_invoices: bool = False,
        include_tags: bool = False,
        include_fin_operations: bool = False,
        include_consignment: bool = False,
    ) -> DealFullDetails:
        """Get full deal details with related entities.

        This method fetches the deal and optionally loads related data in parallel
        for better performance.

        Args:
            deal_id: Deal identifier.
            include_comments: Load deal comments.
            include_history: Load change history.
            include_status_history: Load status change history.
            include_auditors: Load auditors list.
            include_manager_details: Load full manager (responsible Employee) details.
            include_contractor_details: Load full contractor details.
            include_related_tasks: Load tasks related to this deal.
            include_contacts: Load contacts for this deal.
            include_payers: Load payers for this deal.
            include_offer_rows: Load offer rows for this deal.
            include_possible_triggers: Load possible triggers for this deal.
            include_invoices: Load invoices into linked_invoices.
            include_tags: Load attached tags into assigned_tags.
            include_fin_operations: Request embedded financial operations and payment progress.
            include_consignment: Request the consignment referenced by this deal.

            resolve_participants: Resolve ``auditors`` to full Employee
                objects via one cached batch (#35). On by default —
                participant lists are small (3-8 entries) and the
                related-list endpoint returns bare references otherwise.
                Pass False to keep the raw references.
            comments_limit: Limit for comments (if included).
                None = use global default (from MegaplanClient) or API default.
                Explicit value overrides global default.
                Example: comments_limit=50 returns max 50 comments.
                Requires the matching include_* flag to be True; passing a
                limit without it raises ValueError.
                Note: the API caps a single comments page (~100); requesting
                more returns at most one server page. Use client.comments.iterate
                for full pagination.
            history_limit: Limit for history (if included).
                None = use global default (from MegaplanClient) or API default.
                Explicit value overrides global default.
                Example: history_limit=100 returns max 100 history entries.
                Requires the matching include_* flag to be True; passing a
                limit without it raises ValueError.

        Returns:
            DealFullDetails object with all requested data.

        Note:
            The card is requested with ``fields=["commentsCount"]`` so
            ``details.comments_count`` is populated regardless of
            ``comments_limit`` (#34). ``len(details.comments) <
            details.comments_count`` reliably signals truncation.

        Examples:
            >>> # Get deal with comments and history
            >>> details = await client.deals.get_full_details(
            ...     deal_id=123,
            ...     include_comments=True,
            ...     include_history=True,
            ...     comments_limit=50
            ... )
            >>> print(details.deal.name)
            >>> print(len(details.comments))
        """
        fields = ["commentsCount"]
        if include_fin_operations:
            fields.extend(["financeOperations", "paymentProgress"])
        if include_consignment:
            fields.append("consignment")
        details = cast(
            DealFullDetails,
            await self._get_full_details_generic(
                entity_id=deal_id,
                entity_getter="get",
                full_details_class=DealFullDetails,
                config=self._full_details_config,
                main_entity_field="deal",
                entity_getter_kwargs={"fields": fields},
                include_comments=include_comments,
                include_history=include_history,
                include_status_history=include_status_history,
                include_auditors=include_auditors,
                include_manager_details=include_manager_details,
                include_contractor_details=include_contractor_details,
                include_related_tasks=include_related_tasks,
                include_contacts=include_contacts,
                include_payers=include_payers,
                include_offer_rows=include_offer_rows,
                include_possible_triggers=include_possible_triggers,
                include_invoices=include_invoices,
                include_tags=include_tags,
                comments_limit=comments_limit,
                history_limit=history_limit,
            ),
        )
        return await self._finalize_full_details(details, resolve_participants=resolve_participants)

    async def get_all_participants(
        self,
        deal_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        fields: Any | None = None,
        sort_by: builtins.list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
    ) -> builtins.list[Employee]:
        """Get all participants of a deal.

        Returns complete list of participants including responsible and
        auditors in a single request.

        Note: Unlike tasks and projects, deals only return Employee participants
        (no ContractorHuman or Group).

        Args:
            deal_id: Deal identifier.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            fields: Additional fields to include.
            sort_by: Sort fields.
            only_requested_fields: Return only requested fields.

        Returns:
            List of Employee participants.

        Examples:
            >>> participants = await client.deals.get_all_participants(deal_id=123)
            >>> for employee in participants:
            ...     print(employee.display_name())
        """
        path = self._build_path("api", "v3", "deal", str(deal_id), "allParticipants")

        params = self._build_list_params(
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
        )

        return await self._get_list(path, Employee, params if params else None)

    async def extra_fields(self) -> builtins.list[ExtraField]:
        """Read deal field definitions without interpreting IDs as write keys."""
        return await self._collection(
            self._build_path("api", "v3", "deal", "extraFields"), ExtraField
        )

    async def _load_deal_schema(self, program_id: int | None) -> builtins.list[ExtraField]:
        global_fields = await self._load_cached_extra_fields("deal", self.extra_fields)
        if program_id is None:
            return global_fields
        pid = positive_id(program_id)
        program_fields = await self._load_cached_extra_fields(
            f"program:{pid}",
            lambda: self._collection(f"/api/v3/program/{pid}/fields", ExtraField),
        )
        merged: dict[str, ExtraField] = {f.wire_name: f for f in global_fields}
        for field in program_fields:
            merged[field.wire_name] = field
        return list(merged.values())

    async def get_extra_fields(
        self,
        deal_id: int,
        *,
        program_id: int | None = None,
        include_system: bool = False,
        typed: bool = True,
    ) -> dict[str, Any]:
        """Read custom field values from a deal card using its program schema."""
        did = positive_id(deal_id)
        card = await self._get_entity("deal", did, Deal)
        resolved_program_id = (
            program_id if program_id is not None else (card.program.id if card.program else None)
        )
        schema = await self._load_deal_schema(resolved_program_id)
        return extract_extra_fields(card, schema, include_system=include_system, typed=typed)

    async def set_extra_fields(
        self,
        deal_id: int,
        values: Mapping[str, Any],
        *,
        program_id: int | None = None,
        validate: bool = True,
        allow_system: bool = False,
        by_hr_name: bool = False,
    ) -> Deal:
        """Validate and update custom field values on a deal."""
        did = positive_id(deal_id)
        editable_fields: builtins.list[str] | None = None
        schema: builtins.list[ExtraField] | None = None
        if validate:
            resolved_program_id = program_id
            if resolved_program_id is None:
                card = await self._get_entity("deal", did, Deal)
                resolved_program_id = card.program.id if card.program else None
                editable_fields = card.editable_fields
            schema = await self._load_deal_schema(resolved_program_id)
        return await self._set_entity_extra_fields(
            "deal",
            did,
            Deal,
            values,
            schema,
            validate=validate,
            allow_system=allow_system,
            by_hr_name=by_hr_name,
            editable_fields=editable_fields,
        )

    async def clear_extra_fields(
        self,
        deal_id: int,
        field_names: Sequence[str],
        *,
        program_id: int | None = None,
        by_hr_name: bool = False,
    ) -> Deal:
        """Clear one or more custom fields on a deal."""
        return await self.set_extra_fields(
            deal_id,
            dict.fromkeys(field_names, CLEAR),
            program_id=program_id,
            by_hr_name=by_hr_name,
        )

    @staticmethod
    def _validate_extra_field_name(extra_field_name: str) -> str:
        if (
            not extra_field_name
            or extra_field_name.strip() != extra_field_name
            or any(c.isspace() for c in extra_field_name)
            or "/" in extra_field_name
            or "\\" in extra_field_name
            or extra_field_name in {".", ".."}
            or ".." in extra_field_name
        ):
            raise ValueError(f"Invalid extra_field_name: {extra_field_name!r}")
        return quote(extra_field_name, safe="")

    async def add_extra_field_employee(
        self,
        deal_id: int,
        extra_field_name: str,
        employee_id: int,
    ) -> Deal:
        """Add an employee to a deal custom field via ``POST /deal/{id}/{field}``."""
        did = positive_id(deal_id)
        eid = positive_id(employee_id)
        segment = self._validate_extra_field_name(extra_field_name)
        path = f"/api/v3/deal/{did}/{segment}"
        body = {"contentType": ContentType.EMPLOYEE, "id": eid}
        with invalidate_after_write(self._cache, "deal"):
            response = await self._http.post(path, json_data=body, retry_on_error=False)
        return Deal.model_validate(response["data"])

    async def remove_extra_field_employee(
        self,
        deal_id: int,
        extra_field_name: str,
        employee_id: int,
    ) -> Deal:
        """Remove an employee from a deal custom field via ``DELETE /deal/{id}/{field}/{empId}``."""
        did = positive_id(deal_id)
        eid = positive_id(employee_id)
        segment = self._validate_extra_field_name(extra_field_name)
        path = f"/api/v3/deal/{did}/{segment}/{eid}"
        with invalidate_after_write(self._cache, "deal"):
            response = await self._http.delete(path, retry_on_error=False)
        return Deal.model_validate(response["data"])

    async def get_contacts(self, deal_id: int) -> builtins.list[Contractor]:
        """Get the contacts of this deal as concrete contractor profiles."""
        path = self._build_path("api", "v3", "deal", str(deal_id), "contacts")
        return [self._parse_contractor_response(row) for row in await self._collection(path, dict)]

    async def get_contractor(self, deal_id: int) -> Contractor:
        """Get the contractor linked directly to a deal."""
        path = self._build_path("api", "v3", "deal", str(deal_id), "contractor")
        return self._parse_contractor_response((await self._http.get(path))["data"])

    async def get_payers(self, deal_id: int) -> builtins.list[Payer]:
        """List the payers for the contractor on this deal."""
        path = self._build_path("api", "v3", "deal", str(deal_id), "payers")
        return await self._collection(path, Payer)

    async def get_offer_rows(
        self,
        deal_id: int,
        *,
        q: str | None = None,
        filter: dict[str, Any] | None = None,
        warehouse: dict[str, Any] | None = None,
    ) -> builtins.list[OfferRow]:
        """Read line items, optionally filtering by text, offer filter or warehouse."""
        path = self._build_path("api", "v3", "deal", str(deal_id), "offerRows")
        return await self._collection(path, OfferRow, q=q, filter=filter, warehouse=warehouse)

    async def get_possible_triggers(self, deal_id: int) -> builtins.list[ProgramTrigger]:
        """List triggers available on this particular deal."""
        path = self._build_path("api", "v3", "deal", str(deal_id), "possibleTriggers")
        return await self._collection(path, ProgramTrigger)

    async def find_duplicates(self, name: str) -> builtins.list[Deal]:
        """Search for duplicate deals by name."""
        return await self._collection("/api/v3/deal/duplicates", Deal, name=name)

    async def get_available_tags(self, name: str | None = None) -> builtins.list[BaseEntity]:
        """Read available deal tags, optionally by name."""
        return await self._collection("/api/v3/deal/tags", BaseEntity, name=name)

    async def prepare(
        self, status: int | ProgramState | None = None, *, fields: builtins.list[str] | None = None
    ) -> PreparedDeal:
        """Get an unsaved draft with server defaults for an optional entry state."""
        params = self._build_list_params(fields=fields)
        if status is not None:
            params["status"] = {
                "contentType": "ProgramState",
                "id": status.id if isinstance(status, ProgramState) else status,
            }
        response = await self._http.get("/api/v3/deal/prepared", params=params or None)
        return PreparedDeal.model_validate(response["data"])

    async def get_invoices(self, deal_id: int) -> builtins.list[Invoice]:
        """Get all invoices linked to a deal."""
        return await self._collection(f"/api/v3/deal/{positive_id(deal_id)}/invoices", Invoice)

    async def get_tags(self, deal_id: int) -> builtins.list[BaseEntity]:
        """Read tags assigned to the specified deal."""
        return await self._collection(f"/api/v3/deal/{positive_id(deal_id)}/tags", BaseEntity)

    async def add_tag(self, deal_id: int, tag_id: int) -> BaseEntity:
        """Attach an existing tag and return the server's entity reference."""
        path = f"/api/v3/deal/{positive_id(deal_id)}/tags"
        link = {"contentType": "Tag", "id": positive_id(tag_id)}
        with invalidate_after_write(self._cache, "deal"):
            response = await self._http.post(path, json_data=link)
        return BaseEntity.model_validate(response["data"])

    async def remove_tag(self, deal_id: int, tag_id: int) -> builtins.list[BaseEntity]:
        """Detach a tag from one deal and return the resulting tags."""
        path = f"/api/v3/deal/{positive_id(deal_id)}/tags/{positive_id(tag_id)}"
        with invalidate_after_write(self._cache, "deal"):
            response = await self._http.delete(path)
        return [BaseEntity.model_validate(tag) for tag in response["data"]]

    async def update_tag(self, tag_id: int, tag_data: dict[str, Any]) -> BaseEntity:
        """Update a tag in the shared deal tag catalogue."""
        return await self._update_entity("deal/tags", positive_id(tag_id), tag_data, BaseEntity)

    async def delete_tag(self, tag_id: int) -> BaseEntity:
        """Delete a tag from the shared catalogue, affecting every linked deal."""
        path = f"/api/v3/deal/tags/{positive_id(tag_id)}"
        with invalidate_after_write(self._cache, "deal"):
            response = await self._http.delete(path)
        return BaseEntity.model_validate(response["data"])

    async def set_offer_rows(self, deal_id: int, positions: builtins.list[dict[str, Any]]) -> Deal:
        """Submit the full positions field. Include any existing lines you wish to keep."""
        return await self.update(positive_id(deal_id), {"positions": positions})

    async def update_offer_row(
        self, row_id: int, row_data: dict[str, Any]
    ) -> builtins.list[Deal | OfferRow]:
        """Update a line by its own ID and retain mixed response order."""
        path = f"/api/v3/offerRow/{positive_id(row_id)}"
        with invalidate_after_write(self._cache, "offerRow"):
            response = await self._http.post(path, json_data=row_data)
        items: builtins.list[Deal | OfferRow] = []
        for item in response["data"]:
            if item.get("contentType") == "OfferRow":
                items.append(OfferRow.model_validate(item))
            elif item.get("contentType") == "Deal":
                items.append(Deal.model_validate(item))
            else:
                raise MegaplanError("Expected Deal or OfferRow in line update")
        return items

    async def delete_offer_row(self, row_id: int) -> Deal:
        """Delete one line by its own ID and return the updated deal."""
        path = f"/api/v3/offerRow/{positive_id(row_id)}"
        with invalidate_after_write(self._cache, "offerRow"):
            response = await self._http.delete(path)
        return Deal.model_validate(response["data"])

    async def sort_offer_rows(
        self, deal_id: int, row_id: int, *, after_id: int | None = None
    ) -> None:
        """Order a line using the current and optional after references."""
        path = f"/api/v3/deal/{positive_id(deal_id)}/sortOfferRows"
        body: dict[str, Any] = {
            "contentType": "OfferRowSortRequest",
            "current": {"contentType": "OfferRow", "id": positive_id(row_id)},
        }
        if after_id is not None:
            body["after"] = {"contentType": "OfferRow", "id": positive_id(after_id)}
        with invalidate_after_write(self._cache, "deal"):
            await self._http.post(path, json_data=body)

    async def get_fin_operations(self, deal_id: int) -> builtins.list[FinOperation] | None:
        """Read embedded operations and reject known incomplete lists."""
        card = await self.get(positive_id(deal_id), fields=["financeOperations"])
        return embedded_operations(card.finance_operations, card.finance_operations_count)

    async def get_consignment(self, deal_id: int) -> Consignment | None:
        """Get the consignment reference embedded in the deal, when available."""
        return (await self.get(positive_id(deal_id), fields=["consignment"])).consignment
