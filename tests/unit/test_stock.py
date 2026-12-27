"""Warehouse and consignment contracts from the API v3 RAML."""

import json
from typing import Any
from urllib.parse import unquote

import httpx
import pytest

from megaplan_sdk import ServerError

WAREHOUSE = {
    "id": "3",
    "contentType": "Warehouse",
    "isActive": True,
    "type": {"id": "6", "contentType": "WarehouseType"},
}
OFFER = {"contentType": "Offer", "id": 9}
ROW = {"contentType": "ConsignmentRow", "offer": OFFER, "quantity": 1.5}
SHIPMENT: dict[str, Any] = {
    "contentType": "Consignment",
    "id": "5",
    "type": "expense",
    "state": "reserved",
    "warehouse": WAREHOUSE,
    "rows": [dict(ROW, id="7")],
    "deal": {"contentType": "Deal", "id": 8},
}


def query(request: httpx.Request) -> dict[str, Any]:
    params = json.loads(unquote(request.url.query.decode()))
    assert isinstance(params, dict)
    return params


async def test_lookup_and_inventory(sdk, megaplan_api):
    w = sdk.warehouses
    route = megaplan_api.get("warehouse", data=[WAREHOUSE])
    assert (await w.list(q="A", offer_id=9, page_after=2))[0].is_active
    params = query(route.calls[0].request)
    assert params["q"] == "A" and params["offer"] == OFFER
    assert params["pageAfter"] == {"contentType": "Warehouse", "id": 2}
    assert [v.id async for v in w.iterate(offer_id=9)] == [3]
    assert query(route.calls[1].request)["offer"] == OFFER
    megaplan_api.get("warehouse/3", data=WAREHOUSE)
    assert (await w.get(3)).type.id == 6
    megaplan_api.get("warehouseType", data=[WAREHOUSE["type"]])
    megaplan_api.get("warehouseType/6", data=WAREHOUSE["type"])
    assert await w.get_types() == [await w.get_type(6)]
    megaplan_api.get("warehouse/extraFields", data=[{"contentType": "StringField", "id": "custom"}])
    assert (await w.extra_fields())[0].id == "custom"
    balance = {
        "id": "3:9",
        "contentType": "WarehouseBalance",
        "warehouse": WAREHOUSE,
        "offer": OFFER,
        "balance": 8.5,
        "available": 6,
        "availableNow": 4,
        "expected": 2,
        "reserved": 4.5,
    }
    megaplan_api.get("offer/9/balances", data=[balance])
    (b,) = await sdk.offers.get_balances(9)
    assert (b.balance, b.available, b.available_now, b.expected, b.reserved) == (8.5, 6, 4, 2, 4.5)
    assert b.warehouse.id == 3 and b.offer.id == 9


async def test_stock_requests_use_query_not_json_body(sdk, megaplan_api):
    deficit = {"offer": OFFER, "need": 4, "available": 2}
    check = megaplan_api.post("warehouse/3/deficitOffers", data=[deficit])
    (item,) = await sdk.warehouses.get_deficit_offers(3, deficit_offers=[deficit], quantity_ratio=2)
    assert item.need == 4 and item.available == 2
    assert query(check.calls[0].request) == {"deficitOffers": [deficit], "quantityRatio": 2}
    move = megaplan_api.post("warehouse/3/moveOffers/4", data=SHIPMENT)
    assert (await sdk.warehouses.move_offers(3, 4, [ROW])).id == 5
    assert query(move.calls[0].request) == {"rows": [ROW]} and not move.calls[0].request.content
    with pytest.raises(ValueError):
        await sdk.warehouses.move_offers(3, 3, [ROW])
    with pytest.raises(ValueError):
        await sdk.warehouses.move_offers(3, 4, [])
    assert move.call_count == 1


