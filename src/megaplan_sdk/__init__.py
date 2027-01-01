"""Megaplan Python SDK - Professional SDK for Megaplan API v3."""

from megaplan_sdk._notification_links import NotificationEntityRef
from megaplan_sdk.client import MegaplanClient
from megaplan_sdk.constants import DEFAULT_SORT_RECENT, DEFAULT_TASK_LIST_FIELDS
from megaplan_sdk.exceptions import (
    AuthenticationError,
    AuthorizationError,
    MegaplanError,
    NotFoundError,
    RateLimitError,
    ServerError,
    UpdateAuditError,
    UpdateConflictError,
    ValidationError,
)
from megaplan_sdk.extra_fields import CLEAR, ExtraFieldSchema
from megaplan_sdk.filter_builder import (
    FilterBuilder,
    ProjectFilterBuilder,
    TaskFilterBuilder,
    TradeFilterBuilder,
)
from megaplan_sdk.helpers import (
    make_contractor_entity,
    make_deal_entity,
    make_employee_entity,
    make_entity,
    make_project_entity,
    make_task_entity,
    normalize_state_name,
)
from megaplan_sdk.logging_config import setup_logging
from megaplan_sdk.models.auth import AuthTokenResponse
from megaplan_sdk.models.bulk import ApiCall, BulkCallResult, BulkEntitiesResult
from megaplan_sdk.models.comment import Comment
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
from megaplan_sdk.models.common import DateInterval, DateOnly, DateTime, Money
from megaplan_sdk.models.contact import Address, ContactInfo
from megaplan_sdk.models.contractor import Contractor, ContractorCompany, ContractorHuman
from megaplan_sdk.models.deal import Deal, DealFullDetails, OfferRow, PreparedDeal, ProgramState
from megaplan_sdk.models.department import Department
from megaplan_sdk.models.doc import Doc, DocContent, DocFolder, DocVersion
from megaplan_sdk.models.employee import Employee
from megaplan_sdk.models.filter import (
    BaseFilter,
    EmployeeFilter,
    FilterExport,
    ProjectFilter,
    TaskFilter,
    TradeFilter,
    UserSetting,
)
from megaplan_sdk.models.finance import DealsByProgram, FinAccount, FinOperation, FinOperationType
from megaplan_sdk.models.group import Group
from megaplan_sdk.models.history import (
    BasedOnHistory,
    Changeset,
    FieldChange,
    LinkEvent,
)
from megaplan_sdk.models.knowledge import (
    KnowledgeArticle,
    KnowledgeBase,
    KnowledgeSectionWithArticles,
)
from megaplan_sdk.models.mass_actions import MassActionReport, MassActionResult
from megaplan_sdk.models.milestone import Milestone
from megaplan_sdk.models.notification import (
    Notification,
    NotificationCounter,
    NotificationType,
)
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
from megaplan_sdk.models.project import Project, ProjectFullDetails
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
from megaplan_sdk.models.task import Task, TaskFullDetails
from megaplan_sdk.models.todo import Todo, TodoCategory, TodoStatus, TodoWhen
from megaplan_sdk.models.update import ContractorPatch, UpdateFieldChange, UpdatePreview
from megaplan_sdk.pagination import Page
from megaplan_sdk.resources.docs import DocsResource
from megaplan_sdk.resources.extra_fields import ExtraFieldsResource
from megaplan_sdk.resources.filters import FiltersResource
from megaplan_sdk.resources.finance import FinAccountsResource, FinOperationsResource
from megaplan_sdk.resources.history import HistoryResource
from megaplan_sdk.resources.invoices import InvoicesResource
from megaplan_sdk.resources.mass_actions import MassActionsResource
from megaplan_sdk.resources.offers import OffersResource
from megaplan_sdk.resources.payers import PayersResource
from megaplan_sdk.resources.programs import ProgramsResource
from megaplan_sdk.resources.search import SearchResource
from megaplan_sdk.resources.stock import ConsignmentsResource, WarehousesResource
from megaplan_sdk.resources.todos import TodosResource
from megaplan_sdk.sync.todos import TodoChanges, TodoSync, TodoSyncState
from megaplan_sdk.task_query import TaskQuery

__all__ = [
    # Client
    "MegaplanClient",
    # Exceptions
    "MegaplanError",
    "AuthenticationError",
    "AuthorizationError",
    "NotFoundError",
    "ValidationError",
    "RateLimitError",
    "ServerError",
    "UpdateConflictError",
    "UpdateAuditError",
    # Models
    "AuthTokenResponse",
    "Task",
    "TaskFullDetails",
    "Project",
    "ProjectFullDetails",
    "ProgramState",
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
    "DealFullDetails",
    "Comment",
    "Money",
    "Contractor",
    "ContractorCompany",
    "ContractorHuman",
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
    "ExtraFieldSchema",
    "CLEAR",
    "Payer",
    "PayerCreate",
    "PayerPatch",
    "WarehousesResource",
    "ConsignmentsResource",
    "FinOperationsResource",
    "FinAccountsResource",
    "OffersResource",
    "InvoicesResource",
    "ProgramsResource",
    "SearchResource",
    "MassActionsResource",
    "ExtraFieldsResource",
    "PayersResource",
    "ContactInfo",
    "Address",
    "ContractorPatch",
    "UpdateFieldChange",
    "UpdatePreview",
    "Employee",
    "Department",
    "BulkEntitiesResult",
    "Doc",
    "DocContent",
    "DocFolder",
    "DocVersion",
    "Group",
    "Milestone",
    "KnowledgeBase",
    "KnowledgeArticle",
    "KnowledgeSectionWithArticles",
    "ApiCall",
    "BulkCallResult",
    "Changeset",
    "FieldChange",
    "BasedOnHistory",
    "LinkEvent",
    "Notification",
    "NotificationCounter",
    "NotificationEntityRef",
    "NotificationType",
    "Todo",
    "TodoStatus",
    "TodoCategory",
    "TodoWhen",
    "TodosResource",
    "TodoSync",
    "TodoSyncState",
    "TodoChanges",
    "Participant",
    "parse_participant",
    "parse_participants",
    "DateInterval",
    "DateOnly",
    "DateTime",
    # Pagination
    "Page",
    # Task queries
    "TaskQuery",
    # Filters
    "DocsResource",
    "FiltersResource",
    "HistoryResource",
    "BaseFilter",
    "TaskFilter",
    "TradeFilter",
    "EmployeeFilter",
    "ProjectFilter",
    "FilterExport",
    "UserSetting",
    # Utils
    "setup_logging",
    # Helpers
    "make_entity",
    "make_employee_entity",
    "make_project_entity",
    "make_task_entity",
    "make_deal_entity",
    "make_contractor_entity",
    "normalize_state_name",
    # Filter Builder
    "FilterBuilder",
    "TaskFilterBuilder",
    "TradeFilterBuilder",
    "ProjectFilterBuilder",
    # Constants
    "DEFAULT_SORT_RECENT",
    "DEFAULT_TASK_LIST_FIELDS",
]

__version__ = "8.9.0"
