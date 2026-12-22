"""Finance endpoints, transfer direction and optional projections."""

import json
from urllib.parse import unquote

import pytest

from megaplan_sdk import MegaplanError, ServerError

ACCOUNT = {
    "id": "3",
    "contentType": "FinRealAccount",
    "account": {"id": 2, "contentType": "FinAccount", "number": "001"},
}
AMOUNT = {"contentType": "Money", "value": 12.34, "currency": "RUB", "valueInMain": 12.34}
OP = {
    "id": "9",
    "contentType": "FinOperation",
    "kind": "income",
    "incomeSum": AMOUNT,
    "realAccount": ACCOUNT,
    "status": "closed",
}
LINK = {"id": 7, "contentType": "Deal"}


async def test_finance_read(sdk, megaplan_api):
    fin = sdk.fin_operations
    megaplan_api.get("invoice/realAccounts", data=[ACCOUNT])
    assert (await sdk.fin_accounts.list())[0].account.number == "001"
    megaplan_api.get("finOperation/9", data=OP)
    op = await fin.get(9)
    assert op.real_account.id == 3 and op.income_sum.value == 12.34
    route = megaplan_api.get("finOperation/search", data=[OP])
    assert (await fin.search(q="ABC", limit=3))[0].id == 9
    assert json.loads(unquote(route.calls[0].request.url.query.decode())) == {
        "q": "ABC",
        "limit": 3,
    }
    megaplan_api.get("finOperation/types", data=[{"contentType": "FinOperationType", "id": "8"}])
    assert (await fin.get_types())[0].id == 8
    groups = megaplan_api.get(
        "finOperation/9/linkedDealsByProgram",
        data=[
            {
                "contentType": "DealsByProgram",
                "program": {"contentType": "Program", "id": "1"},
                "count": 3,
            }
        ],
    )
    filters = [{"contentType": "DealResultTypeFilter", "id": 2}]
    assert (await fin.get_linked_deals_by_program(9, filters=filters))[0].count == 3
    assert json.loads(unquote(groups.calls[0].request.url.query.decode()))["filters"] == filters
    for kind, resource in [("project", sdk.projects), ("task", sdk.tasks)]:
        megaplan_api.get(kind + "/5/finOperations", data=[OP])
        assert (await resource.get_fin_operations(5))[0].status == "closed"


async def test_finance_write_and_links(sdk, megaplan_api):
    fin = sdk.fin_operations
    create = megaplan_api.post("finOperation", data=OP)
    payload = {"kind": "income", "incomeSum": AMOUNT}
    assert (await fin.create(payload)).id == 9
    assert json.loads(create.calls[0].request.content) == payload
    edit = megaplan_api.post("finOperation/9", data=OP)
    assert (await fin.update(9, {"status": "closed"})).status == "closed"
    assert json.loads(edit.calls[0].request.content) == {"status": "closed"}
    for suffix, method in [("linkWith", fin.link_with), ("unlinkWith", fin.unlink_with)]:
        route = megaplan_api.post("finOperation/9/" + suffix, data=LINK)
        assert (await method(9, "Deal", 7)).id == 7
        assert json.loads(route.calls[0].request.content) == LINK


async def test_transfer_direction_and_validation(sdk, megaplan_api):
    route = megaplan_api.post("finOperation/createTransfer", data=dict(OP, kind="transfer"))
    transfer = sdk.fin_operations.create_transfer
    assert (await transfer(3, 5, AMOUNT, description="transfer")).kind == "transfer"
    assert json.loads(route.calls[0].request.content) == {
        "contentType": "CreateFinTransferRequest",
        "sum": AMOUNT,
        "debitAccount": {"contentType": "FinRealAccount", "id": 3},
        "creditAccount": {"contentType": "FinRealAccount", "id": 5},
        "description": "transfer",
    }
    with pytest.raises(ValueError):
        await transfer(3, 3, AMOUNT)
    for invalid in [True, 0, -1, float("inf"), "100"]:
        with pytest.raises(ValueError):
            await transfer(3, 5, dict(AMOUNT, value=invalid))
    assert route.call_count == 1


async def test_transfer_and_search_failures_are_explicit(sdk, megaplan_api):
    route = megaplan_api.post("finOperation/createTransfer", status=503)
    with pytest.raises(ServerError):
        await sdk.fin_operations.create_transfer(1, 2, AMOUNT)
    assert route.call_count == 1
    sdk._http.max_retries = 0
    megaplan_api.get("finOperation/search", status=500)
    with pytest.raises(ServerError):
        await sdk.fin_operations.search(q="x")


async def test_deal_finance_and_shipment_use_one_card(sdk, megaplan_api):
    route = megaplan_api.get(
        "deal/7",
        data=dict(
            LINK,
            paymentProgress=0.5,
            financeOperations=[OP],
            financeOperationsCount=1,
            consignment={"contentType": "Consignment", "id": "4"},
        ),
    )
    details = await sdk.deals.get_full_details(
        7, include_fin_operations=True, include_consignment=True
    )
    assert route.call_count == 1
    assert set(json.loads(unquote(route.calls[0].request.url.query.decode()))["fields"]) == {
        "commentsCount",
        "financeOperations",
        "paymentProgress",
        "consignment",
    }
    assert details.deal.finance_operations[0].id == 9 and details.payment_progress == 0.5
    assert details.consignment.id == 4
    assert (await sdk.deals.get_fin_operations(7))[0].kind == "income"
    assert (await sdk.deals.get_consignment(7)).id == 4


async def test_invoice_embedded_operations_and_missing_projection(sdk, megaplan_api):
    card = {
        "id": 3,
        "contentType": "Invoice",
        "financeOperations": [OP],
        "actualPaymentDate": {"contentType": "DateTime", "value": "2026-12-22"},
    }
    megaplan_api.get("invoice/3", data=card)
    assert (await sdk.invoices.get(3)).actual_payment_date.value == "2026-12-22"
    assert (await sdk.invoices.get_fin_operations(3))[0].id == 9
    megaplan_api.get("invoice/4", data={"id": 4, "contentType": "Invoice"})
    assert await sdk.invoices.get_fin_operations(4) is None
    megaplan_api.get("invoice/5", data=dict(card, id=5, financeOperationsCount=3))
    with pytest.raises(MegaplanError, match="incomplete"):
        await sdk.invoices.get_fin_operations(5)


async def test_fin_operation_invalidates_cached_deal(sdk, megaplan_api):
    cache = megaplan_api.post("bulk/getEntitiesByLinks", data=[LINK])
    await sdk.deals.get_many([7])
    megaplan_api.post("finOperation/9", data=OP)
    await sdk.fin_operations.update(9, {"status": "closed"})
    await sdk.deals.get_many([7])
    assert cache.call_count == 2


async def test_transfer_optional_fields_and_invalid_currency(sdk, megaplan_api):
    fin = sdk.fin_operations
    route = megaplan_api.post("finOperation/createTransfer", data=OP)
    date = {"contentType": "DateTime", "value": "2026-12-22"}
    await fin.create_transfer(1, 2, AMOUNT, date=date, operation_type_id=5)
    body = json.loads(route.calls[0].request.content)
    assert body["operationType"] == {"contentType": "FinOperationType", "id": 5}
    assert body["date"] == date
    with pytest.raises(ValueError):
        await fin.create_transfer(1, 2, dict(AMOUNT, currency=""))
    assert route.call_count == 1
    with pytest.raises(ValueError):
        await fin.search(limit=0)
