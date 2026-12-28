"""Programs and schema metadata on paged and unpaged servers."""

import json
from urllib.parse import unquote

import httpx
import pytest

from megaplan_sdk import MegaplanClient, MegaplanError

PROGRAM = {"contentType": "Program", "id": "1", "name": "Sales"}
STATE = {"contentType": "ProgramState", "id": "7", "name": "Open", "isEntry": True}
TRIGGER = {"contentType": "ProgramTrigger", "id": "8", "name": "Go"}
FIELD = {
    "id": "Custom_A",
    "name": "customA",
    "hrName": "Label",
    "contentType": "EnumField",
    "enumValues": ["A"],
    "isRequired": True,
    "unknown": 42,
}


@pytest.fixture
async def sdk(megaplan_api):
    async with MegaplanClient(megaplan_api.base_url) as client:
        yield client


def query(request):
    return json.loads(unquote(request.url.query.decode()))


async def test_program_lists_and_nested_data(sdk, megaplan_api):
    route = megaplan_api.get(
        "program",
        json={"data": [PROGRAM, dict(PROGRAM, id=2)], "meta": {"pagination": {"count": 2}}},
    )
    assert [p.id async for p in sdk.programs.iterate(limit=1, with_inactive=True)] == [1, 2]
    assert route.call_count == 1 and query(route.calls[0].request)["withInactivePrograms"]
    assert (await sdk.programs.list(with_possible_actions=["can_create"]))[0].id == 1
    assert query(route.calls[-1].request)["withPossibleActions"] == ["can_create"]
    megaplan_api.get("program/1", data=dict(PROGRAM, states=[STATE], triggers=[TRIGGER]))
    card = await sdk.programs.get(1)
    assert card.states[0].is_entry and card.triggers[0].id == 8
    megaplan_api.get("program/slug/sales", data=PROGRAM)
    assert (await sdk.programs.get_by_slug("sales")).id == 1
    with pytest.raises(ValueError):
        await sdk.programs.get_by_slug("../sales")
    for path, method in [
        ("entryPoints", "get_entry_points"),
        ("states", "get_states"),
        ("commonPossibleStatusesTo", "get_possible_statuses"),
    ]:
        megaplan_api.get("program/1/" + path, data=[STATE])
        assert (await getattr(sdk.programs, method)(program_id=1))[0].id == 7
    t = megaplan_api.get("program/1/triggers", data=[TRIGGER])
    assert (await sdk.programs.get_triggers(1, trigger_type="manual"))[0].id == 8
    assert query(t.calls[0].request) == {"type": "manual"}


async def test_program_pagination_and_cycle(sdk, megaplan_api):
    def page(request):
        return httpx.Response(
            200, json={"data": [PROGRAM], "meta": {"pagination": {"hasMoreNext": True}}}
        )

    route = megaplan_api.get("program").mock(side_effect=page)
    rows = sdk.programs.iterate()
    assert (await anext(rows)).name == "Sales"
    with pytest.raises(MegaplanError, match="cursor"):
        await anext(rows)
    assert query(route.calls[1].request)["pageAfter"] == {"contentType": "Program", "id": "1"}


async def test_metadata_preserves_field_identifiers(sdk, megaplan_api):
    for path, resource in [
        ("task", sdk.tasks),
        ("project", sdk.projects),
        ("deal", sdk.deals),
        ("employee", sdk.employees),
        ("contractorCompany", sdk.contractors),
        ("contractorHuman", sdk.contractors),
    ]:
        megaplan_api.get(path + "/extraFields", data=[FIELD])
        rows = (
            await resource.extra_fields(path[0].upper() + path[1:])
            if resource is sdk.contractors
            else await resource.extra_fields()
        )
        assert rows[0].id == "Custom_A" and rows[0].hr_name == "Label"
        assert rows[0].enum_values == ["A"] and rows[0].is_required
        assert rows[0].model_extra["unknown"] == 42
    with pytest.raises(ValueError):
        await sdk.contractors.extra_fields("Contractor")
    route = megaplan_api.get("program/1/fields", data=[FIELD])
    assert (await sdk.programs.get_fields(1, field_names=["customA"]))[0].name == "customA"
    assert query(route.calls[0].request)["fieldNames"] == ["customA"]


@pytest.mark.parametrize("limit", [True, 0, 101])
async def test_invalid_page_size_before_request(sdk, limit):
    with pytest.raises(ValueError, match="limit"):
        await sdk.programs.list(limit=limit)
    with pytest.raises(ValueError, match="limit"):
        await anext(sdk.programs.iterate(limit=limit))


@pytest.mark.parametrize("data,message", [({}, "collection"), ([], "Empty page")])
async def test_invalid_page_does_not_silently_truncate(sdk, megaplan_api, data, message):
    megaplan_api.get("program", json={"data": data, "meta": {"pagination": {"hasMoreNext": True}}})
    with pytest.raises(MegaplanError, match=message):
        await anext(sdk.programs.iterate())


