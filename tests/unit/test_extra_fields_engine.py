"""Tests for custom field schema indexing, validation, serialization, parsing, and clearing."""

from datetime import UTC, date, datetime, timedelta

import pytest

from megaplan_sdk.extra_fields import (
    CLEAR,
    ExtraFieldSchema,
    clear_value_for,
    extract_extra_fields,
    parse_extra_field_value,
    prepare_extra_fields_patch,
    serialize_extra_field_value,
)
from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.common import DateInterval, DateOnly, DateTime, File, Money
from megaplan_sdk.models.deal import Deal
from megaplan_sdk.models.program import ExtraField
from megaplan_sdk.models.task import Task


def _field(content_type: str, name: str = "Category1CustomFieldX", **kwargs) -> ExtraField:
    return ExtraField(id="1001", contentType=content_type, name=name, isSystem=False, **kwargs)


def test_serialize_all_scalar_types_and_bounds():
    unlimited_str = _field("StringField", "WorkSchedule", maxLength=0)
    assert (
        serialize_extra_field_value(unlimited_str, "Mon-Fri 09:00-18:00") == "Mon-Fri 09:00-18:00"
    )

    bounded_str = _field("StringField", maxLength=5)
    assert serialize_extra_field_value(bounded_str, "hello") == "hello"
    with pytest.raises(ValueError, match="maxLength"):
        serialize_extra_field_value(bounded_str, "toolong")
    with pytest.raises(ValueError, match="str"):
        serialize_extra_field_value(bounded_str, 123)

    multi_str = _field("StringField", isMultiple=True, maxLength=4)
    assert serialize_extra_field_value(multi_str, ["ab", "cd"]) == ["ab", "cd"]
    with pytest.raises(ValueError, match="list"):
        serialize_extra_field_value(multi_str, "ab")
    with pytest.raises(ValueError, match="maxLength"):
        serialize_extra_field_value(multi_str, ["ab", "toolong"])

    int_f = _field("IntegerField", minValue=1, maxValue=10)
    assert serialize_extra_field_value(int_f, 5) == 5
    with pytest.raises(ValueError, match="minValue"):
        serialize_extra_field_value(int_f, 0)
    with pytest.raises(ValueError, match="maxValue"):
        serialize_extra_field_value(int_f, 11)

    bigint_f = _field("BigIntField")
    assert serialize_extra_field_value(bigint_f, 10**14) == 10**14

    float_f = _field("FloatField", minValue=0, maxValue=100)
    assert serialize_extra_field_value(float_f, 12) == 12
    assert serialize_extra_field_value(float_f, 12.5) == 12.5
    with pytest.raises(ValueError, match="maxValue"):
        serialize_extra_field_value(float_f, 100.1)

    rating_f = _field("RatingField", minValue=1, maxValue=5)
    assert serialize_extra_field_value(rating_f, 4) == 4
    with pytest.raises(ValueError, match="minValue"):
        serialize_extra_field_value(rating_f, 0)

    bool_f = _field("BoolField")
    assert serialize_extra_field_value(bool_f, True) is True
    assert serialize_extra_field_value(bool_f, False) is False
    with pytest.raises(ValueError, match="bool"):
        serialize_extra_field_value(bool_f, "true")
    with pytest.raises(ValueError, match="bool"):
        serialize_extra_field_value(bool_f, 1)

    ext_f = _field("ExternalSourceField")
    assert serialize_extra_field_value(ext_f, "ext-123") == "ext-123"
    assert serialize_extra_field_value(ext_f, {"id": "1"}) == {"id": "1"}
    with pytest.raises(ValueError):
        serialize_extra_field_value(ext_f, [1, 2])

    res_f = _field("ResourceField", unitName="hours")
    assert serialize_extra_field_value(res_f, 2.5) == 2.5
    assert serialize_extra_field_value(res_f, {"value": 2}) == {"value": 2}


