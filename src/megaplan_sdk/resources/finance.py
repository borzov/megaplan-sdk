"""Settlement accounts and financial operations."""

from __future__ import annotations

import math
from typing import Any

from megaplan_sdk.cache import invalidate_after_write
from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.finance import (
    DealsByProgram,
    FinOperation,
    FinOperationType,
    FinRealAccount,
)
from megaplan_sdk.resources.base import BaseResource, positive_id


class FinAccountsResource(BaseResource):
    """Settlement accounts exposed by the invoice directory."""

    async def list(self) -> list[FinRealAccount]:
        """Get the accounts available to the caller, without inferring balances."""
        return await self._collection("/api/v3/invoice/realAccounts", FinRealAccount)


class FinOperationsResource(BaseResource):
    """Inspect, record and link financial operations."""

    async def get(self, operation_id: int) -> FinOperation:
        """Read a financial operation by ID."""
        return await self._get_entity("finOperation", positive_id(operation_id), FinOperation)

    async def search(
        self,
        q: str | None = None,
        *,
        limit: int = 100,
        page_after: dict[str, Any] | None = None,
        fields: list[str] | None = None,
    ) -> list[BaseEntity]:
        """Search one page. RAML permits heterogeneous entity links."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        params = self._build_list_params(q=q, limit=limit, page_after=page_after, fields=fields)
        return await self._get_list("/api/v3/finOperation/search", BaseEntity, params)

    async def get_types(self) -> list[FinOperationType]:
        """Read the operation type catalogue."""
        return await self._collection("/api/v3/finOperation/types", FinOperationType)

    async def create(self, data: dict[str, Any]) -> FinOperation:
        """Record one financial operation from API fields."""
        with invalidate_after_write(self._cache, "finOperation"):
            return await self._create_entity("finOperation", data, FinOperation)

    async def update(self, operation_id: int, data: dict[str, Any]) -> FinOperation:
        """Submit only the specified operation fields."""
        return await self._update_entity(
            "finOperation", positive_id(operation_id), data, FinOperation
        )

    async def create_transfer(
        self,
        from_account_id: int,
        to_account_id: int,
        amount: dict[str, Any],
        *,
        date: dict[str, Any] | None = None,
        operation_type_id: int | None = None,
        description: str | None = None,
    ) -> FinOperation:
        """Transfer Money from the debit account to the credit account once."""
        source = positive_id(from_account_id)
        target = positive_id(to_account_id)
        if source == target:
            raise ValueError("Transfer accounts must be different")
        value = amount.get("value")
        currency = amount.get("currency")
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or (isinstance(value, float) and not math.isfinite(value))
            or value <= 0
        ):
            raise ValueError("Expected a positive finite amount")
        if (
            not isinstance(currency, str)
            or not currency.strip()
            or amount.get("contentType", "Money") != "Money"
        ):
            raise ValueError("Expected Money with a currency")
        body: dict[str, Any] = {
            "contentType": "CreateFinTransferRequest",
            "debitAccount": {"contentType": "FinRealAccount", "id": source},
            "creditAccount": {"contentType": "FinRealAccount", "id": target},
            "sum": {**amount, "contentType": "Money"},
        }
        if operation_type_id is not None:
            body["operationType"] = {
                "contentType": "FinOperationType",
                "id": positive_id(operation_type_id),
            }
        if date is not None:
            body["date"] = date
        if description is not None:
            body["description"] = description
        with invalidate_after_write(self._cache, "finOperation"):
            response = await self._http.post(
                "/api/v3/finOperation/createTransfer", json_data=body, retry_on_error=False
            )
        return FinOperation.model_validate(response["data"])

    async def _link(
        self, operation_id: int, action: str, content_type: str, entity_id: int
    ) -> BaseEntity:
        path = f"/api/v3/finOperation/{positive_id(operation_id)}/{action}"
        link = {"contentType": content_type, "id": positive_id(entity_id)}
        with invalidate_after_write(self._cache, path):
            response = await self._http.post(path, json_data=link)
        return BaseEntity.model_validate(response["data"])

    async def link_with(self, operation_id: int, content_type: str, entity_id: int) -> BaseEntity:
        """Attach an entity to the operation by its type and ID."""
        return await self._link(operation_id, "linkWith", content_type, entity_id)

    async def unlink_with(self, operation_id: int, content_type: str, entity_id: int) -> BaseEntity:
        """Detach one entity without deleting the operation."""
        return await self._link(operation_id, "unlinkWith", content_type, entity_id)

    async def get_linked_deals_by_program(
        self, operation_id: int, *, filters: list[dict[str, Any]] | None = None
    ) -> list[DealsByProgram]:
        """Get counts of linked deals grouped by program."""
        path = f"/api/v3/finOperation/{positive_id(operation_id)}/linkedDealsByProgram"
        response = await self._http.get(
            path, params={"filters": filters} if filters is not None else None
        )
        return [DealsByProgram.model_validate(row) for row in response["data"]]
