"""Deal models for Megaplan SDK."""

from __future__ import annotations

from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field

from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.commerce import Invoice
from megaplan_sdk.models.commerce import OfferRow as OfferRow
from megaplan_sdk.models.common import DateTime, MainEntityProxyMixin, Money, TimestampMixin
from megaplan_sdk.models.contractor import Contractor
from megaplan_sdk.models.finance import FinOperation
from megaplan_sdk.models.payer import Payer
from megaplan_sdk.models.stock import Consignment


class TradeFilter(BaseModel):
    """Trade filter configuration for deals.

    Can be used as filter ID (integer) or filter configuration (dict).
    """

    id: int | None = None
    config: dict[str, Any] | None = None


class ProgramState(BaseModel):
    """Program state model.

    Represents a state in a deal program.

    Note:
        The ``name`` field may be absent in list endpoint responses.
        In that case ``str(state)`` falls back to ``"State#<id>"``.
        Use ``client.deals.get(deal_id)`` to retrieve the full state object
        with the name populated.
    """

    id: int
    content_type: str = Field(alias="contentType", default="ProgramState")
    name: str | None = None
    program: BaseEntity | None = None
    is_entry: bool | None = Field(None, alias="isEntry")

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    def __str__(self) -> str:
        """Return state name for display.

        Returns:
            State name or fallback ID representation.

        Examples:
            >>> state = ProgramState(id=1, name="In Progress")
            >>> str(state)
            'In Progress'
        """
        return self.name or f"State#{self.id}"


class Deal(TimestampMixin):
    """Deal model.

    Represents a deal in Megaplan with all its properties.

    Note:
        The list endpoint (``GET /api/v3/deal``) returns a subset of fields
        compared to the single-entity endpoint (``GET /api/v3/deal/{id}``).
        Request ``fields=["description"]`` for the full description in a list.
        The list endpoint rejects ``deadline``.

        When using the ``fields`` parameter in ``list()``, use the actual
        API field names: ``manager``, ``price``, ``timeCreated``, etc.

        Unknown API fields are preserved in ``model_extra`` (``extra="allow"``).
    """

    id: int
    content_type: str = Field(alias="contentType", default="Deal")
    name: str | None = None
    number: str | None = None
    short_description: str | None = Field(None, alias="shortDescription")
    description: str | None = None

    manager: BaseEntity | None = None
    program: BaseEntity | None = None
    state: ProgramState | None = None
    contractor: BaseEntity | None = None
    currency: BaseEntity | None = None

    price: Money | None = None
    cost: Money | None = None
    debt: Money | None = None
    payment_progress: float | None = Field(default=None, alias="paymentProgress")
    consignment: Consignment | None = None
    finance_operations: list[FinOperation] | None = Field(default=None, alias="financeOperations")
    finance_operations_count: int | None = Field(default=None, alias="financeOperationsCount")

    result: str | None = None
    state_time_updated: str | DateTime | None = Field(None, alias="stateTimeUpdated")
    deadline: str | DateTime | dict[str, Any] | None = None
    tags: list[BaseEntity] | None = None
    attaches: list[BaseEntity] | None = None
    comments_count: int | None = Field(alias="commentsCount", default=None)
    editable_fields: list[str] | None = Field(default=None, alias="editableFields")
    visible_fields: list[str] | None = Field(default=None, alias="visibleFields")

    model_config = ConfigDict(populate_by_name=True, extra="allow")


class ProgramTrigger(BaseEntity):
    """A trigger defined by a program or available on a specific deal."""

    content_type: str = Field("ProgramTrigger", alias="contentType")
    type: str | None = None
    order_position: int | None = Field(None, alias="orderPosition")
    program: BaseEntity | None = None
    possible_operations: list[str] | None = Field(None, alias="possibleOperations")
    enabled: bool | None = None
    params: str | None = None
    reasons: list[str] | None = None
    rule: dict[str, Any] | None = None
    operations: list[dict[str, Any]] | None = None
    operations_count: int | None = Field(None, alias="operationsCount")
    params_required_operations: list[dict[str, Any]] | None = Field(
        None, alias="paramsRequiredOperations"
    )
    params_required_operations_count: int | None = Field(
        None, alias="paramsRequiredOperationsCount"
    )


class PreparedDeal(BaseModel):
    """Server defaults for a new deal. Unsaved drafts need not have an ID."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")
    id: int | None = None
    content_type: str = Field("Deal", alias="contentType")
    number: str | None = None
    name: str | None = None
    state: ProgramState | None = None
    program: BaseEntity | None = None


class DealFullDetails(MainEntityProxyMixin, BaseModel):
    """Full deal details with all related entities.

    Attribute access falls through to the wrapped ``deal`` (#25): both
    ``details.deal.manager`` and ``details.manager`` resolve identically.

    ``manager``/``contractor`` prefer the loaded ``*_details`` when expand
    populated them, falling back to the raw wire reference otherwise (#25).

    Attributes:
        deal: Main deal entity.
        comments: List of comments (if requested).
        history: Journal entries (if requested), parsed the same way as
            get_history(): typed Changeset/BasedOnHistory, unknown types as dict.
        status_history: Status change history (if requested).
        auditors: List of auditors (if requested); Employee instances once
            resolved (default), or raw references with resolve_participants=False.
        manager_details: Full manager (responsible) employee details (if requested).
        contractor_details: Full contractor details (if requested).
        related_tasks: Tasks related to this deal (if requested).
        linked_invoices: Invoices linked to the deal.
        assigned_tags: Tags attached to the deal.
        contacts: Contact profiles linked to the deal.
        payers: Payers available for the contractor.
        offer_rows: Line items on this deal.
        possible_triggers: Triggers available in the current state.

    Optional collections are None when omitted or unavailable and empty
    when a successful request returned no entries.
    """

    _main_field: ClassVar[str] = "deal"

    deal: Deal
    comments: list[Any] | None = None
    history: list[Any] | None = None
    status_history: list[dict[str, Any]] | None = None
    auditors: list[Any] | None = None
    manager_details: Any | None = None
    contractor_details: Any | None = None
    related_tasks: list[Any] | None = None
    linked_invoices: list[Invoice] | None = None
    assigned_tags: list[BaseEntity] | None = None
    contacts: list[Contractor] | None = None
    payers: list[Payer] | None = None
    offer_rows: list[OfferRow] | None = None
    possible_triggers: list[ProgramTrigger] | None = None

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    @property
    def manager(self) -> Any:
        """Loaded manager (``manager_details``) or the raw ``deal.manager`` reference."""
        return self.manager_details if self.manager_details is not None else self.deal.manager

    @property
    def contractor(self) -> Any:
        """Loaded contractor (``contractor_details``) or the raw reference."""
        return (
            self.contractor_details if self.contractor_details is not None else self.deal.contractor
        )
