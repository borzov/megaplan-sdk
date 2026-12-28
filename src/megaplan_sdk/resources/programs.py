"""Deal schemes and their workflow triggers."""

from __future__ import annotations

import builtins
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

from megaplan_sdk.cache import invalidate_after_write
from megaplan_sdk.exceptions import MegaplanError
from megaplan_sdk.models.deal import ProgramState
from megaplan_sdk.models.program import ExtraField, Program, ProgramTrigger, TriggerLogSet
from megaplan_sdk.resources.base import BaseResource, positive_id


class ProgramsResource(BaseResource):
    """Deal programs and their workflow metadata."""

    async def list(
        self,
        *,
        with_inactive: bool = False,
        with_possible_actions: builtins.list[str] | None = None,
        limit: int = 100,
        page_after: int | dict[str, Any] | None = None,
        fields: list[str] | None = None,
    ) -> list[Program]:
        """Read programs, optionally requesting can_create or can_export permissions."""
        if isinstance(limit, bool) or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        params = self._build_list_params(
            limit=limit,
            page_after=page_after,
            page_content_type="Program",
            fields=fields,
            withInactivePrograms=with_inactive,
            withPossibleActions=with_possible_actions,
        )
        return await self._get_list("/api/v3/program", Program, params)

    async def iterate(
        self,
        limit: int = 100,
        *,
        with_inactive: bool = False,
        with_possible_actions: builtins.list[str] | None = None,
        fields: builtins.list[str] | None = None,
    ) -> AsyncIterator[Program]:
        """Yield programs, including inactive programs only when requested."""
        async for item in self._iterate_collection(
            "/api/v3/program",
            Program,
            limit=limit,
            withInactivePrograms=with_inactive,
            withPossibleActions=with_possible_actions,
            fields=fields,
        ):
            yield item

    async def get(self, program_id: int) -> Program:
        """Get a program with its embedded states, transitions and triggers."""
        return await self._get_entity("program", program_id, Program)

    async def get_by_slug(self, slug: str) -> Program:
        """Resolve a single program slug."""
        if not slug.strip() or slug in {".", ".."} or "/" in slug or "\\" in slug:
            raise ValueError("Expected a single program slug")
        response = await self._http.get(
            self._build_path("api", "v3", "program", "slug", quote(slug, safe=""))
        )
        return Program.model_validate(response["data"])

    async def get_fields(
        self,
        program_id: int,
        *,
        field_names: builtins.list[str] | None = None,
        q: str | None = None,
    ) -> builtins.list[ExtraField]:
        """Describe program fields, optionally filtered by wire names or query."""
        return await self._collection(
            self._build_path("api", "v3", "program", str(program_id), "fields"),
            ExtraField,
            fieldNames=field_names,
            q=q,
        )

    async def get_triggers(
        self, program_id: int, *, trigger_type: str | None = None
    ) -> builtins.list[ProgramTrigger]:
        """Read program triggers, optionally by trigger type."""
        return await self._get_list(
            self._build_path("api", "v3", "program", str(program_id), "triggers"),
            ProgramTrigger,
            {"type": trigger_type} if trigger_type is not None else None,
        )

    async def get_trigger(self, trigger_id: int) -> ProgramTrigger:
        """Get a full trigger card including operations and rules."""
        return await self._get_entity("programTrigger", positive_id(trigger_id), ProgramTrigger)

    async def update_trigger(
        self,
        trigger_id: int,
        *,
        name: str | None = None,
        order_position: int | None = None,
        enabled: bool | None = None,
        params: str | None = None,
    ) -> ProgramTrigger:
        """Send only the specified trigger settings, without retrying uncertain writes."""
        path = f"/api/v3/programTrigger/{positive_id(trigger_id)}"
        if name is not None and (not isinstance(name, str) or not name.strip()):
            raise ValueError("Expected a non-empty trigger name")
        if order_position is not None and type(order_position) is not int:
            raise ValueError("Expected an integer order position")
        if enabled is not None and not isinstance(enabled, bool):
            raise ValueError("Expected a boolean enabled flag")
        if params is not None and not isinstance(params, str):
            raise ValueError("Expected a trigger parameters string")
        fields = {
            "name": name,
            "orderPosition": order_position,
            "enabled": enabled,
            "params": params,
        }
        body = {key: value for key, value in fields.items() if value is not None}
        if not body:
            raise ValueError("Expected at least one trigger setting")
        body.update(contentType="ProgramTrigger", id=str(trigger_id))
        with invalidate_after_write(self._cache, path):
            response = await self._http.post(path, json_data=body, retry_on_error=False)
        trigger = ProgramTrigger.model_validate(response.get("data"))
        if trigger.id != trigger_id or trigger.content_type != "ProgramTrigger":
            raise MegaplanError("Unexpected trigger in update response")
        return trigger

    async def get_trigger_log_set(self, log_set_id: int) -> TriggerLogSet:
        """Read a log set by its own ID, independent of the trigger ID."""
        return await self._get_entity("triggerLogSet", positive_id(log_set_id), TriggerLogSet)

    async def get_states(self, program_id: int) -> builtins.list[ProgramState]:
        """List program states."""
        return await self._collection(
            self._build_path("api", "v3", "program", str(program_id), "states"), ProgramState
        )

    async def get_entry_points(self, program_id: int) -> builtins.list[ProgramState]:
        """List program entry states."""
        return await self._collection(
            self._build_path("api", "v3", "program", str(program_id), "entryPoints"), ProgramState
        )

    async def get_possible_statuses(self, program_id: int) -> builtins.list[ProgramState]:
        """List program target states allowed for this user, independent of any particular deal."""
        return await self._collection(
            self._build_path("api", "v3", "program", str(program_id), "commonPossibleStatusesTo"),
            ProgramState,
        )
