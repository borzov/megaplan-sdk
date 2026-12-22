"""Invoice and line item responses. Monetary totals come from Megaplan."""

from pydantic import BaseModel, ConfigDict, Field

from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.common import DateOnly, DateTime, Money
from megaplan_sdk.models.finance import FinOperation
from megaplan_sdk.models.finance import FinRealAccount as FinRealAccount
from megaplan_sdk.models.payer import Payer


class Discount(BaseModel):
    """Server discount or markup, absolute or percentage based."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")
    type: str | None = None
    value_in_main: float | None = Field(None, alias="valueInMain")


class Tax(BaseEntity):
    """Tax reference with an optional rate."""

    content_type: str = Field("Tax", alias="contentType")
    rate: float | None = None


class OfferCategory(BaseEntity):
    """Category in the product and service catalogue."""

    content_type: str = Field("OfferCategory", alias="contentType")
    type: str | None = None
    parent: BaseEntity | None = None
    parents: list[BaseEntity] | None = None


class Offer(BaseEntity):
    """A product or service with optional pricing, unit and category."""

    content_type: str = Field("Offer", alias="contentType")
    article: str | None = None
    type: str | None = None
    price: Money | None = None
    price_without_tax: Money | None = Field(None, alias="priceWithoutTax")
    tax: Tax | None = None
    unit: BaseEntity | None = None
    category: OfferCategory | None = None
    description: str | None = None
    quantity: float | None = None
    available_quantity: float | None = Field(None, alias="availableQuantity")
    is_dropped: bool | None = Field(None, alias="isDropped")


class OfferRow(BaseEntity):
    """A deal line item, including quantities and server-calculated amounts."""

    content_type: str = Field("OfferRow", alias="contentType")
    quantity: float | None = None
    offer: BaseEntity | None = None
    unit: BaseEntity | None = None
    price: Money | None = None
    sum: Money | None = None
    tax_sum: Money | None = Field(None, alias="taxSum")
    price_without_tax: Money | None = Field(None, alias="priceWithoutTax")
    sum_without_tax: Money | None = Field(None, alias="sumWithoutTax")
    tax: Tax | None = None
    discount: Discount | None = None
    margin: Discount | None = None
    deal: BaseEntity | None = None
    offer_category: BaseEntity | None = Field(None, alias="offerCategory")
    description: str | None = None


InvoiceRow = OfferRow


class InvoiceTemplate(BaseEntity):
    """Invoice template available to the current user."""

    content_type: str = Field("InvoiceTemplate", alias="contentType")
    is_default: bool | None = Field(None, alias="isDefault")
    numeration_mask: str | None = Field(None, alias="numerationMask")


class TemplateVariable(BaseModel):
    """A template placeholder with no entity ID."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")
    content_type: str = Field("Variable", alias="contentType")
    name: str | None = None
    value: str | None = None


class Invoice(BaseEntity):
    """Invoice card or sparse list entry, including server-calculated amounts."""

    content_type: str = Field("Invoice", alias="contentType")
    number: str | None = None
    invoice_date: DateOnly | None = Field(None, alias="invoiceDate")
    deadline: DateOnly | None = None
    status: str | None = None
    possible_statuses: list[str] | None = Field(None, alias="possibleStatuses")
    currency: BaseEntity | None = None
    sum: Money | None = None
    tax_total: float | None = Field(None, alias="taxTotal")
    payer: Payer | None = None
    recipient: Payer | None = None
    consignee: Payer | None = None
    deal: BaseEntity | None = None
    rows: list[OfferRow] | None = None
    rows_count: int | None = Field(None, alias="rowsCount")
    invoice_template: InvoiceTemplate | None = Field(None, alias="invoiceTemplate")
    external_id: str | None = Field(None, alias="externalId")
    actual_payment_date: DateTime | None = Field(default=None, alias="actualPaymentDate")
    finance_operations: list[FinOperation] | None = Field(default=None, alias="financeOperations")
    finance_operations_count: int | None = Field(default=None, alias="financeOperationsCount")
