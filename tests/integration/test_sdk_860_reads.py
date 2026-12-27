"""Opt-in read-only checks for trigger cards, logs and mixed GET batches."""

import json
import os
from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio

from megaplan_sdk import MegaplanClient

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("MEGAPLAN_LIVE_READ_860") != "1",
        reason="Enable with MEGAPLAN_LIVE_READ_860=1 on a populated account",
    ),
]


async def _read_only(request: httpx.Request) -> None:
    if request.method == "GET":
        return
    if request.method == "POST":
        if request.url.path in {"/api/v3/auth/access_token", "/api/v3/bulk/getEntitiesByLinks"}:
            return
        if request.url.path == "/api/v3/bulk" and all(
            call["method"] == "GET" for call in json.loads(request.content)["calls"]
        ):
            return
    raise AssertionError("Write request in read-only suite")


@pytest_asyncio.fixture
async def sdk() -> AsyncIterator[MegaplanClient]:
    async with MegaplanClient(
        os.environ["MEGAPLAN_URL"],
        username=os.getenv("MEGAPLAN_USERNAME"),
        password=os.getenv("MEGAPLAN_PASSWORD"),
        access_token=os.getenv("MEGAPLAN_ACCESS_TOKEN"),
        timeout=60,
    ) as client:
        assert client._http._client is not None
        client._http._client.event_hooks["request"].append(_read_only)
        yield client


async def test_trigger_card_and_mixed_bulk(sdk: MegaplanClient) -> None:
    for program in await sdk.programs.list(limit=5):
        triggers = await sdk.programs.get_triggers(program.id)
        if triggers:
            break
    else:
        pytest.skip("Requires a visible program with a trigger")
    trigger = await sdk.programs.get_trigger(triggers[0].id)
    assert trigger.id == triggers[0].id
    card = f"/api/v3/programTrigger/{trigger.id}"
    paths = [card, f"/api/v3/program/{program.id}/triggers", card]
    results = [row async for row in sdk.iter_bulk_get(paths, batch_size=2)]
    assert all(row.is_success for row in results)
    assert int(results[0].data["id"]) == int(results[2].data["id"]) == trigger.id
    assert any(int(t["id"]) == trigger.id for t in results[1].data)


async def test_deal_links_with_duplicate(sdk: MegaplanClient) -> None:
    deals = await sdk.deals.list(limit=3)
    if not deals:
        pytest.skip("Requires a visible deal")
    ids = [deal.id for deal in deals] + [deals[0].id]
    batch = await sdk.get_entities_by_links([{"contentType": "Deal", "id": i} for i in ids])
    assert not batch.missing
    assert [int(item["id"]) for item in batch.items] == ids


async def test_trigger_log_set(sdk: MegaplanClient) -> None:
    key = os.getenv("MEGAPLAN_TRIGGER_LOG_SET_ID")
    if not key:
        pytest.skip("Requires a known trigger log set ID")
    log = await sdk.programs.get_trigger_log_set(int(key))
    assert log.id == int(key)
