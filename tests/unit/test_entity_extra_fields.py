"""Tests for custom field value management across all 8 resources and related deal field routes."""

import json
from datetime import date
from urllib.parse import unquote

import httpx
import pytest

from megaplan_sdk import MegaplanClient, ServerError
from megaplan_sdk.extra_fields import CLEAR
from megaplan_sdk.models.common import DateOnly


def _query(request: httpx.Request) -> dict:
    return json.loads(unquote(request.url.query.decode()))


@pytest.fixture
async def sdk(megaplan_api):
    async with MegaplanClient(megaplan_api.base_url, max_retries=3) as client:
        yield client


async def test_tasks_projects_employees_warehouses_get_set_clear_extra_fields(sdk, megaplan_api):
    # Task
    t_schema = megaplan_api.get(
        "task/extraFields",
        data=[
            {
                "id": "1001",
                "contentType": "EnumField",
                "name": "Category130CustomFieldPrioritet",
                "hrName": "Приоритет",
                "enumValues": ["Low", "High"],
                "newValuesAllowed": False,
                "isSystem": False,
            }
        ],
    )
    megaplan_api.get(
        "task/10",
        data={
            "id": 10,
            "contentType": "Task",
            "Category130CustomFieldPrioritet": "Low",
        },
    )
    values = await sdk.tasks.get_extra_fields(10)
    assert values == {"Category130CustomFieldPrioritet": "Low"}

    t_post = megaplan_api.post(
        "task/10",
        data={"id": 10, "contentType": "Task", "Category130CustomFieldPrioritet": "High"},
    )
    updated_task = await sdk.tasks.set_extra_fields(10, {"Приоритет": "High"}, by_hr_name=True)
    assert updated_task.id == 10
    assert json.loads(t_post.calls[0].request.content) == {
        "Category130CustomFieldPrioritet": "High"
    }
    # Schema was cached across get_extra_fields and set_extra_fields
    assert t_schema.call_count == 1

    cleared_task = await sdk.tasks.clear_extra_fields(10, ["Category130CustomFieldPrioritet"])
    assert cleared_task.id == 10
    assert json.loads(t_post.calls[1].request.content) == {"Category130CustomFieldPrioritet": ""}

    # Project
    megaplan_api.get(
        "project/extraFields",
        data=[
            {
                "id": "2001",
                "contentType": "StringField",
                "name": "Category200CustomFieldCode",
                "isSystem": False,
            }
        ],
    )
    megaplan_api.get(
        "project/20",
        data={"id": 20, "contentType": "Project", "Category200CustomFieldCode": "PRJ-1"},
    )
    assert await sdk.projects.get_extra_fields(20) == {"Category200CustomFieldCode": "PRJ-1"}
    p_post = megaplan_api.post("project/20", data={"id": 20, "contentType": "Project"})
    await sdk.projects.set_extra_fields(20, {"Category200CustomFieldCode": "PRJ-2"})
    assert json.loads(p_post.calls[0].request.content) == {"Category200CustomFieldCode": "PRJ-2"}
    await sdk.projects.clear_extra_fields(20, ["Category200CustomFieldCode"])
    assert json.loads(p_post.calls[1].request.content) == {"Category200CustomFieldCode": ""}

    # Employee (non-Category* custom name with maxLength=0)
    megaplan_api.get(
        "employee/extraFields",
        data=[
            {
                "id": "3001",
                "contentType": "StringField",
                "name": "WorkSchedule",
                "maxLength": 0,
                "isSystem": False,
            }
        ],
    )
    megaplan_api.get(
        "employee/30",
        data={"id": 30, "contentType": "Employee", "WorkSchedule": "5/2"},
    )
    assert await sdk.employees.get_extra_fields(30) == {"WorkSchedule": "5/2"}
    e_post = megaplan_api.post("employee/30", data={"id": 30, "contentType": "Employee"})
    await sdk.employees.set_extra_fields(30, {"WorkSchedule": "remote"})
    assert json.loads(e_post.calls[0].request.content) == {"WorkSchedule": "remote"}
    await sdk.employees.clear_extra_fields(30, ["WorkSchedule"])
    assert json.loads(e_post.calls[1].request.content) == {"WorkSchedule": ""}

    # Warehouse (non-Category* custom name)
    megaplan_api.get(
        "warehouse/extraFields",
        data=[
            {
                "id": "4001",
                "contentType": "StringField",
                "name": "Address",
                "maxLength": 0,
                "isSystem": False,
            }
        ],
    )
    megaplan_api.get(
        "warehouse/40",
        data={"id": 40, "contentType": "Warehouse", "Address": "Main st"},
    )
    assert await sdk.warehouses.get_extra_fields(40) == {"Address": "Main st"}
    w_post = megaplan_api.post("warehouse/40", data={"id": 40, "contentType": "Warehouse"})
    await sdk.warehouses.set_extra_fields(40, {"Address": "Second st"})
    assert json.loads(w_post.calls[0].request.content) == {"Address": "Second st"}
    await sdk.warehouses.clear_extra_fields(40, ["Address"])
    assert json.loads(w_post.calls[1].request.content) == {"Address": ""}