def test_rejects_bool_as_number_and_non_finite_floats():
    for ct in (
        "IntegerField",
        "BigIntField",
        "FloatField",
        "RatingField",
        "DurationField",
        "ResourceField",
    ):
        f = _field(ct)
        with pytest.raises(ValueError):
            serialize_extra_field_value(f, True)
        with pytest.raises(ValueError):
            serialize_extra_field_value(f, False)

    money_f = _field("MoneyField")
    with pytest.raises(ValueError):
        serialize_extra_field_value(money_f, {"value": True, "currency": "RUB"})
    with pytest.raises(ValueError):
        serialize_extra_field_value(money_f, {"value": float("nan"), "currency": "RUB"})
    with pytest.raises(ValueError):
        serialize_extra_field_value(money_f, {"value": 100, "currency": ""})

    for bad in (float("nan"), float("inf"), float("-inf")):
        for ct in ("FloatField", "RatingField", "ResourceField"):
            with pytest.raises(ValueError, match="finite"):
                serialize_extra_field_value(_field(ct), bad)


def test_date_and_datetime_and_duration_serialization_and_parsing():
    date_f = _field("DateField")
    assert serialize_extra_field_value(date_f, date(2026, 1, 15)) == {
        "contentType": "DateOnly",
        "year": 2026,
        "month": 0,
        "day": 15,
    }
    assert serialize_extra_field_value(date_f, date(2026, 12, 31)) == {
        "contentType": "DateOnly",
        "year": 2026,
        "month": 11,
        "day": 31,
    }
    assert serialize_extra_field_value(date_f, "2026-03-05") == {
        "contentType": "DateOnly",
        "year": 2026,
        "month": 2,
        "day": 5,
    }
    assert serialize_extra_field_value(date_f, DateOnly(year=2026, month=0, day=1)) == {
        "contentType": "DateOnly",
        "year": 2026,
        "month": 0,
        "day": 1,
    }
    with pytest.raises(ValueError, match="month"):
        serialize_extra_field_value(date_f, DateOnly(year=2026, month=12, day=1))
    with pytest.raises(ValueError, match="month"):
        serialize_extra_field_value(
            date_f, {"contentType": "DateOnly", "year": 2026, "month": -1, "day": 1}
        )
    with pytest.raises(ValueError, match="DateField"):
        serialize_extra_field_value(date_f, datetime(2026, 1, 15, 10, 0))

    dt_f = _field("DateTimeField")
    dt = datetime(2026, 5, 1, 14, 30, tzinfo=UTC)
    assert serialize_extra_field_value(dt_f, dt) == {
        "contentType": "DateTime",
        "value": "2026-05-01T14:30:00+00:00",
    }
    assert serialize_extra_field_value(dt_f, DateTime(value="2026-05-01T14:30:00Z")) == {
        "contentType": "DateTime",
        "value": "2026-05-01T14:30:00Z",
    }
    assert serialize_extra_field_value(dt_f, "2026-05-01T14:30:00Z") == {
        "contentType": "DateTime",
        "value": "2026-05-01T14:30:00Z",
    }
    with pytest.raises(ValueError):
        serialize_extra_field_value(dt_f, "not-a-datetime")

    dur_f = _field("DurationField")
    assert serialize_extra_field_value(dur_f, timedelta(hours=2)) == {
        "contentType": "DateInterval",
        "value": 7200,
    }
    assert serialize_extra_field_value(dur_f, DateInterval(value=90)) == {
        "contentType": "DateInterval",
        "value": 90,
    }
    assert serialize_extra_field_value(dur_f, 3600) == {
        "contentType": "DateInterval",
        "value": 3600,
    }
    with pytest.raises(ValueError, match="negative"):
        serialize_extra_field_value(dur_f, timedelta(seconds=-1))
    with pytest.raises(ValueError, match="negative"):
        serialize_extra_field_value(dur_f, -5)

    money_f = _field("MoneyField")
    assert serialize_extra_field_value(money_f, Money(value=1500.5, currency="RUB")) == {
        "contentType": "Money",
        "currency": "RUB",
        "value": 1500.5,
    }
    parsed_date = parse_extra_field_value(
        date_f, {"contentType": "DateOnly", "year": 2026, "month": 0, "day": 15}
    )
    assert isinstance(parsed_date, DateOnly)
    assert parsed_date.to_calendar_date() == date(2026, 1, 15)
    assert isinstance(
        parse_extra_field_value(dt_f, {"contentType": "DateTime", "value": "2026-05-01T14:30:00Z"}),
        DateTime,
    )
    assert isinstance(
        parse_extra_field_value(dur_f, {"contentType": "DateInterval", "value": 60}),
        DateInterval,
    )
    assert isinstance(
        parse_extra_field_value(money_f, {"contentType": "Money", "value": 10, "currency": "USD"}),
        Money,
    )


