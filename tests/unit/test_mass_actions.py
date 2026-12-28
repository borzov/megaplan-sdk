"""Mass action targets and per-entity outcomes."""

import json

import httpx
import pytest

from megaplan_sdk import MegaplanClient, MegaplanError
from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.mass_actions import MassActionReport, _targets


def task(i):
    return {"contentType": "Task", "id": i}


def result(i, success):
    return {"contentType": "MassActionResult", "entity": task(i), "isSucceed": success}


def test_mass_action_reconcile_by_reference():
    unexpected = result(5, True)
    report = MassActionReport.from_payload(
        _targets([task(i) for i in range(1, 5)]),
        [
            dict(result("2", False), message="denied"),
            result(1, True),
            {"contentType": "MassActionResult", "entity": task(3)},
            unexpected,
        ],
    )
    assert [row.entity.id for row in report.items] == [1, 2, 3, 4]
    assert [row.is_succeed for row in report.items] == [True, False, None, None]
    assert report.items[1].message == "denied"
    assert report.unmatched == [unexpected]


def test_mass_action_ambiguous_results():
    entities = _targets([task(1), task(2)])
    data = [
        result(1, True),
        result("1", False),
        task(2),
        {"contentType": "Response", "data": result(2, True)},
        {"contentType": "MassActionResult", "isSucceed": True},
        dict(result(2, True), entity={"contentType": "Deal", "id": 2}),
        dict(result(2, True), contentType="NewResult"),
        result(True, True),
    ]
    report = MassActionReport.from_payload(entities, data)
    assert all(row.is_succeed is None for row in report.items)
    assert report.unmatched == data
    assert MassActionReport.from_payload(entities, []).items == report.items
    assert MassActionReport.from_payload(entities, [result(1, "true")]).items[0].is_succeed is None
    for invalid in (None, {}, [None]):
        with pytest.raises(MegaplanError):
            MassActionReport.from_payload(entities, invalid)


@pytest.mark.parametrize(
    "bad",
    [
        [],
        "1",
        [None],
        [task(True)],
        [task(1.0)],
        [task("")],
        [task(" 1")],
        [task(-1)],
        [task(0)],
        [task("0")],
        [task(7), task("7")],
        [task(1), {"contentType": "Deal", "id": 2}],
        [dict(task(1), filter={})],
        [dict(task(1), query="x")],
        [{"id": 1}],
        [dict(task(1), contentType=" ")],
    ],
)
def test_mass_action_invalid_targets(bad):
    with pytest.raises(ValueError):
        _targets(bad)


def test_mass_action_targets_strip_models():
    obj = BaseEntity(**task(7), name="ignore", filter={"ignore": True})
    assert _targets([obj])[0].model_dump(by_alias=True, exclude_none=True) == task(7)


@pytest.fixture
async def sdk(megaplan_api):
    async with MegaplanClient(megaplan_api.base_url, access_token="dummy") as client:
        yield client


EMPLOYEE = {"contentType": "Employee", "id": 3}
DEAL = {"contentType": "Deal", "id": 4}
STATE = {"contentType": "ProgramState", "id": 5}
TRIGGER = {"contentType": "ProgramTrigger", "id": 6}
PROGRAM = {"contentType": "Program", "id": 7}


