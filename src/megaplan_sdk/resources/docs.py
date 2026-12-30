"""Read documents and walk folder-scoped document lists."""

from collections import deque
from collections.abc import AsyncIterator
from typing import Any

from megaplan_sdk.exceptions import MegaplanError
from megaplan_sdk.http_client import HTTPClient
from megaplan_sdk.models.common import File
from megaplan_sdk.models.doc import Doc, DocFolder, DocVersion
from megaplan_sdk.resources.attachments import AttachmentsResource
from megaplan_sdk.resources.search import SearchableResource


def compact_employee_refs(data: Any, *, nested: bool = False) -> Any:
    """Copy API data, retaining only identity and name on nested employee links."""
    if isinstance(data, list):
        return [compact_employee_refs(row, nested=nested) for row in data]
    if isinstance(data, dict):
        if nested and data.get("contentType") == "Employee" and "id" in data:
            return {key: data[key] for key in ("contentType", "id", "name") if key in data}
        return {key: compact_employee_refs(value, nested=True) for key, value in data.items()}
    return data


class DocsResource(SearchableResource):
    """Read documents and manage document versions."""

    _search_route = "doc"
    _page_content_type = "Doc"

    def __init__(self, http_client: HTTPClient, attachments: AttachmentsResource) -> None:
        """Use the client's authorized JSON and binary transports."""
        super().__init__(http_client)
        self._attachments = attachments

    async def get(self, doc_id: int, *, compact: bool = False) -> Doc:
        """Get a document card, optionally shortening nested employee references."""
        path = self._build_path("api", "v3", "doc", str(doc_id))
        data = self._parse_single_response(await self._http.get(path))
        return Doc.model_validate(compact_employee_refs(data) if compact else data)

    @staticmethod
    def _version_path(doc_id: int, endpoint: str) -> str:
        if type(doc_id) is not int or doc_id <= 0:
            raise ValueError("Expected a positive document ID")
        return f"/api/v3/doc/{doc_id}/{endpoint}"

    async def get_versions(self, doc_id: int) -> list[DocVersion]:
        """List all versions of a document."""
        return await self._collection(self._version_path(doc_id, "versions"), DocVersion)

    async def get_actual_version(self, doc_id: int) -> DocVersion:
        """Get the current version of a document."""
        path = self._version_path(doc_id, "actualVersion")
        return DocVersion.model_validate(self._parse_single_response(await self._http.get(path)))

    async def get_version(self, doc_id: int, revision: int | str) -> DocVersion:
        """Get a document version by revision number, distinct from its ID."""
        number = str(revision)
        if not number.isascii() or not number.isdecimal():
            raise ValueError("Expected a numeric revision")
        path = self._version_path(doc_id, f"versionByRevision/{number}")
        return DocVersion.model_validate(self._parse_single_response(await self._http.get(path)))

    async def download_version(self, doc_id: int, revision: int | str | None = None) -> bytes:
        """Download a revision, defaulting to the current version."""
        version = (
            await self.get_actual_version(doc_id)
            if revision is None
            else await self.get_version(doc_id, revision)
        )
        if version.content is None:
            raise ValueError("Document version has no content")
        return await self.download(version.content)

    async def new_version(self, doc_id: int, file: File | dict[str, Any]) -> Doc:
        """Create a version from a previously uploaded file and return the updated card."""
        uploaded = File.model_validate(file)
        if uploaded.content_type != "File" or uploaded.id <= 0:
            raise ValueError("Expected an uploaded File with a positive ID")
        response = await self._http.post(
            self._version_path(doc_id, "newVersion"),
            json_data={"contentType": "File", "id": uploaded.id},
            retry_on_error=False,
        )
        return Doc.model_validate(self._parse_single_response(response))

    async def set_actual_version(self, doc_id: int, version_id: int) -> Doc:
        """Select an existing DocVersion by ID, not by revision number."""
        if type(version_id) is not int or version_id <= 0:
            raise ValueError("Expected a positive version ID")
        response = await self._http.post(
            self._version_path(doc_id, "setActualVersion"),
            json_data={"contentType": "DocVersion", "id": version_id},
            retry_on_error=False,
        )
        return Doc.model_validate(self._parse_single_response(response))

    async def get_folder(self, folder_id: int, *, compact: bool = False) -> DocFolder:
        """Get a folder, including the documents embedded in its card."""
        path = self._build_path("api", "v3", "docFolder", str(folder_id))
        data = self._parse_single_response(await self._http.get(path))
        return DocFolder.model_validate(compact_employee_refs(data) if compact else data)

    async def download(self, doc_or_content: Doc | File | str | dict[str, Any]) -> bytes:
        """Download a document's current version or a content object by its path.

        Raises:
            ValueError: The document has no available version or the content lacks a path.
        """
        content: Any = doc_or_content
        if isinstance(doc_or_content, dict) and (
            doc_or_content.get("contentType") == "Doc" or "actualVersion" in doc_or_content
        ):
            doc_or_content = Doc.model_validate(doc_or_content)
        if isinstance(doc_or_content, Doc):
            version = doc_or_content.actual_version
            if version is None or version.content is None:
                raise ValueError("Document has no current version with downloadable content")
            content = version.content
        if isinstance(content, str) and not content.startswith(("/", "https://", "http://")):
            raise ValueError("Document content has no downloadable file path")
        return await self._attachments.download(content)

    async def _entries(
        self, route: str, folder_id: int, limit: int
    ) -> AsyncIterator[dict[str, Any]]:
        path = self._build_path("api", "v3", route)
        params: dict[str, Any] = {
            "parentFolder": {"contentType": "DocFolder", "id": folder_id},
            "limit": limit,
        }
        if route == "doc":
            params["fields"] = ["actualVersion"]
        else:
            params["onlyRequestedFields"] = True
            params["fields"] = ["id"]
        seen_cursors: set[tuple[str, str]] = set()
        while True:
            page = self._parse_list_response(await self._http.get(path, params=params))
            if not page:
                return
            last = page[-1]
            cursor = {"contentType": last["contentType"], "id": last["id"]}
            key = (last["contentType"], str(last["id"]))
            if key in seen_cursors:
                raise MegaplanError(f"{route} pagination repeated its cursor")
            seen_cursors.add(key)
            for row in page:
                yield row
            params["pageAfter"] = cursor

    async def iterate(
        self, folder_id: int, recursive: bool = False, *, compact: bool = False, limit: int = 100
    ) -> AsyncIterator[Doc]:
        """Yield documents in this folder and optionally visit each descendant folder once."""
        if limit < 1:
            raise ValueError("limit must be positive")
        pending = deque([folder_id])
        visited = {folder_id}
        while pending:
            current = pending.popleft()
            async for row in self._entries("doc", current, limit):
                yield Doc.model_validate(compact_employee_refs(row) if compact else row)
            if recursive:
                async for folder in self._entries("docFolder", current, limit):
                    child = int(folder["id"])
                    if child not in visited:
                        pending.append(child)
                        visited.add(child)
