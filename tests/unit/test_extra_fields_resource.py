"""Tests for ExtraFieldsResource (client.extra_fields) and calculated fields CRUD."""

import json
from urllib.parse import unquote

import httpx
import pytest

from megaplan_sdk import (
    CLEAR,
    CalculatedField,
    ExtraField,
    ExtraFieldSchema,
    ExtraFieldsResource,
    FieldSetting,
    MegaplanClient,
    ServerError,
)
from megaplan_sdk.models.base import BaseEntity


@pytest.fixture
async def sdk(megaplan_api):
    async with MegaplanClient(megaplan_api.base_url, max_retries=3) as client:
        yield client


def _query(request: httpx.Request) -> dict:
    return json.loads(unquote(request.url.query.decode()))


async def test_generic_extra_field_crud_and_cache_invalidation(sdk, megaplan_api):
    assert isinstance(sdk.extra_fields, ExtraFieldsResource)
    assert CLEAR is not None and ExtraFieldSchema is not None and FieldSetting is not None

    field_payload = {
        "id": "1000703",
        "contentType": "EnumField",
        "name": "Category130CustomFieldPrioritet",
        "hrName": "Приоритет",
        "enumValues": ["Low", "High"],
        "isSystem": False,
    }
    megaplan_api.get("extraFields/1000703", data=field_payload)
    got = await sdk.extra_fields.get(1000703)
    assert isinstance(got, ExtraField) and got.id == "1000703"

    sdk._cache.set("ExtraField", "task", [got])
    create_route = megaplan_api.post("extraFields", data=field_payload)
    created = await sdk.extra_fields.create({"contentType": "EnumField", "hrName": "Приоритет"})
    assert created.name == "Category130CustomFieldPrioritet"
    assert create_route.call_count == 1
    assert sdk._cache.get("ExtraField", "task") is None

    sdk._cache.set("ExtraField", "task", [got])
    update_route = megaplan_api.post("extraFields/1000703", data=field_payload)
    updated = await sdk.extra_fields.update(1000703, {"hrName": "Важность"})
    assert updated.id == "1000703"
    assert json.loads(update_route.calls[0].request.content) == {"hrName": "Важность"}
    assert sdk._cache.get("ExtraField", "task") is None

    sdk._cache.set("ExtraField", "task", [got])
    del_route = megaplan_api.delete("extraFields/1000703", data={})
    await sdk.extra_fields.delete(1000703)
    assert del_route.call_count == 1
    assert sdk._cache.get("ExtraField", "task") is None

    # Verify no retry on 500
    fail = megaplan_api.router.post(f"{megaplan_api.base_url}/api/v3/extraFields/999").mock(
        return_value=httpx.Response(500, json={"meta": {"status": 500, "errors": []}})
    )
    with pytest.raises(ServerError):
        await sdk.extra_fields.update(999, {"hrName": "Fail"})
    assert fail.call_count == 1


@pytest.mark.parametrize(
    "entity_type",
    [
        "task",
        "project",
        "deal",
        "contractorCompany",
        "contractorHuman",
        "employee",
        "offer",
        "warehouse",
    ],
)
async def test_entity_scoped_extra_field_create_and_delete_all_8_entities(
    sdk, megaplan_api, entity_type
):
    payload = {
        "id": "555",
        "contentType": "StringField",
        "name": "Category1CustomFieldDemo",
        "hrName": "Demo",
        "isSystem": False,
    }
    sdk._cache.set("ExtraField", entity_type, [ExtraField.model_validate(payload)])
    post_route = megaplan_api.post(f"{entity_type}/extraFields/12", data=[payload])
    created = await sdk.extra_fields.create_for_entity(
        entity_type, 12, {"contentType": "StringField", "hrName": "Demo"}
    )
    assert len(created) == 1 and created[0].id == "555"
    assert post_route.call_count == 1
    assert sdk._cache.get("ExtraField", entity_type) is None

    sdk._cache.set("ExtraField", entity_type, [ExtraField.model_validate(payload)])
    del_route = megaplan_api.delete(f"{entity_type}/extraFields/555", data=payload)
    deleted = await sdk.extra_fields.delete_for_entity(entity_type, 555)
    assert deleted.id == "555" and del_route.call_count == 1
    assert sdk._cache.get("ExtraField", entity_type) is None


async def test_entity_scoped_validation_errors(sdk):
    with pytest.raises(ValueError, match="entity_type"):
        await sdk.extra_fields.create_for_entity("invoice", 1, {})  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="entity_type"):
        await sdk.extra_fields.delete_for_entity("invoice", 1)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        await sdk.extra_fields.get(0)
    with pytest.raises(ValueError):
        await sdk.extra_fields.create_for_entity("task", -1, {})


async def test_calculated_fields_crud(sdk, megaplan_api):
    calc_payload = {
        "id": 7,
        "contentType": "CalculatedField",
        "subject": {"contentType": "Task", "id": 10},
        "fieldName": "Category1CustomFieldSum",
        "strategy": "hierarchy_sum",
    }
    list_route = megaplan_api.get("calculatedField", data=[calc_payload])
    items = await sdk.extra_fields.list_calculated(subject=BaseEntity(contentType="Task", id=10))
    assert len(items) == 1 and isinstance(items[0], CalculatedField)
    assert _query(list_route.calls[0].request)["subject"] == {"contentType": "Task", "id": 10}

    megaplan_api.get("calculatedField/7", data=calc_payload)
    got = await sdk.extra_fields.get_calculated(7)
    assert got.field_name == "Category1CustomFieldSum"

    sdk._cache.set("Task", 10, {"id": 10})
    sdk._cache.set("Project", 20, {"id": 20})
    post_route = megaplan_api.post("calculatedField/7", data=calc_payload)
    created = await sdk.extra_fields.create_calculated(7, calc_payload)
    assert created.id == 7 and post_route.call_count == 1
    assert sdk._cache.get("Task", 10) is None
    assert sdk._cache.get("Project", 20) is None

    sdk._cache.set("Task", 10, {"id": 10})
    del_route = megaplan_api.delete("calculatedField/7", data={})
    await sdk.extra_fields.delete_calculated(7)
    assert del_route.call_count == 1
    assert sdk._cache.get("Task", 10) is None


async def test_delete_methods_do_not_retry_on_500(sdk, megaplan_api):
    r1 = megaplan_api.router.delete(f"{megaplan_api.base_url}/api/v3/extraFields/901").mock(
        return_value=httpx.Response(500, json={"meta": {"status": 500, "errors": []}})
    )
    with pytest.raises(ServerError):
        await sdk.extra_fields.delete(901)
    assert r1.call_count == 1

    r2 = megaplan_api.router.delete(f"{megaplan_api.base_url}/api/v3/task/extraFields/902").mock(
        return_value=httpx.Response(500, json={"meta": {"status": 500, "errors": []}})
    )
    with pytest.raises(ServerError):
        await sdk.extra_fields.delete_for_entity("task", 902)
    assert r2.call_count == 1

    r3 = megaplan_api.router.delete(f"{megaplan_api.base_url}/api/v3/calculatedField/903").mock(
        return_value=httpx.Response(500, json={"meta": {"status": 500, "errors": []}})
    )
    with pytest.raises(ServerError):
        await sdk.extra_fields.delete_calculated(903)
    assert r3.call_count == 1
