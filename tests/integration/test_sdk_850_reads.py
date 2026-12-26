"""Opt-in custom fields read checks. No account data is modified."""

import os
from collections.abc import AsyncIterator
from datetime import date

import pytest
import pytest_asyncio

from megaplan_sdk import DateOnly, MegaplanClient

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("MEGAPLAN_LIVE_READ_850") != "1",
        reason="Enable with MEGAPLAN_LIVE_READ_850=1 on a populated account",
    ),
]


@pytest_asyncio.fixture
async def sdk() -> AsyncIterator[MegaplanClient]:
    async with MegaplanClient(
        os.environ["MEGAPLAN_URL"],
        username=os.getenv("MEGAPLAN_USERNAME"),
        password=os.getenv("MEGAPLAN_PASSWORD"),
        access_token=os.getenv("MEGAPLAN_ACCESS_TOKEN"),
    ) as client:
        yield client


async def test_extra_field_card_and_calculated_list(sdk: MegaplanClient) -> None:
    task_fields = await sdk.tasks.extra_fields()
    numeric_ids = [int(f.id) for f in task_fields if str(f.id).isdigit()]
    if numeric_ids:
        got = await sdk.extra_fields.get(numeric_ids[0])
        assert str(got.id) == str(numeric_ids[0])
    calculated = await sdk.extra_fields.list_calculated()
    assert isinstance(calculated, list)


async def test_task_and_deal_extra_fields_read(sdk: MegaplanClient) -> None:
    tasks = await sdk.tasks.list(limit=1)
    if tasks:
        task_values = await sdk.tasks.get_extra_fields(tasks[0].id)
        assert isinstance(task_values, dict)

    deals = await sdk.deals.list(limit=5)
    if not deals:
        pytest.skip("Requires a visible deal")
    for deal in deals:
        deal_values = await sdk.deals.get_extra_fields(deal.id)
        assert isinstance(deal_values, dict)
        for val in deal_values.values():
            if isinstance(val, DateOnly):
                cal = val.to_calendar_date()
                if val.year is not None and val.month is not None and val.day is not None:
                    assert isinstance(cal, date)


async def test_employee_warehouse_payer_extra_fields_read(sdk: MegaplanClient) -> None:
    employees = await sdk.employees.list(limit=1)
    if employees:
        assert isinstance(await sdk.employees.get_extra_fields(employees[0].id), dict)

    warehouses = await sdk.warehouses.list(limit=1)
    if warehouses:
        assert isinstance(await sdk.warehouses.get_extra_fields(warehouses[0].id), dict)

    payers = await sdk.payers.list(limit=10)
    for payer in payers:
        if payer.country is not None and payer.type in ("Legal", "Natural"):
            assert isinstance(await sdk.payers.get_extra_fields(payer.id), dict)
            break


async def test_related_deals_extra_fields_read(sdk: MegaplanClient) -> None:
    tasks = await sdk.tasks.list(limit=1)
    if tasks:
        assert isinstance(await sdk.tasks.get_deals_extra_fields(tasks[0].id), list)

    projects = await sdk.projects.list(limit=1)
    if projects:
        assert isinstance(await sdk.projects.get_deals_extra_fields(projects[0].id), list)

    companies = await sdk.contractors.list(limit=1)
    if companies:
        assert isinstance(await sdk.contractors.get_deals_extra_fields(companies[0].id), list)
        if companies[0].content_type == "ContractorCompany":
            assert isinstance(
                await sdk.contractors.get_deals_extra_fields(
                    companies[0].id, content_type="ContractorCompany"
                ),
                list,
            )