@pytest.mark.parametrize(
    "method,kind,kwargs,extra",
    [
        ("edit_field", "EditField", dict(field="name", value="x"), dict(field="name", value="x")),
        (
            "append_collection",
            "AppendCollection",
            dict(field="auditors", values=[EMPLOYEE]),
            dict(field="auditors", value=[EMPLOYEE]),
        ),
        (
            "subtract_collection",
            "SubtractCollection",
            dict(field="executors", values=[EMPLOYEE]),
            dict(field="executors", value=[EMPLOYEE]),
        ),
        ("link_entities", "LinkEntities", dict(subject=DEAL), dict(subject=DEAL)),
        ("unlink_entities", "UnlinkEntities", dict(subject=DEAL), dict(subject=DEAL)),
        ("change_program_state", "ChangeProgramState", dict(state_id=5), dict(state=STATE)),
        ("apply_trigger", "ApplyTrigger", dict(trigger_id=6), dict(trigger=TRIGGER)),
    ],
)
async def test_mass_action_request(sdk, megaplan_api, method, kind, kwargs, extra):
    route = megaplan_api.post("massAction", data=[])
    deals = method in ("change_program_state", "apply_trigger")
    if deals:
        megaplan_api.get("deal/4", data=dict(DEAL, program=PROGRAM))
        megaplan_api.get("program/7/commonPossibleStatusesTo", data=[STATE])
        megaplan_api.get(
            "programTrigger/6", data=dict(TRIGGER, enabled=True, paramsRequiredOperations=[])
        )
        megaplan_api.get("deal/4/possibleTriggers", data=[dict(TRIGGER, enabled=True)])
    report = await getattr(sdk.mass_actions, method)([4] if deals else [task("1")], **kwargs)
    assert route.call_count == 1
    assert json.loads(route.calls[0].request.content) == {
        "contentType": "MassAction" + kind,
        "entities": [DEAL if deals else task(1)],
        **extra,
    }
    assert report.items[0].is_succeed is None


async def test_invalid_selection_never_sends(sdk, megaplan_api):
    ma = sdk.mass_actions
    for action in (
        ma.edit_field([], field="name", value="x"),
        ma.edit_field([task(1)], field="name", value=" "),
        ma.append_collection([task(1)], field="auditors", values=[DEAL]),
        ma.edit_field([task(1)], field=" ", value="x"),
        ma.edit_field([EMPLOYEE], field="name", value="x"),
        ma.append_collection([task(1)], field="name", values=[EMPLOYEE]),
        ma.subtract_collection([task(1)], field="auditors", values=[]),
        ma.link_entities([task(1)], subject=task(1)),
        ma.unlink_entities([task(1)], subject=dict(DEAL, query="x")),
        ma.apply_trigger([4, 4], trigger_id=6),
        ma.apply_trigger([4], trigger_id=True),
        ma.change_program_state([False], state_id=5),
    ):
        with pytest.raises(ValueError):
            await action
    assert not megaplan_api.router.calls


async def test_mass_action_custom_field(sdk, megaplan_api):
    f = {"id": "12", "name": "CustomA", "contentType": "StringField", "isRequired": True}
    megaplan_api.get("task/extraFields", data=[f])
    route = megaplan_api.post("massAction", data=[result(1, True)])
    for value in (None, "", 42):
        with pytest.raises(ValueError):
            await sdk.mass_actions.edit_field([task(1)], field="CustomA", value=value)
    await sdk.mass_actions.edit_field([task(1)], field="CustomA", value="valid")
    assert route.call_count == 1 and json.loads(route.calls[0].request.content)["value"] == "valid"


async def test_mass_action_program_guard(sdk, megaplan_api):
    megaplan_api.get("deal/3", data=dict(DEAL, id=3))
    with pytest.raises(ValueError, match="determine"):
        await sdk.mass_actions.change_program_state([3], state_id=5)
    for i in (4, 5):
        megaplan_api.get(f"deal/{i}", data=dict(DEAL, id=i, program=dict(PROGRAM, id=i)))
    with pytest.raises(ValueError):
        await sdk.mass_actions.change_program_state([4, 5], state_id=5)
    megaplan_api.get("program/4/commonPossibleStatusesTo", data=[])
    with pytest.raises(ValueError):
        await sdk.mass_actions.change_program_state([4], state_id=5)
    assert all(c.request.method == "GET" for c in megaplan_api.router.calls)


