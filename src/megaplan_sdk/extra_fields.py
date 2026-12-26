"""Validation, serialization, parsing, and clearing for Megaplan custom fields."""

from __future__ import annotations

import datetime
import math
from collections.abc import Mapping, Sequence
from typing import Any, Final

from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.common import DateInterval, DateOnly, DateTime, File, Money
from megaplan_sdk.models.program import ExtraField


class _ClearSentinel:
    """Marker indicating that a custom field should be cleared to its empty wire value."""

    def __repr__(self) -> str:
        return "CLEAR"


CLEAR: Final[_ClearSentinel] = _ClearSentinel()


class ExtraFieldSchema:
    """Indexed collection of ``ExtraField`` definitions for one entity or program."""

    def __init__(self, fields: Sequence[ExtraField]) -> None:
        self.fields: tuple[ExtraField, ...] = tuple(fields)
        self._by_wire: dict[str, ExtraField] = {}
        self._by_hr: dict[str, list[ExtraField]] = {}
        for field in self.fields:
            self._by_wire[field.wire_name] = field
            if field.hr_name:
                self._by_hr.setdefault(field.hr_name, []).append(field)

    def get(self, key: str, *, by_hr_name: bool = False) -> ExtraField:
        """Resolve a field by wire name, or by unambiguous ``hr_name`` when enabled."""
        if key in self._by_wire:
            return self._by_wire[key]
        if by_hr_name and key in self._by_hr:
            matches = self._by_hr[key]
            if len(matches) > 1:
                names = ", ".join(m.wire_name for m in matches)
                raise ValueError(f"Ambiguous hr_name '{key}' matches multiple fields: {names}")
            return matches[0]
        raise ValueError(f"Unknown extra field: '{key}'")

    def custom_only(self) -> ExtraFieldSchema:
        """Return a schema containing only user-defined fields."""
        return ExtraFieldSchema([f for f in self.fields if f.is_custom])

    def wire_names(self, *, include_system: bool = False) -> list[str]:
        """Return API wire names suitable for ``list(fields=...)`` requests."""
        return [f.wire_name for f in self.fields if include_system or f.is_custom]


def clear_value_for(field: ExtraField) -> Any:
    """Return the canonical wire value used to clear ``field``."""
    if field.is_multi_value:
        return []
    if field.content_type in ("StringField", "EnumField"):
        return ""
    return None


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _check_bounds(field: ExtraField, value: int | float) -> None:
    if field.min_value is not None and value < field.min_value:
        raise ValueError(
            f"Field '{field.wire_name}' value {value} is below minValue {field.min_value}"
        )
    if field.max_value is not None and value > field.max_value:
        raise ValueError(
            f"Field '{field.wire_name}' value {value} exceeds maxValue {field.max_value}"
        )


