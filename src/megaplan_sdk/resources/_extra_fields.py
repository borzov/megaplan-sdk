"""Shared mixin for reading, validating, writing, and clearing custom field values."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, TypeVar

from pydantic import BaseModel

from megaplan_sdk.cache import EntityCache, invalidate_after_write
from megaplan_sdk.extra_fields import (
    CLEAR,
    extract_extra_fields,
    prepare_extra_fields_patch,
)
from megaplan_sdk.models.program import ExtraField
from megaplan_sdk.resources.base import positive_id

if TYPE_CHECKING:
    from megaplan_sdk.http_client import HTTPClient

T = TypeVar("T", bound=BaseModel)


class _ExtraFieldValuesMixin:
    """Mixin providing cached schema loading and safe custom field reads/writes."""

    _http: HTTPClient
    _cache: EntityCache | None

    async def _load_cached_extra_fields(
        self,
        cache_key: str,
        loader: Callable[[], Awaitable[list[ExtraField]]],
    ) -> list[ExtraField]:
        """Load field definitions with TTL caching and stale-write protection."""
        if self._cache is not None:
            cached = self._cache.get("ExtraField", cache_key)
            if isinstance(cached, list):
                return list(cached)
            version = self._cache.invalidation_version
        else:
            version = None

        fields = await loader()

        if self._cache is not None and self._cache.invalidation_version == version:
            self._cache.set("ExtraField", cache_key, list(fields))
        return fields

    async def _get_entity_extra_fields(
        self,
        segment: str,
        entity_id: int,
        model_class: type[T],
        schema: Sequence[ExtraField],
        *,
        include_system: bool = False,
        typed: bool = True,
    ) -> dict[str, Any]:
        """Fetch an entity card and extract its custom field values."""
        eid = positive_id(entity_id)
        response = await self._http.get(f"/api/v3/{segment}/{eid}")
        entity = model_class.model_validate(response["data"])
        return extract_extra_fields(entity, schema, include_system=include_system, typed=typed)

    async def _set_entity_extra_fields(
        self,
        segment: str,
        entity_id: int,
        model_class: type[T],
        values: Mapping[str, Any],
        schema: Sequence[ExtraField] | None,
        *,
        validate: bool = True,
        allow_system: bool = False,
        by_hr_name: bool = False,
        editable_fields: Sequence[str] | None = None,
        content_type: str | None = None,
        parser: Callable[[dict[str, Any]], T] | None = None,
    ) -> T:
        """Validate, serialize, and POST custom field values without automatic retry."""
        eid = positive_id(entity_id)
        if validate:
            if schema is None:
                raise ValueError("Field schema is required when validate=True")
            patch = prepare_extra_fields_patch(
                values,
                schema,
                allow_system=allow_system,
                editable_fields=editable_fields,
                by_hr_name=by_hr_name,
            )
        else:
            if not values:
                raise ValueError("At least one custom field must be provided")
            patch = {k: (None if v is CLEAR else v) for k, v in values.items()}

        payload = {**patch, "contentType": content_type} if content_type else patch
        path = f"/api/v3/{segment}/{eid}"
        with invalidate_after_write(self._cache, segment):
            response = await self._http.post(path, json_data=payload, retry_on_error=False)
        data: dict[str, Any] = response["data"]
        if parser is not None:
            return parser(data)
        return model_class.model_validate(data)
