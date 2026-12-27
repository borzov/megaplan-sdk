"""Explicit selections and partial results for massAction."""

from collections import Counter
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel

from megaplan_sdk.exceptions import MegaplanError
from megaplan_sdk.models.base import BaseEntity


def _key(ref: Any) -> tuple[str, int] | None:
    if not isinstance(ref, dict):
        return None
    kind, pk = ref.get("contentType"), ref.get("id")
    if not isinstance(kind, str) or not kind.isidentifier():
        return None
    if isinstance(pk, str) and pk.isascii() and pk.isdecimal():
        try:
            pk = int(pk)
        except ValueError:
            return None
    if type(pk) is not int or pk <= 0:
        return None
    return kind, pk


def _targets(items: Sequence[BaseEntity | dict[str, Any]]) -> list[BaseEntity]:
    """Reject ambiguous selections before coercion or transport."""
    if not isinstance(items, Sequence) or not items:
        raise ValueError("Expected a non-empty sequence of entity references")
    refs: list[BaseEntity] = []
    seen: set[int] = set()
    for item in items:
        if isinstance(item, BaseEntity):
            item = {"contentType": item.content_type, "id": item.id}
        key = _key(item)
        if key is None or set(item) != {"contentType", "id"}:
            raise ValueError("Expected only contentType and a positive id")
        kind, pk = key
        if pk in seen or (refs and refs[0].content_type != kind):
            raise ValueError("Expected unique references of one entity type")
        seen.add(pk)
        refs.append(BaseEntity(contentType=kind, id=pk))
    return refs


class MassActionResult(BaseModel):
    """Outcome for one requested entity. None means unconfirmed."""

    entity: BaseEntity
    is_succeed: bool | None = None
    message: str | None = None


class MassActionReport(BaseModel):
    """Requested entities in input order and unassigned server records."""

    items: list[MassActionResult]
    unmatched: list[dict[str, Any]]

    @classmethod
    def from_payload(cls, entities: list[BaseEntity], data: object) -> "MassActionReport":
        """Only an explicit, unique result can confirm success or failure."""
        if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
            raise MegaplanError("Expected a list of mass action results")
        items = [MassActionResult(entity=entity) for entity in entities]
        by_key = {(item.entity.content_type, item.entity.id): item for item in items}
        # A bare card also counts as a response, but cannot confirm success.
        keys = [_key(row.get("entity")) or _key(row) for row in data]
        counts = Counter(keys)
        unmatched = []
        for key, row in zip(keys, data, strict=True):
            if (
                key is None
                or key not in by_key
                or counts[key] != 1
                or row.get("contentType") != "MassActionResult"
            ):
                unmatched.append(row)
                continue
            item = by_key[key]
            if isinstance(row.get("isSucceed"), bool):
                item.is_succeed = row["isSucceed"]
            if isinstance(row.get("message"), str):
                item.message = row["message"]
        return cls(items=items, unmatched=unmatched)