async def test_deals_extra_fields_uses_program_schema_and_editable_fields(sdk, megaplan_api):
    # Global deal/extraFields is empty on real accounts; custom fields live in program/{id}/fields
    megaplan_api.get("deal/extraFields", data=[])
    megaplan_api.get(
        "program/14/fields",
        data=[
            {"id": "1", "contentType": "StringField", "name": "name", "isSystem": True},
            {
                "id": "1000782",
                "contentType": "DateField",
                "name": "Category1000061CustomFieldDogovor",
                "isSystem": False,
            },
            {
                "id": "1000779",
                "contentType": "StringField",
                "name": "Category1000061CustomFieldLocked",
                "isSystem": False,
            },
        ],
    )
    deal_get = megaplan_api.get(
        "deal/10",
        data={
            "id": 10,
            "contentType": "Deal",
            "program": {"contentType": "Program", "id": 14},
            "editableFields": ["name", "Category1000061CustomFieldDogovor"],
            "Category1000061CustomFieldDogovor": {
                "contentType": "DateOnly",
                "year": 2026,
                "month": 0,
                "day": 15,
            },
        },
    )

    vals = await sdk.deals.get_extra_fields(10)
    assert isinstance(vals["Category1000061CustomFieldDogovor"], DateOnly)
    assert vals["Category1000061CustomFieldDogovor"].to_calendar_date() == date(2026, 1, 15)

    # Attempting to edit field outside deal.editableFields fails before POST
    with pytest.raises(ValueError, match="editable"):
        await sdk.deals.set_extra_fields(10, {"Category1000061CustomFieldLocked": "x"})

    d_post = megaplan_api.post("deal/10", data={"id": 10, "contentType": "Deal"})
    calls_before = deal_get.call_count
    # Passing program_id skips extra card GET
    await sdk.deals.set_extra_fields(
        10,
        {"Category1000061CustomFieldDogovor": date(2026, 12, 31)},
        program_id=14,
    )
    assert deal_get.call_count == calls_before
    assert json.loads(d_post.calls[0].request.content) == {
        "Category1000061CustomFieldDogovor": {
            "contentType": "DateOnly",
            "year": 2026,
            "month": 11,
            "day": 31,
        }
    }

    await sdk.deals.clear_extra_fields(10, ["Category1000061CustomFieldDogovor"], program_id=14)
    assert json.loads(d_post.calls[1].request.content) == {
        "Category1000061CustomFieldDogovor": None
    }


