"""Base models for Megaplan SDK."""

from pydantic import BaseModel, ConfigDict, Field, field_validator


class BaseEntity(BaseModel):
    """Base entity with contentType, id, and optional name.

    All Megaplan entities have ``contentType`` and ``id`` fields.
    Many API responses also include a ``name`` field even in reference
    objects, so it is captured here to avoid silent data loss.

    Unknown fields from the API are preserved in ``model_extra`` via
    ``extra="allow"``, which enables forward compatibility and prevents
    silent data loss when the API returns new fields.

    Attributes:
        content_type: Entity type identifier (e.g., "Employee", "Task").
        id: Entity numeric identifier.
        name: Optional display name returned by the API in many contexts.
    """

    content_type: str = Field(alias="contentType")
    id: int
    name: str | None = None

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    @field_validator("id", mode="before")
    @classmethod
    def _validate_id(cls, value: object) -> object:
        # Reject coercions such as True -> 1 before the original ID is lost.
        if value is None or type(value) is int:
            return value
        if isinstance(value, str) and value.isascii() and value.isdecimal():
            return value
        raise ValueError("Expected an integer ID or a string of decimal digits")
