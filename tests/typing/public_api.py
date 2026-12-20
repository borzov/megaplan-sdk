"""Static checks against an installed wheel, including dynamically bound ID keywords."""

from typing import assert_type

from megaplan_sdk import (
    DocVersion,
    ExtraField,
    Invoice,
    InvoiceTemplate,
    MegaplanClient,
    Offer,
    OfferCategory,
    OfferRow,
    Program,
    Project,
)
from megaplan_sdk.models.task import Task


async def check_public_api(client: MegaplanClient) -> None:
    """Check concrete result types and resource-specific history arguments."""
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
    await client.tasks.get_history(task_id=1)
    await client.employees.get_link_events(employee_id=1)
    await client.projects.search_history(project_id=1, query="example")
    await client.todos.get_history(todo_id=1)
    async for _ in client.deals.iterate_history(deal_id=1):
        pass
