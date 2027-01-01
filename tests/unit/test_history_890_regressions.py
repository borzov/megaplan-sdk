"""Journal cursor and since_time regressions for 8.9.0.

The cursor and instant-comparison cases fail on 8.8.0. Mixed and unparseable
timestamps keep the old string comparison and must not raise.
"""

import pytest
from httpx import Response

from megaplan_sdk.exceptions import MegaplanError


def script(megaplan_api, path: str, pages: list) -> None:
    pending = list(pages)

    def handler(request):
        del request
        page = pending.pop(0) if pending else []
        return Response(200, json={"meta": {"status": 200}, "data": page})

    megaplan_api.router.request("GET", f"{megaplan_api.base_url}/api/v3/{path}").mock(
        side_effect=handler
    )


def row(record_id, content_type="Comment"):
    payload = {"id": record_id}
    if content_type is not None:
        payload["contentType"] = content_type
    return payload


def link(when, record_id="2000"):
    payload = {
        "contentType": "BasedOnHistory",
        "id": record_id,
        "basedModel": {"contentType": "Deal", "id": "86"},
        "generatedModel": {"contentType": "Deal", "id": "219"},
        "unlink": False,
    }
    if when is not None:
        payload["timeCreated"] = {"contentType": "DateTime", "value": when}
    return payload


async def take(iterator):
    items = []
    try:
        async for item in iterator:
            items.append(item)
    except MegaplanError:
        return items, True
    return items, False


async def test_repeated_full_page_is_rejected(megaplan_api, deals):
    """A→A: yield the first full page, then MegaplanError before the copy."""
    page = [row(7)]
    script(megaplan_api, "deal/219/history", [page, page])

    items, failed = await take(deals.iterate_history(deal_id=219, limit=1))

    assert failed, items
    assert [item["id"] for item in items] == [7]


async def test_repeated_full_page_is_rejected_for_raw(megaplan_api, deals):
    page = [row(7)]
    script(megaplan_api, "deal/219/history", [page, page])

    items, failed = await take(deals.iterate_history(deal_id=219, limit=1, raw=True))

    assert failed, items
    assert items == [row(7)]


async def test_cursor_cycle_is_rejected_before_the_third_page(megaplan_api, deals):
    """A→B→A: two pages, then MegaplanError before the repeated cursor."""
    script(megaplan_api, "deal/219/history", [[row(1)], [row(2)], [row(1)]])

    items, failed = await take(deals.iterate_history(deal_id=219, limit=1))

    assert failed, items
    assert [item["id"] for item in items] == [1, 2]


async def test_same_id_of_different_types_is_not_a_repeated_cursor(megaplan_api, deals):
    script(
        megaplan_api,
        "deal/219/history",
        [[row(7, "Comment")], [row(7, "Task")]],
    )

    items, failed = await take(deals.iterate_history(deal_id=219, limit=1))

    assert not failed
    assert [(item["contentType"], item["id"]) for item in items] == [
        ("Comment", 7),
        ("Task", 7),
    ]


async def test_string_and_int_ids_are_the_same_cursor(megaplan_api, deals):
    script(megaplan_api, "deal/219/history", [[row(7)], [row("7")]])

    items, failed = await take(deals.iterate_history(deal_id=219, limit=1))

    assert failed, items
    assert [item["id"] for item in items] == [7]


async def test_missing_type_repeats_on_the_third_page(megaplan_api, deals):
    """(None, 7) → (Type, 7) → (None, 7) yields the middle page, then errors."""
    script(
        megaplan_api,
        "deal/219/history",
        [[row(7, None)], [row(7, "Comment")], [row(7, None)]],
    )

    items, failed = await take(deals.iterate_history(deal_id=219, limit=1))

    assert failed, items
    assert [item.get("contentType") for item in items] == [None, "Comment"]


async def test_short_page_stops_without_an_error(megaplan_api, deals):
    script(megaplan_api, "deal/219/history", [[row(1), row(2)], [row(2)]])

    items, failed = await take(deals.iterate_history(deal_id=219, limit=2))

    assert not failed
    assert [item["id"] for item in items] == [1, 2, 2]


async def test_full_page_without_id_stops_after_yielding_it(megaplan_api, deals):
    script(megaplan_api, "deal/219/history", [[{"contentType": "Comment"}]])

    items, failed = await take(deals.iterate_history(deal_id=219, limit=1))

    assert not failed
    assert items == [{"contentType": "Comment"}]


async def test_overlap_with_a_new_end_cursor_is_kept(megaplan_api, deals):
    script(megaplan_api, "deal/219/history", [[row(1), row(2)], [row(2), row(3)]])

    items, failed = await take(deals.iterate_history(deal_id=219, limit=2))

    assert not failed
    assert [item["id"] for item in items] == [1, 2, 2, 3]


