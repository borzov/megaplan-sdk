"""Opt-in warehouse and finance checks. No account data is modified."""

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

from megaplan_sdk import MegaplanClient

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("MEGAPLAN_LIVE_READ_840") != "1",
        reason="Enable with MEGAPLAN_LIVE_READ_840=1 on a populated account",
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


async def test_stock_catalogues(sdk: MegaplanClient) -> None:
    warehouses = await sdk.warehouses.list(limit=1)
    if not warehouses:
        pytest.skip("Requires a visible warehouse")
    assert (await sdk.warehouses.get(warehouses[0].id)).id == warehouses[0].id
    kinds = await sdk.warehouses.get_types()
    if kinds:
        assert (await sdk.warehouses.get_type(kinds[0].id)).id == kinds[0].id
    await sdk.warehouses.extra_fields()
    offers = await sdk.offers.list(limit=1)
    if offers:
        balances = await sdk.offers.get_balances(offers[0].id)
        assert all(b.offer is None or b.offer.id == offers[0].id for b in balances)


async def test_shipment_lines(sdk: MegaplanClient) -> None:
    docs = await sdk.consignments.list(limit=1)
    if not docs or docs[0].id is None:
        pytest.skip("Requires a visible consignment")
    card = await sdk.consignments.get(docs[0].id)
    assert card.id == docs[0].id
    rows = await sdk.consignments.get_rows(docs[0].id)
    if card.rows_count is not None:
        assert card.rows_count == len(rows)
    if rows:
        assert (await sdk.consignments.get_row(rows[0].id)).id == rows[0].id


async def test_finance_directories(sdk: MegaplanClient) -> None:
    accounts = await sdk.fin_accounts.list()
    assert {a.id for a in accounts} == {a.id for a in await sdk.invoices.get_real_accounts()}
    types = await sdk.fin_operations.get_types()
    assert len(types) == len({t.id for t in types})


async def test_deal_projection(sdk: MegaplanClient) -> None:
    deals = await sdk.deals.list(limit=1)
    if not deals:
        pytest.skip("Requires a visible deal")
    details = await sdk.deals.get_full_details(
        deals[0].id, include_fin_operations=True, include_consignment=True
    )
    assert details.deal.id == deals[0].id
    assert "finance_operations" in details.deal.model_fields_set
    assert "consignment" in details.deal.model_fields_set
