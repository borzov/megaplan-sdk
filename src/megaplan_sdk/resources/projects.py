"""Projects resource for Megaplan API."""

from __future__ import annotations

import builtins
from collections.abc import AsyncIterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any, cast

from megaplan_sdk.cache import EntityCache
from megaplan_sdk.constants import ContentType
from megaplan_sdk.extra_fields import CLEAR
from megaplan_sdk.http_client import HTTPClient
from megaplan_sdk.models.comment import Comment
from megaplan_sdk.models.deal import Deal
from megaplan_sdk.models.employee import Employee
from megaplan_sdk.models.finance import FinOperation
from megaplan_sdk.models.program import ExtraField
from megaplan_sdk.models.project import Project, ProjectFullDetails
from megaplan_sdk.models.task import Task
from megaplan_sdk.models.todo import Todo
from megaplan_sdk.pagination import Page
from megaplan_sdk.resources._actions import ProjectAction, perform_action
from megaplan_sdk.resources._expand import ExpandRule
from megaplan_sdk.resources._extra_fields import _ExtraFieldValuesMixin
from megaplan_sdk.resources._history import HistoryDataMixin
from megaplan_sdk.resources.base import positive_id
from megaplan_sdk.resources.full_details import FullDetailsMixin, RelatedDataConfig
from megaplan_sdk.resources.search import SearchableResource
from megaplan_sdk.types import FilterType

if TYPE_CHECKING:
    from megaplan_sdk.models.history import FieldChange, LinkEvent
    from megaplan_sdk.models.milestone import Milestone
    from megaplan_sdk.models.participant import Participant


