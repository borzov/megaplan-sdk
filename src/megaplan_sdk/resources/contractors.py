"""Contractors resource for Megaplan API."""

from __future__ import annotations

import builtins
import re
from collections.abc import AsyncIterator, Mapping, Sequence
from os import PathLike
from typing import Any, Literal, overload

from megaplan_sdk.cache import invalidate_after_write
from megaplan_sdk.constants import ContentType
from megaplan_sdk.extra_fields import CLEAR, extract_extra_fields
from megaplan_sdk.models.contractor import Contractor
from megaplan_sdk.models.deal import Deal
from megaplan_sdk.models.history import FieldChange, LinkEvent, parse_history_entry
from megaplan_sdk.models.payer import Payer
from megaplan_sdk.models.program import ExtraField
from megaplan_sdk.models.todo import Todo
from megaplan_sdk.models.update import ContractorPatch, UpdatePreview
from megaplan_sdk.pagination import Page
from megaplan_sdk.resources._extra_fields import _ExtraFieldValuesMixin
from megaplan_sdk.resources._history import _field_changes
from megaplan_sdk.resources.base import BaseResource, positive_id
from megaplan_sdk.resources.payers import PayersResource
from megaplan_sdk.updates import apply_update, prepare_update

# GET .../contractor/{id}/history and .../contractor/{id}/todos 500 server-side
# ("There is no model class for bums\crm\api\v03\Entity\Contractor") — the
# server cannot instantiate the abstract polymorphic Contractor type on these
# two routes. Confirmed on the live stand 2026-08-21: the concrete subtype
# route works (200, real data) for both subtypes:
#   GET /contractorCompany/{id}/history | /todos  -> 200
#   GET /contractorHuman/{id}/history   | /todos  -> 200
#   GET /contractor/{id}/history        | /todos  -> 500 (same entity, both subtypes)
# So the fix is picking the right path segment, not avoiding the routes.
_SUBTYPE_SEGMENTS: dict[str, str] = {
    "ContractorCompany": "contractorCompany",
    "ContractorHuman": "contractorHuman",
}


