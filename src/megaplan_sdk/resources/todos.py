"""Todos resource for Megaplan API — read and write access to todos ("Дела")."""

from __future__ import annotations

import builtins
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

from megaplan_sdk.constants import ContentType
from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.comment import Comment
from megaplan_sdk.models.deal import Deal
from megaplan_sdk.models.employee import Employee
from megaplan_sdk.models.program import ExtraField
from megaplan_sdk.models.task import Task
from megaplan_sdk.models.todo import Todo
from megaplan_sdk.registry import filter_content_type_for
from megaplan_sdk.resources._expand import ExpandRule
from megaplan_sdk.resources._history import HistoryDataMixin
from megaplan_sdk.resources.base import BaseResource, positive_id

if TYPE_CHECKING:
    from megaplan_sdk.models.history import FieldChange, LinkEvent


class TodosResource(HistoryDataMixin, BaseResource):
    """Resource for todos ("Дела").

    Unlike tasks and deals, a todo has no ``timeUpdated`` and the API offers
    no "changed after" filter — incremental sync must go through app event
    streams instead.

    Note:
        Writes on this entity are eventually consistent on the live API: a
        write POST returns 200 with the intended state right away, but a GET
        issued immediately after can still show the previous value for a few
        seconds — worse under several rapid writes to the same todo. This is
        a server-side characteristic; the SDK does not poll to mask it.

    Note:
        Three ``doAction`` requests are investigated, not forgotten:
        ``accept_invitation``/``reject_invitation`` — route accepts the body
        but a live probe got 403 "No act_accept_invite/act_reject_invite
        rights" (the probing account can't be an invited participant on its
        own todo); needs a probe from an account that actually holds a
        pending invitation. ``delete_repeatable`` — needs a repeating todo,
        but every ``when`` shape tried on create 422s; needs the accepted
        wire format for ``when``. ``give`` — no request type exists for it in
        the API (``possibleActions`` lists ``act_give``, but there is no
        ``TodoGiveActionRequest`` in the schema).
    """

    _page_content_type = ContentType.TODO
    _history_entity_type = "todo"
    _history_id_param = "todo_id"

    if TYPE_CHECKING:
        # IdParamMeta binds these keywords at runtime.
        async def get_history(
            self,
            todo_id: int,
            limit: int | None = None,
            page_after: dict[str, Any] | None = None,
            page_before: dict[str, Any] | None = None,
            page_with: dict[str, Any] | None = None,
            raw: bool = False,
        ) -> list[Any]: ...
        async def get_history_data(
            self,
            todo_id: int,
            limit: int | None = None,
            page_after: dict[str, Any] | None = None,
            page_before: dict[str, Any] | None = None,
            page_with: dict[str, Any] | None = None,
            raw: bool = False,
        ) -> list[Any]: ...
        def iterate_field_changes(
            self,
            todo_id: int,
            field: str | None = None,
            limit: int = 100,
        ) -> AsyncIterator[FieldChange]: ...
        def iterate_history(
            self,
            todo_id: int,
            limit: int = 100,
            raw: bool = False,
        ) -> AsyncIterator[Any]: ...
        async def get_link_events(
            self,
            todo_id: int,
            since_id: int | None = None,
            since_time: str | None = None,
            limit: int = 100,
        ) -> list[LinkEvent]: ...
        async def search_history(
            self,
            todo_id: int,
            query: str,
            limit: int | None = None,
            page_after: dict[str, Any] | None = None,
            page_before: dict[str, Any] | None = None,
            page_with: dict[str, Any] | None = None,
        ) -> list[dict[str, Any]]: ...

    _filter_content_type = filter_content_type_for("todo")

    _expand_rules = {
        "responsible": ExpandRule("employee", Employee),
        "user_created": ExpandRule("employee", Employee),
    }

    # Todo has no `statement` field: the base allowlist would let
    # q_in=["statement"] through and the server would answer 200 with an
    # unfiltered list (#11-class trap).
    _Q_ALLOWED_FIELDS = ("name",)

    async def create(self, name: str, **fields: Any) -> Todo:
        """Create a todo.

        Args:
            name: Todo name.
            **fields: Any other Todo fields, in API notation (e.g.
                ``responsible``, ``category``, ``status``).

        Returns:
            The created todo.

        Note:
            ``when`` cannot be set through this method: any shape tried for
            it (``IntervalDates``/``IntervalTime``) gives a 422 on the live
            API (``'stdClass' is not assignable to 'IntervalDates|
            IntervalTime'``) — the wire format the server expects for
            scheduling on create has not been found.
        """
        payload: dict[str, Any] = {"contentType": ContentType.TODO, "name": name, **fields}
        return await self._create_entity("todo", payload, Todo)

    async def update(self, todo_id: int, todo_data: dict[str, Any]) -> Todo:
        """Update a todo.

        Args:
            todo_id: Todo identifier.
            todo_data: Updated todo fields, in API notation.

        Returns:
            Updated todo.

        Note:
            Confirmed on a live account: ``POST /todo/{id}`` *without* ``id``
            in the JSON body ignores the path id and silently creates a
            brand-new todo instead of updating this one — a 200 response
            with a different ``data.id``, easy to miss and a leak on every
            call (#1, task 12b). This method always sends the path id in the
            body — any ``id`` the caller passed in ``todo_data`` is
            overridden with the correct one, and ``todo_data`` itself is
            never mutated.
        """
        body = {**todo_data, "id": str(todo_id)}
        return await self._update_entity("todo", todo_id, body, Todo)

    async def delete(self, todo_id: int) -> None:
        """Delete a todo.

        Args:
            todo_id: Todo identifier.
        """
        await self._delete_entity("todo", todo_id)

    async def _do_action(self, todo_id: int, body: dict[str, Any]) -> Todo:
        """Send ``POST /todo/{id}/doAction`` and parse the resulting todo.

        The shared action route used by :meth:`finish`, :meth:`renew` and
        :meth:`take` (and the same convention Tasks and Projects use). Each
        caller builds its own discriminated ``Todo*ActionRequest`` body.

        Args:
            todo_id: Todo identifier.
            body: Action request body, including its ``contentType``.

        Returns:
            The todo after the action was applied.
        """
        path = self._build_path("api", "v3", "todo", str(todo_id), "doAction")
        response = await self._http.post(path, json_data=body)
        return Todo(**self._parse_single_response(response))

    async def finish(
        self,
        todo_id: int,
        status_id: int | None = None,
        result_text: str | None = None,
        result_attaches: list[dict[str, Any]] | None = None,
        notify_contractors: bool | None = None,
    ) -> Todo:
        """Finish a todo via the shared ``doAction`` route.

        Confirmed on a live account: the request returns 200 and switches
        the todo's status. ``result_text`` does **not** end up in a
        ``Todo.resultText`` field — there is none — the server instead posts
        it as a regular ``Comment`` on the todo (``"<p>{result_text}</p>"``).

        Args:
            todo_id: Todo identifier.
            status_id: Id of a ``TodoStatus`` to switch to. A ``masterType``
                of "finished", "success", "fail" or "finish_without_result"
                closes the todo — see ``GET /api/v3/todoStatus`` for the
                account's actual status list, since ids are not stable
                across accounts. Optional; omit to let the server pick the
                default finished status.
            result_text: Result note. Ends up as a ``Comment`` on the todo,
                not a field on it (see above).
            result_attaches: File references (``{contentType, id}``) to
                attach to the result.
            notify_contractors: Whether to notify contractors about the
                result.

        Returns:
            The finished todo.
        """
        body: dict[str, Any] = {"contentType": ContentType.TODO_FINISH_ACTION_REQUEST}
        if status_id is not None:
            body["status"] = {"contentType": ContentType.TODO_STATUS, "id": str(status_id)}
        if result_text is not None:
            body["resultText"] = result_text
        if result_attaches is not None:
            body["resultAttaches"] = result_attaches
        if notify_contractors is not None:
            body["notifyContractors"] = notify_contractors
        return await self._do_action(todo_id, body)

    async def renew(self, todo_id: int) -> Todo:
        """Revert a finished todo back to "scheduled" via ``doAction``.

        Confirmed on a live account: works when the todo is currently
        finished (status returns to "scheduled"). Calling it on a todo that
        is not finished 403s with "No act_renew rights for model {id}" —
        that is server-side state gating, not an SDK error.

        Args:
            todo_id: Todo identifier.

        Returns:
            The renewed todo.
        """
        body = {"contentType": ContentType.TODO_RENEW_ACTION_REQUEST}
        return await self._do_action(todo_id, body)

    async def take(self, todo_id: int) -> Todo:
        """Take a todo — assign the current user as ``responsible``.

        Confirmed on a live account: the request returns 200 and sets
        ``responsible`` to the current user.

        Args:
            todo_id: Todo identifier.

        Returns:
            The todo with ``responsible`` set to the current user.
        """
        body = {"contentType": ContentType.TODO_TAKE_ACTION_REQUEST}
        return await self._do_action(todo_id, body)

    async def list(
        self,
        limit: int | None = None,
        q: str | None = None,
        q_in: list[str] | None = None,
        filter: dict[str, Any] | None = None,
        page_after: dict[str, Any] | None = None,
        page_before: dict[str, Any] | None = None,
        page_with: dict[str, Any] | None = None,
        only_requested_fields: bool | None = None,
        expand: list[str] | None = None,
        fields: Any | None = None,
        sort_by: list[dict[str, str]] | None = None,
        *,
        fields_strict: bool = False,
    ) -> list[Todo]:
        """Get a page of todos.

        Args:
            limit: Number of items per page.
            q: Free-text query. Converted to a ``TodoFilter`` name filter
                (see Note) — never sent to the server as a raw ``q``.
            q_in: Fields to search within when ``q`` is provided (default:
                ``["name"]``).
            filter: Ad-hoc filter, passed through untouched.
            page_after: Load page starting from this entity.
            page_before: Load page strictly before this entity.
            page_with: Load page containing this entity.
            only_requested_fields: Return only requested fields.
            expand: Reference fields to load fully (e.g. ["responsible"]).
                The loaded entities replace the bare references; the type is
                unchanged.
            fields_strict: Require fields confirmed on this list route.
            fields: Additional fields to request from the API.
            sort_by: Sort fields, e.g.
                ``[{"contentType": "SortField", "fieldName": "timeCreated", "desc": True}]``.
                The key is ``fieldName``, not ``field`` — the server 422s
                with ``'array' is not assignable to 'SortField[]'`` for the
                latter (#4, confirmed on a live account); this method raises
                ``ValueError`` for that mistake instead.

        Returns:
            List of todos, with expanded references loaded in place.

        Raises:
            ValueError: If both ``q`` and ``filter`` are given, or a
                ``sort_by`` item uses ``field`` instead of ``fieldName``.
            NotImplementedError: If ``q_in`` names a field Megaplan cannot
                filter on server-side.

        Note:
            A raw ``q`` is silently ignored by the server: confirmed on a
            live account (#5, same #11-class trap as tasks/deals) — a
            filtered and an unfiltered call returned identical rows. This
            method converts ``q`` into a real ``TodoFilter`` name filter
            instead, the same way ``TasksResource.list()``/
            ``DealsResource.list()`` do.

            An ad-hoc ``filter`` is passed through untouched. The server
            silently ignores unknown filter fields (200 + unfiltered result),
            so always verify a new filter by the number of rows it returns.
        """
        if q is not None:
            if filter is not None:
                raise ValueError("Pass either `q` or `filter`, not both.")
            filter = self._q_to_filter(self._filter_content_type, q, q_in or ["name"])
            q = None

        if sort_by:
            for rule in sort_by:
                if isinstance(rule, dict) and "fieldName" not in rule:
                    raise ValueError(
                        "todos.list(sort_by=...) items need a 'fieldName' key, not "
                        f"{sorted(rule.keys())!r} (confirmed on a live account: the server "
                        "422s with \"'array' is not assignable to 'SortField[]'\" otherwise). "
                        'Example: sort_by=[{"contentType": "SortField", "fieldName": '
                        '"timeCreated", "desc": True}]'
                    )

        path = self._build_path("api", "v3", "todo")
        params = self._build_list_params(
            list_route="todo",
            fields_strict=fields_strict,
            filter=filter,
            limit=limit,
            page_after=page_after,
            page_before=page_before,
            page_with=page_with,
            fields=fields,
            sort_by=sort_by,
            only_requested_fields=only_requested_fields,
        )
        todos = await self._get_list(path, Todo, params)
        return await self._expand_references(todos, expand)

    async def iterate(
        self,
        limit: int = 100,
        **kwargs: Any,
    ) -> AsyncIterator[Todo]:
        """Iterate over all todos with automatic pagination.

        Args:
            limit: Number of items per page.
            **kwargs: Additional parameters passed to :meth:`list`.

        Yields:
            Todo objects.
        """
        todo: Todo
        async for todo in self._iterate_generic(
            ContentType.TODO,
            self.list,
            limit,
            **kwargs,
        ):
            yield todo

    async def get(self, todo_id: int, fields: builtins.list[str] | None = None) -> Todo:
        """Get a single todo by id.

        Args:
            todo_id: Todo identifier.
            fields: Extra fields to request (e.g. ``["commentsCount"]``).

        Returns:
            The todo.
        """
        return await self._get_entity("todo", todo_id, Todo, fields=fields)

    async def search(self, q: str) -> builtins.list[BaseEntity]:
        """Search todos by free text.

        Args:
            q: Search query.

        Returns:
            Bare entity references matching the query (``GET /todo/search``
            returns ``BaseEntity[]``, not full ``Todo`` objects).
        """
        path = self._build_path("api", "v3", "todo", "search")
        return await self._get_list(path, BaseEntity, {"q": q})

    async def busy_days(
        self, filter: dict[str, Any] | None = None
    ) -> builtins.list[dict[str, Any]]:
        """Get an aggregate of busy days.

        Args:
            filter: Ad-hoc ``TodoFilter``, passed through untouched.

        Returns:
            Raw payloads as returned by the server. ``GET /todo/busyDays``
            answers with ``TodosBusyDay[]``, a shape the SDK has no typed
            model for yet — parse the dicts yourself until one is added.

        Note:
            There is no date-range parameter — confirmed against RAML
            (``docs/megaplan.raml``, ``/todo/busyDays``) and on a live
            account (task 12b, #3): the endpoint's queryParameters are only
            ``filter``/``ignoreRights``/``q``/pagination/``fields``/
            ``sortBy``/``onlyRequestedFields``, no ``from``/``to``. A prior
            version of this method sent ``{"from": ..., "to": ...}`` and got
            a 422 (``There is extra field "from", which is not defined for
            content type "TodoFilterListRequest"``) on every call. A plain
            call with no ``filter`` was confirmed to return real data on the
            live stand; a working date-range ``TodoFilter`` shape was not
            found in that investigation — pass one yourself if you find it.
        """
        path = self._build_path("api", "v3", "todo", "busyDays")
        params = {"filter": filter} if filter is not None else None
        response = await self._http.get(path, params=params)
        return self._parse_list_response(response)

    async def get_comments(self, todo_id: int) -> builtins.list[Comment]:
        """Get comments for a todo.

        Args:
            todo_id: Todo identifier.

        Returns:
            List of comments.
        """
        return await self._get_entity_comments("todo", todo_id)

    async def get_linked_deals(self, todo_id: int) -> builtins.list[Deal]:
        """Get deals linked to a todo.

        Args:
            todo_id: Todo identifier.

        Returns:
            Linked deals.
        """
        return await self._get_linked_entities(todo_id, "deals", Deal)

    async def get_linked_tasks(self, todo_id: int) -> builtins.list[Task]:
        """Get tasks linked to a todo.

        Args:
            todo_id: Todo identifier.

        Returns:
            Linked tasks.

        Note:
            The subresource is named ``issues``, not ``tasks`` — a trap in
            the API surface this method hides from callers.
        """
        return await self._get_linked_entities(todo_id, "issues", Task)

    async def get_deals_extra_fields(
        self,
        todo_id: int,
        *,
        field_names: builtins.list[str] | None = None,
        q: str | None = None,
    ) -> builtins.list[ExtraField]:
        """Read deal extra fields available in the context of this todo."""
        return await self._collection(
            f"/api/v3/todo/{positive_id(todo_id)}/deals/extraFields",
            ExtraField,
            fieldNames=field_names,
            q=q,
        )