@pytest.mark.parametrize("needs_params", [True, False])
async def test_mass_action_trigger_guard(sdk, megaplan_api, needs_params):
    megaplan_api.get(
        "programTrigger/6",
        data=dict(TRIGGER, enabled=True, paramsRequiredOperationsCount=int(needs_params)),
    )
    megaplan_api.get("deal/4/possibleTriggers", data=[dict(TRIGGER, enabled=True)])
    megaplan_api.get("deal/5/possibleTriggers", data=[])
    with pytest.raises(ValueError):
        await sdk.mass_actions.apply_trigger([4] if needs_params else [4, 5], trigger_id=6)
    assert all(c.request.method == "GET" for c in megaplan_api.router.calls)


@pytest.mark.parametrize("error", [429, 500, "timeout", "bad-json", "partial", 401])
async def test_mass_action_no_replay_and_cache(sdk, megaplan_api, error):
    route = megaplan_api.post("massAction", data=[result(1, False)])
    sdk._cache.set("Task", 1, task(1))
    sdk._cache.set("ExtraField", "task", ["schema"])
    if error == "timeout":
        route.mock(side_effect=httpx.ReadTimeout("timeout"))
    elif error == "bad-json":
        route.mock(return_value=httpx.Response(200, text="{"))
    elif isinstance(error, int):
        route.mock(return_value=httpx.Response(error, json={"meta": {"status": error}}))
    call = sdk.mass_actions.edit_field([task(1)], field="name", value="changed")
    if error == "partial":
        assert (await call).items[0].is_succeed is False
    else:
        with pytest.raises((MegaplanError, httpx.ReadTimeout, json.JSONDecodeError)):
            await call
    assert route.call_count == 1
    assert sdk._cache.get("Task", 1) is sdk._cache.get("ExtraField", "task") is None


@pytest.mark.parametrize("bulk", [False, True])
async def test_mass_action_indirect_cache(sdk, megaplan_api, bulk):
    sdk._cache.set("Deal", 1, DEAL)
    path = "/api/v3/massAction"
    if bulk:
        megaplan_api.post("bulk", data=[{"meta": {"status": 200}, "data": []}])
        await sdk.bulk([{"method": "POST", "url": path}])
    else:
        megaplan_api.post("massAction", data=[])
        await sdk.raw("POST", path)
    assert sdk._cache.get("Deal", 1) is None


async def test_mass_action_deal_schema_and_editability(sdk, megaplan_api):
    field = {"id": "12", "name": "CustomA", "contentType": "StringField", "isRequired": True}
    megaplan_api.get("deal/4", data=dict(DEAL, program=PROGRAM, editableFields=["CustomA"]))
    megaplan_api.get("deal/5", data=dict(DEAL, id=5, program=PROGRAM, editableFields=[]))
    megaplan_api.get("deal/extraFields", data=[])
    megaplan_api.get("program/7/fields", data=[field])
    route = megaplan_api.post("massAction", data=[])
    with pytest.raises(ValueError, match="editable"):
        await sdk.mass_actions.edit_field([DEAL, dict(DEAL, id=5)], field="CustomA", value="x")
    with pytest.raises(ValueError, match="required"):
        await sdk.mass_actions.edit_field([DEAL], field="CustomA", value=None)
    await sdk.mass_actions.edit_field([DEAL], field="CustomA", value="y")
    assert route.call_count == 1


async def test_mass_action_rejected_token_refresh(megaplan_api, auth_response):
    token = megaplan_api.post("auth/access_token", json=auth_response)
    route = megaplan_api.post("massAction").mock(
        side_effect=[
            httpx.Response(401, json={"meta": {"status": 401}}),
            httpx.Response(200, json={"data": [result(1, True)]}),
        ]
    )
    async with MegaplanClient(
        megaplan_api.base_url, access_token="old", refresh_token="dummy"
    ) as api:
        report = await api.mass_actions.edit_field([task(1)], field="name", value="x")
    assert report.items[0].is_succeed is True
    assert token.call_count == 1 and route.call_count == 2


