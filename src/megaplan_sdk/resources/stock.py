"""Inventory and shipment routes."""

from __future__ import annotations

import builtins
from collections.abc import AsyncIterator, Mapping, Sequence
from typing import Any

from megaplan_sdk.cache import invalidate_after_write
from megaplan_sdk.extra_fields import CLEAR
from megaplan_sdk.models.program import ExtraField
from megaplan_sdk.models.stock import (
    Consignment,
    ConsignmentRow,
    DeficitOffer,
    Warehouse,
    WarehouseType,
)
from megaplan_sdk.resources._extra_fields import _ExtraFieldValuesMixin
from megaplan_sdk.resources.base import BaseResource, positive_id


def _creation_id(value: int) -> int:
    # RAML requires an integer in the creation path but specifies no default.
    if type(value) is not int or value < 0:
        raise ValueError("Supply the non-negative creation ID used by this server")
    return value


def _offer(offer_id: int | None) -> dict[str, Any] | None:
    return {"contentType": "Offer", "id": positive_id(offer_id)} if offer_id is not None else None


class WarehousesResource(_ExtraFieldValuesMixin, BaseResource):
    """Manage warehouses and request stock movements."""

    _page_content_type = "Warehouse"

    async def list(
        self,
        *,
        q: str | None = None,
        filter: dict[str, Any] | None = None,
        offer_id: int | None = None,
        limit: int = 100,
        page_after: int | dict[str, Any] | None = None,
        fields: list[str] | None = None,
    ) -> list[Warehouse]:
        """Get a warehouse page, optionally scoped to an offer."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        params = self._build_list_params(
            limit=limit,
            page_after=page_after,
            fields=fields,
            q=q,
            filter=filter,
            offer=_offer(offer_id),
        )
        return await self._get_list("/api/v3/warehouse", Warehouse, params)

    async def iterate(
        self,
        limit: int = 100,
        *,
        q: str | None = None,
        filter: dict[str, Any] | None = None,
        offer_id: int | None = None,
        fields: builtins.list[str] | None = None,
    ) -> AsyncIterator[Warehouse]:
        """Yield warehouses across all matching pages."""
        async for w in self._iterate_collection(
            "/api/v3/warehouse",
            Warehouse,
            limit=limit,
            q=q,
            filter=filter,
            offer=_offer(offer_id),
            fields=fields,
        ):
            yield w

    async def get(self, warehouse_id: int) -> Warehouse:
        """Get one warehouse."""
        return await self._get_entity("warehouse", positive_id(warehouse_id), Warehouse)

    async def create(self, data: dict[str, Any], *, creation_id: int) -> Warehouse:
        """POST a new warehouse using the server's explicit creation path ID."""
        return await self._update_entity("warehouse", _creation_id(creation_id), data, Warehouse)

    async def update(self, warehouse_id: int, data: dict[str, Any]) -> Warehouse:
        """Submit warehouse fields to the specified ID."""
        return await self._update_entity("warehouse", positive_id(warehouse_id), data, Warehouse)

    async def delete(self, warehouse_id: int) -> None:
        """Delete a warehouse by ID."""
        await self._delete_entity("warehouse", positive_id(warehouse_id))

    async def get_types(self) -> builtins.list[WarehouseType]:
        """List warehouse types."""
        return await self._collection("/api/v3/warehouseType", WarehouseType)

    async def get_type(self, type_id: int) -> WarehouseType:
        """Read a warehouse type."""
        return await self._get_entity("warehouseType", positive_id(type_id), WarehouseType)

    async def extra_fields(self) -> builtins.list[ExtraField]:
        """Read warehouse field metadata."""
        return await self._collection("/api/v3/warehouse/extraFields", ExtraField)

    async def get_extra_fields(
        self,
        warehouse_id: int,
        *,
        include_system: bool = False,
        typed: bool = True,
    ) -> dict[str, Any]:
        """Read custom field values from a warehouse card."""
        schema = await self._load_cached_extra_fields("warehouse", self.extra_fields)
        return await self._get_entity_extra_fields(
            "warehouse",
            warehouse_id,
            Warehouse,
            schema,
            include_system=include_system,
            typed=typed,
        )

    async def set_extra_fields(
        self,
        warehouse_id: int,
        values: Mapping[str, Any],
        *,
        validate: bool = True,
        allow_system: bool = False,
        by_hr_name: bool = False,
    ) -> Warehouse:
        """Validate and update custom field values on a warehouse."""
        schema = (
            await self._load_cached_extra_fields("warehouse", self.extra_fields)
            if validate
            else None
        )
        return await self._set_entity_extra_fields(
            "warehouse",
            warehouse_id,
            Warehouse,
            values,
            schema,
            validate=validate,
            allow_system=allow_system,
            by_hr_name=by_hr_name,
        )

    async def clear_extra_fields(
        self,
        warehouse_id: int,
        field_names: Sequence[str],
        *,
        by_hr_name: bool = False,
    ) -> Warehouse:
        """Clear one or more custom fields on a warehouse."""
        return await self.set_extra_fields(
            warehouse_id,
            dict.fromkeys(field_names, CLEAR),
            by_hr_name=by_hr_name,
        )

    async def get_deficit_offers(
        self,
        warehouse_id: int,
        *,
        mode: str | None = None,
        context_entity: dict[str, Any] | None = None,
        deficit_offers: builtins.list[dict[str, Any]] | None = None,
        quantity_ratio: int | None = None,
    ) -> builtins.list[DeficitOffer]:
        """Ask Megaplan to compute shortages for a document or a list of needs."""
        path = f"/api/v3/warehouse/{positive_id(warehouse_id)}/deficitOffers"
        params = self._build_list_params(
            mode=mode,
            contextEntity=context_entity,
            deficitOffers=deficit_offers,
            quantityRatio=quantity_ratio,
        )
        response = await self._http.post(path, params=params)
        return [DeficitOffer.model_validate(item) for item in response["data"]]

    async def move_offers(
        self, from_id: int, to_id: int, rows: builtins.list[dict[str, Any]]
    ) -> Consignment:
        """Move stock between distinct warehouses and return the resulting document."""
        path = f"/api/v3/warehouse/{positive_id(from_id)}/moveOffers/{positive_id(to_id)}"
        if from_id == to_id or not rows:
            raise ValueError("Expected distinct warehouses and non-empty rows")
        with invalidate_after_write(self._cache, path):
            response = await self._http.post(path, params={"rows": rows}, retry_on_error=False)
        return Consignment.model_validate(response["data"])