class ProjectsResource(
    HistoryDataMixin, _ExtraFieldValuesMixin, SearchableResource, FullDetailsMixin
):
    """Resource for working with projects."""

    _search_route = "project"
    _page_content_type = ContentType.PROJECT
    _history_entity_type = "project"
    _history_id_param = "project_id"

    if TYPE_CHECKING:
        # IdParamMeta binds these keywords at runtime.
        async def get_history(
            self,
            project_id: int,
            limit: int | None = None,
            page_after: dict[str, Any] | None = None,
            page_before: dict[str, Any] | None = None,
            page_with: dict[str, Any] | None = None,
            raw: bool = False,
        ) -> list[Any]: ...
        async def get_history_data(
            self,
            project_id: int,
            limit: int | None = None,
            page_after: dict[str, Any] | None = None,
            page_before: dict[str, Any] | None = None,
            page_with: dict[str, Any] | None = None,
            raw: bool = False,
        ) -> list[Any]: ...
        def iterate_field_changes(
            self,
            project_id: int,
            field: str | None = None,
            limit: int = 100,
        ) -> AsyncIterator[FieldChange]: ...
        def iterate_history(
            self,
            project_id: int,
            limit: int = 100,
            raw: bool = False,
        ) -> AsyncIterator[Any]: ...
        async def get_link_events(
            self,
            project_id: int,
            since_id: int | None = None,
            since_time: str | None = None,
            limit: int = 100,
        ) -> list[LinkEvent]: ...
        async def search_history(
            self,
            project_id: int,
            query: str,
            limit: int | None = None,
            page_after: dict[str, Any] | None = None,
            page_before: dict[str, Any] | None = None,
            page_with: dict[str, Any] | None = None,
        ) -> list[dict[str, Any]]: ...

    _expand_rules = {
        "responsible": ExpandRule("employee", Employee),
        "owner": ExpandRule("employee", Employee),
    }

    _full_details_config = [
        RelatedDataConfig("deals", "include_deals", "get_deals"),
        RelatedDataConfig("issues", "include_issues", "get_issues"),
        RelatedDataConfig("actual_issues", "include_actual_issues", "get_actual_issues"),
        RelatedDataConfig(
            "comments", "include_comments", "get_comments", limit_param="comments_limit"
        ),
        RelatedDataConfig("history", "include_history", "get_history", limit_param="history_limit"),
        RelatedDataConfig("auditors", "include_auditors", "get_auditors"),
        RelatedDataConfig("executors", "include_executors", "get_executors"),
        RelatedDataConfig("milestones", "include_milestones", "get_milestones"),
        RelatedDataConfig(
            "responsible_details",
            "include_responsible_details",
            None,
            entity_field="responsible",
            entity_type="employee",
        ),
        RelatedDataConfig(
            "owner_details",
            "include_owner_details",
            None,
            entity_field="owner",
            entity_type="employee",
        ),
    ]

    def __init__(
        self,
        http_client: HTTPClient,
        cache: EntityCache | None = None,
        default_comments_limit: int | None = None,
        default_history_limit: int | None = None,
    ) -> None:
        """Initialize projects resource.

        Args:
            http_client: HTTP client for making requests.
            cache: Optional entity cache.
            default_comments_limit: Default limit for comments in get_full_details().
            default_history_limit: Default limit for history in get_full_details().
        """
        super().__init__(
            http_client,
            cache=cache,
            default_comments_limit=default_comments_limit,
            default_history_limit=default_history_limit,
        )

    async def create(
        self, project_data: dict[str, Any], auto_fill_required: bool = True
    ) -> Project:
        """Create a new project.

        Args:
            project_data: Project data dictionary.
            auto_fill_required: Automatically fill required fields if not provided.
                Default: True. Sets isTemplate=False if not specified.

        Returns:
            Created project.

        Examples:
            >>> # Minimal project creation (auto-fills required fields)
            >>> project = await client.projects.create({"name": "New project"})
            >>>
            >>> # With explicit required fields
            >>> project = await client.projects.create({
            ...     "name": "New project",
            ...     "isTemplate": False
            ... })
        """
        # Auto-fill required fields if not provided
        if auto_fill_required:
            if "isTemplate" not in project_data:
                project_data["isTemplate"] = False

        return await self._create_entity("project", project_data, Project)

    async def create_simple(
        self,
        name: str,
        owner_id: int | None = None,
        responsible_id: int | None = None,
        description: str | None = None,
        employees_resource: Any | None = None,
    ) -> Project:
        """Create a project with minimal required parameters.

        Automatically fills required fields (isTemplate) and optionally
        determines owner/responsible from current user if not provided.

        Args:
            name: Project name (required).
            owner_id: Owner employee ID. If None and employees_resource
                is provided, uses current user.
            responsible_id: Responsible employee ID. If None and employees_resource
                is provided, uses current user.
            description: Project description.
            employees_resource: EmployeesResource instance for auto-detecting current user.
                If provided and owner_id/responsible_id are None, will use current user.

        Returns:
            Created project.

        Examples:
            >>> # Simple project with current user as owner/responsible
            >>> project = await client.projects.create_simple(
            ...     "New project",
            ...     employees_resource=client.employees
            ... )
            >>>
            >>> # Simple project with specific owner
            >>> project = await client.projects.create_simple(
            ...     "New project",
            ...     owner_id=123,
            ...     responsible_id=123
            ... )
        """
        project_data: dict[str, Any] = {
            "name": name,
            "isTemplate": False,
        }

        if description:
            project_data["description"] = description

        # Auto-determine owner/responsible from current user if not provided
        if employees_resource and (owner_id is None or responsible_id is None):
            try:
                current_user = await employees_resource.get_current()
                if owner_id is None:
                    owner_id = current_user.id
                if responsible_id is None:
                    responsible_id = current_user.id
            except Exception:
                # If we can't get current user, skip owner/responsible
                # API will return error if required
                pass

        if owner_id:
            project_data["owner"] = {"contentType": ContentType.EMPLOYEE, "id": owner_id}
        if responsible_id:
            project_data["responsible"] = {
                "contentType": ContentType.EMPLOYEE,
                "id": responsible_id,
            }

        return await self.create(project_data, auto_fill_required=False)

    async def list(
        self,
        filter: FilterType | None = None,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        page: Page | None = None,
        fields: Any | None = None,
        sort_by: list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
        expand: list[str] | None = None,
        *,
        fields_strict: bool = False,
    ) -> list[Project]:
        """Get list of projects.

        Args:
            filter: Project filter (``ProjectFilterBuilder`` result or filter config dict).
                Use ``ProjectFilterBuilder`` for fluent filter construction:

                .. code-block:: python

                    from megaplan_sdk import ProjectFilterBuilder

                    f = ProjectFilterBuilder().field_date("timeCreated").greater_than("2025-01-01").build()
                    projects = await client.projects.list(filter=f)

            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            page: Page position (replaces page_after/page_before/page_with).
            fields_strict: Require fields confirmed on this list route.
            fields: Additional fields to include.

                **Linked entities** (owner/responsible/manager/contractor):
                the server embeds a repeated entity fully only at its first
                occurrence per response (#36); the SDK fills the repeats from
                it, so every reference on the page carries its ``name``
                (#BUG-4). Use ``expand=`` to load the entities in full.
            sort_by: Sort fields. Defaults to the native project list order.
            only_requested_fields: Return only requested fields.
            expand: List of fields to expand (e.g., ["responsible", "owner"]).
                Supported values: "responsible", "owner".
                The loaded entities replace the bare references on the
                returned Project objects — the type never changes (#BUG-2).

        Returns:
            List of Project objects, with expanded references loaded in place.

        Examples:
            >>> # Get projects without expansion
            >>> projects = await client.projects.list(limit=10)
            >>>
            >>> # Get projects with filter
            >>> from megaplan_sdk import ProjectFilterBuilder
            >>> f = ProjectFilterBuilder().field("name").contains("SDK").build()
            >>> projects = await client.projects.list(filter=f)
            >>>
            >>> # Get projects with responsible and owner loaded in place
            >>> projects = await client.projects.list(
            ...     limit=10, expand=["responsible", "owner"]
            ... )
            >>> for project in projects:
            ...     if project.responsible:
            ...         print(project.responsible.display_name())
        """
        path = self._build_path("api", "v3", "project")

        # Use base method to build params (DRY)
        params = self._build_list_params(
            list_route="project",
            fields_strict=fields_strict,
            filter=filter,
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
            page=page,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
        )

        projects = await self._get_list(path, Project, params)
        return await self._expand_references(projects, expand)

    async def get(self, project_id: int, fields: builtins.list[str] | None = None) -> Project:
        """Get project by ID.

        Args:
            project_id: Project identifier.
            fields: Extra fields to request (e.g. ``["commentsCount"]``).

        Returns:
            Project details.
        """
        return await self._get_entity("project", project_id, Project, fields=fields)

    async def do_action(
        self,
        project_id: int,
        action: ProjectAction,
        *,
        text: str | None = None,
        check_todos: bool | None = None,
    ) -> Project:
        """Run an API action and return the updated project.

        Args:
            project_id: Positive project identifier.
            action: API action code allowed for this resource.
            text: Optional message for the action.
            check_todos: Ask the server to check unfinished todos.
        """
        data = await perform_action(
            self._http, self._cache, "Project", project_id, action, text, check_todos
        )
        return Project.model_validate(data)

    async def finish(self, project_id: int, *, text: str | None = None) -> Project:
        """Apply act_done and return the updated project."""
        return await self.do_action(project_id, "act_done", text=text)

    async def pause(self, project_id: int, *, text: str | None = None) -> Project:
        """Apply act_pause and return the updated project."""
        return await self.do_action(project_id, "act_pause", text=text)

    async def resume(self, project_id: int, *, text: str | None = None) -> Project:
        """Apply act_resume and return the updated project."""
        return await self.do_action(project_id, "act_resume", text=text)

    async def cancel(self, project_id: int, *, text: str | None = None) -> Project:
        """Apply act_cancel and return the updated project."""
        return await self.do_action(project_id, "act_cancel", text=text)

    async def renew(self, project_id: int, *, text: str | None = None) -> Project:
        """Apply act_renew and return the updated project."""
        return await self.do_action(project_id, "act_renew", text=text)

    async def accept_work(self, project_id: int, *, text: str | None = None) -> Project:
        """Apply act_accept_work and return the updated project."""
        return await self.do_action(project_id, "act_accept_work", text=text)

    async def reject_work(self, project_id: int, *, text: str | None = None) -> Project:
        """Apply act_reject_work and return the updated project."""
        return await self.do_action(project_id, "act_reject_work", text=text)

    async def update(self, project_id: int, project_data: dict[str, Any]) -> Project:
        """Update project.

        Args:
            project_id: Project identifier.
            project_data: Updated project data.

        Returns:
            Updated project.
        """
        return await self._update_entity("project", project_id, project_data, Project)

    async def delete(self, project_id: int) -> None:
        """Delete project.

        Args:
            project_id: Project identifier.
        """
        await self._delete_entity("project", project_id)

    async def get_deals(
        self,
        project_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        fields: Any | None = None,
        sort_by: builtins.list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
    ) -> builtins.list[Deal]:
        """Get deals associated with project.

        Args:
            project_id: Project identifier.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            fields: Additional fields to include.
            sort_by: Sort fields.
            only_requested_fields: Return only requested fields.

        Returns:
            List of deals.
        """
        path = self._build_path("api", "v3", "project", str(project_id), "deals")

        # Use base method to build params (DRY)
        params = self._build_list_params(
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
        )

        return await self._get_list(path, Deal, params)

    async def get_issues(
        self,
        project_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        fields: Any | None = None,
        sort_by: builtins.list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
    ) -> builtins.list[Task]:
        """Get tasks (issues) associated with project.

        Args:
            project_id: Project identifier.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            fields: Additional fields to include.
            sort_by: Sort fields.
            only_requested_fields: Return only requested fields.

        Returns:
            List of tasks.
        """
        path = self._build_path("api", "v3", "project", str(project_id), "issues")

        # Use base method to build params (DRY)
        params = self._build_list_params(
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
        )

        return await self._get_list(path, Task, params)

    async def get_actual_issues(
        self,
        project_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        fields: Any | None = None,
        sort_by: builtins.list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
    ) -> builtins.list[Task]:
        """Get actual tasks (issues) associated with project.

        Args:
            project_id: Project identifier.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            fields: Additional fields to include.
            sort_by: Sort fields.
            only_requested_fields: Return only requested fields.

        Returns:
            List of actual tasks.
        """
        path = self._build_path("api", "v3", "project", str(project_id), "actualIssues")

        # Use base method to build params (DRY)
        params = self._build_list_params(
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
        )

        return await self._get_list(path, Task, params)

    async def iterate(
        self,
        limit: int = 100,
        **kwargs: Any,
    ) -> AsyncIterator[Project]:
        """Iterate over all projects with automatic pagination.

        Args:
            limit: Number of items per page.
            **kwargs: Additional parameters to pass to list().

        Yields:
            Project objects.
        """
        project: Project
        async for project in self._iterate_generic(
            ContentType.PROJECT,
            self.list,
            limit,
            **kwargs,
        ):
            yield project

    async def get_comments(
        self,
        project_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
    ) -> builtins.list[Comment]:
        """Get comments for a project. See ``HistoryMixin._comments_of_entity``."""
        return await self._comments_of_entity(project_id, limit, page_after, page_before, page_with)

    async def get_todos(
        self,
        project_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
    ) -> builtins.list[Todo]:
        """Get todos attached to this project. See ``EntityTodosMixin._todos_of_entity``."""
        return await self._todos_of_entity(project_id, limit, page_after)

    async def get_auditors(
        self,
        project_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
    ) -> builtins.list[Any]:
        """Get auditors for a project.

        Args:
            project_id: Project identifier.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.

        Returns:
            List of auditors (Employees).

        Examples:
            >>> auditors = await client.projects.get_auditors(project_id=123)
        """
        return await self._get_entity_related_list(
            "project", project_id, "auditors", limit, page_after, page_before, page_with
        )

    async def add_auditor(
        self,
        project_id: int,
        auditor_id: int,
        auditor_content_type: str = ContentType.EMPLOYEE,
    ) -> Any:
        """Add auditor to the project.

        Args:
            project_id: Project identifier.
            auditor_id: Auditor ID (usually Employee ID).
            auditor_content_type: Content type (usually "Employee").

        Returns:
            Added auditor.

        Examples:
            >>> auditor = await client.projects.add_auditor(
            ...     project_id=123,
            ...     auditor_id=456
            ... )
        """
        return await self._add_entity_related(
            "project", project_id, "auditors", auditor_id, auditor_content_type
        )

    async def remove_auditor(
        self,
        project_id: int,
        auditor_id: int,
        auditor_content_type: str = ContentType.EMPLOYEE,
    ) -> None:
        """Remove auditor from the project.

        Args:
            project_id: Project identifier.
            auditor_id: Auditor ID.
            auditor_content_type: Content type (usually "Employee").

        Examples:
            >>> await client.projects.remove_auditor(project_id=123, auditor_id=456)
        """
        await self._remove_entity_related(
            "project", project_id, "auditors", auditor_id, auditor_content_type
        )

    async def get_executors(
        self,
        project_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
    ) -> builtins.list[Any]:
        """Get executors (co-performers) for a project.

        Args:
            project_id: Project identifier.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.

        Returns:
            List of executors (Employees).

        Examples:
            >>> executors = await client.projects.get_executors(project_id=123)
        """
        return await self._get_entity_related_list(
            "project", project_id, "executors", limit, page_after, page_before, page_with
        )

    async def add_executor(
        self,
        project_id: int,
        executor_id: int,
        executor_content_type: str = ContentType.EMPLOYEE,
    ) -> Any:
        """Add executor (co-performer) to the project.

        Args:
            project_id: Project identifier.
            executor_id: Executor ID (usually Employee ID).
            executor_content_type: Content type (usually "Employee").

        Returns:
            Added executor.

        Examples:
            >>> executor = await client.projects.add_executor(
            ...     project_id=123,
            ...     executor_id=456
            ... )
        """
        return await self._add_entity_related(
            "project", project_id, "executors", executor_id, executor_content_type
        )

    async def remove_executor(
        self,
        project_id: int,
        executor_id: int,
        executor_content_type: str = ContentType.EMPLOYEE,
    ) -> None:
        """Remove executor from the project.

        Args:
            project_id: Project identifier.
            executor_id: Executor ID.
            executor_content_type: Content type (usually "Employee").

        Examples:
            >>> await client.projects.remove_executor(project_id=123, executor_id=456)
        """
        await self._remove_entity_related(
            "project", project_id, "executors", executor_id, executor_content_type
        )

    async def get_milestones(
        self,
        project_id: int,
    ) -> builtins.list[Milestone]:
        """Get milestones for a project.

        Note: Direct endpoint /project/{id}/milestones returns 500 error.
        This method uses /project/{id} with fields parameter to get milestones.

        Args:
            project_id: Project identifier.

        Returns:
            List of Milestone objects.

        Examples:
            >>> milestones = await client.projects.get_milestones(project_id=123)
            >>> for milestone in milestones:
            ...     print(f"{milestone.name}: {milestone.date}")
        """
        return await self._get_milestones_generic("project", project_id)

    async def add_milestone(
        self,
        project_id: int,
        milestone_data: Milestone | dict[str, Any],
    ) -> Milestone:
        """Add milestone to the project.

        Args:
            project_id: Project identifier.
            milestone_data: Milestone data as Milestone object or dict.
                Required fields: description, type, date.
                Type must be one of: "report", "reminder", "note".
                Date can be ISO 8601 string, DateTime object, or dict.

        Returns:
            Created Milestone object.

        Examples:
            >>> # Using dict
            >>> milestone = await client.projects.add_milestone(
            ...     project_id=123,
            ...     milestone_data={
            ...         "name": "Phase 1",
            ...         "description": "First phase milestone",
            ...         "type": "report",
            ...         "date": "2026-03-15T10:00:00Z"
            ...     }
            ... )
            >>>
            >>> # Using Milestone model
            >>> from megaplan_sdk.models.milestone import Milestone
            >>> milestone = await client.projects.add_milestone(
            ...     project_id=123,
            ...     milestone_data=Milestone(
            ...         name="Phase 1",
            ...         description="First phase milestone",
            ...         type="report",
            ...         date="2026-03-15T10:00:00Z"
            ...     )
            ... )
        """
        return await self._add_milestone_generic("project", project_id, milestone_data)

    async def get_full_details(
        self,
        project_id: int,
        include_deals: bool = False,
        include_issues: bool = False,
        include_actual_issues: bool = False,
        include_comments: bool = False,
        include_history: bool = False,
        include_auditors: bool = False,
        include_executors: bool = False,
        include_milestones: bool = False,
        include_responsible_details: bool = False,
        include_owner_details: bool = False,
        resolve_participants: bool = True,
        comments_limit: int | None = None,
        history_limit: int | None = None,
    ) -> ProjectFullDetails:
        """Get full project details with related entities.

        This method fetches the project and optionally loads related data in parallel
        for better performance.

        Args:
            project_id: Project identifier.
            include_deals: Load associated deals.
            include_issues: Load tasks/issues.
            include_actual_issues: Load actual tasks/issues.
            include_comments: Load project comments.
            include_history: Load change history.
            include_auditors: Load auditors list.
            include_executors: Load executors/co-performers list.
            include_milestones: Load milestones list.
            include_responsible_details: Load full responsible (Employee) details.
            include_owner_details: Load full owner (Employee) details.
            resolve_participants: Resolve ``auditors`` and ``executors`` to
                full Employee objects via one cached batch (#35). On by
                default — participant lists are small (3-8 entries) and the
                related-list endpoint returns bare references otherwise.
                Pass False to keep the raw references.
            comments_limit: Limit for comments (if included).
                None = use global default (from MegaplanClient) or API default.
                Explicit value overrides global default.
                Example: comments_limit=50 returns max 50 comments.
                Requires the matching include_* flag to be True; passing a
                limit without it raises ValueError.
                Note: the API caps a single comments page (~100); requesting
                more returns at most one server page. Use client.comments.iterate
                for full pagination.
            history_limit: Limit for history (if included).
                None = use global default (from MegaplanClient) or API default.
                Explicit value overrides global default.
                Example: history_limit=100 returns max 100 history entries.
                Requires the matching include_* flag to be True; passing a
                limit without it raises ValueError.

        Returns:
            ProjectFullDetails object with all requested data.

        Note:
            The card is requested with ``fields=["commentsCount"]`` so
            ``details.comments_count`` is populated regardless of
            ``comments_limit`` (#34). ``len(details.comments) <
            details.comments_count`` reliably signals truncation.

        Examples:
            >>> # Get project with deals and tasks
            >>> details = await client.projects.get_full_details(
            ...     project_id=123,
            ...     include_deals=True,
            ...     include_issues=True,
            ...     include_responsible_details=True
            ... )
            >>> print(details.project.name)
            >>> print(len(details.deals))
        """
        details = cast(
            ProjectFullDetails,
            await self._get_full_details_generic(
                entity_id=project_id,
                entity_getter="get",
                full_details_class=ProjectFullDetails,
                config=self._full_details_config,
                main_entity_field="project",
                entity_getter_kwargs={"fields": ["commentsCount"]},
                include_deals=include_deals,
                include_issues=include_issues,
                include_actual_issues=include_actual_issues,
                include_comments=include_comments,
                include_history=include_history,
                include_auditors=include_auditors,
                include_executors=include_executors,
                include_milestones=include_milestones,
                include_responsible_details=include_responsible_details,
                include_owner_details=include_owner_details,
                comments_limit=comments_limit,
                history_limit=history_limit,
            ),
        )
        return await self._finalize_full_details(details, resolve_participants=resolve_participants)

    async def get_available_parents(
        self,
        is_template: bool | None = None,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        fields: Any | None = None,
        sort_by: builtins.list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
    ) -> builtins.list[Project]:
        """Get available parent projects for a new project.

        Returns list of projects that can be set as parent
        for a new project being created.

        Args:
            is_template: Filter by template status.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            fields: Additional fields to include.
            sort_by: Sort fields.
            only_requested_fields: Return only requested fields.

        Returns:
            List of Project instances that can be parents.

        Examples:
            >>> # Get all available parent projects
            >>> parents = await client.projects.get_available_parents(limit=10)
            >>> for parent in parents:
            ...     print(f"Project: {parent.name}")
            >>>
            >>> # Get only non-template parents
            >>> parents = await client.projects.get_available_parents(is_template=False)
        """
        path = self._build_path("api", "v3", "project", "availableParents")

        params = self._build_list_params(
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
            isTemplate=is_template,
        )

        return await self._get_list(path, Project, params if params else None)

    async def get_available_parents_for(
        self,
        project_id: int,
        is_template: bool | None = None,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        fields: Any | None = None,
        sort_by: builtins.list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
    ) -> builtins.list[Project]:
        """Get available parent projects for an existing project.

        Returns list of projects that can be set as parent
        for the specified project.

        Args:
            project_id: Project identifier.
            is_template: Filter by template status.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            fields: Additional fields to include.
            sort_by: Sort fields.
            only_requested_fields: Return only requested fields.

        Returns:
            List of Project instances that can be parents.

        Examples:
            >>> # Get available parents for project #123
            >>> parents = await client.projects.get_available_parents_for(123)
            >>> for parent in parents:
            ...     print(f"Project: {parent.name}")
        """
        path = self._build_path("api", "v3", "project", str(project_id), "availableParents")

        params = self._build_list_params(
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
            isTemplate=is_template,
        )

        return await self._get_list(path, Project, params if params else None)

    async def get_all_participants(
        self,
        project_id: int,
        limit: int | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        fields: Any | None = None,
        sort_by: builtins.list[dict[str, str]] | None = None,
        only_requested_fields: bool | None = None,
    ) -> builtins.list[Participant]:
        """Get all participants of a project.

        Returns complete list of participants including responsible, executors,
        auditors, and owner in a single request.

        Args:
            project_id: Project identifier.
            limit: Number of items per page.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            fields: Additional fields to include.
            sort_by: Sort fields.
            only_requested_fields: Return only requested fields.

        Returns:
            List of participants (Employee, ContractorHuman, or Group).

        Examples:
            >>> participants = await client.projects.get_all_participants(project_id=123)
            >>> for p in participants:
            ...     if hasattr(p, 'display_name'):
            ...         print(p.display_name())
        """
        from megaplan_sdk.models.participant import parse_participants

        path = self._build_path("api", "v3", "project", str(project_id), "allParticipants")

        params = self._build_list_params(
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
        )

        response = await self._http.get(path, params=params if params else None)
        data = self._parse_list_response(response)

        return parse_participants(data)

    async def extra_fields(self) -> builtins.list[ExtraField]:
        """Read project field definitions without interpreting IDs as write keys."""
        return await self._collection(
            self._build_path("api", "v3", "project", "extraFields"), ExtraField
        )

    async def get_extra_fields(
        self,
        project_id: int,
        *,
        include_system: bool = False,
        typed: bool = True,
    ) -> dict[str, Any]:
        """Read custom field values from a project card."""
        schema = await self._load_cached_extra_fields("project", self.extra_fields)
        return await self._get_entity_extra_fields(
            "project", project_id, Project, schema, include_system=include_system, typed=typed
        )

    async def set_extra_fields(
        self,
        project_id: int,
        values: Mapping[str, Any],
        *,
        validate: bool = True,
        allow_system: bool = False,
        by_hr_name: bool = False,
    ) -> Project:
        """Validate and update custom field values on a project."""
        schema = (
            await self._load_cached_extra_fields("project", self.extra_fields) if validate else None
        )
        return await self._set_entity_extra_fields(
            "project",
            project_id,
            Project,
            values,
            schema,
            validate=validate,
            allow_system=allow_system,
            by_hr_name=by_hr_name,
        )

    async def clear_extra_fields(
        self,
        project_id: int,
        field_names: Sequence[str],
        *,
        by_hr_name: bool = False,
    ) -> Project:
        """Clear one or more custom fields on a project."""
        return await self.set_extra_fields(
            project_id,
            dict.fromkeys(field_names, CLEAR),
            by_hr_name=by_hr_name,
        )

    async def get_deals_extra_fields(
        self,
        project_id: int,
        *,
        field_names: builtins.list[str] | None = None,
        q: str | None = None,
    ) -> builtins.list[ExtraField]:
        """Read deal extra fields available in the context of this project."""
        return await self._collection(
            f"/api/v3/project/{positive_id(project_id)}/deals/extraFields",
            ExtraField,
            fieldNames=field_names,
            q=q,
        )

    async def get_fin_operations(self, project_id: int) -> builtins.list[FinOperation]:
        """Get all financial operations linked to the project."""
        return await self._collection(
            f"/api/v3/project/{positive_id(project_id)}/finOperations", FinOperation
        )
