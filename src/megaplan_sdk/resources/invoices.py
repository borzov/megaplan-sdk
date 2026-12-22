"""Invoices, their rows and template metadata."""

from __future__ import annotations

import builtins
from collections.abc import AsyncIterator
from typing import Any

from megaplan_sdk.cache import invalidate_after_write
from megaplan_sdk.models.commerce import (
    FinRealAccount,
    Invoice,
    InvoiceRow,
    InvoiceTemplate,
    TemplateVariable,
)
from megaplan_sdk.models.finance import FinOperation, embedded_operations
from megaplan_sdk.resources.base import BaseResource, positive_id


class InvoicesResource(BaseResource):
    """Read and manage invoices in the current account."""

    _page_content_type = "Invoice"

    async def list(
        self,
        *,
        status_filter_id: str | None = None,
        period_filter_id: str | None = None,
        q: str | None = None,
        filter: dict[str, Any] | None = None,
        limit: int = 100,
        page_after: int | dict[str, Any] | None = None,
        fields: list[str] | None = None,
        sort_by: list[dict[str, str]] | None = None,
    ) -> list[Invoice]:
        """Get one page using server status and period filter IDs."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        params = self._build_list_params(
            statusFilterId=status_filter_id,
            periodFilterId=period_filter_id,
            q=q,
            filter=filter,
            limit=limit,
            page_after=page_after,
            fields=fields,
            sort_by=sort_by,
        )
        return await self._get_list("/api/v3/invoice", Invoice, params)

    async def iterate(
        self,
        limit: int = 100,
        *,
        status_filter_id: str | None = None,
        period_filter_id: str | None = None,
        q: str | None = None,
        filter: dict[str, Any] | None = None,
        fields: builtins.list[str] | None = None,
        sort_by: builtins.list[dict[str, str]] | None = None,
    ) -> AsyncIterator[Invoice]:
        """Walk matching invoices while preserving filters across pages."""
        async for item in self._iterate_collection(
            "/api/v3/invoice",
            Invoice,
            limit=limit,
            statusFilterId=status_filter_id,
            periodFilterId=period_filter_id,
            q=q,
            filter=filter,
            fields=fields,
            sort_by=sort_by,
        ):
            yield item

    async def get(self, invoice_id: int) -> Invoice:
        """Get an invoice card by ID."""
        return await self._get_entity("invoice", positive_id(invoice_id), Invoice)

    async def create(self, invoice_data: dict[str, Any]) -> Invoice:
        """Create an invoice from API fields including invoiceDate, recipient, payer and consignee."""
        with invalidate_after_write(self._cache, "invoice"):
            return await self._create_entity("invoice", invoice_data, Invoice)

    async def update(self, invoice_id: int, invoice_data: dict[str, Any]) -> Invoice:
        """Submit only the supplied API fields to an existing invoice."""
        return await self._update_entity("invoice", positive_id(invoice_id), invoice_data, Invoice)

    async def delete(self, invoice_id: int) -> None:
        """Delete the specified invoice."""
        await self._delete_entity("invoice", positive_id(invoice_id))

    async def get_rows(self, invoice_id: int) -> builtins.list[InvoiceRow]:
        """Return all invoice lines with the amounts calculated by Megaplan."""
        return await self._collection(f"/api/v3/invoice/{positive_id(invoice_id)}/rows", InvoiceRow)

    async def get_real_accounts(self) -> builtins.list[FinRealAccount]:
        """Return available settlement accounts."""
        return await self._collection("/api/v3/invoice/realAccounts", FinRealAccount)

    async def get_template(self) -> builtins.list[InvoiceTemplate]:
        """Return the list of available invoice templates."""
        return await self._collection("/api/v3/invoice/template", InvoiceTemplate)

    async def get_template_variables(
        self, *, only_for_file_name: bool | None = None
    ) -> builtins.list[TemplateVariable]:
        """List template variables, optionally restricted to file names."""
        params = {"onlyForFileName": only_for_file_name} if only_for_file_name is not None else None
        return await self._get_list("/api/v3/invoice/templateVariables", TemplateVariable, params)

    async def get_fin_operations(self, invoice_id: int) -> builtins.list[FinOperation] | None:
        """Read embedded operations and reject known incomplete lists."""
        card = await self.get(positive_id(invoice_id))
        return embedded_operations(card.finance_operations, card.finance_operations_count)
