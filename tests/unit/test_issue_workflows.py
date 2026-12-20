"""Public task and project workflows at the HTTP boundary."""

import json
from urllib.parse import unquote

import pytest
from httpx import Response
from pydantic import ValidationError

USER = {"contentType": "Employee", "id": 7}
TASK = {"contentType": "Task", "id": 9}
PROJECT = {"contentType": "Project", "id": 12}


async def test_create_task_then_link_created_id(tasks, employees, megaplan_api):
    megaplan_api.get("currentUser", data=USER)
    create = megaplan_api.post("task", data=TASK)
    link = megaplan_api.post("task/9", data=dict(TASK, parent=PROJECT))
    task = await tasks.create_in_project(
        "Review", 12, subject="Check", employees_resource=employees
    )
    assert task.id == 9
    assert json.loads(create.calls[0].request.content) == {
        "name": "Review",
        "subject": "Check",
        "responsible": USER,
        "isUrgent": False,
        "isTemplate": False,
    }
    assert json.loads(link.calls[0].request.content) == {"parent": PROJECT}


async def test_project_respects_explicit_owner(projects, employees, megaplan_api):
    megaplan_api.get("currentUser", data=USER)
    route = megaplan_api.post("project", data=PROJECT)
    await projects.create_simple(
        "New", owner_id=8, description="First", employees_resource=employees
    )
    assert json.loads(route.calls[0].request.content) == {
        "name": "New",
        "description": "First",
        "isTemplate": False,
        "owner": dict(USER, id=8),
        "responsible": USER,
    }
    await projects.create_simple("Second", employees_resource=employees)
    assert json.loads(route.calls[1].request.content)["owner"] == USER


@pytest.mark.parametrize("kind", ["task", "project"])
async def test_no_invented_assignee_when_identity_unavailable(
    kind, tasks, projects, employees, megaplan_api
):
    current = megaplan_api.get("currentUser", status=403)
    route = megaplan_api.post(kind, data=TASK if kind == "task" else PROJECT)
    resource = tasks if kind == "task" else projects
    await resource.create_simple("New", employees_resource=employees)
    assert current.call_count == 1
    assert not {"owner", "responsible"} & json.loads(route.calls[0].request.content).keys()


@pytest.mark.parametrize("kind", ["task", "project"])
@pytest.mark.parametrize("role", ["executor", "auditor"])
async def test_participant_identity_in_body_and_delete_path(
    kind, role, tasks, projects, megaplan_api
):
    path = f"{kind}/9/{role}s"
    add = megaplan_api.post(path, data=USER)
    remove = megaplan_api.delete(path + "/Employee/7")
    resource = tasks if kind == "task" else projects
    await getattr(resource, "add_" + role)(9, 7)
    assert json.loads(add.calls[0].request.content) == USER
    await getattr(resource, "remove_" + role)(9, 7)
    assert remove.call_count == 1


async def test_tree_preserves_kind_and_extracts_numeric_ids(tasks, megaplan_api):
    route = megaplan_api.get(
        "task/treeLevel",
        data=[dict(TASK, id="Task:9:hash"), dict(PROJECT, id="Project:12:hash"), dict(TASK, id=13)],
    )
    nodes = await tasks.tree_level(limit=3)
    assert [(n.content_type, n.id) for n in nodes] == [("Task", 9), ("Project", 12), ("Task", 13)]
    assert json.loads(unquote(route.calls[0].request.url.query.decode()))["limit"] == 3


@pytest.mark.parametrize("bad_id", ["Task:broken:hash", "unknown", {}])
async def test_malformed_node_cannot_be_used_as_task_id(tasks, megaplan_api, bad_id):
    megaplan_api.get("task/treeLevel", data=[dict(TASK, id=bad_id)])
    with pytest.raises(ValidationError) as error:
        await tasks.tree_level()
    assert error.value.errors()[0]["loc"] == ("id",)


async def test_numeric_task_filter_uses_saved_filter_link(tasks, megaplan_api):
    route = megaplan_api.get("task", data=[TASK])
    assert (await tasks.list(filter=5))[0].id == 9
    params = json.loads(unquote(route.calls[0].request.url.query.decode()))
    assert params["filter"] == {"contentType": "TaskFilter", "id": "5"}


async def test_project_iteration_continues_after_last_project(projects, megaplan_api):
    route = megaplan_api.get("project").mock(
        side_effect=[Response(200, json={"data": [PROJECT]}), Response(200, json={"data": []})]
    )
    assert [row.id async for row in projects.iterate(limit=1)] == [12]
    params = json.loads(unquote(route.calls[1].request.url.query.decode()))
    assert params["pageAfter"] == PROJECT