@pytest.mark.parametrize("ids", [b"42", bytearray(b"42"), memoryview(b"42"), {42: False}, {42}])
async def test_deal_ids_require_an_explicit_sequence(sdk, megaplan_api, ids):
    with pytest.raises(ValueError):
        await sdk.mass_actions.apply_trigger(ids, trigger_id=6)
    with pytest.raises(ValueError):
        await sdk.mass_actions.change_program_state(ids, state_id=5)
    assert not megaplan_api.router.calls


@pytest.mark.parametrize(
    "kind,value",
    [
        ("FutureField", {}),
        ("ExternalSourceField", ""),
        ("RefLinkField", task(True)),
        ("ResourceField", {}),
    ],
)
async def test_reject_unverified_mass_field_formats(sdk, megaplan_api, kind, value):
    megaplan_api.get(
        "task/extraFields",
        data=[{"id": "12", "name": "CustomA", "contentType": kind, "isRequired": True}],
    )
    route = megaplan_api.post("massAction", data=[])
    with pytest.raises(ValueError):
        await sdk.mass_actions.edit_field([task(1)], field="CustomA", value=value)
    assert not route.called


@pytest.mark.parametrize(
    "kind,value",
    [
        ("IntegerField", 1),
        ("BigIntField", 10000000000),
        ("BoolField", False),
        ("RatingField", 2),
        ("FloatField", 0.5),
        ("EnumField", "blue"),
    ],
)
async def test_mass_field_scalar_formats(sdk, megaplan_api, kind, value):
    megaplan_api.get(
        "task/extraFields",
        data=[{"id": "12", "name": "CustomA", "contentType": kind, "enumValues": ["blue"]}],
    )
    route = megaplan_api.post("massAction", data=[])
    await sdk.mass_actions.edit_field([task(1)], field="CustomA", value=value)
    assert json.loads(route.calls[0].request.content)["value"] == value


def test_bare_card_conflicts_with_explicit_result():
    data = [task("7"), result(7, True)]
    report = MassActionReport.from_payload(_targets([task(7)]), data)
    assert report.items[0].is_succeed is None
    assert report.unmatched == data


@pytest.mark.parametrize("bad_id", [True, False, 1.0, "1.0", " 1", b"1"])
async def test_model_id_rejected_before_coercion(sdk, megaplan_api, bad_id):
    from pydantic import ValidationError

    route = megaplan_api.post("massAction", data=[])
    with pytest.raises(ValidationError):
        target = BaseEntity(contentType="Task", id=bad_id)
        await sdk.mass_actions.edit_field([target], field="name", value="updated")
    assert not route.called


@pytest.mark.parametrize("valid_id", [1, "1", "001"])
async def test_model_id_retains_numeric_strings(sdk, megaplan_api, valid_id):
    route = megaplan_api.post("massAction", data=[])
    target = BaseEntity(contentType="Task", id=valid_id)
    await sdk.mass_actions.edit_field([target], field="name", value="updated")
    assert json.loads(route.calls[0].request.content)["entities"] == [task(1)]


PROJECT = {"contentType": "Project", "id": 2}
OFFER = {"contentType": "Offer", "id": 5}


