"""Opt-in CRM search checks against a populated Megaplan account."""

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

from megaplan_sdk import MegaplanClient, Page

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("MEGAPLAN_LIVE_READ_880") != "1", reason="Requires live search data"
    ),
]


@pytest_asyncio.fixture
async def client() -> AsyncIterator[MegaplanClient]:
    async with MegaplanClient(
        os.environ["MEGAPLAN_URL"],
        username=os.getenv("MEGAPLAN_USERNAME"),
        password=os.getenv("MEGAPLAN_PASSWORD"),
        access_token=os.getenv("MEGAPLAN_ACCESS_TOKEN"),
        log_level="CRITICAL",
    ) as client:
        yield client


async def test_crm_search(client: MegaplanClient) -> None:
    q = os.getenv("MEGAPLAN_SEARCH_QUERY", "тест")
    await client.search.groups(q, limit=1)
    await client.search.total(q)
    first = await client.search.smart(q, limit=1, offset=0)
    if first:
        await client.search.smart(q, limit=1, offset=1)
    for resource in (client.tasks, client.projects, client.deals, client.employees, client.docs):
        rows = await resource.search(q, limit=1)
        if rows:
            await resource.search(q, limit=1, page=Page(after=rows[0]))
    if not first:
        pytest.skip("Choose MEGAPLAN_SEARCH_QUERY with a smart search match")


@pytest.mark.parametrize(
    "kind", ["task", "project", "deal", "todo", "contractorCompany", "contractorHuman"]
)
async def test_comment_search(client: MegaplanClient, kind: str) -> None:
    rows = (await client.raw("GET", f"/api/v3/{kind}", query={"limit": 1}))["data"]
    if not rows:
        pytest.skip("No visible parent")
    await client.comments.search(
        int(rows[0]["id"]), os.getenv("MEGAPLAN_SEARCH_QUERY", "тест"), entity_type=kind, limit=1
    )
