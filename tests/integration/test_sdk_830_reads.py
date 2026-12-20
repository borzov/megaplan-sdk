"""Opt-in commercial API checks. No account data is modified."""

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

from megaplan_sdk import MegaplanClient

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("MEGAPLAN_LIVE_READ_830") != "1",
        reason="Enable with MEGAPLAN_LIVE_READ_830=1 on a populated account",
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


async def test_invoice_and_lines(sdk: MegaplanClient) -> None:
    invoices = await sdk.invoices.list(limit=1)
    if not invoices:
        pytest.skip("Requires a visible invoice")
    card = await sdk.invoices.get(invoices[0].id)
    assert card.id == invoices[0].id
    rows = await sdk.invoices.get_rows(card.id)
    if card.rows_count is not None:
        assert len(rows) == card.rows_count


async def test_invoice_dictionaries(sdk: MegaplanClient) -> None:
    for entries in (await sdk.invoices.get_template(), await sdk.invoices.get_real_accounts()):
        assert len({entry.id for entry in entries}) == len(entries)
    variables = await sdk.invoices.get_template_variables(only_for_file_name=True)
    assert all(variable.name for variable in variables)


async def test_catalogue_and_hierarchy(sdk: MegaplanClient) -> None:
    items = await sdk.offers.list(limit=2)
    if not items:
        pytest.skip("Requires a visible product or service")
    sample = await sdk.offers.get(items[0].id)
    assert sample.id == items[0].id
    if sample.category:
        category = await sdk.offers.get_category(sample.category.id)
        assert category.id == sample.category.id
        assert all(p.id != category.id for p in await sdk.offers.get_category_parents(category.id))
        await sdk.offers.get_category_fields(category.id)
    await sdk.offers.extra_fields()
    await sdk.offers.get_row_fields()


async def test_deal_links(sdk: MegaplanClient) -> None:
    deals = await sdk.deals.list(limit=1)
    if not deals:
        pytest.skip("Requires a visible deal")
    details = await sdk.deals.get_full_details(
        deals[0].id, include_invoices=True, include_tags=True
    )
    assert details.linked_invoices is not None and details.assigned_tags is not None
    assert all(i.deal is None or i.deal.id == deals[0].id for i in details.linked_invoices)
