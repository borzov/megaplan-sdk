"""Warehouses, stock levels and consignment documents."""

from pydantic import BaseModel, ConfigDict, Field

from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.commerce import Discount, Tax
from megaplan_sdk.models.common import DateTime, Money


class WarehouseType(BaseEntity):
    """Warehouse classification."""

    content_type: str = Field(default="WarehouseType", alias="contentType")


class Warehouse(BaseEntity):
    """Storage location or a sparse reference to one."""

    content_type: str = Field(default="Warehouse", alias="contentType")
    description: str | None = None
    type: WarehouseType | None = None
    is_active: bool | None = Field(default=None, alias="isActive")
    is_dropped: bool | None = Field(default=None, alias="isDropped")


class WarehouseBalance(BaseModel):
    """Stock figures as reported by the server, including reservations."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")
    id: int | str
    content_type: str = Field(default="WarehouseBalance", alias="contentType")
    warehouse: Warehouse | None = None
    offer: BaseEntity | None = None
    balance: float | None = None
    available: float | None = None
    available_now: float | None = Field(default=None, alias="availableNow")
    expected: float | None = None
    reserved: float | None = None


class DeficitOffer(BaseModel):
    """Required and available amounts of an offer."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")
    offer: BaseEntity | None = None
    need: float | None = None
    available: float | None = None


class ConsignmentRow(BaseEntity):
    """One line in an incoming or outgoing consignment."""

    content_type: str = Field(default="ConsignmentRow", alias="contentType")
    consignment: BaseEntity | None = None
    offer: BaseEntity | None = None
    unit_name: str | None = Field(default=None, alias="unitName")
    quantity: float | None = None
    price: Money | None = None
    price_without_tax: Money | None = Field(default=None, alias="priceWithoutTax")
    tax: Tax | None = None
    tax_sum: Money | None = Field(default=None, alias="taxSum")
    discount: Discount | None = None
    margin: Discount | None = None
    sum: Money | None = None


class Consignment(BaseModel):
    """Warehouse document or server-prepared draft without an ID."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")
    id: int | None = None
    content_type: str = Field(default="Consignment", alias="contentType")
    number: str | None = None
    type: str | None = None
    state: str | None = None
    operation: str | None = None
    description: str | None = None
    planned_time: DateTime | None = Field(default=None, alias="plannedTime")
    actual_time: DateTime | None = Field(default=None, alias="actualTime")
    manager: BaseEntity | None = None
    contractor: BaseEntity | None = None
    deal: BaseEntity | None = None
    price: Money | None = None
    tax_sum: Money | None = Field(default=None, alias="taxSum")
    sum_without_tax: Money | None = Field(default=None, alias="sumWithoutTax")
    warehouse: Warehouse | None = None
    rows: list[ConsignmentRow] | None = None
    rows_count: int | None = Field(default=None, alias="rowsCount")
    possible_states: list[str] | None = Field(default=None, alias="possibleStates")
    linked_consignment: BaseEntity | None = Field(default=None, alias="linkedConsignment")