def test_enum_fixed_vs_extensible_and_multiple():
    fixed = _field("EnumField", enumValues=["Low", "High"], newValuesAllowed=False)
    assert serialize_extra_field_value(fixed, "High") == "High"
    assert serialize_extra_field_value(fixed, "") == ""
    with pytest.raises(ValueError, match="Low"):
        serialize_extra_field_value(fixed, "Medium")

    required_enum = _field("EnumField", enumValues=["A"], isRequired=True)
    with pytest.raises(ValueError, match="required"):
        serialize_extra_field_value(required_enum, "")

    extensible = _field("EnumField", enumValues=["Web", "Phone"], newValuesAllowed=True)
    assert serialize_extra_field_value(extensible, "Partner") == "Partner"

    multi_enum = _field("EnumField", enumValues=["A", "B"], isMultiple=True, newValuesAllowed=False)
    assert serialize_extra_field_value(multi_enum, ["A", "B"]) == ["A", "B"]
    with pytest.raises(ValueError, match="list"):
        serialize_extra_field_value(multi_enum, "A")
    with pytest.raises(ValueError, match="A"):
        serialize_extra_field_value(multi_enum, ["A", "Z"])


def test_ref_link_single_ref_file_list_and_ref_set():
    single_ref = _field(
        "RefLinkField",
        isMultiple=False,
        refContentType=["Employee", "ContractorCompany"],
    )
    emp = BaseEntity(contentType="Employee", id=42)
    assert serialize_extra_field_value(single_ref, emp) == {"contentType": "Employee", "id": 42}
    assert serialize_extra_field_value(
        single_ref, {"contentType": "ContractorCompany", "id": "7"}
    ) == {
        "contentType": "ContractorCompany",
        "id": "7",
    }
    with pytest.raises(ValueError, match="refContentType"):
        serialize_extra_field_value(single_ref, BaseEntity(contentType="Task", id=1))

    file_list = _field(
        "RefLinkField",
        type="RefFileList",
        isMultiple=True,
        refContentType=["File"],
    )
    fobj = File(id=99, name="kp.pdf")
    assert serialize_extra_field_value(file_list, [fobj]) == [{"contentType": "File", "id": 99}]
    with pytest.raises(ValueError, match="list"):
        serialize_extra_field_value(file_list, fobj)

    ref_set = _field("RefSetField", refContentType=["Employee"])
    assert serialize_extra_field_value(ref_set, [emp]) == [{"contentType": "Employee", "id": 42}]
    with pytest.raises(ValueError, match="refContentType"):
        serialize_extra_field_value(ref_set, [{"contentType": "Deal", "id": 5}])

    parsed_files = parse_extra_field_value(
        file_list, [{"contentType": "File", "id": 99, "name": "kp.pdf"}]
    )
    assert isinstance(parsed_files[0], File)
    parsed_emp = parse_extra_field_value(single_ref, {"contentType": "Employee", "id": 42})
    assert isinstance(parsed_emp, BaseEntity)


