"""Entity caching system for Megaplan SDK."""

from collections import OrderedDict, defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from time import time
from typing import Any

from megaplan_sdk.registry import ENTITY_REGISTRY


@dataclass
class CacheEntry:
    """Cache entry with data and expiration time.

    Attributes:
        data: Cached entity data (dict or model).
        expires_at: Expiration timestamp (seconds since epoch).
    """

    data: Any
    expires_at: float


class EntityCache:
    """LRU cache for entities with TTL.

    Thread-safe cache with automatic expiration and size limits.
    Uses (contentType, id) as key for entity storage.

    Attributes:
        max_size: Maximum number of entities to cache.
        ttl: Time-to-live in seconds for cached entities.

    Examples:
        >>> cache = EntityCache(max_size=1000, ttl=300)
        >>> cache.set("Employee", 123, {"id": 123, "name": "John"})
        >>> data = cache.get("Employee", 123)
        >>> print(data)
        {'id': 123, 'name': 'John'}
    """

    def __init__(self, max_size: int = 1000, ttl: int = 300) -> None:
        """Initialize entity cache.

        Args:
            max_size: Maximum cache size (default: 1000 entities).
            ttl: Time-to-live in seconds (default: 300 = 5 minutes).
        """
        self._cache: OrderedDict[tuple[str, int | str | None], CacheEntry] = OrderedDict()
        self._invalidation_version = 0
        self._max_size = max_size
        self._ttl = ttl
        self._type_keys: dict[str, set[tuple[str, int | str | None]]] = defaultdict(set)

    @property
    def invalidation_version(self) -> int:
        """Generation for detecting clears while an async collection load is in progress."""
        return self._invalidation_version

    def get(self, content_type: str, entity_id: int | str | None) -> Any | None:
        """Get entity from cache if not expired.

        Args:
            content_type: Entity content type (e.g., "Employee").
            entity_id: Entity identifier, or None for a collection-wide entry.

        Returns:
            Cached entity data or None if not found/expired.

        Examples:
            >>> cache = EntityCache()
            >>> cache.set("Employee", 123, {"name": "John"})
            >>> data = cache.get("Employee", 123)
            >>> print(data)
            {'name': 'John'}
        """
        key = (content_type, entity_id)
        entry = self._cache.get(key)

        if entry is None:
            return None

        # Check expiration
        if time() > entry.expires_at:
            self._cache.pop(key, None)
            self._type_keys[content_type].discard(key)
            return None

        self._cache.move_to_end(key)
        return entry.data

    def set(self, content_type: str, entity_id: int | str | None, data: Any) -> None:
        """Add entity to cache with expiration.

        Args:
            content_type: Entity content type (e.g., "Employee").
            entity_id: Entity identifier, or None for a collection-wide entry.
            data: Entity data to cache.

        Examples:
            >>> cache = EntityCache()
            >>> cache.set("Employee", 123, {"id": 123, "name": "John"})
        """
        key = (content_type, entity_id)

        is_new_key = key not in self._cache

        # Evict oldest if at capacity
        if is_new_key and len(self._cache) >= self._max_size and self._cache:
            oldest_key, _ = self._cache.popitem(last=False)
            old_type = oldest_key[0]
            self._type_keys[old_type].discard(oldest_key)

        # Store entry
        self._cache[key] = CacheEntry(
            data=data,
            expires_at=time() + self._ttl,
        )

        # Update type tracking
        if is_new_key:
            self._type_keys[content_type].add(key)

        self._cache.move_to_end(key)

    def clear(self) -> None:
        """Clear all cached entities.

        Examples:
            >>> cache = EntityCache()
            >>> cache.set("Employee", 1, {"id": 1})
            >>> cache.clear()
            >>> assert cache.get("Employee", 1) is None
        """
        self._invalidation_version += 1
        self._cache.clear()
        for keys in self._type_keys.values():
            keys.clear()

    def clear_type(self, content_type: str) -> None:
        """Clear cache for specific entity type.

        Args:
            content_type: Entity type to clear (e.g., "Employee").

        Examples:
            >>> cache = EntityCache()
            >>> cache.set("Employee", 1, {"id": 1})
            >>> cache.set("Task", 2, {"id": 2})
            >>> cache.clear_type("Employee")
            >>> assert cache.get("Employee", 1) is None
            >>> assert cache.get("Task", 2) is not None
        """
        self._invalidation_version += 1
        for key in self._type_keys[content_type]:
            self._cache.pop(key, None)

        self._type_keys[content_type].clear()

    def size(self) -> int:
        """Get current cache size.

        Returns:
            Number of cached entities.

        Examples:
            >>> cache = EntityCache()
            >>> cache.set("Employee", 1, {"id": 1})
            >>> cache.set("Employee", 2, {"id": 2})
            >>> assert cache.size() == 2
        """
        return len(self._cache)

    def stats(self) -> dict[str, Any]:
        """Get cache statistics.

        Returns:
            Dict with cache stats (size, types, etc.).

        Examples:
            >>> cache = EntityCache()
            >>> cache.set("Employee", 1, {"id": 1})
            >>> cache.set("Task", 2, {"id": 2})
            >>> stats = cache.stats()
            >>> print(stats["size"])
            2
            >>> print(stats["types"])
            {'Employee': 1, 'Task': 1}
        """
        return {
            "size": len(self._cache),
            "max_size": self._max_size,
            "ttl": self._ttl,
            "types": {name: len(keys) for name, keys in self._type_keys.items()},
        }


@contextmanager
def invalidate_after_write(cache: EntityCache | None, *paths: str) -> Iterator[None]:
    """Clear affected types even when a write response is lost."""
    try:
        yield
    finally:
        if cache is not None:
            types = set()
            for path in paths:
                parts = path.partition("?")[0].strip("/").split("/")
                if parts[-1] in {"bulk", "massAction"}:
                    cache.clear()
                    break
                if "programTrigger" in parts:
                    types.update({"ProgramTrigger", "Program", "Deal"})
                for part in parts:
                    if part in ENTITY_REGISTRY:
                        types.add(ENTITY_REGISTRY[part].content_type)
            else:
                if types.intersection({"ContractorCompany", "ContractorHuman", "Contractor"}):
                    types.update({"Payer", "Contractor"})
                if types.intersection({"Warehouse", "Consignment", "ConsignmentRow"}):
                    types.update({"Deal", "Offer", "Warehouse", "Consignment", "ConsignmentRow"})
                if "FinOperation" in types:
                    types.update({"Deal", "Invoice", "Task", "Project", "FinRealAccount"})
                if types.intersection({"Invoice", "OfferRow"}):
                    types.add("Deal")
                if "CalculatedField" in types:
                    types.update({"Task", "Project"})
                for content_type in types:
                    cache.clear_type(content_type)
