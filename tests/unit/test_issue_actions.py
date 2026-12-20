"""Task and project workflow actions."""

import json

import pytest

from megaplan_sdk import MegaplanClient, ServerError


@pytest.mark.parametrize("kind", ["task", "project"])
@pytest.mark.parametrize(
    "method,action",
    [
        ("accept_work", "act_accept_work"),
        ("reject_work", "act_reject_work"),
        ("finish", "act_done"),
        ("pause", "act_pause"),
        ("resume", "act_resume"),
        ("cancel", "act_cancel"),
        ("renew", "act_renew"),
    ],
)
async def test_common_actions(megaplan_api, kind, method, action):
    route = megaplan_api.post(f"{kind}/2/doAction", data={"id": 2, "contentType": kind.title()})
    async with MegaplanClient(megaplan_api.base_url) as client:
        obj = await getattr(getattr(client, kind + "s"), method)(**{kind + "_id": 2}, text="ok")
    assert obj.id == 2
    assert json.loads(route.calls[0].request.content) == {
        "contentType": kind.title() + "ActionRequest",
        "action": action,
        "text": "ok",
    }


async def test_task_actions_and_validation(tasks, projects, megaplan_api):
    route = megaplan_api.post("task/5/doAction", data={"contentType": "Task", "id": "5"})
    await tasks.accept(5)
    await tasks.reject(5, text="reason")
    await tasks.do_action(5, "act_done", check_todos=False, next_tasks_status="accepted")
    bodies = [json.loads(c.request.content) for c in route.calls]
    assert [b["action"] for b in bodies] == ["act_accept_task", "act_reject_task", "act_done"]
    assert bodies[-1] == {
        "contentType": "TaskActionRequest",
        "action": "act_done",
        "checkTodos": False,
        "nextTasksStatus": "accepted",
    }
    with pytest.raises(ValueError):
        await projects.do_action(5, "act_accept_task")
    with pytest.raises(ValueError):
        await tasks.do_action(5, "bad")
    with pytest.raises(ValueError):
        await tasks.do_action(5, "act_done", next_tasks_status="bad")
    assert route.call_count == 3


async def test_failed_action_invalidates_and_never_replays(megaplan_api):
    batch = megaplan_api.post("bulk/getEntitiesByLinks", data=[{"contentType": "Task", "id": 5}])
    action = megaplan_api.post("task/5/doAction", status=503, headers={"Retry-After": "0"})
    async with MegaplanClient(megaplan_api.base_url) as client:
        await client.tasks.get_many([5])
        with pytest.raises(ServerError):
            await client.tasks.finish(5)
        await client.tasks.get_many([5])
    assert action.call_count == 1 and batch.call_count == 2


@pytest.mark.parametrize(
    "method,action",
    [
        ("accept_deadline", "act_accept_deadline"),
        ("reject_deadline", "act_reject_deadline"),
        ("delegate", "act_delegate"),
        ("take", "act_takeup"),
    ],
)
async def test_task_specific_actions(tasks, megaplan_api, method, action):
    route = megaplan_api.post("task/7/doAction", data={"id": 7, "contentType": "Task"})
    assert (await getattr(tasks, method)(7, text="ok")).id == 7
    assert json.loads(route.calls[0].request.content) == {
        "contentType": "TaskActionRequest",
        "action": action,
        "text": "ok",
    }


@pytest.mark.parametrize("bad_id", [True, 0, -1, "1/2"])
async def test_reject_invalid_issue_id_before_write(tasks, projects, bad_id):
    for resource in (tasks, projects):
        with pytest.raises(ValueError, match="ID"):
            await resource.finish(bad_id)
