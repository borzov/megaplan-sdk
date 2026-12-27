"""Mass action targets and per-entity outcomes."""

import pytest

from megaplan_sdk import MegaplanError
from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.mass_actions import MassActionReport, _targets


def task(i):
    return {"contentType": "Task", "id": i}


def result(i, success):
    return {"contentType": "MassActionResult", "entity": task(i), "isSucceed": success}


def test_mass_action_reconcile_by_reference():
    unexpected = result(5, True)
    report = MassActionReport.from_payload(
        _targets([task(i) for i in range(1, 5)]),
        [
            dict(result("2", False), message="denied"),
            result(1, True),
            {"contentType": "MassActionResult", "entity": task(3)},
            unexpected,
        ],
    )
    assert [row.entity.id for row in report.items] == [1, 2, 3, 4]
    assert [row.is_succeed for row in report.items] == [True, False, None, None]
    assert report.items[1].message == "denied"
    assert report.unmatched == [unexpected]


def test_mass_action_ambiguous_results():
    entities = _targets([task(1), task(2)])
    data = [
        result(1, True),
        result("1", False),
        task(2),
        {"contentType": "Response", "data": result(2, True)},
        {"contentType": "MassActionResult", "isSucceed": True},
        dict(result(2, True), entity={"contentType": "Deal", "id": 2}),
        dict(result(2, True), contentType="NewResult"),
        result(True, True),
    ]
    report = MassActionReport.from_payload(entities, data)
    assert all(row.is_succeed is None for row in report.items)
    assert report.unmatched == data
    assert MassActionReport.from_payload(entities, []).items == report.items
    assert MassActionReport.from_payload(entities, [result(1, "true")]).items[0].is_succeed is None
    for invalid in (None, {}, [None]):
        with pytest.raises(MegaplanError):
            MassActionReport.from_payload(entities, invalid)


@pytest.mark.parametrize(
    "bad",
    [
        [],
        "1",
        [None],
        [task(True)],
        [task(1.0)],
        [task("")],
        [task(" 1")],
        [task(-1)],
        [task(0)],
        [task("0")],
        [task(7), task("7")],
        [task(1), {"contentType": "Deal", "id": 2}],
        [dict(task(1), filter={})],
        [dict(task(1), query="x")],
        [{"id": 1}],
        [dict(task(1), contentType=" ")],
    ],
)
def test_mass_action_invalid_targets(bad):
    with pytest.raises(ValueError):
        _targets(bad)


def test_mass_action_targets_strip_models():
    obj = BaseEntity(**task(7), name="ignore", filter={"ignore": True})
    assert _targets([obj])[0].model_dump(by_alias=True, exclude_none=True) == task(7)
