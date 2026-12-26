"""Tests for enriched ExtraField metadata, CalculatedField, and 0-based DateOnly helpers."""

from datetime import date, datetime

import pytest

from megaplan_sdk.constants import ContentType
from megaplan_sdk.models.common import DateOnly
from megaplan_sdk.models.deal import Deal
from megaplan_sdk.models.program import CalculatedField, ExtraField, FieldSetting
from megaplan_sdk.models.project import Project
from megaplan_sdk.models.task import Task
from megaplan_sdk.registry import ENTITY_REGISTRY, content_type_for


def test_date_only_zero_based_helpers_preserve_legacy_date():
    jan = DateOnly.from_date(date(2026, 1, 15))
    assert (jan.year, jan.month, jan.day) == (2026, 0, 15)
    assert jan.to_calendar_date() == date(2026, 1, 15)

    dec = DateOnly.from_date(date(2026, 12, 31))
    assert (dec.year, dec.month, dec.day) == (2026, 11, 31)
    assert dec.to_calendar_date() == date(2026, 12, 31)

    assert DateOnly(year=2026, month=12, day=1).to_calendar_date() is None
    assert DateOnly(year=2026, month=-1, day=1).to_calendar_date() is None
    assert DateOnly(year=2026, month=1, day=30).to_calendar_date() is None
    assert DateOnly(month=0, day=1).to_calendar_date() is None

    with pytest.raises(TypeError, match="datetime.date"):
        DateOnly.from_date(datetime(2026, 1, 15, 10, 0))  # type: ignore[arg-type]

    # Legacy .date contract stays unchanged for backward compatibility
    assert DateOnly(year=1987, month=2, day=7).date == date(1987, 2, 7)


def test_extra_field_parses_all_raml_metadata_and_helpers():
    raw = {
        "id": "1000819",
        "contentType": "RefLinkField",
        "name": "Category1000067CustomFieldKp",
        "hrName": "КП",
        "type": "RefFileList",
        "targetEntity": "bums\\trade\\api\\v03\\Entity\\Deal",
        "isSystem": False,
        "isRequired": False,
        "isMultiple": True,
        "isSortable": True,
        "isIndexable": False,
        "orderPos": 3,
        "refContentType": ["File"],
        "settingsCount": 1,
        "settings": [
            {
                "contentType": "FieldSetting",
                "name": "card_visibility",
                "enabled": True,
                "readOnly": False,
            }
        ],
    }
    field = ExtraField.model_validate(raw)
    assert field.is_custom is True
    assert field.wire_name == "Category1000067CustomFieldKp"
    assert field.is_multi_value is True
    assert field.ref_content_type == ["File"]
    assert field.target_entity == "bums\\trade\\api\\v03\\Entity\\Deal"
    assert field.order_pos == 3
    assert field.settings is not None
    assert isinstance(field.settings[0], FieldSetting)
    assert field.settings[0].name == "card_visibility"
    assert field.settings[0].read_only is False


def test_extra_field_distinguishes_system_and_plain_custom_names():
    sys_f = ExtraField(
        id="activityType", contentType="RefLinkField", name="activityType", isSystem=True
    )
    emp_f = ExtraField(
        id="10001", contentType="StringField", name="WorkSchedule", isSystem=False, maxLength=0
    )
    refset = ExtraField(id="10002", contentType="RefSetField", name="Category1CustomFieldRefs")
    fallback_id = ExtraField(id="customOnly", contentType="StringField")

    assert sys_f.is_custom is False
    assert emp_f.is_custom is True and emp_f.max_length == 0
    assert refset.is_custom is True and refset.is_multi_value is True
    assert fallback_id.wire_name == "customOnly"
    assert fallback_id.is_custom is False


def test_calculated_field_registry_and_card_editability_fields():
    calc = CalculatedField.model_validate(
        {
            "id": 7,
            "contentType": "CalculatedField",
            "subject": {"contentType": "Task", "id": 10},
            "fieldName": "Category1CustomFieldSum",
            "strategy": "hierarchy_sum",
        }
    )
    assert calc.field_name == "Category1CustomFieldSum"
    assert calc.strategy == "hierarchy_sum"
    assert ContentType.EXTRA_FIELD == "ExtraField"
    assert ContentType.CALCULATED_FIELD == "CalculatedField"
    assert content_type_for("extraFields") == "ExtraField"
    assert "calculatedField" in ENTITY_REGISTRY

    deal = Deal.model_validate(
        {"id": 1, "editableFields": ["name", "Category1CustomFieldA"], "visibleFields": ["name"]}
    )
    assert deal.editable_fields == ["name", "Category1CustomFieldA"]
    assert deal.visible_fields == ["name"]

    task = Task.model_validate(
        {
            "id": 2,
            "editableFields": [],
            "responsibleCanEditExtFields": True,
            "executorsCanEditExtFields": False,
            "auditorsCanEditExtFields": False,
        }
    )
    assert task.editable_fields == []
    assert task.responsible_can_edit_ext_fields is True

    project = Project.model_validate(
        {"id": 3, "editableFields": ["name"], "auditorsCanEditExtFields": True}
    )
    assert project.editable_fields == ["name"]
    assert project.auditors_can_edit_ext_fields is True