class ContractorsResource(_ExtraFieldValuesMixin, BaseResource):
    """Resource for working with contractors.

    Note:
        Contractor comments are not supported by Megaplan API (returns 500 error).
        Use action history or other entities for tracking contractor-related notes.

    Note:
        ``get_todos()``, ``get_history()``, ``iterate_history()``,
        ``search_history()`` and ``get_link_events()`` all read/write a
        concrete subtype route
        (``contractorCompany``/``contractorHuman``), not the abstract
        ``contractor`` path — ``GET /contractor/{id}/history`` and
        ``/contractor/{id}/todos`` 500 server-side (``There is no model class
        for bums\\crm\\api\\v03\\Entity\\Contractor``; confirmed on a live
        account, tasks 12b and the 0.6.1 stand gate) because the server
        cannot instantiate the abstract polymorphic ``Contractor`` type on
        those two routes specifically. The concrete subtype route works
        (confirmed live 2026-08-21, both ``ContractorCompany`` and
        ``ContractorHuman``). Each of these five methods accepts an optional
        ``content_type`` — pass ``"ContractorCompany"``/``"ContractorHuman"``
        when you already know it (e.g. from a prior ``list()``/``get()``
        call, since ``Contractor.content_type`` carries it) to skip an extra
        lookup; otherwise the method calls ``get()`` once first to resolve it,
        at the cost of one extra request.
    """

    _page_content_type = ContentType.CONTRACTOR

    async def create(self, contractor_data: dict[str, Any]) -> Contractor:
        """Create a new contractor.

        Args:
            contractor_data: Contractor data dictionary.
                contentType: "ContractorCompany" or "ContractorHuman"
                Required fields vary by type.

        Returns:
            Created contractor.

        Examples:
            >>> # Create company
            >>> company_data = {
            ...     "contentType": "ContractorCompany",
            ...     "name": "Company Name",
            ... }
            >>> contractor = await client.contractors.create(company_data)
        """
        segment = _SUBTYPE_SEGMENTS.get(contractor_data.get("contentType", ""))
        if segment is None:
            raise ValueError("contentType must be ContractorCompany or ContractorHuman")
        path = self._build_path("api", "v3", segment)
        with invalidate_after_write(self._cache, "contractor"):
            response = await self._http.post(path, json_data=contractor_data)
        data = response["data"]
        return self._parse_contractor_response(data)

    async def list(
        self,
        q: str | None = None,
        category_id: int | None = None,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        page: Page | None = None,
        fields: Any | None = None,
        sort_by: list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
        *,
        fields_strict: bool = False,
    ) -> list[Contractor]:
        """Get list of contractors.

        Search via q delegates to search(), returning reduced profiles of both
        subtypes. Search cannot be combined with category_id; its meaning is not
        supported by the search endpoint. Pagination uses concrete subtype links.

        Note: BaseEntity objects in pagination parameters are automatically normalized
        to ensure correct format (id as int, contentType as string).

        Args:
            q: Search by name or contacts. INN search is not reliable.
            category_id: Filter by category ID.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            page: Page position (replaces page_after/page_before/page_with).
            fields_strict: Require fields confirmed on this list route.
            fields: Additional fields to include.
            sort_by: Sort fields.
            only_requested_fields: Return only requested fields.

        Returns:
            List of contractors.

        Examples:
            >>> # Search contractors by name
            >>> contractors = await client.contractors.list(q="Company")
            >>>
            >>> # Get contractors with limit
            >>> contractors = await client.contractors.list(limit=50)
        """
        if q:
            if category_id is not None:
                raise NotImplementedError(
                    "Search with category_id is not supported; filter explicitly."
                )
            return await self.search(
                q,
                limit=limit,
                page_after=page_after,
                page_before=page_before,
                page_with=page_with,
                page=page,
                fields_strict=fields_strict,
                fields=fields,
                sort_by=sort_by,
                only_requested_fields=only_requested_fields,
            )
        path = self._build_path("api", "v3", "contractor")

        # Prepare contractor-specific parameters
        extra_params: dict[str, Any] = {}
        if category_id:
            extra_params["category"] = {
                "id": category_id,
                "contentType": ContentType.CONTRACTOR_CATEGORY,
            }

        # Use base method to build params (DRY)
        params = self._build_list_params(
            list_route="contractor",
            fields_strict=fields_strict,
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

        response = await self._http.get(path, params=params if params else None)
        data = self._parse_list_response(response)

        result: list[Contractor] = []
        for item in data:
            if isinstance(item, dict):
                result.append(self._parse_contractor_response(item))
            else:
                result.append(item)
        return result

    async def search(
        self,
        q: str,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        page: Page | None = None,
        fields: Any | None = None,
        sort_by: builtins.list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
        *,
        fields_strict: bool = False,
    ) -> builtins.list[Contractor]:
        """Search reduced company and human profiles by name or contacts.

        Both concrete search routes return both subtypes. This method uses
        contractorCompany/search; the abstract contractor/search returns 500.
        Payers are omitted by default. INN matching is unreliable: use payers.iterate()
        to find exact requisites, then load the contractor explicitly.

        Args:
            q: Nonempty search text.
            limit: Items per page.
            page_after: Concrete subtype cursor.
            page_before: Cursor before the requested page.
            page_with: Cursor included in the requested page.
            page: Page position replacing the cursor arguments.
            fields_strict: Require fields confirmed on this list route.
            fields: Additional fields.
            sort_by: Sort rules.
            only_requested_fields: Return only requested fields.

        Returns:
            Reduced contractor profiles parsed by their contentType.

        Raises:
            ValueError: If q is empty.
        """
        if not q.strip():
            raise ValueError("q must contain search text")
        params = self._build_list_params(
            list_route="contractorCompany/search",
            fields_strict=fields_strict,
            q=q,
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
            page=page,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
        )
        path = self._build_path("api", "v3", "contractorCompany", "search")
        response = await self._http.get(path, params=params)
        return [
            self._parse_contractor_response(item) for item in self._parse_list_response(response)
        ]

    async def iterate_search(
        self, q: str, limit: int = 100, **kwargs: Any
    ) -> AsyncIterator[Contractor]:
        """Iterate search results using concrete subtype cursors.

        Args:
            q: Search text.
            limit: Items per page.
            **kwargs: Additional search parameters.

        Yields:
            Reduced profiles of either contractor subtype.
        """
        async for contractor in self._iterate_generic(
            ContentType.CONTRACTOR, self.search, limit, q=q, **kwargs
        ):
            yield contractor

    async def get(self, contractor_id: int) -> Contractor:
        """Get contractor by ID.

        Args:
            contractor_id: Contractor identifier.

        Returns:
            Contractor details.
        """
        path = self._build_path("api", "v3", "contractor", str(contractor_id))
        response = await self._http.get(path)
        return self._parse_contractor_response(response["data"])

    async def find_by_inn(self, inn: str, kpp: str | None = None) -> builtins.list[Contractor]:
        """Read all distinct company and human owners matching a payer's requisites.

        Args:
            inn: Ten or twelve ASCII digits. Spaces are ignored.
            kpp: Optional exact registration code on the same active payer.

        Returns:
            Fresh contractor cards in the order their matching payers were found.
            The first lookup scans all payer pages. Later lookups share the
            client's cache TTL. Use clear_cache() after an external write.

        Raises:
            ValueError: The INN has an invalid format.
        """
        if not isinstance(inn, str) or not re.fullmatch(
            r"[0-9]{10}(?:[0-9]{2})?", inn.replace(" ", "")
        ):
            raise ValueError("INN must contain 10 or 12 ASCII digits")
        inn = inn.replace(" ", "")
        cache = self._cache
        index: dict[str, builtins.list[tuple[str | None, str, int]]] | None = (
            cache.get("Payer", None) if cache is not None else None
        )
        if index is None:
            generation = cache.invalidation_version if cache is not None else None
            index = {}
            payers = PayersResource(self._http, cache)
            async for payer in payers.iterate(fields=["inn", "kpp", "contractor", "isDropped"]):
                owner = payer.contractor
                if (
                    payer.is_dropped
                    or not payer.inn
                    or not owner
                    or owner.content_type not in _SUBTYPE_SEGMENTS
                ):
                    continue
                index.setdefault(payer.inn.replace(" ", ""), []).append(
                    (payer.kpp, owner.content_type, owner.id)
                )
            if cache is not None and generation == cache.invalidation_version:
                cache.set("Payer", None, index)
        owners = dict.fromkeys(
            (kind, owner_id)
            for code, kind, owner_id in index.get(inn, ())
            if kpp is None or code == kpp
        )
        result = []
        for kind, owner_id in owners:
            path = self._build_path("api", "v3", _SUBTYPE_SEGMENTS[kind], str(owner_id))
            response = await self._http.get(path)
            result.append(self._parse_contractor_response(response["data"]))
        return result

    async def possible_duplicates(
        self,
        contractor_id: int,
        content_type: str | None = None,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
    ) -> builtins.list[Contractor]:
        """Read possible duplicate candidates for an existing contractor.

        Args:
            contractor_id: Contractor identifier.
            content_type: Known concrete subtype; omitting it costs one get().
            limit: Candidates per page.
            page_after: Concrete subtype cursor.

        Returns:
            Candidates of either subtype, not proof of duplication.
        """
        segment, _ = await self._resolve_subtype(contractor_id, content_type)
        path = self._build_path("api", "v3", segment, str(contractor_id), "possibleDuplicates")
        params = self._build_list_params(limit=limit, page_after=page_after)
        response = await self._http.get(path, params=params or None)
        return [
            self._parse_contractor_response(item) for item in self._parse_list_response(response)
        ]

    async def find_duplicates(
        self,
        *,
        name: str | None = None,
        contact_info: builtins.list[dict[str, Any]] | None = None,
        content_type: str = "ContractorCompany",
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
    ) -> builtins.list[Contractor]:
        """Find duplicate candidates by name or contacts without writing.

        Args:
            name: Candidate name.
            contact_info: ContactInfo dictionaries.
            content_type: Concrete route subtype, not a result-type filter.
            limit: Candidates per page.
            page_after: Concrete subtype cursor.

        Returns:
            Candidates of either subtype.

        Raises:
            ValueError: No criteria or an unsupported subtype.
        """
        if not name and not contact_info:
            raise ValueError("Pass name or contact_info")
        segment = _SUBTYPE_SEGMENTS.get(content_type)
        if segment is None:
            raise ValueError("content_type must be ContractorCompany or ContractorHuman")
        params = self._build_list_params(
            name=name,
            contactInfo=contact_info,
            limit=limit,
            page_after=page_after,
        )
        path = self._build_path("api", "v3", segment, "possibleDuplicates")
        response = await self._http.get(path, params=params)
        return [
            self._parse_contractor_response(item) for item in self._parse_list_response(response)
        ]

    async def get_similar(
        self,
        contractor_id: int,
        content_type: str | None = None,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
    ) -> builtins.list[Contractor]:
        """Read contractors already marked similar; this method does not mark them.

        Args:
            contractor_id: Contractor identifier.
            content_type: Known subtype, or resolved with get().
            limit: Items per page.
            page_after: Concrete subtype cursor.

        Returns:
            Marked contractors, parsed by contentType.
        """
        segment, _ = await self._resolve_subtype(contractor_id, content_type)
        path = self._build_path("api", "v3", segment, str(contractor_id), "similar")
        params = self._build_list_params(limit=limit, page_after=page_after)
        response = await self._http.get(path, params=params or None)
        return [
            self._parse_contractor_response(item) for item in self._parse_list_response(response)
        ]

    @overload
    async def update(
        self,
        contractor_id: int,
        contractor_data: dict[str, Any],
        *,
        dry_run: Literal[False] = False,
    ) -> Contractor: ...

    @overload
    async def update(
        self, contractor_id: int, contractor_data: dict[str, Any], *, dry_run: Literal[True]
    ) -> UpdatePreview: ...

    @overload
    async def update(
        self, contractor_id: int, contractor_data: dict[str, Any], *, dry_run: bool
    ) -> Contractor | UpdatePreview: ...

    async def update(
        self,
        contractor_id: int,
        contractor_data: dict[str, Any],
        *,
        dry_run: bool = False,
    ) -> Contractor | UpdatePreview:
        """Update contractor.

        Args:
            contractor_id: Contractor identifier.
            contractor_data: Updated contractor data.
            dry_run: Return a validated preview without writing. Ordinary
                updates retain the historical direct dictionary POST.

        Returns:
            Updated contractor, or an UpdatePreview for dry_run.
        """
        path = self._build_path("api", "v3", "contractor", str(contractor_id))
        if dry_run:
            return await prepare_update(
                self._http,
                path,
                contractor_id,
                contractor_data,
                ContractorPatch,
                tuple(_SUBTYPE_SEGMENTS),
            )
        with invalidate_after_write(self._cache, "contractor"):
            response = await self._http.post(path, json_data=contractor_data)
        return self._parse_contractor_response(response["data"])

    async def apply_update(
        self,
        preview: UpdatePreview,
        *,
        audit_path: str | PathLike[str],
        actor: str,
    ) -> Contractor:
        """Apply a reviewed patch after a fresh conflict check and durable audit.

        Args:
            preview: Preview prepared by update(..., dry_run=True).
            audit_path: Existing parent directory and local JSONL audit path.
            actor: Operator identity supplied by the application.

        Returns:
            Updated contractor, or the fresh card if there are no changes.

        Raises:
            UpdateConflictError: The profile changed; nothing was written.
            UpdateAuditError: Audit failed after POST; do not replay blindly.
            OSError: The intent audit could not be persisted; no POST was sent.

        Note:
            Rechecking is not an atomic server lock. Unset fields are omitted;
            server semantics for clearing and partial POST need a stand check.
        """
        path = self._build_path("api", "v3", "contractor", str(preview.entity_id))
        segment = _SUBTYPE_SEGMENTS.get(preview.entity_type)
        if segment is None:
            raise ValueError("Preview is not a concrete contractor")
        post_path = self._build_path("api", "v3", segment, str(preview.entity_id))
        with invalidate_after_write(self._cache, "contractor"):
            response = await apply_update(
                self._http,
                path,
                preview,
                ContractorPatch,
                tuple(_SUBTYPE_SEGMENTS),
                audit_path,
                actor,
                post_path=post_path,
            )
        return self._parse_contractor_response(response["data"])

    async def iterate(
        self,
        limit: int = 100,
        **kwargs: Any,
    ) -> AsyncIterator[Contractor]:
        """Iterate over all contractors with automatic pagination.

        Args:
            limit: Number of items per page.
            **kwargs: Additional parameters to pass to list().

        Yields:
            Contractor objects.

        Examples:
            >>> async for contractor in client.contractors.iterate():
            ...     print(contractor.name)
        """
        contractor: Contractor
        async for contractor in self._iterate_generic(
            ContentType.CONTRACTOR,
            self.list,
            limit,
            **kwargs,
        ):
            yield contractor

    async def get_deals(
        self,
        contractor_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        fields: Any | None = None,
        sort_by: builtins.list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
    ) -> builtins.list[Deal]:
        """Get deals associated with contractor.

        Args:
            contractor_id: Contractor identifier.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            fields: Additional fields to include.
            sort_by: Sort fields.
            only_requested_fields: Return only requested fields.

        Returns:
            List of deals.

        Examples:
            >>> deals = await client.contractors.get_deals(contractor_id=123)
            >>> for deal in deals:
            ...     print(f"{deal.id}: {deal.name}")
        """
        path = self._build_path("api", "v3", "contractor", str(contractor_id), "deals")

        params = self._build_list_params(
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
        )

        return await self._get_list(path, Deal, params)

    async def get_payers(
        self,
        contractor_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        fields: Any | None = None,
        sort_by: builtins.list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
    ) -> builtins.list[Payer]:
        """Read this contractor's payers without choosing a primary one.

        Args:
            contractor_id: Contractor identifier.
            limit: Items per page.
            page_after: Payer cursor after the previous page.
            page_before: Cursor before the requested page.
            page_with: Payer included in the requested page.
            fields: Additional fields.
            sort_by: Sort rules.
            only_requested_fields: Return only requested fields.

        Returns:
            Typed payers belonging to the contractor.
        """
        params = self._build_list_params(
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
        )
        path = self._build_path("api", "v3", "contractor", str(contractor_id), "payers")
        return await self._get_list(path, Payer, params)

    async def _resolve_subtype(
        self, contractor_id: int, content_type: str | None
    ) -> tuple[str, str]:
        """Resolve the concrete path segment + contentType for one contractor.

        See the module-level comment above `_SUBTYPE_SEGMENTS` for why this
        exists: `GET /contractor/{id}/history|todos` 500s, the subtype route
        doesn't. Pass `content_type` when already known to skip the extra
        `get()` round trip this does otherwise.

        Raises:
            ValueError: `content_type` (given or resolved) is neither
                "ContractorCompany" nor "ContractorHuman".
        """
        if content_type is None:
            contractor = await self.get(contractor_id)
            content_type = contractor.content_type
        segment = _SUBTYPE_SEGMENTS.get(content_type)
        if segment is None:
            raise ValueError(
                f"Unknown contractor contentType {content_type!r} for contractor "
                f"#{contractor_id}; expected 'ContractorCompany' or 'ContractorHuman'"
            )
        return segment, content_type

    async def get_todos(
        self,
        contractor_id: int,
        limit: int | None = None,
        content_type: str | None = None,
        page_after: dict[str, Any] | None = None,
    ) -> builtins.list[Todo]:
        """Get todos attached to this contractor.

        Unlike `deals`/`tasks`/`projects`/`employees`, this goes through the
        concrete subtype route (`contractorCompany`/`contractorHuman`), not
        `contractor` — see the class docstring. Confirmed live 2026-08-21 on
        both subtypes.

        Args:
            contractor_id: Contractor identifier.
            limit: Number of items per page.
            content_type: "ContractorCompany" or "ContractorHuman" if already
                known (e.g. from a prior `list()`/`get()`), to skip an extra
                lookup. Resolved via `get()` otherwise.
            page_after: Load page starting from this entity.

        Returns:
            Todos of the contractor.
        """
        segment, _ = await self._resolve_subtype(contractor_id, content_type)
        return await self._get_entity_todos(segment, contractor_id, limit, page_after)

    async def get_history(
        self,
        contractor_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        raw: bool = False,
        content_type: str | None = None,
    ) -> builtins.list[Any]:
        """Get the journal of a contractor.

        The stream is mixed: ``Changeset`` (field changes), ``BasedOnHistory``
        (link/unlink), comments, trigger logs. Known types are parsed; unknown
        ones are returned as raw dicts, so a new server-side type never breaks
        the call. Goes through the concrete subtype route — see the class
        docstring.

        Args:
            contractor_id: Contractor identifier.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            raw: Return untouched payloads (pre-0.6.1 behaviour).
            content_type: "ContractorCompany" or "ContractorHuman" if already
                known, to skip an extra `get()` lookup.

        Returns:
            Journal entries, newest first.

        Examples:
            >>> history = await client.contractors.get_history(contractor_id=123, limit=10)
        """
        segment, _ = await self._resolve_subtype(contractor_id, content_type)
        entries = await self._get_entity_history(
            segment, contractor_id, limit, page_after, page_before, page_with
        )
        if raw:
            return list(entries)
        return [parse_history_entry(entry) for entry in entries]

    async def get_history_data(
        self,
        contractor_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        raw: bool = False,
        content_type: str | None = None,
    ) -> builtins.list[Any]:
        """Read one history/data page with the same decoding as get_history."""
        segment, _ = await self._resolve_subtype(contractor_id, content_type)
        entries = await self._get_entity_history(
            segment, contractor_id, limit, page_after, page_before, page_with, route="history/data"
        )
        return entries if raw else [parse_history_entry(entry) for entry in entries]

    async def iterate_field_changes(
        self,
        contractor_id: int,
        field: str | None = None,
        limit: int = 100,
        content_type: str | None = None,
    ) -> AsyncIterator[FieldChange]:
        """Yield embedded changes in server order, optionally matching an exact field."""
        entries = self.iterate_history(contractor_id, limit, content_type=content_type)
        async for change in _field_changes(entries, field):
            yield change

    async def search_history(
        self,
        contractor_id: int,
        query: str,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        content_type: str | None = None,
    ) -> builtins.list[dict[str, Any]]:
        """Search in contractor history log.

        Routed through the concrete subtype: the abstract ``/contractor/{id}``
        path returns 500 for history and todos, while
        ``/contractorCompany``/``/contractorHuman`` work (see the class
        docstring).

        Args:
            contractor_id: Contractor identifier.
            query: Search query.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            content_type: "ContractorCompany" or "ContractorHuman" if already
                known; saves one lookup request.

        Returns:
            List of matching history entries.

        Raises:
            ValueError: The resolved contentType is neither known subtype.
        """
        segment, _ = await self._resolve_subtype(contractor_id, content_type)
        return await self._search_entity_history(
            segment, contractor_id, query, limit, page_after, page_before, page_with
        )

    async def iterate_history(
        self,
        contractor_id: int,
        limit: int = 100,
        raw: bool = False,
        content_type: str | None = None,
    ) -> AsyncIterator[Any]:
        """Iterate the contractor's journal with automatic pagination.

        Goes through the concrete subtype route — see the class docstring.

        Args:
            contractor_id: Contractor identifier.
            limit: Number of entries per page.
            raw: Yield untouched payloads instead of parsed entries.
            content_type: "ContractorCompany" or "ContractorHuman" if already
                known, to skip an extra `get()` lookup.

        Yields:
            Journal entries, newest first.
        """
        segment, _ = await self._resolve_subtype(contractor_id, content_type)
        async for entry in self._iterate_entity_history(segment, contractor_id, limit, raw):
            yield entry

    async def get_link_events(
        self,
        contractor_id: int,
        since_id: int | None = None,
        since_time: str | None = None,
        limit: int = 100,
        content_type: str | None = None,
    ) -> builtins.list[LinkEvent]:
        """Get link/unlink events for a contractor.

        Megaplan has no webhook for linking (the app event streams only carry
        on_after_create/update/drop) and the contractor card exposes no list
        of related entities — only counters. The journal does record every
        link change, so this is the way to learn *which* link appeared or
        disappeared without diffing two states of the contractor. Goes
        through the concrete subtype route — see the class docstring.

        Args:
            contractor_id: Contractor identifier.
            since_id: Return only events newer than this event id — store the
                largest id seen to poll incrementally.
            since_time: Return only events created strictly after this
                ISO-8601 timestamp. Mixed timezone awareness or invalid
                timestamps retain the legacy string comparison.
            limit: Number of journal entries fetched per page.
            content_type: "ContractorCompany" or "ContractorHuman" if already
                known, to skip an extra `get()` lookup.

        Returns:
            Link events, newest first.

        Examples:
            >>> events = await client.contractors.get_link_events(contractor_id=66, since_id=1096)
            >>> for event in events:
            ...     verb = "отвязал" if event.unlink else "привязал"
            ...     print(verb, event.other.content_type, event.other.id)
        """
        segment, resolved_content_type = await self._resolve_subtype(contractor_id, content_type)
        return await self._get_link_events(
            segment,
            contractor_id,
            since_id,
            since_time,
            limit,
            entity_content_type=resolved_content_type,
        )

    async def extra_fields(
        self, content_type: Literal["ContractorCompany", "ContractorHuman"]
    ) -> builtins.list[ExtraField]:
        """Read contractor field definitions without interpreting IDs as write keys."""
        if content_type not in _SUBTYPE_SEGMENTS:
            raise ValueError("Expected ContractorCompany or ContractorHuman")
        segment = _SUBTYPE_SEGMENTS[content_type]
        return await self._collection(
            self._build_path("api", "v3", segment, "extraFields"), ExtraField
        )

    async def get_extra_fields(
        self,
        contractor_id: int,
        *,
        content_type: Literal["ContractorCompany", "ContractorHuman"] | None = None,
        include_system: bool = False,
        typed: bool = True,
    ) -> dict[str, Any]:
        """Read custom field values from a contractor card."""
        cid = positive_id(contractor_id)
        if content_type is None:
            card = await self.get(cid)
            if card.content_type not in _SUBTYPE_SEGMENTS:
                raise ValueError(
                    f"Cannot determine contractor subtype for contentType={card.content_type!r}; "
                    "expected ContractorCompany or ContractorHuman"
                )
            resolved_ct: Literal["ContractorCompany", "ContractorHuman"] = (
                "ContractorCompany"
                if card.content_type == "ContractorCompany"
                else "ContractorHuman"
            )
        else:
            if content_type not in _SUBTYPE_SEGMENTS:
                raise ValueError("Expected ContractorCompany or ContractorHuman")
            resolved_ct = content_type
            segment = _SUBTYPE_SEGMENTS[resolved_ct]
            response = await self._http.get(f"/api/v3/{segment}/{cid}")
            card = self._parse_contractor_response(response["data"])
        schema = await self._load_cached_extra_fields(
            f"contractor:{resolved_ct}",
            lambda: self.extra_fields(resolved_ct),
        )
        return extract_extra_fields(card, schema, include_system=include_system, typed=typed)

    async def set_extra_fields(
        self,
        contractor_id: int,
        values: Mapping[str, Any],
        *,
        content_type: Literal["ContractorCompany", "ContractorHuman"] | None = None,
        validate: bool = True,
        allow_system: bool = False,
        by_hr_name: bool = False,
    ) -> Contractor:
        """Validate and update custom field values on a contractor."""
        cid = positive_id(contractor_id)
        segment, resolved = await self._resolve_subtype(cid, content_type)
        resolved_ct: Literal["ContractorCompany", "ContractorHuman"] = (
            "ContractorCompany" if resolved == "ContractorCompany" else "ContractorHuman"
        )
        schema = (
            await self._load_cached_extra_fields(
                f"contractor:{resolved_ct}",
                lambda: self.extra_fields(resolved_ct),
            )
            if validate
            else None
        )
        return await self._set_entity_extra_fields(
            segment,
            cid,
            Contractor,
            values,
            schema,
            validate=validate,
            allow_system=allow_system,
            by_hr_name=by_hr_name,
            content_type=resolved_ct,
            parser=self._parse_contractor_response,
        )

    async def clear_extra_fields(
        self,
        contractor_id: int,
        field_names: Sequence[str],
        *,
        content_type: Literal["ContractorCompany", "ContractorHuman"] | None = None,
        by_hr_name: bool = False,
    ) -> Contractor:
        """Clear one or more custom fields on a contractor."""
        return await self.set_extra_fields(
            contractor_id,
            dict.fromkeys(field_names, CLEAR),
            content_type=content_type,
            by_hr_name=by_hr_name,
        )

    async def get_deals_extra_fields(
        self,
        contractor_id: int,
        *,
        content_type: Literal["ContractorCompany", "ContractorHuman"] | None = None,
        field_names: builtins.list[str] | None = None,
        q: str | None = None,
    ) -> builtins.list[ExtraField]:
        """Read deal extra fields in the context of a contractor."""
        cid = positive_id(contractor_id)
        if content_type is None:
            segment = "contractor"
        else:
            if content_type not in _SUBTYPE_SEGMENTS:
                raise ValueError("Expected ContractorCompany or ContractorHuman")
            segment = _SUBTYPE_SEGMENTS[content_type]
        return await self._collection(
            f"/api/v3/{segment}/{cid}/deals/extraFields",
            ExtraField,
            fieldNames=field_names,
            q=q,
        )