async def test_shipment_draft_and_lines(sdk, megaplan_api):
    c = sdk.consignments
    megaplan_api.get("consignment/prepared", data={"contentType": "Consignment", "number": "001"})
    draft = await c.prepare()
    assert draft.id is None and draft.number == "001"
    route = megaplan_api.get("consignment", data=[SHIPMENT])
    assert (await c.list(limit=10, q="A", page_after=4))[0].rows[0].quantity == 1.5
    assert query(route.calls[0].request)["pageAfter"] == {"contentType": "Consignment", "id": 4}
    assert [s.state async for s in c.iterate(q="A")] == ["reserved"]
    megaplan_api.get("consignment/5", data=SHIPMENT)
    assert (await c.get(5)).warehouse.id == 3
    for route in ["consignment/5/rows", "consignmentRow"]:
        megaplan_api.get(route, data=SHIPMENT["rows"])
    megaplan_api.get("consignmentRow/7", data=SHIPMENT["rows"][0])
    assert await c.get_rows(5) == [await c.get_row(7)] == await c.list_rows()


@pytest.mark.parametrize(
    "resource,path,card",
    [("warehouses", "warehouse", WAREHOUSE), ("consignments", "consignment", SHIPMENT)],
)
async def test_stock_card_writes(sdk, megaplan_api, resource, path, card):
    api = getattr(sdk, resource)
    create = megaplan_api.post(path + "/0", data=card)
    data = {"name": "Test"} if path == "warehouse" else {"rows": [ROW]}
    obj = await api.create(data, creation_id=0)
    assert json.loads(create.calls[0].request.content) == data
    update = megaplan_api.post(f"{path}/{obj.id}", data=card)
    await api.update(obj.id, {"description": "note"})
    assert json.loads(update.calls[0].request.content) == {"description": "note"}
    delete = megaplan_api.delete(f"{path}/{obj.id}")
    await api.delete(obj.id)
    assert delete.call_count == 1
    with pytest.raises(ValueError):
        await api.create(data, creation_id=True)
    with pytest.raises(ValueError):
        await api.list(limit=101)
    with pytest.raises(ValueError):
        await api.delete(0)


async def test_row_writes_and_uncertain_move(sdk, megaplan_api):
    c = sdk.consignments
    megaplan_api.post("consignmentRow/0", data=SHIPMENT["rows"][0])
    assert (await c.create_row(ROW, creation_id=0)).id == 7
    megaplan_api.post("consignmentRow/7", data=dict(ROW, id=7, quantity=3))
    assert (await c.update_row(7, {"quantity": 3})).quantity == 3
    delete = megaplan_api.delete("consignmentRow/7")
    await c.delete_row(7)
    assert delete.call_count == 1
    failure = megaplan_api.post("warehouse/3/moveOffers/4", status=503)
    with pytest.raises(ServerError):
        await sdk.warehouses.move_offers(3, 4, [ROW])
    assert failure.call_count == 1


async def test_inventory_pages_keep_offer_and_filter(sdk, megaplan_api):
    route = megaplan_api.get("warehouse").mock(
        side_effect=[
            httpx.Response(200, json={"data": [WAREHOUSE]}),
            httpx.Response(200, json={"data": []}),
        ]
    )
    saved = {"contentType": "WarehouseFilter", "id": "active"}
    assert [w.id async for w in sdk.warehouses.iterate(limit=1, offer_id=9, filter=saved)] == [3]
    assert query(route.calls[1].request) == {
        "limit": 1,
        "offer": OFFER,
        "filter": saved,
        "pageAfter": {"contentType": "Warehouse", "id": "3"},
    }
    with pytest.raises(ValueError):
        await sdk.consignments.list_rows(limit=0)


async def test_bulk_shipment_write_clears_cached_deals(sdk, megaplan_api):
    lookup = megaplan_api.post("bulk/getEntitiesByLinks", data=[SHIPMENT["deal"]])
    megaplan_api.post("bulk", data=[{"meta": {"status": 200}, "data": []}])
    await sdk.deals.get_many([8])
    await sdk.bulk([{"method": "DELETE", "url": "/api/v3/consignmentRow/7"}])
    await sdk.deals.get_many([8])
    assert lookup.call_count == 2
