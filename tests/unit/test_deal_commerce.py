"""Opt-in commercial data and distinct tag/row write contracts."""

import json

import pytest

from megaplan_sdk import Deal, MegaplanClient, MegaplanError, OfferRow, ServerError

DEAL = {"contentType": "Deal", "id": "7"}
TAG = {"contentType": "Tag", "id": "3", "name": "Sale"}
ROW = {
    "contentType": "OfferRow",
    "id": "9",
    "quantity": 2,
    "offer": {"contentType": "Offer", "id": 4},
}


async def test_opt_in_and_empty_data(deals, megaplan_api):
    megaplan_api.get("deal/7", data=DEAL)
    invoices = megaplan_api.get(
        "deal/7/invoices", data=[{"contentType": "Invoice", "id": "11", "status": "paid"}]
    )
    tags = megaplan_api.get("deal/7/tags", data=[])
    original = await deals.get_full_details(7)
    assert original.linked_invoices is None and original.assigned_tags is None
    assert not invoices.called and not tags.called
    details = await deals.get_full_details(7, include_invoices=True, include_tags=True)
    assert details.linked_invoices[0].status == "paid" and details.assigned_tags == []


async def test_detaching_tag_does_not_delete_catalog_entry(deals, megaplan_api):
    add = megaplan_api.post("deal/7/tags", data=DEAL)
    assert (await deals.add_tag(7, 3)).id == 7
    assert json.loads(add.calls[0].request.content) == {"contentType": "Tag", "id": 3}
    megaplan_api.delete("deal/7/tags/3", data=[dict(TAG, id=4)])
    assert [t.id for t in await deals.remove_tag(7, 3)] == [4]
    update = megaplan_api.post("deal/tags/3", data=TAG)
    assert (await deals.update_tag(3, {"name": "Sale"})).name == "Sale"
    assert json.loads(update.calls[0].request.content) == {"name": "Sale"}
    megaplan_api.delete("deal/tags/3", data=TAG)
    assert (await deals.delete_tag(3)).id == 3


async def test_deal_positions_and_mixed_results(deals, megaplan_api):
    positions = [{"offer": ROW["offer"], "quantity": 2}]
    submit = megaplan_api.post("deal/7", data=DEAL)
    assert (await deals.set_offer_rows(7, positions)).id == 7
    assert json.loads(submit.calls[0].request.content) == {"positions": positions}
    edit = megaplan_api.post("offerRow/9", data=[ROW, DEAL])
    row, deal = await deals.update_offer_row(9, {"quantity": 2})
    assert isinstance(row, OfferRow) and row.quantity == 2
    assert isinstance(deal, Deal) and deal.id == 7
    assert json.loads(edit.calls[0].request.content) == {"quantity": 2}
    megaplan_api.delete("offerRow/9", data=DEAL)
    assert (await deals.delete_offer_row(9)).id == 7
    sort = megaplan_api.post("deal/7/sortOfferRows", data={})
    await deals.sort_offer_rows(7, 9, after_id=6)
    assert json.loads(sort.calls[0].request.content) == {
        "contentType": "OfferRowSortRequest",
        "current": {"contentType": "OfferRow", "id": 9},
        "after": {"contentType": "OfferRow", "id": 6},
    }


async def test_unknown_row_response_is_not_a_deal(deals, megaplan_api):
    megaplan_api.post("offerRow/9", data=[TAG])
    with pytest.raises(MegaplanError, match="OfferRow"):
        await deals.update_offer_row(9, {"quantity": 3})


async def test_failed_write_evicts_deal_without_replay(megaplan_api):
    cached = megaplan_api.post("bulk/getEntitiesByLinks", data=[DEAL])
    write = megaplan_api.post("offerRow/9", status=503)
    async with MegaplanClient(megaplan_api.base_url, access_token="dummy") as sdk:
        await sdk.deals.get_many([7])
        with pytest.raises(ServerError):
            await sdk.deals.update_offer_row(9, {"quantity": 1})
        await sdk.deals.get_many([7])
    assert write.call_count == 1 and cached.call_count == 2
