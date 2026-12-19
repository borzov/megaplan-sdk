"""Deal lookup helpers and opt-in relations."""

import json
from urllib.parse import unquote

import httpx
import pytest

from megaplan_sdk import AuthorizationError, ContractorHuman

DEAL = {"id": "7", "contentType": "Deal"}
CONTACT = {"id": "1", "contentType": "ContractorHuman", "firstName": "Example"}
ROW = {
    "id": "2",
    "contentType": "OfferRow",
    "quantity": 1.5,
    "price": {"value": 20, "currency": "RUB"},
    "sum": {"value": 30},
}


async def test_optional_details_are_not_loaded_by_default(deals, megaplan_api):
    megaplan_api.get("deal/7", data=DEAL)
    contacts = megaplan_api.get("deal/7/contacts", data=[CONTACT])
    payers = megaplan_api.get("deal/7/payers", data=[{"contentType": "Payer", "id": "4"}])
    rows = megaplan_api.get("deal/7/offerRows", data=[ROW])
    triggers = megaplan_api.get(
        "deal/7/possibleTriggers", data=[{"contentType": "ProgramTrigger", "id": "9"}]
    )
    default = await deals.get_full_details(7)
    assert default.contacts is None and not any(
        r.called for r in [contacts, payers, rows, triggers]
    )
    details = await deals.get_full_details(
        7,
        include_contacts=True,
        include_payers=True,
        include_offer_rows=True,
        include_possible_triggers=True,
    )
    assert isinstance(details.contacts[0], ContractorHuman)
    assert details.payers[0].id == 4 and details.possible_triggers[0].id == 9
    assert details.offer_rows[0].sum.value == 30 and details.offer_rows[0].quantity == 1.5


async def test_get_offer_rows_access_denied(deals, megaplan_api):
    megaplan_api.get("deal/7/offerRows", status=403)
    with pytest.raises(AuthorizationError):
        await deals.get_offer_rows(7)
    megaplan_api.get("deal/7", data=DEAL)
    details = await deals.get_full_details(7, include_offer_rows=True)
    assert details.offer_rows is None and details.deal.id == 7


async def test_related_pagination(deals, megaplan_api):
    def respond(request):
        params = json.loads(unquote(request.url.query.decode()))
        assert params["q"] == "book"
        if "pageAfter" in params:
            assert params["pageAfter"] == {"contentType": "OfferRow", "id": "2"}
            return httpx.Response(
                200,
                json={"data": [dict(ROW, id="3")], "meta": {"pagination": {"hasMoreNext": False}}},
            )
        return httpx.Response(
            200, json={"data": [ROW], "meta": {"pagination": {"hasMoreNext": True}}}
        )

    megaplan_api.get("deal/7/offerRows").mock(side_effect=respond)
    assert [r.id for r in await deals.get_offer_rows(7, q="book")] == [2, 3]


async def test_prepare_and_discovery(deals, megaplan_api):
    path = megaplan_api.get(
        "deal/prepared", data={"contentType": "Deal", "number": "123", "state": {"id": 2}}
    )
    draft = await deals.prepare(status=2)
    assert draft.id is None and draft.state.id == 2
    assert json.loads(unquote(path.calls[0].request.url.query.decode()))["status"] == {
        "contentType": "ProgramState",
        "id": 2,
    }
    megaplan_api.get("deal/duplicates", data=[DEAL])
    assert (await deals.find_duplicates("name"))[0].id == 7
    megaplan_api.get("deal/tags", data=[{"contentType": "Tag", "id": 3, "name": "tag"}])
    assert (await deals.get_available_tags())[0].name == "tag"
    megaplan_api.get("deal/7/contractor", data=CONTACT)
    assert isinstance(await deals.get_contractor(7), ContractorHuman)