class ConsignmentsResource(BaseResource):
    """Incoming and outgoing documents and their lines."""

    _page_content_type = "Consignment"

    async def list(
        self,
        *,
        q: str | None = None,
        filter: dict[str, Any] | None = None,
        limit: int = 100,
        page_after: int | dict[str, Any] | None = None,
        fields: list[str] | None = None,
    ) -> list[Consignment]:
        """Read one page of consignments."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        params = self._build_list_params(
            limit=limit, page_after=page_after, fields=fields, q=q, filter=filter
        )
        return await self._get_list("/api/v3/consignment", Consignment, params)

    async def iterate(
        self,
        limit: int = 100,
        *,
        q: str | None = None,
        filter: dict[str, Any] | None = None,
        fields: builtins.list[str] | None = None,
    ) -> AsyncIterator[Consignment]:
        """Yield all matching documents."""
        async for item in self._iterate_collection(
            "/api/v3/consignment", Consignment, limit=limit, q=q, filter=filter, fields=fields
        ):
            yield item

    async def get(self, consignment_id: int) -> Consignment:
        """Get a consignment by ID."""
        return await self._get_entity("consignment", positive_id(consignment_id), Consignment)

    async def prepare(self) -> Consignment:
        """Get a draft with a server-generated number."""
        response = await self._http.get("/api/v3/consignment/prepared")
        return Consignment.model_validate(response["data"])

    async def create(self, data: dict[str, Any], *, creation_id: int) -> Consignment:
        """POST a document with the creation ID required by the server."""
        return await self._update_entity(
            "consignment", _creation_id(creation_id), data, Consignment
        )

    async def update(self, consignment_id: int, data: dict[str, Any]) -> Consignment:
        """Update a consignment by ID."""
        return await self._update_entity(
            "consignment", positive_id(consignment_id), data, Consignment
        )

    async def delete(self, consignment_id: int) -> None:
        """Delete a consignment."""
        await self._delete_entity("consignment", positive_id(consignment_id))

    async def get_rows(self, consignment_id: int) -> builtins.list[ConsignmentRow]:
        """Return all lines of one consignment."""
        return await self._collection(
            f"/api/v3/consignment/{positive_id(consignment_id)}/rows", ConsignmentRow
        )

    async def list_rows(
        self, *, limit: int = 100, page_after: int | dict[str, Any] | None = None
    ) -> builtins.list[ConsignmentRow]:
        """Read a page of lines across consignments."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        params = self._build_list_params(
            limit=limit, page_after=page_after, page_content_type="ConsignmentRow"
        )
        return await self._get_list("/api/v3/consignmentRow", ConsignmentRow, params)

    async def get_row(self, row_id: int) -> ConsignmentRow:
        """Get a line using its own ID."""
        return await self._get_entity("consignmentRow", positive_id(row_id), ConsignmentRow)

    async def create_row(self, data: dict[str, Any], *, creation_id: int) -> ConsignmentRow:
        """POST a line using the server's explicit creation ID."""
        return await self._update_entity(
            "consignmentRow", _creation_id(creation_id), data, ConsignmentRow
        )

    async def update_row(self, row_id: int, data: dict[str, Any]) -> ConsignmentRow:
        """Update a line using its own ID."""
        return await self._update_entity(
            "consignmentRow", positive_id(row_id), data, ConsignmentRow
        )

    async def delete_row(self, row_id: int) -> None:
        """Remove one consignment line."""
        await self._delete_entity("consignmentRow", positive_id(row_id))