async def test_deals_add_and_remove_extra_field_employee(sdk, megaplan_api):
    sdk._cache.set("Deal", 10, {"id": 10})
    add_route = megaplan_api.post(
        "deal/10/Category1000075CustomFieldRazborLidov",
        data={"id": 10, "contentType": "Deal"},
    )
    deal = await sdk.deals.add_extra_field_employee(10, "Category1000075CustomFieldRazborLidov", 5)
    assert deal.id == 10
    assert json.loads(add_route.calls[0].request.content) == {"contentType": "Employee", "id": 5}
    assert sdk._cache.get("Deal", 10) is None

    sdk._cache.set("Deal", 10, {"id": 10})
    del_route = megaplan_api.delete(
        "deal/10/Category1000075CustomFieldRazborLidov/5",
        data={"id": 10, "contentType": "Deal"},
    )
    deal2 = await sdk.deals.remove_extra_field_employee(
        10, "Category1000075CustomFieldRazborLidov", 5
    )
    assert deal2.id == 10 and del_route.call_count == 1
    assert sdk._cache.get("Deal", 10) is None

    # No retry on 500
    fail_route = megaplan_api.router.post(
        f"{megaplan_api.base_url}/api/v3/deal/11/Category1CustomFieldEmp"
    ).mock(return_value=httpx.Response(500, json={"meta": {"status": 500, "errors": []}}))
    with pytest.raises(ServerError):
        await sdk.deals.add_extra_field_employee(11, "Category1CustomFieldEmp", 5)
    assert fail_route.call_count == 1

    # Invalid extra_field_name rejected before HTTP
    for bad in ("", "   ", "../evil", "a/b", "a\\b"):
        with pytest.raises(ValueError):
            await sdk.deals.add_extra_field_employee(10, bad, 5)
        with pytest.raises(ValueError):
            await sdk.deals.remove_extra_field_employee(10, bad, 5)


async def test_contractors_payers_offers_extra_fields_resolution(sdk, megaplan_api):
    # Contractor: subtype resolution -> contractorCompany
    megaplan_api.get(
        "contractor/50",
        data={
            "id": 50,
            "contentType": "ContractorCompany",
            "Category50CustomFieldTier": "Gold",
        },
    )
    megaplan_api.get(
        "contractorCompany/50",
        data={
            "id": 50,
            "contentType": "ContractorCompany",
            "Category50CustomFieldTier": "Gold",
        },
    )
    megaplan_api.get(
        "contractorCompany/extraFields",
        data=[
            {
                "id": "5001",
                "contentType": "StringField",
                "name": "Category50CustomFieldTier",
                "isSystem": False,
            }
        ],
    )
    assert await sdk.contractors.get_extra_fields(50) == {"Category50CustomFieldTier": "Gold"}
    c_post = megaplan_api.post(
        "contractorCompany/50",
        data={"id": 50, "contentType": "ContractorCompany"},
    )
    updated_c = await sdk.contractors.set_extra_fields(
        50,
        {"Category50CustomFieldTier": "Platinum"},
        content_type="ContractorCompany",
    )
    assert updated_c.id == 50
    assert json.loads(c_post.calls[0].request.content) == {
        "Category50CustomFieldTier": "Platinum",
        "contentType": "ContractorCompany",
    }
    await sdk.contractors.clear_extra_fields(
        50, ["Category50CustomFieldTier"], content_type="ContractorCompany"
    )
    assert json.loads(c_post.calls[1].request.content) == {
        "Category50CustomFieldTier": "",
        "contentType": "ContractorCompany",
    }

    # Payer: resolves country/type from card and fetches /payer/extraFields/RU/Legal
    megaplan_api.get(
        "payer/60",
        data={
            "id": 60,
            "contentType": "Payer",
            "type": "Legal",
            "country": {"contentType": "Country", "id": "RU"},
            "Category715CustomFieldFioPodpisanta": "Ivanov",
        },
    )
    megaplan_api.get(
        "payer/extraFields/RU/Legal",
        data=[
            {"id": "inn", "contentType": "StringField", "name": "inn", "isSystem": True},
            {
                "id": "7151",
                "contentType": "StringField",
                "name": "Category715CustomFieldFioPodpisanta",
                "isSystem": False,
            },
        ],
    )
    assert await sdk.payers.get_extra_fields(60) == {
        "Category715CustomFieldFioPodpisanta": "Ivanov"
    }
    p_post = megaplan_api.post("payer/60", data={"id": 60, "contentType": "Payer"})
    await sdk.payers.set_extra_fields(
        60,
        {"Category715CustomFieldFioPodpisanta": "Petrov"},
        country="RU",
        payer_type="Legal",
    )
    assert json.loads(p_post.calls[0].request.content) == {
        "Category715CustomFieldFioPodpisanta": "Petrov",
        "contentType": "Payer",
    }
    await sdk.payers.clear_extra_fields(
        60, ["Category715CustomFieldFioPodpisanta"], country="RU", payer_type="Legal"
    )
    assert json.loads(p_post.calls[1].request.content) == {
        "Category715CustomFieldFioPodpisanta": "",
        "contentType": "Payer",
    }

    # Offer: merges /offer/extraFields and /offerCategory/{id}/fields
    megaplan_api.get("offer/extraFields", data=[])
    megaplan_api.get(
        "offerCategory/7/fields",
        data=[
            {
                "id": "7001",
                "contentType": "FloatField",
                "name": "Category7CustomFieldWeight",
                "isSystem": False,
            }
        ],
    )
    megaplan_api.get(
        "offer/70",
        data={
            "id": 70,
            "contentType": "Offer",
            "category": {"contentType": "OfferCategory", "id": 7},
            "Category7CustomFieldWeight": 2.5,
        },
    )
    assert await sdk.offers.get_extra_fields(70) == {"Category7CustomFieldWeight": 2.5}
    o_post = megaplan_api.post("offer/70", data={"id": 70, "contentType": "Offer"})
    await sdk.offers.set_extra_fields(70, {"Category7CustomFieldWeight": 3.0}, category_id=7)
    assert json.loads(o_post.calls[0].request.content) == {"Category7CustomFieldWeight": 3.0}
    await sdk.offers.clear_extra_fields(70, ["Category7CustomFieldWeight"], category_id=7)
    assert json.loads(o_post.calls[1].request.content) == {"Category7CustomFieldWeight": None}


