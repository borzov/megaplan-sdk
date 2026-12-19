"""Allowed doAction payloads from Megaplan API v3."""

from typing import Any, Literal, get_args

from megaplan_sdk.cache import EntityCache, invalidate_after_write
from megaplan_sdk.http_client import HTTPClient
from megaplan_sdk.task_query import validate_task_statuses

TaskAction = Literal[
    "update_deep_last_activity",
    "act_accept_task",
    "act_reject_task",
    "act_accept_work",
    "act_reject_work",
    "act_done",
    "act_pause",
    "act_resume",
    "act_cancel",
    "act_expire",
    "act_edit",
    "act_delete",
    "act_accept_deadline",
    "act_reject_deadline",
    "act_renew",
    "act_convert",
    "act_delegate",
    "act_takeup",
]
ProjectAction = Literal[
    "act_accept_work",
    "act_reject_work",
    "act_done",
    "act_pause",
    "act_resume",
    "act_cancel",
    "act_expire",
    "act_renew",
    "act_delete",
]


async def perform_action(
    http: HTTPClient,
    cache: EntityCache | None,
    kind: Literal["Task", "Project"],
    issue_id: int,
    action: str,
    text: str | None,
    check_todos: bool | None,
    next_tasks_status: str | None = None,
) -> dict[str, Any]:
    """Validate a workflow action before sending a single write."""
    allowed = get_args(TaskAction) if kind == "Task" else get_args(ProjectAction)
    if action not in allowed:
        raise ValueError(f"Unsupported {kind} action: {action}")
    if isinstance(issue_id, bool) or not isinstance(issue_id, int) or issue_id <= 0:
        raise ValueError("Expected a positive issue ID")
    body: dict[str, Any] = {"contentType": kind + "ActionRequest", "action": action}
    if text is not None:
        body["text"] = text
    if check_todos is not None:
        body["checkTodos"] = check_todos
    if next_tasks_status is not None:
        validate_task_statuses([next_tasks_status])
        body["nextTasksStatus"] = next_tasks_status
    with invalidate_after_write(cache, kind.lower()):
        response = await http.post(
            f"/api/v3/{kind.lower()}/{issue_id}/doAction", json_data=body, retry_on_error=False
        )
    data: dict[str, Any] = response["data"]
    return data
