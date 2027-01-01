"""Paths, errors and compatibility for the 8.9.0 journal API."""

import json
from urllib.parse import unquote

import pytest

from megaplan_sdk import AuthorizationError, Changeset, FieldChange, HistoryResource


def query(route) -> dict:
    return json.loads(unquote(route.calls[-1].request.url.query.decode()))


def change(field: str | None, new: str = "b") -> dict:
    return {"contentType": "FieldChange", "field": field, "oldValue": "a", "newValue": new}


def changeset(changes: list, count: int | None = None, record_id: str = "9001") -> dict:
    payload = {"contentType": "Changeset", "id": record_id, "changes": changes}
    if count is not None:
        payload["changesCount"] = count
    return payload


UNKNOWN = {"contentType": "TriggerLogSet", "id": "4"}


def test_employees_keep_the_old_journal_and_not_the_new_methods(employees):
    assert callable(employees.get_history)
    assert not hasattr(employees, "get_history_data")
    assert not hasattr(employees, "iterate_field_changes")


async def test_history_data_routes_types_raw_and_empty(
    megaplan_api, tasks, projects, deals, todos, contractors
):
    cases = [
        (tasks, "task/7/history/data", {"task_id": 7}),
        (projects, "project/7/history/data", {"project_id": 7}),
        (deals, "deal/7/history/data", {"deal_id": 7}),
        (todos, "todo/7/history/data", {"todo_id": 7}),
        (
            contractors,
            "contractorCompany/7/history/data",
            {"contractor_id": 7, "content_type": "ContractorCompany"},
        ),
        (
            contractors,
            "contractorHuman/8/history/data",
            {"contractor_id": 8, "content_type": "ContractorHuman"},
        ),
    ]
    payload = [changeset([change("state")], count=2), UNKNOWN]
    for resource, path, kwargs in cases:
        route = megaplan_api.get(path, data=payload)
        entries = await resource.get_history_data(**kwargs)
        assert route.calls[-1].request.url.path == f"/api/v3/{path}"
        assert isinstance(entries[0], Changeset)
        assert entries[0].author is None
        assert entries[0].changes_count == 2
        assert len(entries[0].changes or []) == 1
        assert entries[1] == UNKNOWN
        raw = await resource.get_history_data(**kwargs, raw=True)
        assert raw[0]["contentType"] == "Changeset" and isinstance(raw[0], dict)
        megaplan_api.get(path, data=[])
        assert await resource.get_history_data(**kwargs) == []


async def test_history_data_passes_the_page_cursor(megaplan_api, deals):
    route = megaplan_api.get("deal/7/history/data", data=[])
    cursor = {"contentType": "Changeset", "id": 3}
    await deals.get_history_data(deal_id=7, limit=2, page_after=cursor, raw=True)
    assert query(route) == {"limit": 2, "pageAfter": cursor}


async def test_get_history_stays_on_the_history_route(megaplan_api, tasks):
    route = megaplan_api.get("task/7/history", data=[changeset([change("state")])])
    entries = await tasks.get_history(task_id=7)
    assert route.calls[-1].request.url.path == "/api/v3/task/7/history"
    assert isinstance(entries[0], Changeset)
    assert entries[0].author is None


async def test_history_data_forbidden_is_not_empty(megaplan_api, deals):
    megaplan_api.get("deal/7/history/data", status=403)
    with pytest.raises(AuthorizationError):
        await deals.get_history_data(deal_id=7)


async def test_changeset_card_parses_and_rejects_a_bad_id(megaplan_api, http_client):
    history = HistoryResource(http_client)
    route = megaplan_api.get("changeset/9", data=changeset([change("name")], count=1))
    card = await history.get_changeset(9)
    assert route.call_count == 1
    assert isinstance(card, Changeset)
    assert card.author is None
    assert card.changes[0].field == "name"
    for bad in (0, -1, True):
        with pytest.raises(ValueError):
            await history.get_changeset(bad)
    assert route.call_count == 1


async def test_changeset_forbidden(megaplan_api, http_client):
    megaplan_api.get("changeset/9", status=403)
    with pytest.raises(AuthorizationError):
        await HistoryResource(http_client).get_changeset(9)


async def test_field_changes_follow_server_order_and_do_not_fetch_the_card(megaplan_api, tasks):
    """changesCount may exceed the embedded list. Only those objects are yielded."""
    first = changeset([change("state"), change("name")], count=5)
    second = changeset([change(None, "c")], record_id="9002")
    pages = [[first], [second]]

    def handler(request):
        from httpx import Response

        assert request.url.path == "/api/v3/task/7/history"
        page = pages.pop(0) if pages else []
        return Response(200, json={"meta": {"status": 200}, "data": page})

    megaplan_api.router.request("GET", f"{megaplan_api.base_url}/api/v3/task/7/history").mock(
        side_effect=handler
    )

    changes = [item async for item in tasks.iterate_field_changes(task_id=7, limit=1)]
    assert [(item.field, item.new_value) for item in changes] == [
        ("state", "b"),
        ("name", "b"),
        (None, "c"),
    ]
    assert all(isinstance(item, FieldChange) for item in changes)

    pages[:] = [[first], [second]]
    named = [
        item.field async for item in tasks.iterate_field_changes(task_id=7, field="state", limit=1)
    ]
    assert named == ["state"]
    pages[:] = [[changeset([change("states")])]]
    assert [
        item async for item in tasks.iterate_field_changes(task_id=7, field="state", limit=1)
    ] == []
    pages[:] = [[changeset([], count=3), UNKNOWN]]
    assert [item async for item in tasks.iterate_field_changes(task_id=7)] == []


async def test_contractor_field_changes_use_the_subtype_route(megaplan_api, contractors):
    route = megaplan_api.get(
        "contractorHuman/8/history",
        data=[changeset([change("name")])],
    )
    changes = [
        item
        async for item in contractors.iterate_field_changes(
            contractor_id=8, field="name", content_type="ContractorHuman"
        )
    ]
    assert route.call_count == 1
    assert route.calls[-1].request.url.path == "/api/v3/contractorHuman/8/history"
    assert [item.field for item in changes] == ["name"]


async def test_new_methods_keep_their_own_id_keyword(tasks, deals):
    with pytest.raises(TypeError):
        await tasks.get_history_data(deal_id=1)
    with pytest.raises(TypeError):
        await deals.get_history_data(task_id=1)
    with pytest.raises(TypeError):
        async for _ in tasks.iterate_field_changes(deal_id=1):
            pass
