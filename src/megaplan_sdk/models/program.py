"""Deal programs and dynamic schema descriptions."""

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.common import DateTime
from megaplan_sdk.models.deal import ProgramState
from megaplan_sdk.models.deal import ProgramTrigger as ProgramTrigger

_CUSTOM_FIELD_NAME = re.compile(r"^Category\d+CustomField\w+$")


class FieldSetting(BaseModel):
    """Per-field UI/visibility setting returned inside ``ExtraField.settings``."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")
    content_type: str = Field(default="FieldSetting", alias="contentType")
    name: str | None = None
    enabled: bool | None = None
    read_only: bool | None = Field(default=None, alias="readOnly")


class ExtraField(BaseModel):
    """Field metadata across all 15 RAML ``*Field`` types.

    The ID, wire name and display label are distinct.
    """

    model_config = ConfigDict(populate_by_name=True, extra="allow")
    id: str | int
    content_type: str = Field(alias="contentType")
    name: str | None = None
    hr_name: str | None = Field(None, alias="hrName")
    type: str | None = None
    target_entity: str | None = Field(default=None, alias="targetEntity")
    is_required: bool | None = Field(None, alias="isRequired")
    is_multiple: bool | None = Field(None, alias="isMultiple")
    is_system: bool | None = Field(default=None, alias="isSystem")
    is_sortable: bool | None = Field(default=None, alias="isSortable")
    is_indexable: bool | None = Field(default=None, alias="isIndexable")
    is_unique: bool | None = Field(default=None, alias="isUnique")
    is_html: bool | None = Field(default=None, alias="isHtml")
    default_value: Any = Field(default=None, alias="defaultValue")
    enum_values: list[str] | None = Field(None, alias="enumValues")
    new_values_allowed: bool | None = Field(default=None, alias="newValuesAllowed")
    ref_content_type: list[str] | None = Field(default=None, alias="refContentType")
    max_length: int | None = Field(default=None, alias="maxLength")
    min_value: int | float | None = Field(default=None, alias="minValue")
    max_value: int | float | None = Field(default=None, alias="maxValue")
    order_pos: int | None = Field(default=None, alias="orderPos")
    settings_count: int | None = Field(default=None, alias="settingsCount")
    settings: list[FieldSetting] | None = None
    owner: BaseEntity | None = None
    unit_name: str | None = Field(default=None, alias="unitName")
    representation_type: str | None = Field(default=None, alias="representationType")

    @property
    def wire_name(self) -> str:
        """API wire property name on entity cards."""
        return self.name if self.name else str(self.id)

    @property
    def is_custom(self) -> bool:
        """Whether this field is user-defined rather than a built-in system field."""
        if self.is_system is not None:
            return not self.is_system
        return bool(self.name and _CUSTOM_FIELD_NAME.fullmatch(self.name))

    @property
    def is_multi_value(self) -> bool:
        """Whether values for this field are lists on the wire."""
        return bool(self.is_multiple) or self.content_type == "RefSetField"


class CalculatedField(BaseEntity):
    """Calculated field rule (e.g. ``hierarchy_sum``) attached to a subject."""

    content_type: str = Field(default="CalculatedField", alias="contentType")
    subject: BaseEntity
    field_name: str = Field(alias="fieldName")
    strategy: str


class Program(BaseEntity):
    """Deal workflow, with optional embedded references."""

    content_type: str = Field("Program", alias="contentType")
    states: list[ProgramState] | None = None
    triggers: list[ProgramTrigger] | None = None
    transitions: list[BaseEntity] | None = None
    possible_actions: list[str] | None = Field(None, alias="possibleActions")


class TriggerLog(BaseEntity):
    """One trigger execution, possibly still in progress."""

    content_type: str = Field("TriggerLog", alias="contentType")
    trigger: ProgramTrigger | None = None
    start_time: DateTime | None = Field(None, alias="startTime")
    finish_time: DateTime | None = Field(None, alias="finishTime")
    message: str | None = None
    operation_logs: list[dict[str, Any]] | None = Field(None, alias="operationLogs")


class TriggerLogSet(BaseEntity):
    """Execution history addressed by a log set ID."""

    content_type: str = Field("TriggerLogSet", alias="contentType")
    result: str | None = None
    message: str | None = None
    rows: list[TriggerLog] | None = None
    rows_count: int | None = Field(None, alias="rowsCount")
    time_created: DateTime | None = Field(None, alias="timeCreated")