async def test_link_events_reject_a_repeated_full_page(megaplan_api, deals):
    page = [link("2026-10-01T11:00:00Z")]
    script(megaplan_api, "deal/219/history", [page, page])

    try:
        events = await deals.get_link_events(deal_id=219, limit=1)
    except MegaplanError:
        return
    pytest.fail(f"expected MegaplanError, got ids {[event.id for event in events]}")


async def test_contractor_iterate_history_rejects_a_repeated_full_page(megaplan_api, contractors):
    page = [row(7)]
    script(megaplan_api, "contractorCompany/66/history", [page, page])

    items, failed = await take(
        contractors.iterate_history(66, limit=1, content_type="ContractorCompany")
    )

    assert failed, items
    assert [item["id"] for item in items] == [7]


async def test_earlier_offset_is_excluded(megaplan_api, deals):
    """12:00+03 is 09:00Z and is not after 10:00Z."""
    script(megaplan_api, "deal/219/history", [[link("2026-10-01T12:00:00+03:00")]])

    events = await deals.get_link_events(deal_id=219, since_time="2026-10-01T10:00:00Z")

    assert events == []


async def test_later_offset_is_kept(megaplan_api, deals):
    """15:00+03 is 12:00Z and is after 10:00Z."""
    script(megaplan_api, "deal/219/history", [[link("2026-10-01T15:00:00+03:00")]])

    events = await deals.get_link_events(deal_id=219, since_time="2026-10-01T10:00:00Z")

    assert [event.id for event in events] == [2000]


async def test_fractional_second_after_z_threshold_is_kept(megaplan_api, deals):
    script(megaplan_api, "deal/219/history", [[link("2026-10-01T10:00:00.100Z")]])

    events = await deals.get_link_events(deal_id=219, since_time="2026-10-01T10:00:00Z")

    assert [event.id for event in events] == [2000]


@pytest.mark.parametrize(
    ("value", "threshold"),
    [
        ("2026-10-01T10:00:00+00:00", "2026-10-01T10:00:00Z"),
        ("2026-10-01T10:00:00Z", "2026-10-01T10:00:00+00:00"),
    ],
)
async def test_equal_z_and_offset_are_excluded(megaplan_api, deals, value, threshold):
    script(megaplan_api, "deal/219/history", [[link(value)]])

    events = await deals.get_link_events(deal_id=219, since_time=threshold)

    assert events == []


async def test_later_naive_time_is_kept_and_equal_naive_time_is_excluded(megaplan_api, deals):
    script(
        megaplan_api,
        "deal/219/history",
        [[link("2026-10-01T12:00:00", "2001"), link("2026-10-01T10:00:00", "2000")]],
    )

    events = await deals.get_link_events(deal_id=219, since_time="2026-10-01T10:00:00")

    assert [event.id for event in events] == [2001]


async def test_missing_time_is_skipped_when_threshold_is_set(megaplan_api, deals):
    script(megaplan_api, "deal/219/history", [[link(None)]])

    events = await deals.get_link_events(deal_id=219, since_time="2026-10-01T10:00:00Z")

    assert events == []


async def test_since_id_and_since_time_both_apply(megaplan_api, deals):
    script(
        megaplan_api,
        "deal/219/history",
        [[link("2026-10-01T11:00:00Z", "50"), link("2026-10-01T12:00:00+03:00", "2000")]],
    )

    events = await deals.get_link_events(
        deal_id=219, since_id=1000, since_time="2026-10-01T10:00:00Z"
    )

    assert events == []


async def test_absent_since_time_does_not_filter_by_time(megaplan_api, deals):
    script(megaplan_api, "deal/219/history", [[link("2026-10-01T12:00:00+03:00")]])

    events = await deals.get_link_events(deal_id=219, since_time=None)

    assert [event.id for event in events] == [2000]


async def test_mixed_dates_keep_string_order_without_raising(megaplan_api, deals):
    script(megaplan_api, "deal/219/history", [[link("2026-10-01T12:00:00+00:00")]])

    events = await deals.get_link_events(deal_id=219, since_time="2026-10-01T10:00:00")

    assert [event.id for event in events] == [2000]


async def test_unparseable_dates_keep_string_order_without_raising(megaplan_api, deals):
    script(megaplan_api, "deal/219/history", [[link("not-a-date")]])

    events = await deals.get_link_events(deal_id=219, since_time="2026-10-01T10:00:00Z")

    assert [event.id for event in events] == [2000]


async def test_unparseable_threshold_on_an_empty_journal_returns_empty(megaplan_api, deals):
    script(megaplan_api, "deal/219/history", [[]])

    events = await deals.get_link_events(deal_id=219, since_time="not-a-date")

    assert events == []
