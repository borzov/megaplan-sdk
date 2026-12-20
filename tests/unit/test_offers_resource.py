"""Catalog, hierarchy and wire-level tests for product and service requests."""

import json
from typing import Any
from urllib.parse import unquote

import httpx
import pytest

from megaplan_sdk import MegaplanClient

CATEGORY = {"id": "3", "contentType": "OfferCategory", "name": "Services"}
PRICE = {"contentType": "Money", "currency": "RUB", "value": 79.99, "valueInMain": 79.99}
DATA = {"name": "Delivery", "price": PRICE, "category": CATEGORY, "type": "service"}
CARD = dict(
    DATA,
    contentType="Offer",
    id="7",
    priceWithoutTax=PRICE,
    tax={"contentType": "Tax", "id": "5", "rate": 10},
)
FIELD = {"id": "sku", "name": "article", "contentType": "StringField"}


@pytest.fixture
async def offers(megaplan_api):
    async with MegaplanClient(megaplan_api.base_url, access_token="dummy") as sdk:
        yield sdk.offers


def query(request: httpx.Request) -> dict[str, Any]:
    params = json.loads(unquote(request.url.query.decode()))
    assert isinstance(params, dict)
    return params


async def test_catalogue_search_preserves_filter_and_warehouse(offers, megaplan_api):
    route = megaplan_api.get("offer", data=[CARD])
    warehouse = {"contentType": "Warehouse", "id": 9}
    saved = {"contentType": "OfferFilter", "id": "services"}
    (item,) = await offers.list(
        q="Delivery", filter=saved, warehouse=warehouse, page_after=2, limit=10, fields=["price"]
    )
    assert item.category.id == 3 and item.price.value == 79.99 and item.tax.rate == 10
    assert query(route.calls[0].request) == {
        "q": "Delivery",
        "filter": saved,
        "warehouse": warehouse,
        "pageAfter": {"contentType": "Offer", "id": 2},
        "limit": 10,
        "fields": ["price"],
    }
    with pytest.raises(ValueError):
        await offers.list(limit=0)
    assert route.call_count == 1


async def test_catalogue_iterate(offers, megaplan_api):
    route = megaplan_api.get("offer").mock(
        side_effect=[
            httpx.Response(200, json={"data": [CARD]}),
            httpx.Response(200, json={"data": []}),
        ]
    )
    assert [o.id async for o in offers.iterate(limit=1, q="service")] == [7]
    assert query(route.calls[1].request) == {
        "q": "service",
        "limit": 1,
        "pageAfter": {"contentType": "Offer", "id": "7"},
    }


async def test_catalogue_writes_and_get(offers, megaplan_api):
    create = megaplan_api.post("offer", data=CARD)
    assert (await offers.create(DATA)).id == 7
    assert json.loads(create.calls[0].request.content) == DATA
    megaplan_api.get("offer/7", data=CARD)
    assert (await offers.get(7)).price_without_tax.value == 79.99
    update = megaplan_api.post("offer/7", data=dict(CARD, article="007"))
    assert (await offers.update(7, {"article": "007"})).article == "007"
    assert json.loads(update.calls[0].request.content) == {"article": "007"}
    delete = megaplan_api.delete("offer/7")
    await offers.delete(7)
    assert delete.call_count == 1
    with pytest.raises(ValueError):
        await offers.update("../deal", {})


async def test_categories_and_metadata(offers, megaplan_api):
    route = megaplan_api.get("offerCategory", data=[CATEGORY])
    (category,) = await offers.get_categories(parent_id=1)
    assert category.id == 3
    assert query(route.calls[0].request)["parent"] == {"contentType": "OfferCategory", "id": 1}
    megaplan_api.get("offerCategory/3", data=CATEGORY)
    assert (await offers.get_category(3)).name == "Services"
    megaplan_api.get("offerCategory/3/parents", data=[dict(CATEGORY, id="1")])
    assert (await offers.get_category_parents(3))[0].id == 1
    megaplan_api.get("offerCategory/3/fields", data=[FIELD])
    assert (await offers.get_category_fields(3))[0].name == "article"
    megaplan_api.get("offer/extraFields", data=[FIELD])
    assert (await offers.extra_fields())[0].id == "sku"
    megaplan_api.get("offerRow/extraFields", data=[dict(FIELD, id="row")])
    assert (await offers.get_row_fields())[0].id == "row"