async def test_related_deals_extra_fields_all_six_routes(sdk, megaplan_api):
    sample = [
        {
            "id": "1000818",
            "contentType": "StringField",
            "name": "Category1000067CustomFieldKodSdelki",
            "isSystem": False,
        }
    ]
    routes = [
        (
            "task/1/deals/extraFields",
            lambda: sdk.tasks.get_deals_extra_fields(1, field_names=["a"], q="kod"),
        ),
        (
            "project/2/deals/extraFields",
            lambda: sdk.projects.get_deals_extra_fields(2, field_names=["a"]),
        ),
        ("todo/3/deals/extraFields", lambda: sdk.todos.get_deals_extra_fields(3, q="kod")),
        ("contractor/4/deals/extraFields", lambda: sdk.contractors.get_deals_extra_fields(4)),
        (
            "contractorCompany/5/deals/extraFields",
            lambda: sdk.contractors.get_deals_extra_fields(5, content_type="ContractorCompany"),
        ),
        (
            "contractorHuman/6/deals/extraFields",
            lambda: sdk.contractors.get_deals_extra_fields(6, content_type="ContractorHuman"),
        ),
    ]
    for path, call in routes:
        r = megaplan_api.get(path, data=sample)
        result = await call()
        assert len(result) == 1 and result[0].name == "Category1000067CustomFieldKodSdelki"
        assert r.call_count == 1
    assert _query(megaplan_api.router.routes[0].calls[0].request)["fieldNames"] == ["a"]


async def test_set_extra_fields_validate_false_passes_raw_payload(sdk, megaplan_api):
    post = megaplan_api.post("task/99", data={"id": 99, "contentType": "Task"})
    await sdk.tasks.set_extra_fields(99, {"CustomRaw": 123, "ClearMe": CLEAR}, validate=False)
    assert json.loads(post.calls[0].request.content) == {"CustomRaw": 123, "ClearMe": None}


async def test_deals_remove_extra_field_employee_does_not_retry_on_500(sdk, megaplan_api):
    fail_del = megaplan_api.router.delete(
        f"{megaplan_api.base_url}/api/v3/deal/12/Category1CustomFieldEmp/5"
    ).mock(return_value=httpx.Response(500, json={"meta": {"status": 500, "errors": []}}))
    with pytest.raises(ServerError):
        await sdk.deals.remove_extra_field_employee(12, "Category1CustomFieldEmp", 5)
    assert fail_del.call_count == 1


async def test_contractors_get_extra_fields_rejects_unknown_subtype(sdk, megaplan_api):
    megaplan_api.get(
        "contractor/55",
        data={"id": 55, "contentType": "Contractor", "name": "Abstract"},
    )
    with pytest.raises(ValueError, match="ContractorCompany|ContractorHuman|subtype"):
        await sdk.contractors.get_extra_fields(55)
