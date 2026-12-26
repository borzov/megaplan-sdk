"""Field definition management and calculated fields."""

from __future__ import annotations

import builtins
from typing import Any, Literal

from megaplan_sdk.cache import invalidate_after_write
from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.program import CalculatedField, ExtraField
from megaplan_sdk.resources.base import BaseResource, positive_id

ExtraFieldEntityType = Literal[
    "task",
    "project",
    "deal",
    "contractorCompany",
    "contractorHuman",
    "employee",
    "offer",
    "warehouse",
]

_ENTITY_TYPES: frozenset[str] = frozenset(
    {
        "task",
        "project",
        "deal",
        "contractorCompany",
        "contractorHuman",
        "employee",
        "offer",
        "warehouse",
    }
)


class ExtraFieldsResource(BaseResource):
    """Manage custom field definitions and calculated field rules."""

    @staticmethod
    def _validate_entity_type(entity_type: str) -> str:
        if entity_type not in _ENTITY_TYPES:
            allowed = ", ".join(sorted(_ENTITY_TYPES))
            raise ValueError(f"Unsupported entity_type '{entity_type}'; expected one of: {allowed}")
        return entity_type

    async def get(self, field_id: int) -> ExtraField:
        """Read a single field definition by numeric ID (``GET /extraFields/{id}``)."""
        fid = positive_id(field_id)
        response = await self._http.get(f"/api/v3/extraFields/{fid}")
        return ExtraField.model_validate(response["data"])

    async def create(self, data: dict[str, Any]) -> ExtraField:
        """Create a field definition via ``POST /extraFields`` without retry."""
        with invalidate_after_write(self._cache, "extraFields"):
            response = await self._http.post(
                "/api/v3/extraFields", json_data=data, retry_on_error=False
            )
        return ExtraField.model_validate(response["data"])

    async def update(self, field_id: int, data: dict[str, Any]) -> ExtraField:
        """Update a field definition via ``POST /extraFields/{id}`` without retry."""
        fid = positive_id(field_id)
        with invalidate_after_write(self._cache, "extraFields"):
            response = await self._http.post(
                f"/api/v3/extraFields/{fid}", json_data=data, retry_on_error=False
            )
        return ExtraField.model_validate(response["data"])

    async def delete(self, field_id: int) -> None:
        """Delete a field definition via ``DELETE /extraFields/{id}``."""
        fid = positive_id(field_id)
        with invalidate_after_write(self._cache, "extraFields"):
            await self._http.delete(f"/api/v3/extraFields/{fid}", retry_on_error=False)

    async def create_for_entity(
        self,
        entity_type: ExtraFieldEntityType,
        owner_id: int,
        data: dict[str, Any],
    ) -> builtins.list[ExtraField]:
        """Create a custom field on a specific entity family (``POST /{entity}/extraFields/{id}``)."""
        segment = self._validate_entity_type(entity_type)
        oid = positive_id(owner_id)
        path = f"/api/v3/{segment}/extraFields/{oid}"
        with invalidate_after_write(self._cache, path):
            response = await self._http.post(path, json_data=data, retry_on_error=False)
        items = self._parse_list_response(response)
        return [ExtraField.model_validate(item) for item in items]

    async def delete_for_entity(
        self,
        entity_type: ExtraFieldEntityType,
        field_id: int,
    ) -> ExtraField:
        """Delete a custom field from a specific entity family (``DELETE /{entity}/extraFields/{id}``)."""
        segment = self._validate_entity_type(entity_type)
        fid = positive_id(field_id)
        path = f"/api/v3/{segment}/extraFields/{fid}"
        with invalidate_after_write(self._cache, path):
            response = await self._http.delete(path, retry_on_error=False)
        return ExtraField.model_validate(response["data"])

    async def list_calculated(
        self,
        *,
        subject: BaseEntity | dict[str, Any] | None = None,
    ) -> builtins.list[CalculatedField]:
        """List calculated field rules, optionally filtered by subject."""
        subject_payload: dict[str, Any] | None = None
        if isinstance(subject, BaseEntity):
            subject_payload = {"contentType": subject.content_type, "id": subject.id}
        elif subject is not None:
            subject_payload = dict(subject)
        return await self._collection(
            "/api/v3/calculatedField", CalculatedField, subject=subject_payload
        )

    async def get_calculated(self, field_id: int) -> CalculatedField:
        """Read a single calculated field rule by ID."""
        fid = positive_id(field_id)
        response = await self._http.get(f"/api/v3/calculatedField/{fid}")
        return CalculatedField.model_validate(response["data"])

    async def create_calculated(
        self,
        field_id: int,
        data: dict[str, Any] | CalculatedField,
    ) -> CalculatedField:
        """Create a calculated field rule via ``POST /calculatedField/{id}`` without retry."""
        fid = positive_id(field_id)
        payload = (
            data.model_dump(by_alias=True, exclude_none=True)
            if isinstance(data, CalculatedField)
            else dict(data)
        )
        path = f"/api/v3/calculatedField/{fid}"
        with invalidate_after_write(self._cache, path):
            response = await self._http.post(path, json_data=payload, retry_on_error=False)
        return CalculatedField.model_validate(response["data"])

    async def delete_calculated(self, field_id: int) -> None:
        """Delete a calculated field rule via ``DELETE /calculatedField/{id}``."""
        fid = positive_id(field_id)
        path = f"/api/v3/calculatedField/{fid}"
        with invalidate_after_write(self._cache, path):
            await self._http.delete(path, retry_on_error=False)
