"""Financial references and server-calculated amounts."""

from pydantic import BaseModel, ConfigDict, Field

from megaplan_sdk.exceptions import MegaplanError
from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.common import DateTime, Money


class FinAccount(BaseEntity):
    """Bank account reference embedded in a settlement account."""

    content_type: str = Field(default="FinAccount", alias="contentType")
    number: str | None = None


class FinRealAccount(BaseEntity):
    """Settlement account available for invoicing."""

    content_type: str = Field(default="FinRealAccount", alias="contentType")
    currency: BaseEntity | None = None
    account: FinAccount | BaseEntity | None = None


class FinOperationType(BaseEntity):
    """Account-specific financial operation type."""

    content_type: str = Field(default="FinOperationType", alias="contentType")


class FinOperation(BaseEntity):
    """A payment, expense, transfer or sparse operation reference."""

    content_type: str = Field(default="FinOperation", alias="contentType")
    number: str | None = None
    kind: str | None = None
    status: str | None = None
    description: str | None = None
    date: DateTime | None = None
    control_date: DateTime | None = Field(default=None, alias="controlDate")
    contractor: BaseEntity | None = None
    income_sum: Money | None = Field(default=None, alias="incomeSum")
    expense_sum: Money | None = Field(default=None, alias="expenseSum")
    sum: Money | None = None
    real_account: FinRealAccount | None = Field(default=None, alias="realAccount")
    type: FinOperationType | None = None
    paired_operation: BaseEntity | None = Field(default=None, alias="pairedOperation")
    invoices: list[BaseEntity] | None = None


class DealsByProgram(BaseModel):
    """Linked deal count for a single program."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")
    program: BaseEntity | None = None
    count: int | None = None


def embedded_operations(
    rows: list[FinOperation] | None, count: int | None
) -> list[FinOperation] | None:
    """Distinguish omitted data from an empty list and reject known partial results."""
    if count is not None and count > len(rows or []):
        raise MegaplanError("Embedded financial operations are incomplete")
    return rows
