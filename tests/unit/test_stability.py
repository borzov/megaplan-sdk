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