def test_clear_semantics_and_required_protection():
    assert clear_value_for(_field("StringField")) == ""
    assert clear_value_for(_field("EnumField")) == ""
    assert clear_value_for(_field("StringField", isMultiple=True)) == []
    assert clear_value_for(_field("RefLinkField", isMultiple=True, refContentType=["File"])) == []
    assert clear_value_for(_field("RefSetField", refContentType=["Employee"])) == []
    for ct in (
        "DateField",
        "DateTimeField",
        "DurationField",
        "IntegerField",
        "FloatField",
        "BoolField",
        "MoneyField",
        "RatingField",
        "RefLinkField",
    ):
        assert clear_value_for(_field(ct)) is None
        assert serialize_extra_field_value(_field(ct), CLEAR) is None
        assert serialize_extra_field_value(_field(ct), None) is None

    assert serialize_extra_field_value(_field("StringField"), CLEAR) == ""
    assert serialize_extra_field_value(_field("StringField"), None) == ""
    assert serialize_extra_field_value(_field("RefSetField"), CLEAR) == []

    req = _field("StringField", isRequired=True)
    with pytest.raises(ValueError, match="required"):
        serialize_extra_field_value(req, CLEAR)
    with pytest.raises(ValueError, match="required"):
        serialize_extra_field_value(req, None)


def test_prepare_patch_rejects_empty_unknown_system_companion_and_uneditable():
    schema = ExtraFieldSchema(
        [
            ExtraField(
                id="1", contentType="StringField", name="name", hrName="Название", isSystem=True
            ),
            ExtraField(
                id="2",
                contentType="EnumField",
                name="Category130CustomFieldPrioritet",
                hrName="Приоритет",
                enumValues=["Low", "High"],
                isSystem=False,
            ),
            ExtraField(
                id="3",
                contentType="RatingField",
                name="Category130CustomFieldOtsenka",
                hrName="Оценка",
                isSystem=False,
            ),
            ExtraField(
                id="4",
                contentType="StringField",
                name="Category130CustomFieldDup1",
                hrName="Дубль",
                isSystem=False,
            ),
            ExtraField(
                id="5",
                contentType="StringField",
                name="Category130CustomFieldDup2",
                hrName="Дубль",
                isSystem=False,
            ),
        ]
    )

    assert schema.wire_names() == [
        "Category130CustomFieldPrioritet",
        "Category130CustomFieldOtsenka",
        "Category130CustomFieldDup1",
        "Category130CustomFieldDup2",
    ]
    assert "name" in schema.wire_names(include_system=True)
    assert len(schema.custom_only().fields) == 4

    with pytest.raises(ValueError, match="At least one"):
        prepare_extra_fields_patch({}, schema)

    # Companion read-only RatingField keys rejected
    for companion in (
        "Category130CustomFieldOtsenkaUserVote",
        "Category130CustomFieldOtsenkaVoteCount",
    ):
        with pytest.raises(ValueError, match="Unknown"):
            prepare_extra_fields_patch({companion: 5}, schema)

    # System field blocked unless allow_system=True
    with pytest.raises(ValueError, match="system"):
        prepare_extra_fields_patch({"name": "New"}, schema)
    assert prepare_extra_fields_patch({"name": "New"}, schema, allow_system=True) == {"name": "New"}

    # editable_fields guard
    with pytest.raises(ValueError, match="editable"):
        prepare_extra_fields_patch(
            {"Category130CustomFieldOtsenka": 4},
            schema,
            editable_fields=["Category130CustomFieldPrioritet"],
        )

    # hrName resolution: unambiguous works, ambiguous raises
    assert prepare_extra_fields_patch({"Приоритет": "High"}, schema, by_hr_name=True) == {
        "Category130CustomFieldPrioritet": "High"
    }
    with pytest.raises(ValueError, match="Ambiguous"):
        prepare_extra_fields_patch({"Дубль": "x"}, schema, by_hr_name=True)