def _validate_string(field: ExtraField, value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError(f"Field '{field.wire_name}' expects str, got {type(value).__name__}")
    if field.max_length is not None and field.max_length > 0 and len(value) > field.max_length:
        raise ValueError(
            f"Field '{field.wire_name}' length {len(value)} exceeds maxLength {field.max_length}"
        )
    return value


def _validate_enum_item(field: ExtraField, value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError(f"Field '{field.wire_name}' expects str, got {type(value).__name__}")
    if (
        field.enum_values
        and field.new_values_allowed is not True
        and value not in field.enum_values
    ):
        allowed = ", ".join(field.enum_values)
        raise ValueError(
            f"Field '{field.wire_name}' value '{value}' not in allowed values: {allowed}"
        )
    return value


def _serialize_date(field: ExtraField, value: Any) -> dict[str, Any]:
    if isinstance(value, datetime.datetime):
        raise ValueError(
            f"DateField '{field.wire_name}' expects datetime.date or DateOnly, not datetime.datetime"
        )
    if isinstance(value, datetime.date):
        return DateOnly.from_date(value).model_dump(by_alias=True, exclude_none=True)
    if isinstance(value, str):
        try:
            parsed = datetime.date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"DateField '{field.wire_name}' invalid ISO date '{value}'") from exc
        return DateOnly.from_date(parsed).model_dump(by_alias=True, exclude_none=True)
    if isinstance(value, DateOnly):
        data = value.model_dump(by_alias=True, exclude_none=True)
    elif isinstance(value, Mapping):
        data = dict(value)
        data.setdefault("contentType", "DateOnly")
    else:
        raise ValueError(f"DateField '{field.wire_name}' expects date, DateOnly, ISO str, or dict")
    month = data.get("month")
    if month is not None and (not _is_int(month) or not 0 <= month <= 11):
        raise ValueError(f"DateField '{field.wire_name}' wire month must be 0..11, got {month!r}")
    return data


def _serialize_datetime(field: ExtraField, value: Any) -> dict[str, Any]:
    if isinstance(value, datetime.datetime):
        return {"contentType": "DateTime", "value": value.isoformat()}
    if isinstance(value, DateTime):
        return {"contentType": "DateTime", "value": value.value}
    if isinstance(value, str):
        try:
            datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(
                f"DateTimeField '{field.wire_name}' invalid ISO datetime '{value}'"
            ) from exc
        return {"contentType": "DateTime", "value": value}
    if isinstance(value, Mapping) and isinstance(value.get("value"), str):
        return {"contentType": "DateTime", "value": value["value"]}
    raise ValueError(
        f"DateTimeField '{field.wire_name}' expects datetime, DateTime, ISO str, or dict"
    )


def _serialize_duration(field: ExtraField, value: Any) -> dict[str, Any]:
    if isinstance(value, DateInterval):
        seconds = value.value
    elif isinstance(value, datetime.timedelta):
        seconds = int(value.total_seconds())
    elif _is_int(value):
        seconds = value
    elif isinstance(value, Mapping) and _is_int(value.get("value")):
        seconds = value["value"]
    else:
        raise ValueError(
            f"DurationField '{field.wire_name}' expects DateInterval, timedelta, non-negative int, or dict"
        )
    if seconds < 0:
        raise ValueError(f"DurationField '{field.wire_name}' cannot be negative: {seconds}")
    return {"contentType": "DateInterval", "value": seconds}


def _serialize_money(field: ExtraField, value: Any) -> dict[str, Any]:
    if isinstance(value, Money):
        raw = value.model_dump(by_alias=True, exclude_none=True)
    elif isinstance(value, Mapping):
        raw = dict(value)
    else:
        raise ValueError(f"MoneyField '{field.wire_name}' expects Money or dict")
    amount = raw.get("value")
    currency = raw.get("currency")
    if not _is_finite_number(amount):
        raise ValueError(f"MoneyField '{field.wire_name}' requires a finite numeric value")
    if not isinstance(currency, str) or not currency.strip():
        raise ValueError(f"MoneyField '{field.wire_name}' requires a non-empty currency code")
    result: dict[str, Any] = {"contentType": "Money", "currency": currency, "value": amount}
    if "valueInMain" in raw and raw["valueInMain"] is not None:
        result["valueInMain"] = raw["valueInMain"]
    if "rate" in raw and raw["rate"] is not None:
        result["rate"] = raw["rate"]
    return result


def _serialize_ref_item(field: ExtraField, value: Any) -> dict[str, Any]:
    ct: Any
    entity_id: Any
    if isinstance(value, (BaseEntity, File)):
        ct = value.content_type
        entity_id = value.id
    elif isinstance(value, Mapping):
        ct = value.get("contentType")
        entity_id = value.get("id")
    else:
        raise ValueError(f"Field '{field.wire_name}' expects entity reference or dict")
    if not isinstance(ct, str) or not ct or entity_id is None:
        raise ValueError(f"Field '{field.wire_name}' reference requires contentType and id")
    if field.ref_content_type and ct not in field.ref_content_type:
        allowed = ", ".join(field.ref_content_type)
        raise ValueError(
            f"Field '{field.wire_name}' does not allow contentType '{ct}' (refContentType: {allowed})"
        )
    return {"contentType": ct, "id": entity_id}


def serialize_extra_field_value(field: ExtraField, value: Any) -> Any:
    """Validate and serialize a Python value into Megaplan API v3 wire JSON."""
    if value is CLEAR or value is None:
        if field.is_required is True:
            raise ValueError(f"Field '{field.wire_name}' is required and cannot be cleared")
        return clear_value_for(field)

    ct = field.content_type
    if ct == "StringField":
        if field.is_multi_value:
            if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
                raise ValueError(f"Field '{field.wire_name}' expects a list of strings")
            if field.is_required is True and len(value) == 0:
                raise ValueError(f"Field '{field.wire_name}' is required and cannot be cleared")
            return [_validate_string(field, item) for item in value]
        validated = _validate_string(field, value)
        if field.is_required is True and validated == "":
            raise ValueError(f"Field '{field.wire_name}' is required and cannot be cleared")
        return validated

    if ct == "EnumField":
        if field.is_multi_value:
            if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
                raise ValueError(f"Field '{field.wire_name}' expects a list of enum strings")
            if field.is_required is True and len(value) == 0:
                raise ValueError(f"Field '{field.wire_name}' is required and cannot be cleared")
            return [_validate_enum_item(field, item) for item in value]
        if value == "":
            if field.is_required is True:
                raise ValueError(f"Field '{field.wire_name}' is required and cannot be cleared")
            return ""
        return _validate_enum_item(field, value)

    if ct in ("IntegerField", "BigIntField"):
        if not _is_int(value):
            raise ValueError(f"Field '{field.wire_name}' expects int, got {type(value).__name__}")
        _check_bounds(field, value)
        return value

    if ct in ("FloatField", "RatingField"):
        if not _is_finite_number(value):
            raise ValueError(f"Field '{field.wire_name}' expects a finite number, got {value!r}")
        _check_bounds(field, value)
        return value

    if ct == "BoolField":
        if not isinstance(value, bool):
            raise ValueError(f"Field '{field.wire_name}' expects bool, got {type(value).__name__}")
        return value

    if ct == "DateField":
        return _serialize_date(field, value)

    if ct == "DateTimeField":
        return _serialize_datetime(field, value)

    if ct == "DurationField":
        return _serialize_duration(field, value)

    if ct == "MoneyField":
        return _serialize_money(field, value)

    if ct in ("RefLinkField", "RefSetField"):
        if field.is_multi_value:
            if not isinstance(value, Sequence) or isinstance(value, (str, bytes, Mapping)):
                raise ValueError(f"Field '{field.wire_name}' expects a list of entity references")
            if field.is_required is True and len(value) == 0:
                raise ValueError(f"Field '{field.wire_name}' is required and cannot be cleared")
            return [_serialize_ref_item(field, item) for item in value]
        return _serialize_ref_item(field, value)

    if ct == "ExternalSourceField":
        if isinstance(value, str):
            return value
        if isinstance(value, Mapping):
            return dict(value)
        raise ValueError(f"ExternalSourceField '{field.wire_name}' expects str or dict")

    if ct == "ResourceField":
        if _is_finite_number(value):
            return value
        if isinstance(value, Mapping):
            return dict(value)
        raise ValueError(
            f"ResourceField '{field.wire_name}' expects a finite number or dict, got {value!r}"
        )

    return value


def _parse_ref_item(item: Any) -> Any:
    if not isinstance(item, Mapping):
        return item
    ct = item.get("contentType")
    if ct == "File":
        return File.model_validate(item)
    if ct and "id" in item:
        try:
            return BaseEntity.model_validate(item)
        except PydanticValidationError:
            return dict(item)
    return dict(item)


def parse_extra_field_value(field: ExtraField, raw: Any) -> Any:
    """Parse a raw wire value from an entity card into typed SDK models."""
    if raw is None:
        return None
    ct = field.content_type
    if ct == "DateField" and isinstance(raw, Mapping):
        return DateOnly.model_validate(raw)
    if ct == "DateTimeField" and isinstance(raw, Mapping):
        return DateTime.model_validate(raw)
    if (
        ct == "DurationField"
        and isinstance(raw, Mapping)
        and raw.get("contentType") == "DateInterval"
    ):
        return DateInterval.model_validate(raw)
    if ct == "MoneyField" and isinstance(raw, Mapping):
        return Money.model_validate(raw)
    if ct in ("RefLinkField", "RefSetField"):
        if isinstance(raw, list):
            return [_parse_ref_item(item) for item in raw]
        return _parse_ref_item(raw)
    return raw


def extract_extra_fields(
    entity: BaseModel,
    fields: Sequence[ExtraField],
    *,
    include_system: bool = False,
    typed: bool = True,
) -> dict[str, Any]:
    """Extract custom field values present on ``entity`` according to ``fields``."""
    extra = entity.model_extra or {}
    dumped: dict[str, Any] | None = None
    result: dict[str, Any] = {}
    for field in fields:
        if not include_system and not field.is_custom:
            continue
        wire = field.wire_name
        if wire in extra:
            raw = extra[wire]
        elif include_system:
            if dumped is None:
                dumped = entity.model_dump(by_alias=True)
            if wire not in dumped:
                continue
            raw = dumped[wire]
        else:
            continue
        result[wire] = parse_extra_field_value(field, raw) if typed else raw
    return result


def prepare_extra_fields_patch(
    values: Mapping[str, Any],
    schema: Sequence[ExtraField] | ExtraFieldSchema,
    *,
    allow_system: bool = False,
    editable_fields: Sequence[str] | None = None,
    by_hr_name: bool = False,
) -> dict[str, Any]:
    """Validate and serialize a dict of custom field updates before HTTP POST."""
    if not values:
        raise ValueError("At least one custom field must be provided")
    indexed = schema if isinstance(schema, ExtraFieldSchema) else ExtraFieldSchema(schema)
    editable_set = set(editable_fields) if editable_fields else None
    patch: dict[str, Any] = {}
    for key, val in values.items():
        field = indexed.get(key, by_hr_name=by_hr_name)
        if not allow_system and field.is_system is True:
            raise ValueError(
                f"Field '{field.wire_name}' is a system field; pass allow_system=True to edit it"
            )
        wire = field.wire_name
        if editable_set is not None and wire not in editable_set:
            raise ValueError(f"Field '{wire}' is not editable on this entity")
        patch[wire] = serialize_extra_field_value(field, val)
    return patch
