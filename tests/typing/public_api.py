"""Static checks against an installed wheel, including dynamically bound ID keywords."""

from typing import assert_type

from megaplan_sdk import MegaplanClient
from megaplan_sdk.models.task import Task


async def check_public_api(client: MegaplanClient) -> None:
    """Check concrete result types and resource-specific history arguments."""
    assert_type(await client.tasks.get(1), Task)
    await client.tasks.get_history(task_id=1)
    await client.employees.get_link_events(employee_id=1)
    await client.projects.search_history(project_id=1, query="example")
    await client.todos.get_history(todo_id=1)
    async for _ in client.deals.iterate_history(deal_id=1):
        pass
