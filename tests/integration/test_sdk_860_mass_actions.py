"""Synthetic massAction scenario. No credentials or live writes."""

import json

import httpx
import pytest

from megaplan_sdk import MegaplanClient

TARGETS = [{"contentType": "Task", "id": i} for i in (1, 2)]


@pytest.fixture
def stand(megaplan_api):
    names = {1: "first", 2: "second", 3: "control"}

    def edit(request):
        body = json.loads(request.content)
        assert body == {
            "contentType": "MassActionEditField",
            "entities": TARGETS,
            "field": "name",
            "value": "updated",
        }
        names[1] = body["value"]
        return httpx.Response(
            200,
            json={
                "meta": {"status": 200},
                "data": [
                    {
                        "contentType": "MassActionResult",
                        "entity": TARGETS[1],
                        "isSucceed": False,
                        "message": "denied",
                    },
                    {"contentType": "MassActionResult", "entity": TARGETS[0], "isSucceed": True},
                ],
            },
        )

    route = megaplan_api.post("massAction").mock(side_effect=edit)
    return route, names


async def test_raw_mass_action_partial_result(megaplan_api, stand):
    route, names = stand
    async with MegaplanClient(megaplan_api.base_url, access_token="dummy") as sdk:
        response = await sdk.raw(
            "POST",
            "/api/v3/massAction",
            json={
                "contentType": "MassActionEditField",
                "entities": TARGETS,
                "field": "name",
                "value": "updated",
            },
        )
    assert route.call_count == 1
    assert names == {1: "updated", 2: "second", 3: "control"}
    assert [row["isSucceed"] for row in response["data"]] == [False, True]


async def test_sdk_mass_action_partial_result(megaplan_api, stand):
    route, names = stand
    async with MegaplanClient(
        megaplan_api.base_url, access_token="dummy", enable_cache=False
    ) as sdk:
        report = await sdk.mass_actions.edit_field(TARGETS, field="name", value="updated")
    assert route.call_count == 1
    assert names == {1: "updated", 2: "second", 3: "control"}
    assert [row.is_succeed for row in report.items] == [True, False]
    assert report.items[1].message == "denied"
