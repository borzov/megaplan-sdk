"""Static checks against an installed wheel, including dynamically bound ID keywords."""

from collections.abc import AsyncIterator
from typing import Any, assert_type

from megaplan_sdk import (
    CLEAR,
    BulkCallResult,
    CalculatedField,
    Changeset,
    Comment,
    Consignment,
    Contractor,
    DateOnly,
    Deal,
    DocVersion,
    Employee,
    ExtraField,
    ExtraFieldSchema,
    FieldChange,
    FieldSetting,
    FinOperation,
    FinRealAccount,
    HistoryResource,
    Invoice,
    InvoiceTemplate,
    MassActionReport,
    MegaplanClient,
    Offer,
    OfferCategory,
    OfferRow,
    Payer,
    Program,
    ProgramTrigger,
    Project,
    SearchGroup,
    SearchGroupCounter,
    SearchResult,
    TriggerLogSet,
    Warehouse,
    WarehouseBalance,
)
from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.task import Task


async def check_public_api(client: MegaplanClient) -> None:
    """Check concrete result types and resource-specific history arguments."""
    assert_type(await client.search.groups("text"), list[SearchGroup])
    assert_type(await client.search.smart("text", offset=1), list[SearchResult])
    assert_type(await client.search.total("text"), list[SearchGroupCounter])
    assert_type(await client.comments.search(1, "text", entity_type="todo"), list[Comment])
    assert_type(await client.deals.search("text"), list[BaseEntity])
    assert_type(await client.tasks.get(1), Task)
    assert_type(await client.tasks.finish(1), Task)
    assert_type(await client.projects.pause(1), Project)
    assert_type(await client.programs.list(with_possible_actions=["can_create"]), list[Program])
    assert_type(await client.programs.get_fields(1), list[ExtraField])
    assert_type(await client.deals.get_offer_rows(1), list[OfferRow])
    assert_type(await client.docs.get_version(1, revision="3"), DocVersion)
    assert_type(await client.invoices.get(1), Invoice)
    assert_type(await client.invoices.get_rows(1), list[OfferRow])
    assert_type(await client.invoices.get_template(), list[InvoiceTemplate])
    assert_type(await client.offers.get(1), Offer)
    assert_type(await client.offers.get_categories(), list[OfferCategory])
    details = await client.deals.get_full_details(1, include_invoices=True, include_tags=True)
    assert_type(details.linked_invoices, list[Invoice] | None)
    assert_type(await client.warehouses.list(offer_id=1), list[Warehouse])
    assert_type(await client.offers.get_balances(1), list[WarehouseBalance])
    assert_type(await client.consignments.prepare(), Consignment)
    assert_type(await client.fin_accounts.list(), list[FinRealAccount])
    assert_type(await client.fin_operations.get(1), FinOperation)
    assert_type(await client.invoices.get_fin_operations(1), list[FinOperation] | None)
    assert_type(await client.deals.get_consignment(1), Consignment | None)
    assert_type(await client.tasks.get_fin_operations(1), list[FinOperation])
    assert_type(await client.extra_fields.get(1), ExtraField)
    assert_type(await client.extra_fields.list_calculated(), list[CalculatedField])
    assert_type(await client.tasks.get_extra_fields(1), dict[str, Any])
    assert_type(await client.tasks.set_extra_fields(1, {"k": CLEAR}), Task)
    assert_type(await client.tasks.clear_extra_fields(1, ["k"]), Task)
    assert_type(await client.deals.set_extra_fields(1, {"k": "v"}, program_id=14), Deal)
    assert_type(await client.deals.add_extra_field_employee(1, "f", 2), Deal)
    assert_type(await client.deals.remove_extra_field_employee(1, "f", 2), Deal)
    assert_type(await client.contractors.set_extra_fields(1, {"k": "v"}), Contractor)
    assert_type(await client.employees.set_extra_fields(1, {"k": "v"}), Employee)
    assert_type(await client.payers.set_extra_fields(1, {"k": "v"}), Payer)
    assert_type(await client.offers.set_extra_fields(1, {"k": "v"}), Offer)
    assert_type(await client.warehouses.set_extra_fields(1, {"k": "v"}), Warehouse)
    assert_type(await client.tasks.get_deals_extra_fields(1), list[ExtraField])
    assert_type(await client.projects.get_deals_extra_fields(1), list[ExtraField])
    assert_type(await client.todos.get_deals_extra_fields(1), list[ExtraField])
    assert_type(await client.contractors.get_deals_extra_fields(1), list[ExtraField])
    _ = (ExtraFieldSchema, FieldSetting, DateOnly.from_date)
    assert_type(client.history, HistoryResource)
    assert_type(await client.history.get_changeset(1), Changeset)
    assert_type(await client.tasks.get_history_data(task_id=1, raw=True), list[Any])
    assert_type(await client.projects.get_history_data(project_id=1), list[Any])
    assert_type(await client.deals.get_history_data(deal_id=1), list[Any])
    assert_type(await client.todos.get_history_data(todo_id=1), list[Any])
    assert_type(
        await client.contractors.get_history_data(1, content_type="ContractorCompany"),
        list[Any],
    )
    async for change in client.tasks.iterate_field_changes(task_id=1, field="state", limit=1):
        assert_type(change, FieldChange)
    async for change in client.contractors.iterate_field_changes(
        contractor_id=1, content_type="ContractorHuman"
    ):
        assert_type(change, FieldChange)
    await client.tasks.get_history(task_id=1)
    await client.employees.get_link_events(employee_id=1)
    await client.projects.search_history(project_id=1, query="example")
    await client.todos.get_history(todo_id=1)
    async for _ in client.deals.iterate_history(deal_id=1):
        pass
    assert_type(client.iter_bulk_get([]), AsyncIterator[BulkCallResult])
    assert_type(await client.programs.get_trigger(1), ProgramTrigger)
    assert_type(await client.programs.get_trigger_log_set(2), TriggerLogSet)
    assert_type(await client.mass_actions.apply_trigger([1], trigger_id=2), MassActionReport)
    assert_type(await client.programs.update_trigger(1, name="New"), ProgramTrigger)
    tasks: list[dict[str, Any]] = [{"contentType": "Task", "id": 1}]
    assert_type(await client.mass_actions.do_action(tasks, action="act_done"), MassActionReport)
    assert_type(
        await client.mass_actions.entities_to_filters(tasks, filter_ids=[2], mode="include"),
        MassActionReport,
    )
    assert_type(
        await client.mass_actions.create_consignment(
            [{"contentType": "Offer", "id": 1}], type="income", warehouse_id=2
        ),
        MassActionReport,
    )
    assert_type(
        await client.mass_actions.delete(tasks, mode="only_fake_drop", confirm=True),
        MassActionReport,
    )
