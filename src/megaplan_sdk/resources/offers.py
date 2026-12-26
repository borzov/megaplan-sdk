"""Products, services, categories and field metadata."""

from __future__ import annotations

import builtins
from collections.abc import AsyncIterator, Mapping, Sequence
from typing import Any

from megaplan_sdk.extra_fields import CLEAR, extract_extra_fields
from megaplan_sdk.models.commerce import Offer, OfferCategory
from megaplan_sdk.models.program import ExtraField
from megaplan_sdk.models.stock import WarehouseBalance
from megaplan_sdk.resources._extra_fields import _ExtraFieldValuesMixin
from megaplan_sdk.resources.base import BaseResource, positive_id


class OffersResource(_ExtraFieldValuesMixin, BaseResource):
    """Browse and maintain the product and service catalogue."""

    _page_content_type = "Offer"

    async def list(
        self,
        *,
        q: str | None = None,
        filter: dict[str, Any] | None = None,
        warehouse: dict[str, Any] | None = None,
        limit: int = 100,
        page_after: int | dict[str, Any] | None = None,
        fields: list[str] | None = None,
        sort_by: list[dict[str, str]] | None = None,
    ) -> list[Offer]:
        """Get a catalogue page filtered by text, OfferFilter or warehouse."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        params = self._build_list_params(
            q=q,
            filter=filter,
            warehouse=warehouse,
            limit=limit,
            page_after=page_after,
            fields=fields,
            sort_by=sort_by,
        )
        return await self._get_list("/api/v3/offer", Offer, params)

    async def iterate(
        self,
        limit: int = 100,
        *,
        q: str | None = None,
        filter: dict[str, Any] | None = None,
        warehouse: dict[str, Any] | None = None,
        fields: builtins.list[str] | None = None,
        sort_by: builtins.list[dict[str, str]] | None = None,
    ) -> AsyncIterator[Offer]:
        """Walk all matching catalogue pages."""
        async for item in self._iterate_collection(
            "/api/v3/offer",
            Offer,
            limit=limit,
            q=q,
            filter=filter,
            warehouse=warehouse,
            fields=fields,
            sort_by=sort_by,
        ):
            yield item

    async def get(self, offer_id: int) -> Offer:
        """Get a product or service by ID."""
        return await self._get_entity("offer", positive_id(offer_id), Offer)

    async def create(self, offer_data: dict[str, Any]) -> Offer:
        """Create a product or service with a name and a Money price."""
        return await self._create_entity("offer", offer_data, Offer)

    async def update(self, offer_id: int, offer_data: dict[str, Any]) -> Offer:
        """Submit only the supplied API fields."""
        return await self._update_entity("offer", positive_id(offer_id), offer_data, Offer)

    async def delete(self, offer_id: int) -> None:
        """Delete a catalogue entry."""
        await self._delete_entity("offer", positive_id(offer_id))

    async def get_balances(self, offer_id: int) -> builtins.list[WarehouseBalance]:
        """Get per-warehouse quantities, including reservations and expected arrivals."""
        return await self._collection(
            f"/api/v3/offer/{positive_id(offer_id)}/balances", WarehouseBalance
        )

    async def get_categories(self, *, parent_id: int | None = None) -> builtins.list[OfferCategory]:
        """List categories, optionally under the specified parent."""
        parent = (
            {"contentType": "OfferCategory", "id": positive_id(parent_id)}
            if parent_id is not None
            else None
        )
        return await self._collection("/api/v3/offerCategory", OfferCategory, parent=parent)

    async def get_category(self, category_id: int) -> OfferCategory:
        """Get a category by ID."""
        return await self._get_entity("offerCategory", positive_id(category_id), OfferCategory)

    async def get_category_parents(self, category_id: int) -> builtins.list[OfferCategory]:
        """List ancestors of a category in server order."""
        return await self._collection(
            f"/api/v3/offerCategory/{positive_id(category_id)}/parents", OfferCategory
        )

    async def get_category_fields(self, category_id: int) -> builtins.list[ExtraField]:
        """Read fields defined for a specific category."""
        return await self._collection(
            f"/api/v3/offerCategory/{positive_id(category_id)}/fields", ExtraField
        )

    async def extra_fields(self) -> builtins.list[ExtraField]:
        """Read custom fields for products and services."""
        return await self._collection("/api/v3/offer/extraFields", ExtraField)

    async def get_row_fields(self) -> builtins.list[ExtraField]:
        """Read custom fields for line items."""
        return await self._collection("/api/v3/offerRow/extraFields", ExtraField)

    async def _load_offer_schema(self, category_id: int | None) -> builtins.list[ExtraField]:
        global_fields = await self._load_cached_extra_fields("offer", self.extra_fields)
        if category_id is None:
            return global_fields
        cid = positive_id(category_id)
        cat_fields = await self._load_cached_extra_fields(
            f"offerCategory:{cid}",
            lambda: self.get_category_fields(cid),
        )
        merged: dict[str, ExtraField] = {f.wire_name: f for f in global_fields}
        for field in cat_fields:
            merged[field.wire_name] = field
        return list(merged.values())

    async def get_extra_fields(
        self,
        offer_id: int,
        *,
        category_id: int | None = None,
        include_system: bool = False,
        typed: bool = True,
    ) -> dict[str, Any]:
        """Read custom field values from an offer card, including category fields."""
        card = await self.get(positive_id(offer_id))
        resolved_cat_id = (
            category_id
            if category_id is not None
            else (card.category.id if card.category else None)
        )
        schema = await self._load_offer_schema(resolved_cat_id)
        return extract_extra_fields(card, schema, include_system=include_system, typed=typed)

    async def set_extra_fields(
        self,
        offer_id: int,
        values: Mapping[str, Any],
        *,
        category_id: int | None = None,
        validate: bool = True,
        allow_system: bool = False,
        by_hr_name: bool = False,
    ) -> Offer:
        """Validate and update custom field values on an offer."""
        oid = positive_id(offer_id)
        schema: builtins.list[ExtraField] | None = None
        if validate:
            resolved_cat_id = category_id
            if resolved_cat_id is None:
                card = await self.get(oid)
                resolved_cat_id = card.category.id if card.category else None
            schema = await self._load_offer_schema(resolved_cat_id)
        return await self._set_entity_extra_fields(
            "offer",
            oid,
            Offer,
            values,
            schema,
            validate=validate,
            allow_system=allow_system,
            by_hr_name=by_hr_name,
        )

    async def clear_extra_fields(
        self,
        offer_id: int,
        field_names: Sequence[str],
        *,
        category_id: int | None = None,
        by_hr_name: bool = False,
    ) -> Offer:
        """Clear one or more custom fields on an offer."""
        return await self.set_extra_fields(
            offer_id,
            dict.fromkeys(field_names, CLEAR),
            category_id=category_id,
            by_hr_name=by_hr_name,
        )
