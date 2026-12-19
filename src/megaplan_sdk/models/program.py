"""Deal programs and dynamic schema descriptions."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.deal import ProgramState


class ExtraField(BaseModel):
    """Field metadata. The ID, wire name and display label are distinct."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")
    id: str | int
    content_type: str = Field(alias="contentType")
    name: str | None = None
    hr_name: str | None = Field(None, alias="hrName")
    type: str | None = None
    is_required: bool | None = Field(None, alias="isRequired")
    is_multiple: bool | None = Field(None, alias="isMultiple")
    enum_values: list[str] | None = Field(None, alias="enumValues")
    settings: list[dict[str, Any]] | None = None


class ProgramTrigger(BaseEntity):
    """A trigger defined by a program or available on a specific deal."""

    content_type: str = Field("ProgramTrigger", alias="contentType")
    type: str | None = None
    program: BaseEntity | None = None
    possible_operations: list[str] | None = Field(None, alias="possibleOperations")


class Program(BaseEntity):
    """Deal workflow, with optional embedded references."""

    content_type: str = Field("Program", alias="contentType")
    states: list[ProgramState] | None = None
    triggers: list[ProgramTrigger] | None = None
    transitions: list[BaseEntity] | None = None
    possible_actions: list[str] | None = Field(None, alias="possibleActions")
