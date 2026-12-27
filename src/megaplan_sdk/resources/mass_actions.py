"""Explicit, single-request mass actions. Outcomes can be partial or unknown."""

from collections.abc import Sequence
from typing import Any

from megaplan_sdk.cache import EntityCache, invalidate_after_write
from megaplan_sdk.extra_fields import ExtraFieldSchema, prepare_extra_fields_patch
from megaplan_sdk.http_client import HTTPClient
from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.mass_actions import MassActionReport, _targets
from megaplan_sdk.models.program import ExtraField
from megaplan_sdk.resources.base import BaseResource, positive_id
from megaplan_sdk.resources.deals import DealsResource
from megaplan_sdk.resources.programs import ProgramsResource

_Ref = BaseEntity | dict[str, Any]
_Targets = Sequence[_Ref]


def _selection(targets: _Targets) -> list[BaseEntity]:
    refs = _targets(targets)
    if refs[0].content_type not in {"Task", "Project", "Deal"}:
        raise ValueError("Expected Task, Project or Deal references")
    return refs


def _deal_refs(ids: Sequence[int]) -> list[BaseEntity]:
    if not isinstance(ids, Sequence) or isinstance(ids, (bytes, bytearray, memoryview)):
        raise ValueError("Expected a sequence of deal IDs")
    return _targets([{"contentType": "Deal", "id": positive_id(i)} for i in ids])


def _wire(ref: BaseEntity) -> dict[str, Any]:
    return {"contentType": ref.content_type, "id": ref.id}


class MassActionsResource(BaseResource):
    """Mass actions for explicitly selected entities, without filter selection."""

    def __init__(
        self,
        http_client: HTTPClient,
        deals: DealsResource,
        programs: ProgramsResource,
        cache: EntityCache | None = None,
    ) -> None:
        super().__init__(http_client, cache=cache)
        self._deals = deals
        self._programs = programs

    async def _execute(
        self, entities: list[BaseEntity], payload: dict[str, Any]
    ) -> MassActionReport:
        path = "/api/v3/massAction"
        body = {**payload, "entities": [_wire(ref) for ref in entities]}
        with invalidate_after_write(self._cache, path):
            response = await self._http.post(path, json_data=body, retry_on_error=False)
        return MassActionReport.from_payload(entities, response.get("data"))

    async def _program(self, refs: list[BaseEntity], field: str | None = None) -> int:
        programs = set()
        for ref in refs:
            deal = await self._deals.get(ref.id)
            if deal.id != ref.id or not deal.program:
                raise ValueError("Cannot determine the deal program")
            if field and deal.editable_fields is not None and field not in deal.editable_fields:
                raise ValueError("Field is not editable on every deal")
            programs.add(positive_id(deal.program.id))
        if len(programs) != 1:
            raise ValueError("Expected deals from one program")
        return programs.pop()

    async def edit_field(self, targets: _Targets, *, field: str, value: Any) -> MassActionReport:
        """Set a name or one schema-validated custom field on all targets."""
        refs = _selection(targets)
        if not isinstance(field, str) or not field or field.strip() != field:
            raise ValueError("Expected a field name")
        if field == "name":
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Expected a non-empty name")
        else:
            kind = refs[0].content_type
            if kind == "Deal":
                program_id = await self._program(refs, field)
                schema = await self._deals._load_deal_schema(program_id)
            else:
                schema = await self._collection(f"/api/v3/{kind.lower()}/extraFields", ExtraField)
            indexed = ExtraFieldSchema(schema)
            definition = indexed.get(field)
            if definition.is_multi_value or definition.content_type not in {
                "StringField",
                "EnumField",
                "IntegerField",
                "BigIntField",
                "BoolField",
                "RatingField",
                "FloatField",
            }:
                raise ValueError("Unsupported mass action field format")
            value = prepare_extra_fields_patch({field: value}, indexed)[field]
        return await self._execute(
            refs, {"contentType": "MassActionEditField", "field": field, "value": value}
        )

    async def _collection_action(
        self, action: str, targets: _Targets, field: str, values: _Targets
    ) -> MassActionReport:
        refs = _selection(targets)
        members = _targets(values)
        if refs[0].content_type == "Deal" or field not in ("auditors", "executors"):
            raise ValueError("Expected task or project auditors or executors")
        allowed = {"Employee", "Group", "ContractorHuman"}
        if field == "executors":
            allowed.add("ContractorCompany")
        if members[0].content_type not in allowed:
            raise ValueError("Unsupported participant type")
        return await self._execute(
            refs, {"contentType": action, "field": field, "value": [_wire(m) for m in members]}
        )

    async def append_collection(
        self, targets: _Targets, *, field: str, values: _Targets
    ) -> MassActionReport:
        """Add participants to the auditors or executors collection."""
        return await self._collection_action("MassActionAppendCollection", targets, field, values)

    async def subtract_collection(
        self, targets: _Targets, *, field: str, values: _Targets
    ) -> MassActionReport:
        """Remove participants from the auditors or executors collection."""
        return await self._collection_action("MassActionSubtractCollection", targets, field, values)

    async def _link(self, action: str, targets: _Targets, subject: _Ref) -> MassActionReport:
        refs = _selection(targets)
        link = _selection([subject])[0]
        if link in refs:
            raise ValueError("An entity cannot be linked to itself")
        return await self._execute(refs, {"contentType": action, "subject": _wire(link)})

    async def link_entities(self, targets: _Targets, *, subject: _Ref) -> MassActionReport:
        """Link each selected entity to the subject."""
        return await self._link("MassActionLinkEntities", targets, subject)

    async def unlink_entities(self, targets: _Targets, *, subject: _Ref) -> MassActionReport:
        """Remove links to the subject."""
        return await self._link("MassActionUnlinkEntities", targets, subject)

    async def change_program_state(
        self, deal_ids: Sequence[int], *, state_id: int
    ) -> MassActionReport:
        """Request a target state shared by deals of a single program."""
        refs = _deal_refs(deal_ids)
        positive_id(state_id)
        states = await self._programs.get_possible_statuses(await self._program(refs))
        if not any(state.id == state_id for state in states):
            raise ValueError("State is not available in the deal program")
        return await self._execute(
            refs,
            {
                "contentType": "MassActionChangeProgramState",
                "state": {"contentType": "ProgramState", "id": state_id},
            },
        )

    async def apply_trigger(self, deal_ids: Sequence[int], *, trigger_id: int) -> MassActionReport:
        """Run a trigger only if available on every deal and no parameters are needed."""
        refs = _deal_refs(deal_ids)
        trigger = await self._programs.get_trigger(positive_id(trigger_id))
        if (
            trigger.id != trigger_id
            or trigger.enabled is False
            or trigger.params_required_operations
            or trigger.params_required_operations_count
            or (
                trigger.params_required_operations is None
                and trigger.params_required_operations_count is None
            )
        ):
            raise ValueError("Expected an available trigger without required parameters")
        for ref in refs:
            options = await self._deals.get_possible_triggers(ref.id)
            if not any(
                t.id == trigger_id
                and t.enabled is True
                and not t.params_required_operations
                and not t.params_required_operations_count
                for t in options
            ):
                raise ValueError("Trigger is not available on every deal")
        return await self._execute(
            refs,
            {
                "contentType": "MassActionApplyTrigger",
                "trigger": {"contentType": "ProgramTrigger", "id": trigger_id},
            },
        )
