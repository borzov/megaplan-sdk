"""CRM search routes, result identity and pagination."""

import json
from typing import Any
from urllib.parse import unquote

import pytest
import respx

from megaplan_sdk import AuthorizationError, MegaplanClient, Page


@pytest.fixture
async def sdk(megaplan_api):
    async with MegaplanClient(megaplan_api.base_url, access_token="dummy") as client:
        yield client


def query(route: respx.Route) -> dict[str, Any]:
    params: dict[str, Any] = json.loads(unquote(route.calls[-1].request.url.query.decode()))
    return params


TEXT = "Поставка #1 & 100%22"
TASK = {"contentType": "Task", "id": "7", "name": "A"}
OTHER = {"contentType": "Future", "id": 7, "name": "A"}


async def test_groups(sdk, megaplan_api):
    route = megaplan_api.get(
        "search",
        data=[
            {
                "contentType": "SearchGroup",
                "type": item["contentType"],
                "items": [item],
                "totalItemsCount": 8,
            }
            for item in (TASK, OTHER)
        ],
    )
    groups = await sdk.search.groups(TEXT, limit=1, fields=["name"])
    assert query(route) == {"q": TEXT, "limit": 1, "fields": ["name"]}
    assert [(g.items[0].content_type, g.items[0].id) for g in groups] == [
        ("Task", 7),
        ("Future", 7),
    ]
    assert groups[0].total_items_count == 8


async def test_smart(sdk, megaplan_api):
    route = megaplan_api.get(
        "smartsearch",
        data=[
            {
                "contentType": "SearchResult",
                "model": TASK,
                "title": "A",
                "fields": [{"hrName": "Название", "value": "A"}],
            }
        ],
    )
    first = await sdk.search.smart(TEXT, offset=0, limit=1, group_by_parent=False)
    assert first[0].model.id == 7
    assert first[0].fields[0].hr_name == "Название"
    assert query(route) == {"q": TEXT, "offset": 0, "limit": 1, "groupByParent": False}
    await sdk.search.smart(TEXT, offset=1, limit=1)
    assert query(route)["offset"] == 1
    total = megaplan_api.get(
        "smartsearch/total",
        data=[{"contentType": "SearchGroupCounter", "type": "Task", "count": 2}],
    )
    assert (await sdk.search.total(TEXT, content_types=["Task"]))[0].count == 2
    assert query(total) == {"q": TEXT, "contentTypes": ["Task"]}


@pytest.mark.parametrize("kind", ["task", "project", "deal", "employee", "doc"])
async def test_entities(sdk, megaplan_api, kind):
    route = megaplan_api.get(kind + "/search", data=[dict(TASK, contentType=kind.title())])
    resource = getattr(sdk, kind + "s")
    first = await resource.search(TEXT, limit=1)
    await resource.search(TEXT, page=Page(after=first[0]), only_requested_fields=False)
    assert query(route) == {
        "q": TEXT,
        "pageAfter": {"contentType": kind.title(), "id": 7},
        "onlyRequestedFields": False,
    }
    with pytest.raises(ValueError):
        await resource.search("  ")


@pytest.mark.parametrize(
    "kind", ["task", "project", "deal", "todo", "contractorCompany", "contractorHuman"]
)
async def test_comments(sdk, megaplan_api, kind):
    route = megaplan_api.get(
        f"{kind}/2/comments/search", data=[{"contentType": "Comment", "id": 9, "content": "A"}]
    )
    comments = await sdk.comments.search(2, TEXT, entity_type=kind, page=Page(before=10))
    assert comments[0].content == "A"
    assert query(route) == {"q": TEXT, "pageBefore": {"contentType": "Comment", "id": 10}}


async def test_empty_and_invalid(sdk, megaplan_api):
    route = megaplan_api.get("search", data=[])
    assert await sdk.search.groups(TEXT) == []
    for method in (sdk.search.groups, sdk.search.smart, sdk.search.total):
        with pytest.raises(ValueError):
            await method("  ")
    with pytest.raises(ValueError):
        await sdk.search.smart(TEXT, offset=-1)
    with pytest.raises(ValueError):
        await sdk.comments.search(2, " ")
    with pytest.raises(ValueError):
        await sdk.comments.search(0, TEXT)
    with pytest.raises(ValueError):
        await sdk.comments.search(2, TEXT, entity_type="../")
    assert route.call_count == 1


async def test_partial_search_rows(sdk, megaplan_api):
    megaplan_api.get("search", data=[{"contentType": "SearchGroup"}])
    (group,) = await sdk.search.groups(TEXT)
    assert group.items == [] and group.total_items_count is None and group.type is None
    megaplan_api.get("smartsearch/total", data=[{"contentType": "SearchGroupCounter"}])
    (counter,) = await sdk.search.total(TEXT)
    assert counter.type is None and counter.count is None
    megaplan_api.get(
        "smartsearch",
        data=[
            {
                "contentType": "SearchResult",
                "fields": [{"contentType": "SearchFoundField", "subModel": OTHER}],
            }
        ],
    )
    (match,) = await sdk.search.smart(TEXT)
    assert match.model is None and match.fields[0].sub_model.content_type == "Future"


async def test_smart_and_total_can_be_empty(sdk, megaplan_api):
    megaplan_api.get("smartsearch", data=[])
    megaplan_api.get("smartsearch/total", data=[])
    assert await sdk.search.smart(TEXT) == []
    assert await sdk.search.total(TEXT) == []


async def test_search_forbidden_is_not_an_empty_page(sdk, megaplan_api):
    megaplan_api.get("search", status=403)
    megaplan_api.get("task/search", status=403)
    with pytest.raises(AuthorizationError):
        await sdk.search.groups(TEXT)
    with pytest.raises(AuthorizationError):
        await sdk.tasks.search(TEXT)


async def test_entity_search_keeps_a_repeated_cursor_page(sdk, megaplan_api):
    """Search returns the server page unchanged, including a repeated cursor."""
    megaplan_api.get("task/search", data=[TASK])
    first = await sdk.tasks.search(TEXT, limit=1)
    second = await sdk.tasks.search(TEXT, page=Page(after=first[0]))
    assert [row.id for row in first] == [row.id for row in second] == [7]


async def test_cursor_passthrough(sdk, megaplan_api):
    route = megaplan_api.get("task/search", data=[TASK])
    sort = [{"contentType": "SortField", "fieldName": "timeCreated", "desc": True}]
    rows = await sdk.tasks.search(TEXT, page=Page(with_=7), fields=["name"], sort_by=sort)
    assert len(rows) == 1 and rows[0].id == 7
    assert query(route) == {
        "q": TEXT,
        "pageWith": {"contentType": "Task", "id": 7},
        "fields": ["name"],
        "sortBy": sort,
    }
