"""Resources for Megaplan SDK."""

from megaplan_sdk.resources.auth import AuthResource
from megaplan_sdk.resources.base import BaseResource
from megaplan_sdk.resources.comments import CommentsResource
from megaplan_sdk.resources.contractors import ContractorsResource
from megaplan_sdk.resources.deals import DealsResource
from megaplan_sdk.resources.departments import DepartmentsResource
from megaplan_sdk.resources.docs import DocsResource
from megaplan_sdk.resources.employees import EmployeesResource
from megaplan_sdk.resources.extra_fields import ExtraFieldsResource
from megaplan_sdk.resources.filters import FiltersResource
from megaplan_sdk.resources.finance import FinAccountsResource, FinOperationsResource
from megaplan_sdk.resources.history import HistoryResource
from megaplan_sdk.resources.invoices import InvoicesResource
from megaplan_sdk.resources.mass_actions import MassActionsResource
from megaplan_sdk.resources.offers import OffersResource
from megaplan_sdk.resources.payers import PayersResource
from megaplan_sdk.resources.programs import ProgramsResource
from megaplan_sdk.resources.projects import ProjectsResource
from megaplan_sdk.resources.search import SearchResource
from megaplan_sdk.resources.stock import ConsignmentsResource, WarehousesResource
from megaplan_sdk.resources.tasks import TasksResource

__all__ = [
    "BaseResource",
    "AuthResource",
    "TasksResource",
    "ProjectsResource",
    "DealsResource",
    "CommentsResource",
    "ContractorsResource",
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
    "EmployeesResource",
    "DepartmentsResource",
    "DocsResource",
    "FiltersResource",
    "HistoryResource",
]
