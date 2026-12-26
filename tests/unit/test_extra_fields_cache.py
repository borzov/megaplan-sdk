"""Tests for ExtraField schema caching, invalidation, and _ExtraFieldValuesMixin."""

import json

import httpx
import pytest

from megaplan_sdk.cache import EntityCache, invalidate_after_write
from megaplan_sdk.exceptions import ServerError
from megaplan_sdk.http_client import HTTPClient
from megaplan_sdk.models.program import ExtraField
from megaplan_sdk.models.task import Task
from megaplan_sdk.resources._extra_fields import _ExtraFieldValuesMixin
from megaplan_sdk.resources.base import BaseResource


class _DummyResource(_ExtraFieldValuesMixin, BaseResource):
    pass


def test_cache_supports_string_keys_and_clear_type():
    cache = EntityCache()
    cache.set("ExtraField", "task", ["a"])
    cache.set("ExtraField", "program:14", ["b"])
    cache.set("Task", 1, {"id": 1})

    assert cache.get("ExtraField", "task") == ["a"]
    assert cache.get("ExtraField", "program:14") == ["b"]

    cache.clear_type("ExtraField")
    assert cache.get("ExtraField", "task") is None
    assert cache.get("ExtraField", "program:14") is None
    assert cache.get("Task", 1) == {"id": 1}


def test_invalidate_after_write_clears_extra_fields_and_entity_cache():
    cache = EntityCache()

    def seed():
        cache.set("ExtraField", "task", ["f"])
        cache.set("CalculatedField", 3, {"id": 3})
        cache.set("Task", 1, {"id": 1})
        cache.set("Project", 2, {"id": 2})
        cache.set("Deal", 10, {"id": 10})

    seed()
    with invalidate_after_write(cache, "/api/v3/extraFields/10"):
        pass
    assert cache.get("ExtraField", "task") is None
    assert cache.get("Task", 1) == {"id": 1}

    seed()
    with pytest.raises(RuntimeError):
        with invalidate_after_write(cache, "/api/v3/task/extraFields/1"):
            raise RuntimeError("lost response")
    assert cache.get("ExtraField", "task") is None
    assert cache.get("Task", 1) is None

    seed()
    with invalidate_after_write(cache, "/api/v3/deal/10/Category1CustomFieldEmp"):
        pass
    assert cache.get("Deal", 10) is None

    seed()
    with invalidate_after_write(cache, "/api/v3/calculatedField/3"):
        pass
    assert cache.get("CalculatedField", 3) is None
    assert cache.get("Task", 1) is None
    assert cache.get("Project", 2) is None

    seed()
    with invalidate_after_write(cache, "/api/v3/bulk"):
        pass
    assert cache.size() == 0


async def test_cached_schema_loader_respects_invalidation_version(megaplan_api):
    cache = EntityCache()
    async with HTTPClient(megaplan_api.base_url) as http:
        res = _DummyResource(http, cache)
        calls = 0

        async def load_and_invalidate():
            nonlocal calls
            calls += 1
            cache.clear_type("ExtraField")
            return [ExtraField(id="1", contentType="StringField", name="Category1CustomFieldA")]

        fields = await res._load_cached_extra_fields("task", load_and_invalidate)
        assert len(fields) == 1
        assert cache.get("ExtraField", "task") is None

        async def load_clean():
            nonlocal calls
            calls += 1
            return [ExtraField(id="1", contentType="StringField", name="Category1CustomFieldA")]

        assert len(await res._load_cached_extra_fields("task", load_clean)) == 1
        assert len(await res._load_cached_extra_fields("task", load_clean)) == 1
        assert calls == 2


async def test_mixin_set_uses_no_retry_and_invalidates_cache(megaplan_api):
    cache = EntityCache()
    cache.set("Task", 5, {"id": 5})
    schema = [
        ExtraField(
            id="1", contentType="StringField", name="Category1CustomFieldNote", isSystem=False
        )
    ]

    async with HTTPClient(megaplan_api.base_url, max_retries=3) as http:
        res = _DummyResource(http, cache)
        post_route = megaplan_api.post(
            "task/5",
            data={"id": 5, "contentType": "Task", "Category1CustomFieldNote": "ok"},
        )
        updated = await res._set_entity_extra_fields(
            "task", 5, Task, {"Category1CustomFieldNote": "ok"}, schema
        )
        assert updated.id == 5
        assert json.loads(post_route.calls[0].request.content) == {"Category1CustomFieldNote": "ok"}
        assert cache.get("Task", 5) is None

        # On 500 error, no automatic retry and cache is still invalidated
        cache.set("Task", 6, {"id": 6})
        fail_route = megaplan_api.router.post(f"{megaplan_api.base_url}/api/v3/task/6").mock(
            return_value=httpx.Response(500, json={"meta": {"status": 500, "errors": []}})
        )
        with pytest.raises(ServerError):
            await res._set_entity_extra_fields(
                "task", 6, Task, {"Category1CustomFieldNote": "boom"}, schema
            )
        assert fail_route.call_count == 1
        assert cache.get("Task", 6) is None
