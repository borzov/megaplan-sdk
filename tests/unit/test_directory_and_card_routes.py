"""Directory navigation and card endpoints shared across resources."""

import json
from urllib.parse import unquote

import pytest


async def test_employee_card_and_directory(employees, megaplan_api):
    card = {"id": "8", "contentType": "Employee", "firstName": "Alex"}
    megaplan_api.get("employee/8", data=card)
    megaplan_api.get("employee", data=[card])
    employee = await employees.get(8)
    assert employee.first_name == "Alex"
    assert [row async for row in employees.iterate()] == [employee]


@pytest.mark.parametrize("kind", ["employee", "project"])
async def test_update_and_delete_target_same_card(kind, employees, projects, megaplan_api):
    resource = employees if kind == "employee" else projects
    patch = {"firstName": "Alex"} if kind == "employee" else {"name": "Release"}
    update = megaplan_api.post(f"{kind}/8", data={"id": 8, "contentType": kind.title(), **patch})
    remove = megaplan_api.delete(f"{kind}/8")
    updated = await resource.update(8, patch)
    assert updated.id == 8 and json.loads(update.calls[0].request.content) == patch
    await resource.delete(8)
    assert remove.call_count == 1


async def test_department_cursor_and_nested_links(departments, megaplan_api):
    parent = {"id": 3, "contentType": "Department"}
    card = {
        "id": 4,
        "contentType": "Department",
        "parent": parent,
        "manager": {"id": 7, "contentType": "Employee"},
    }
    route = megaplan_api.get("department", data=[card])
    megaplan_api.get("department/4", data=dict(card, name="Sales"))
    rows = await departments.list(limit=1, page_after=parent)
    query = json.loads(unquote(route.calls[0].request.url.query.decode()))
    assert query == {"limit": 1, "pageAfter": parent}
    assert rows[0].parent.id == 3 and str(rows[0]) == "Department#4"
    department = await departments.get(rows[0].id)
    assert department.manager.id == 7 and str(department) == "Sales"
