"""FullDetailsMixin for unified get_full_details implementation."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol, TypeVar

if TYPE_CHECKING:
    from pydantic import BaseModel

T = TypeVar("T")
Details = TypeVar("Details", bound="BaseModel")


class _DetailsHost(Protocol):
    _default_comments_limit: int | None
    _default_history_limit: int | None

    async def _get_entity_cached(
        self, entity_type: str, entity_id: int, model_class: type[T], use_cache: bool = True
    ) -> T: ...
    async def _fetch_details_parallel(self, fetch_map: dict[str, Any]) -> dict[str, Any]: ...
    async def _resolve_comment_owners(self, comments: list[Any]) -> None: ...
    async def _resolve_employee_entities(self, items: list[Any]) -> list[Any]: ...


@dataclass
class RelatedDataConfig:
    """Configuration for related data loading in get_full_details.

    Attributes:
        field_name: Name of the field in FullDetails model (e.g., "sub_tasks").
        include_flag: Name of the include_* parameter (e.g., "include_sub_tasks").
        fetch_method: Name of the method to call for loading (e.g., "get_sub_tasks").
            If None, entity_field and entity_type must be provided for entity loading.
        entity_field: Name of the field in main entity to check (e.g., "responsible").
            Used when fetch_method is None.
        entity_type: Entity type for _get_entity_cached (e.g., "employee", "contractor").
            Used when fetch_method is None.
        limit_param: Name of the limit parameter in kwargs (e.g., "comments_limit").
        fetch_args: Additional arguments to pass to fetch_method.
        custom_fetcher: Custom async method to fetch data.
            Bound method that takes (entity_id, **kwargs) and returns coroutine.
    """

    field_name: str
    include_flag: str
    fetch_method: str | None = None
    entity_field: str | None = None
    entity_type: str | None = None
    limit_param: str | None = None
    fetch_args: dict[str, Any] | None = None
    custom_fetcher: Callable[..., Awaitable[Any]] | None = None


class FullDetailsMixin:
    """Mixin for implementing get_full_details with configurable related data loading."""

    async def _get_full_details_generic(
        self: _DetailsHost,
        entity_id: int,
        entity_getter: str,
        full_details_class: type[BaseModel],
        config: list[RelatedDataConfig],
        main_entity_field: str,
        entity_getter_kwargs: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> BaseModel:
        """Generic implementation of get_full_details.

        Args:
            entity_id: Identifier of the main entity.
            entity_getter: Name of the method to get main entity (e.g., "get").
            full_details_class: FullDetails model class to instantiate.
            config: List of RelatedDataConfig for supported related data.
            main_entity_field: Name of the field in FullDetails for main entity
                (e.g., "task", "project", "deal").
            entity_getter_kwargs: Extra kwargs for the main-entity getter
                (e.g. {"fields": ["commentsCount"]}).
            **kwargs: Parameters from get_full_details call.

        Returns:
            Instance of full_details_class with all requested data.
        """
        # Guard: a *_limit without its include_* flag silently does nothing (#2).
        # Reject it with a clear error instead of returning empty/stub data.
        # This guard runs BEFORE the global-defaults block so that a client-level
        # default (injected below) never triggers a false-positive error here.
        for item_config in config:
            limit_param = item_config.limit_param
            if limit_param is None:
                continue
            if kwargs.get(limit_param) is not None and not kwargs.get(item_config.include_flag):
                raise ValueError(
                    f"'{limit_param}' was provided but '{item_config.include_flag}' is False. "
                    f"Pass '{item_config.include_flag}=True' to load this data, "
                    f"or omit '{limit_param}'."
                )

        # Get main entity
        getter = getattr(self, entity_getter)
        main_entity = await getter(entity_id, **(entity_getter_kwargs or {}))

        # Apply global defaults for limit parameters if not explicitly provided
        # Note: parameters are always in kwargs (even if None), so check value instead of presence
        if hasattr(self, "_default_comments_limit") and kwargs.get("comments_limit") is None:
            if self._default_comments_limit is not None:
                kwargs["comments_limit"] = self._default_comments_limit

        if hasattr(self, "_default_history_limit") and kwargs.get("history_limit") is None:
            if self._default_history_limit is not None:
                kwargs["history_limit"] = self._default_history_limit

        # Prepare parallel tasks
        tasks: dict[str, Any] = {}

        for item_config in config:
            include_value = kwargs.get(item_config.include_flag, False)
            if not include_value:
                continue

            # Handle custom fetcher
            if item_config.custom_fetcher:
                # custom_fetcher is a bound method, call it with entity_id and kwargs
                tasks[item_config.field_name] = item_config.custom_fetcher(entity_id, **kwargs)
                continue

            # Handle entity loading (responsible, owner, contractor)
            if item_config.fetch_method is None:
                if item_config.entity_field and item_config.entity_type:
                    entity_ref = getattr(main_entity, item_config.entity_field, None)
                    if entity_ref and hasattr(entity_ref, "id"):
                        # Import model class based on entity_type
                        model_class: type[BaseModel]
                        if item_config.entity_type == "employee":
                            from megaplan_sdk.models.employee import Employee

                            model_class = Employee
                        elif item_config.entity_type == "contractor":
                            from megaplan_sdk.models.contractor import Contractor

                            model_class = Contractor
                        else:
                            continue

                        tasks[item_config.field_name] = self._get_entity_cached(
                            item_config.entity_type, entity_ref.id, model_class
                        )
                continue

            # Handle method-based loading (lists, etc.)
            fetch_method = getattr(self, item_config.fetch_method)
            fetch_kwargs: dict[str, Any] = {}

            # Add entity_id as first positional argument
            # Methods like get_sub_tasks(task_id, ...) or get_comments(deal_id, ...)
            if item_config.limit_param and item_config.limit_param in kwargs:
                fetch_kwargs["limit"] = kwargs[item_config.limit_param]

            if item_config.fetch_args:
                fetch_kwargs.update(item_config.fetch_args)

            # Call method with entity_id and kwargs
            tasks[item_config.field_name] = fetch_method(entity_id, **fetch_kwargs)

        # Execute all tasks in parallel
        task_results = await self._fetch_details_parallel(tasks)

        # Build FullDetails object
        details_kwargs: dict[str, Any] = {main_entity_field: main_entity}
        for item_config in config:
            details_kwargs[item_config.field_name] = task_results.get(item_config.field_name)

        return full_details_class(**details_kwargs)

    async def _finalize_full_details(
        self: _DetailsHost,
        details: Details,
        *,
        resolve_participants: bool,
        expand_comment_owners: bool = False,
    ) -> Details:
        """Apply the shared post-processing tail of get_full_details.

        Comment authors are resolved before participants, matching the order
        the three resources used to apply by hand.

        ``auditors`` and ``executors`` are resolved only when the details
        class itself declares the field. Reading them off the instance is not
        safe: a FullDetails container proxies unknown attributes to its wrapped
        entity, and that entity keeps undeclared payload keys
        (``extra="allow"``). A deal whose payload happens to contain
        ``executors`` would otherwise be resolved and written back, which
        ``deals.get_full_details`` never did. Deals declare only ``auditors``;
        tasks and projects declare both. A declared but empty list is skipped.

        Args:
            details: FullDetails instance returned by ``_get_full_details_generic``.
            resolve_participants: Resolve non-empty ``auditors`` and
                ``executors`` lists to full Employee objects.
            expand_comment_owners: Resolve comment authors when comments were
                loaded. The caller guards the flag against ``include_comments``.

        Returns:
            The same ``details`` instance, with the resolved fields replaced.
        """
        if expand_comment_owners and (comments := getattr(details, "comments", None)):
            await self._resolve_comment_owners(comments)
        if resolve_participants:
            # Class fields, not the instance: getattr/hasattr follow the proxy.
            declared = getattr(type(details), "model_fields", {})
            for attr in ("auditors", "executors"):
                if attr not in declared:
                    continue
                items = details.__dict__.get(attr)
                if items:
                    setattr(details, attr, await self._resolve_employee_entities(items))
        return details
