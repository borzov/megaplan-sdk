"""Public API regressions from the 0.8.0 audit."""

import asyncio
import traceback

import httpx
import pytest

from megaplan_sdk import MegaplanClient
from megaplan_sdk.exceptions import AuthenticationError, MegaplanError, ServerError


@pytest.fixture
async def sdk(megaplan_api):
    async with MegaplanClient(megaplan_api.base_url, access_token="test", max_retries=1) as client:
        yield client


@pytest.mark.parametrize("operation", ["comment", "raw", "mixed"])
async def test_uncertain_write_is_not_replayed(sdk, megaplan_api, operation):
    path = "bulk" if operation == "mixed" else "task/1/comments"
    route = megaplan_api.post(path, status=503, headers={"Retry-After": "0"})
    with pytest.raises(ServerError):
        if operation == "mixed":
            await sdk.bulk([{"method": m, "url": "/api/v3/task"} for m in ("GET", "POST")])
        elif operation == "raw":
            await sdk.raw("POST", "/api/v3/task/1/comments")
        else:
            await sdk.comments.create(1, content="message")
    assert route.call_count == 1


async def test_timeout_does_not_duplicate_comment(sdk, megaplan_api):
    route = megaplan_api.post("task/1/comments").mock(side_effect=httpx.ReadTimeout("timeout"))
    with pytest.raises(httpx.ReadTimeout):
        await sdk.comments.create(1, content="message")
    assert route.call_count == 1


async def test_read_bulk_still_retries(sdk, megaplan_api):
    route = megaplan_api.post("bulk", status=503, headers={"Retry-After": "0"})
    with pytest.raises(ServerError):
        await sdk.bulk([{"method": "get", "url": "/api/v3/task"}])
    assert route.call_count == 2


async def test_cursor_checked_before_yield(sdk, megaplan_api):
    megaplan_api.get("todo", data=[{"id": 3, "contentType": "Todo"}])
    pages = sdk.todos.iterate(limit=1)
    assert (await anext(pages)).id == 3
    with pytest.raises(MegaplanError, match="cursor"):
        await anext(pages)


@pytest.mark.parametrize("refresh", [True, False])
async def test_invalid_token_body_is_private(sdk, megaplan_api, caplog, refresh):
    megaplan_api.post("auth/access_token", json={"refresh_token": "private-marker"})
    with pytest.raises(AuthenticationError) as error:
        if refresh:
            await sdk.auth.refresh_token("test")
        else:
            await sdk.authenticate("test", "dummy")
    assert "private-marker" not in caplog.text + "".join(traceback.format_exception(error.value))


@pytest.mark.parametrize("failure", [AuthenticationError, asyncio.CancelledError])
async def test_failed_enter_closes_pool(base_url, monkeypatch, failure):
    client = MegaplanClient(base_url, username="test", password="dummy")

    async def fail(*args, **kwargs):
        raise failure("failed")

    monkeypatch.setattr(client._http, "post_form", fail)
    with pytest.raises(failure):
        async with client:
            pytest.fail("unexpected login")
    assert client._http._client is None
    assert client._initial_password is None


@pytest.mark.parametrize("change", ["logout", "replace", "login"])
async def test_auth_change_discards_cache(sdk, megaplan_api, change, auth_response):
    route = megaplan_api.get("employee/1", data={"contentType": "Employee", "id": 1})
    await sdk.employees.get_many([1])
    if change == "logout":
        sdk.auth.clear_tokens()
    elif change == "replace":
        sdk.set_access_token("replacement")
    else:
        megaplan_api.post("auth/access_token", json=auth_response)
        await sdk.auth.authenticate("user", "dummy")
    await sdk.employees.get_many([1])
    assert route.call_count == 2


async def test_old_read_cannot_repopulate_cache(sdk, megaplan_api):
    def respond(request):
        sdk.auth.clear_tokens()
        return httpx.Response(200, json={"data": {"contentType": "Employee", "id": 1}})

    route = megaplan_api.get("employee/1").mock(side_effect=respond)
    await sdk.employees.get_many([1])
    await sdk.employees.get_many([1])
    assert route.call_count == 2


@pytest.mark.parametrize("kind", ["task", "deal"])
async def test_writes_invalidate_batch_reads(sdk, megaplan_api, kind):
    resource = getattr(sdk, kind + "s")
    card = {"contentType": kind.title(), "id": 1}
    route = megaplan_api.post("bulk/getEntitiesByLinks", data=[card])
    megaplan_api.post(f"{kind}/1", data=card)
    megaplan_api.delete(f"{kind}/1")
    await resource.get_many([1])
    await resource.update(1, {"name": "new"})
    await resource.get_many([1])
    await resource.delete(1)
    await resource.get_many([1])
    assert route.call_count == 3


async def test_get_many_distinguishes_outage_from_missing(sdk, megaplan_api):
    for status in (403, 404):
        megaplan_api.get(f"employee/{status}", status=status)
    assert await sdk.employees.get_many([403, 404]) == {}
    megaplan_api.get("employee/1", status=503, headers={"Retry-After": "0"})
    with pytest.raises(ServerError):
        await sdk.employees.get_many([1])


async def test_limits_checked_before_card_read(sdk, megaplan_api):
    route = megaplan_api.get("task/1", data={"contentType": "Task", "id": 1})
    with pytest.raises(ValueError, match="include_comments"):
        await sdk.tasks.get_full_details(1, comments_limit=10)
    assert not route.called


async def test_employee_batches_are_bounded_and_deduplicated(sdk, megaplan_api):
    active = peak = 0

    async def respond(request):
        nonlocal active, peak
        active += 1
        peak = max(active, peak)
        await asyncio.sleep(0)
        active -= 1
        employee_id = int(request.url.path.split("/")[-1])
        return httpx.Response(200, json={"data": {"contentType": "Employee", "id": employee_id}})

    ids = list(range(1, 21))
    routes = [megaplan_api.get(f"employee/{i}").mock(side_effect=respond) for i in ids]
    assert list(await sdk.employees.get_many(ids * 2)) == ids
    assert 1 < peak <= 8
    assert all(route.call_count == 1 for route in routes)


@pytest.mark.parametrize("bulk", [False, True])
async def test_indirect_writes_refresh_only_changed_types(sdk, megaplan_api, bulk):
    card = {"contentType": "Task", "id": 1}
    tasks = megaplan_api.post("bulk/getEntitiesByLinks", data=[card])
    staff = megaplan_api.get("employee/1", data={"contentType": "Employee", "id": 1})
    await sdk.tasks.get_many([1])
    await sdk.employees.get_many([1])
    if bulk:
        megaplan_api.post("bulk", data=[{"meta": {"status": 200}, "data": []}])
        await sdk.bulk([{"method": "POST", "url": "/api/v3/task/1"}])
    else:
        megaplan_api.post("task/1", data=card)
        await sdk.raw("POST", "/api/v3/task/1")
    await sdk.tasks.get_many([1])
    await sdk.employees.get_many([1])
    assert (tasks.call_count, staff.call_count) == (2, 1)
