"""Models for Megaplan SDK."""

from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.bulk import BulkEntitiesResult
from megaplan_sdk.models.commerce import (
    Discount,
    FinRealAccount,
    Invoice,
    InvoiceRow,
    InvoiceTemplate,
    Offer,
    OfferCategory,
    Tax,
    TemplateVariable,
)
from megaplan_sdk.models.common import File, Meta, Pagination, SortField
from megaplan_sdk.models.contact import Address, ContactInfo
from megaplan_sdk.models.deal import Deal, OfferRow, PreparedDeal, ProgramState, TradeFilter
from megaplan_sdk.models.doc import Doc, DocContent, DocFolder, DocVersion
from megaplan_sdk.models.finance import DealsByProgram, FinAccount, FinOperation, FinOperationType
from megaplan_sdk.models.group import Group
from megaplan_sdk.models.knowledge import (
    KnowledgeArticle,
    KnowledgeBase,
    KnowledgeSectionWithArticles,
)
from megaplan_sdk.models.mass_actions import MassActionReport, MassActionResult
from megaplan_sdk.models.participant import Participant, parse_participant, parse_participants
from megaplan_sdk.models.payer import Country, Payer, PayerCreate, PayerPatch
from megaplan_sdk.models.program import (
    CalculatedField,
    ExtraField,
    FieldSetting,
    Program,
    ProgramTrigger,
    TriggerLog,
    TriggerLogSet,
)
from megaplan_sdk.models.project import Project, ProjectFilter
from megaplan_sdk.models.search import (
    SearchFoundField,
    SearchGroup,
    SearchGroupCounter,
    SearchResult,
)
from megaplan_sdk.models.stock import (
    Consignment,
    ConsignmentRow,
    DeficitOffer,
    Warehouse,
    WarehouseBalance,
    WarehouseType,
)
from megaplan_sdk.models.task import Task, TaskFilter
from megaplan_sdk.models.todo import Todo, TodoCategory, TodoStatus, TodoWhen
from megaplan_sdk.models.update import ContractorPatch, UpdateFieldChange, UpdatePreview

__all__ = [
    "BaseEntity",
    "Country",
    "Program",
    "SearchFoundField",
    "SearchGroup",
    "SearchGroupCounter",
    "SearchResult",
    "MassActionReport",
    "MassActionResult",
    "ProgramTrigger",
    "TriggerLog",
    "TriggerLogSet",
    "ExtraField",
    "FieldSetting",
    "CalculatedField",
    "Payer",
    "PayerCreate",
    "PayerPatch",
    "ContactInfo",
    "Address",
    "ContractorPatch",
    "UpdateFieldChange",
    "UpdatePreview",
    "Meta",
    "Pagination",
    "SortField",
    "File",
    "Task",
    "TaskFilter",
    "Project",
    "ProjectFilter",
    "PreparedDeal",
    "OfferRow",
    "Warehouse",
    "WarehouseType",
    "WarehouseBalance",
    "DeficitOffer",
    "Consignment",
    "ConsignmentRow",
    "FinOperation",
    "FinOperationType",
    "FinAccount",
    "DealsByProgram",
    "Invoice",
    "InvoiceRow",
    "Tax",
    "Discount",
    "InvoiceTemplate",
    "Offer",
    "OfferCategory",
    "FinRealAccount",
    "TemplateVariable",
    "Deal",
    "TradeFilter",
    "ProgramState",
    "BulkEntitiesResult",
    "Doc",
    "DocContent",
    "DocFolder",
    "DocVersion",
    "Group",
    "Participant",
    "parse_participant",
    "parse_participants",
    "KnowledgeBase",
    "KnowledgeArticle",
    "KnowledgeSectionWithArticles",
    "Todo",
    "TodoStatus",
    "TodoCategory",
    "TodoWhen",
]
