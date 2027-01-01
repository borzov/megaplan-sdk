"""Individual journal records."""

from megaplan_sdk.models.history import Changeset
from megaplan_sdk.resources.base import BaseResource, positive_id


class HistoryResource(BaseResource):
    """Journal records addressed by their own identifiers."""

    async def get_changeset(self, changeset_id: int) -> Changeset:
        """Fetch a single changeset by its ID."""
        return await self._get_entity("changeset", positive_id(changeset_id), Changeset)