@pytest.mark.parametrize(
    "target,method,kwargs,kind,fields",
    [
        (task(1), "do_action", {"action": "act_done"}, "DoAction", {"value": "act_done"}),
        (PROJECT, "do_action", {"action": "act_pause"}, "DoAction", {"value": "act_pause"}),
        (
            DEAL,
            "entities_to_filters",
            {"filter_ids": [7, "saved"], "mode": "exclude"},
            "EntitiesToFilters",
            {
                "mode": "exclude",
                "toFilters": [
                    {"contentType": "TradeFilter", "id": "7"},
                    {"contentType": "TradeFilter", "id": "saved"},
                ],
            },
        ),
        (
            task(1),
            "entities_to_filters",
            {"filter_ids": ["12"], "mode": "include"},
            "EntitiesToFilters",
            {"mode": "include", "toFilters": [{"contentType": "TaskFilter", "id": "12"}]},
        ),
        (
            OFFER,
            "create_consignment",
            {"type": "income", "warehouse_id": 8},
            "CreateConsignment",
            {"type": "income", "warehouse": {"contentType": "Warehouse", "id": 8}},
        ),
        (
            OFFER,
            "create_consignment",
            {"type": "expense", "warehouse_id": 8, "consignment_id": 2},
            "CreateConsignment",
            {
                "type": "expense",
                "warehouse": {"contentType": "Warehouse", "id": 8},
                "consignment": {"contentType": "Consignment", "id": 2},
            },
        ),
    ],
)
async def test_remaining_actions(sdk, megaplan_api, target, method, kwargs, kind, fields):
    other = {"contentType": "Consignment", "id": "99"}
    route = megaplan_api.post("massAction", data=[other])
    report = await getattr(sdk.mass_actions, method)([target], **kwargs)
    assert route.call_count == 1
    assert json.loads(route.calls[0].request.content) == {
        "contentType": "MassAction" + kind,
        "entities": [target],
        **fields,
    }
    assert report.unmatched == [other] and report.items[0].is_succeed is None


@pytest.mark.parametrize("mode", ["only_fake_drop", "default_drop", "force_drop"])
async def test_delete_requires_explicit_mode_and_confirmation(sdk, megaplan_api, mode):
    route = megaplan_api.post("massAction", data=[result(1, True)])
    report = await sdk.mass_actions.delete([task(1), task(2)], mode=mode, confirm=True)
    assert json.loads(route.calls[0].request.content) == {
        "contentType": "MassActionDelete",
        "entities": [task(1), task(2)],
        "deleteRequest": {"contentType": "DeleteActionRequest", "mode": mode},
    }
    assert [r.is_succeed for r in report.items] == [True, None]


@pytest.mark.parametrize(
    "target,method,kwargs",
    [
        (task(1), "do_action", {"action": "act_delete"}),
        (PROJECT, "do_action", {"action": "act_accept_task"}),
        (DEAL, "do_action", {"action": "act_done"}),
        (task(1), "do_action", {"action": " "}),
        (PROJECT, "entities_to_filters", {"filter_ids": [1], "mode": "include"}),
        (DEAL, "entities_to_filters", {"filter_ids": [1], "mode": "other"}),
        (DEAL, "create_consignment", {"type": "expense", "warehouse_id": 3}),
        (OFFER, "create_consignment", {"type": "unknown", "warehouse_id": 3}),
        (OFFER, "create_consignment", {"type": "income", "warehouse_id": True}),
        (OFFER, "create_consignment", {"type": "income", "warehouse_id": 2, "consignment_id": 0}),
        (task(1), "delete", {"mode": "force_drop", "confirm": 1}),
        (task(1), "delete", {"mode": "default_drop", "confirm": False}),
        (task(1), "delete", {"mode": "drop", "confirm": True}),
    ],
)
async def test_unsafe_mass_action_rejected(sdk, megaplan_api, target, method, kwargs):
    with pytest.raises(ValueError):
        await getattr(sdk.mass_actions, method)([target], **kwargs)
    assert not megaplan_api.router.calls


@pytest.mark.parametrize("ids", [[], "12", [1, "1"], [" "], [True], [0], [1.5], ["-1"]])
async def test_invalid_destination_filters(sdk, megaplan_api, ids):
    with pytest.raises(ValueError):
        await sdk.mass_actions.entities_to_filters([task(1)], filter_ids=ids, mode="include")
    assert not megaplan_api.router.calls


async def test_delete_timeout_is_not_replayed(sdk, megaplan_api):
    route = megaplan_api.post("massAction").mock(side_effect=httpx.ReadTimeout("timeout"))
    sdk._cache.set("Task", 1, task(1))
    with pytest.raises((MegaplanError, httpx.ReadTimeout)):
        await sdk.mass_actions.delete([task(1)], mode="only_fake_drop", confirm=True)
    assert route.call_count == 1 and sdk._cache.get("Task", 1) is None