async def test_program_cursor_and_filters_survive_server_page_cap(sdk, megaplan_api):
    route = megaplan_api.get("program").mock(
        side_effect=[
            httpx.Response(200, json={"data": [PROGRAM], "meta": {"pagination": {"count": 2}}}),
            httpx.Response(
                200, json={"data": [dict(PROGRAM, id="2")], "meta": {"pagination": {"count": 2}}}
            ),
        ]
    )
    ids = [
        p.id
        async for p in sdk.programs.iterate(
            with_inactive=True, with_possible_actions=["can_export"]
        )
    ]
    assert ids == [1, 2]
    first, second = [query(call.request) for call in route.calls]
    assert first["withPossibleActions"] == ["can_export"] and first["withInactivePrograms"]
    assert second == {**first, "pageAfter": {"contentType": "Program", "id": "1"}}


async def test_trigger_card_and_log_set(sdk, megaplan_api):
    trigger = dict(
        TRIGGER,
        enabled=False,
        operations=[{"x": 1}],
        operationsCount=1,
        paramsRequiredOperations=[],
        params="{}",
        rule={"foo": True},
        future=42,
    )
    megaplan_api.get("programTrigger/8", data=trigger)
    card = await sdk.programs.get_trigger(trigger_id=8)
    assert card.id == 8 and card.enabled is False and card.model_extra["future"] == 42
    assert card.operations == [{"x": 1}] and card.operations_count == 1
    assert card.params_required_operations == [] and card.params == "{}"
    time = {"contentType": "DateTime", "value": "2026-12-27T00:00:00Z"}
    rows = [
        {"id": "1", "trigger": TRIGGER, "startTime": time, "finishTime": time},
        {"id": "2", "operationLogs": [{"unknown": "value"}]},
    ]
    megaplan_api.get(
        "triggerLogSet/17", data={"id": "17", "rows": rows, "rowsCount": 2, "timeCreated": time}
    )
    log = await sdk.programs.get_trigger_log_set(log_set_id=17)
    assert len(log.rows) == log.rows_count == 2 and log.id == 17
    assert log.rows[0].finish_time == log.time_created == log.rows[0].start_time
    assert log.rows[0].trigger.enabled is None
    assert log.rows[1].finish_time is None and log.rows[1].operation_logs == [{"unknown": "value"}]


@pytest.mark.parametrize(
    "method,path", [("get_trigger", "programTrigger"), ("get_trigger_log_set", "triggerLogSet")]
)
async def test_trigger_errors(sdk, megaplan_api, method, path):
    from megaplan_sdk import AuthorizationError, NotFoundError

    get = getattr(sdk.programs, method)
    for invalid in (0, -1, True):
        with pytest.raises(ValueError):
            await get(invalid)
    for status, error in [(403, AuthorizationError), (404, NotFoundError)]:
        megaplan_api.get(f"{path}/{status}", status=status)
        with pytest.raises(error):
            await get(status)


@pytest.mark.parametrize(
    "kwargs,body",
    [
        ({"name": "New"}, {"name": "New"}),
        (
            {"enabled": False, "order_position": 0, "params": "{}"},
            {"enabled": False, "orderPosition": 0, "params": "{}"},
        ),
    ],
)
async def test_update_trigger(sdk, megaplan_api, kwargs, body):
    route = megaplan_api.post("programTrigger/8", data={**TRIGGER, **body})
    card = await sdk.programs.update_trigger(8, **kwargs)
    assert json.loads(route.calls[0].request.content) == {
        "contentType": "ProgramTrigger",
        "id": "8",
        **body,
    }
    assert card.id == 8 and card.name == body.get("name", "Go")
    assert card.enabled is body.get("enabled")
    assert card.order_position == body.get("orderPosition")


@pytest.mark.parametrize(
    "pk,kwargs",
    [
        (True, {"name": "New"}),
        (0, {"name": "New"}),
        (8, {}),
        (8, {"name": " "}),
        (8, {"enabled": 1}),
        (8, {"order_position": True}),
        (8, {"params": {}}),
    ],
)
async def test_invalid_trigger_update(sdk, megaplan_api, pk, kwargs):
    with pytest.raises(ValueError):
        await sdk.programs.update_trigger(pk, **kwargs)
    assert not megaplan_api.router.calls


@pytest.mark.parametrize("response", [dict(TRIGGER, id=1), dict(TRIGGER, contentType="Task"), None])
async def test_trigger_update_unknown_outcome(sdk, megaplan_api, response):
    route = megaplan_api.post("programTrigger/8", data=response)
    if response is None:
        route.mock(side_effect=httpx.ReadTimeout("timeout"))
    sdk._cache.set("Deal", 1, {"id": 1})
    with pytest.raises((MegaplanError, httpx.ReadTimeout)):
        await sdk.programs.update_trigger(8, enabled=True)
    assert route.call_count == 1 and sdk._cache.get("Deal", 1) is None