def test_extract_extra_fields_typed_and_raw():
    schema = [
        ExtraField(id="1", contentType="StringField", name="name", isSystem=True),
        ExtraField(
            id="2", contentType="DateField", name="Category1CustomFieldDogovor", isSystem=False
        ),
        ExtraField(
            id="3", contentType="MoneyField", name="Category1CustomFieldBudget", isSystem=False
        ),
        ExtraField(
            id="4",
            contentType="RefLinkField",
            name="Category1CustomFieldKp",
            isMultiple=True,
            refContentType=["File"],
            isSystem=False,
        ),
        ExtraField(
            id="5", contentType="RatingField", name="Category1CustomFieldRate", isSystem=False
        ),
    ]
    deal = Deal.model_validate(
        {
            "id": 10,
            "name": "Acme",
            "Category1CustomFieldDogovor": {
                "contentType": "DateOnly",
                "year": 2026,
                "month": 0,
                "day": 15,
            },
            "Category1CustomFieldBudget": {"contentType": "Money", "value": 500, "currency": "RUB"},
            "Category1CustomFieldKp": [{"contentType": "File", "id": 7, "name": "offer.pdf"}],
            "Category1CustomFieldRate": 5,
            "Category1CustomFieldRateUserVote": 5,
            "Category1CustomFieldRateVoteCount": 1,
        }
    )

    typed = extract_extra_fields(deal, schema)
    assert set(typed.keys()) == {
        "Category1CustomFieldDogovor",
        "Category1CustomFieldBudget",
        "Category1CustomFieldKp",
        "Category1CustomFieldRate",
    }
    assert isinstance(typed["Category1CustomFieldDogovor"], DateOnly)
    assert typed["Category1CustomFieldDogovor"].to_calendar_date() == date(2026, 1, 15)
    assert isinstance(typed["Category1CustomFieldBudget"], Money)
    assert isinstance(typed["Category1CustomFieldKp"][0], File)
    assert typed["Category1CustomFieldRate"] == 5

    raw = extract_extra_fields(deal, schema, include_system=True, typed=False)
    assert raw["name"] == "Acme"
    assert isinstance(raw["Category1CustomFieldDogovor"], dict)

    # Works for Task as well when a field is absent on the card
    task = Task.model_validate({"id": 1})
    assert extract_extra_fields(task, schema) == {}


def test_required_fields_reject_empty_string_and_empty_list():
    req_str = _field("StringField", isRequired=True)
    with pytest.raises(ValueError, match="required"):
        serialize_extra_field_value(req_str, "")

    req_multi_str = _field("StringField", isMultiple=True, isRequired=True)
    with pytest.raises(ValueError, match="required"):
        serialize_extra_field_value(req_multi_str, [])

    req_multi_enum = _field("EnumField", enumValues=["A"], isMultiple=True, isRequired=True)
    with pytest.raises(ValueError, match="required"):
        serialize_extra_field_value(req_multi_enum, [])

    req_files = _field("RefLinkField", isMultiple=True, refContentType=["File"], isRequired=True)
    with pytest.raises(ValueError, match="required"):
        serialize_extra_field_value(req_files, [])

    req_refset = _field("RefSetField", refContentType=["Employee"], isRequired=True)
    with pytest.raises(ValueError, match="required"):
        serialize_extra_field_value(req_refset, [])


def test_parse_ref_item_handles_non_numeric_string_ids():
    country_ref = _field("RefLinkField", refContentType=["Country"])
    raw_country = {"contentType": "Country", "id": "RU", "name": "Russia"}
    assert parse_extra_field_value(country_ref, raw_country) == raw_country

    multi_ref = _field("RefSetField", refContentType=["Country", "Employee"])
    parsed = parse_extra_field_value(
        multi_ref, [raw_country, {"contentType": "Employee", "id": "42", "name": "Ann"}]
    )
    assert parsed[0] == raw_country
    assert isinstance(parsed[1], BaseEntity) and parsed[1].id == 42
