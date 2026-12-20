"""Contract checks for invoices, supporting data and shared offer rows."""

import json
from typing import Any
from urllib.parse import unquote

import httpx
import pytest

from megaplan_sdk import MegaplanClient, ServerError

PAYER = {"contentType": "Payer", "id": "8"}
PRICE = {"contentType": "Money", "value": 12.35, "valueInMain": 12.35, "currency": "RUB"}
ROW = {
    "id": "3",
    "contentType": "OfferRow",
    "quantity": 1.5,
    "price": PRICE,
    "offer": {"contentType": "Offer", "id": "7"},
    "tax": {"contentType": "Tax", "id": "2", "rate": 10},
    "discount": {"contentType": "Discount", "type": "percent", "valueInMain": 5},
    "sumWithoutTax": PRICE,
    "sum": dict(PRICE, value=13.59),
}
CREATE = {
    "contentType": "Invoice",
    "invoiceDate": {"contentType": "DateOnly", "year": 2026, "month": 12, "day": 20},
    "recipient": PAYER,
    "payer": dict(PAYER, id="9"),
    "consignee": dict(PAYER, id="9"),
    "deal": {"contentType": "Deal", "id": 4},
    "rows": [ROW],
}
CARD = dict(
    CREATE,
    id="31",
    number="00031",
    status="created",
    taxTotal=1.24,
    rowsCount=1,
    **{"sum": ROW["sum"]},
)


@pytest.fixture
async def invoices(megaplan_api):
    async with MegaplanClient(megaplan_api.base_url, access_token="dummy") as sdk:
        yield sdk.invoices


def query(request: httpx.Request) -> dict[str, Any]:
    params = json.loads(unquote(request.url.query.decode()))
    assert isinstance(params, dict)
    return params


async def test_invoice_list_and_card(invoices, megaplan_api):
    route = megaplan_api.get("invoice", data=[{"contentType": "Invoice", "id": "31"}])
    rows = await invoices.list(
        limit=5,
        status_filter_id="paid",
        period_filter_id="month",
        q="test",
        filter={"contentType": "InvoiceFilter", "id": "open"},
        page_after=3,
        fields=["number"],
    )
    assert rows[0].id == 31 and rows[0].rows is None
    assert query(route.calls[0].request) == {
        "limit": 5,
        "statusFilterId": "paid",
        "periodFilterId": "month",
        "q": "test",
        "filter": {"contentType": "InvoiceFilter", "id": "open"},
        "pageAfter": {"contentType": "Invoice", "id": 3},
        "fields": ["number"],
    }
    megaplan_api.get("invoice/31", data=CARD)
    invoice = await invoices.get(31)
    assert invoice.number == "00031" and invoice.invoice_date.day == 20
    assert invoice.deal.id == 4 and invoice.payer.id == 9 and invoice.recipient.id == 8
    assert invoice.sum.value == 13.59 and invoice.tax_total == 1.24 and invoice.rows_count == 1
    assert invoice.rows[0].sum_without_tax.currency == "RUB"


async def test_invoice_iteration_preserves_filters(invoices, megaplan_api):
    route = megaplan_api.get("invoice").mock(
        side_effect=[
            httpx.Response(
                200, json={"data": [CARD], "meta": {"pagination": {"hasMoreNext": True}}}
            ),
            httpx.Response(200, json={"data": [dict(CARD, id="32")]}),
        ]
    )
    assert [
        i.id async for i in invoices.iterate(status_filter_id="paid", period_filter_id="year")
    ] == [31, 32]
    assert query(route.calls[1].request) == {
        **query(route.calls[0].request),
        "pageAfter": {"contentType": "Invoice", "id": "31"},
    }


async def test_rows_and_templates(invoices, megaplan_api):
    from megaplan_sdk import InvoiceRow, OfferRow

    megaplan_api.get("invoice/31/rows", data=[ROW])
    (row,) = await invoices.get_rows(31)
    assert InvoiceRow is OfferRow and isinstance(row, InvoiceRow)
    assert row.offer is not None and row.tax is not None
    assert row.discount is not None and row.sum is not None
    assert (
        row.offer.id == 7
        and row.quantity == 1.5
        and row.tax.rate == 10
        and row.discount.value_in_main == 5
    )
    assert row.sum.value == 13.59
    megaplan_api.get(
        "invoice/realAccounts",
        data=[
            {
                "contentType": "FinRealAccount",
                "id": "7",
                "currency": {"id": 1, "contentType": "Currency"},
            }
        ],
    )
    assert (await invoices.get_real_accounts())[0].currency.id == 1
    megaplan_api.get(
        "invoice/template", data=[{"contentType": "InvoiceTemplate", "id": "2", "isDefault": True}]
    )
    assert (await invoices.get_template())[0].is_default
    variables = megaplan_api.get(
        "invoice/templateVariables", data=[{"contentType": "Variable", "name": "number"}]
    )
    assert (await invoices.get_template_variables(only_for_file_name=False))[0].name == "number"
    assert query(variables.calls[0].request) == {"onlyForFileName": False}


async def test_invoice_writes_send_exact_fields(invoices, megaplan_api):
    create = megaplan_api.post("invoice", data=CARD)
    assert (await invoices.create(CREATE)).id == 31
    assert json.loads(create.calls[0].request.content) == CREATE
    update = megaplan_api.post("invoice/31", data=dict(CARD, status="paid"))
    assert (await invoices.update(31, {"status": "paid"})).status == "paid"
    assert json.loads(update.calls[0].request.content) == {"status": "paid"}
    delete = megaplan_api.delete("invoice/31")
    await invoices.delete(31)
    assert delete.call_count == 1


async def test_no_retry_or_invalid_identifiers(invoices, megaplan_api):
    route = megaplan_api.post("invoice", status=503)
    with pytest.raises(ServerError):
        await invoices.create(CREATE)
    assert route.call_count == 1
    for bad in [True, 0, -1, "../deal"]:
        with pytest.raises(ValueError):
            await invoices.delete(bad)
    with pytest.raises(ValueError):
        await invoices.list(limit=101)


async def test_sparse_template_variable_has_no_required_id_or_name(invoices, megaplan_api):
    megaplan_api.get(
        "invoice/templateVariables", data=[{"contentType": "Variable", "value": "example"}]
    )
    (variable,) = await invoices.get_template_variables()
    assert variable.name is None and variable.value == "example"


async def test_uncertain_invoice_write_invalidates_related_deal(megaplan_api):
    lookup = megaplan_api.post("bulk/getEntitiesByLinks", data=[CREATE["deal"]])
    failure = megaplan_api.post("invoice/31", status=503)
    async with MegaplanClient(megaplan_api.base_url, access_token="dummy") as sdk:
        await sdk.deals.get_many([4])
        with pytest.raises(ServerError):
            await sdk.invoices.update(31, {"status": "paid"})
        await sdk.deals.get_many([4])
    assert failure.call_count == 1 and lookup.call_count == 2
