"""Main client for Megaplan SDK."""

import asyncio
from collections.abc import AsyncIterator, Iterable
from itertools import islice
from types import TracebackType
from typing import Any, Literal
from urllib.parse import unquote

from pydantic import BaseModel

from megaplan_sdk.auth import AuthManager
from megaplan_sdk.cache import EntityCache, invalidate_after_write
from megaplan_sdk.exceptions import MegaplanError, NotFoundError
from megaplan_sdk.http_client import HTTPClient
from megaplan_sdk.logging_config import logger, setup_logging
from megaplan_sdk.models.auth import AuthTokenResponse
from megaplan_sdk.models.base import BaseEntity
from megaplan_sdk.models.bulk import BulkCallResult, BulkEntitiesResult
from megaplan_sdk.resources.attachments import AttachmentsResource
from megaplan_sdk.resources.auth import AuthResource
from megaplan_sdk.resources.base import _EMPLOYEE_CONCURRENCY
from megaplan_sdk.resources.comments import CommentsResource
from megaplan_sdk.resources.contractors import ContractorsResource
from megaplan_sdk.resources.deals import DealsResource
from megaplan_sdk.resources.departments import DepartmentsResource
from megaplan_sdk.resources.docs import DocsResource, compact_employee_refs
from megaplan_sdk.resources.employees import EmployeesResource
from megaplan_sdk.resources.extra_fields import ExtraFieldsResource
from megaplan_sdk.resources.filters import FiltersResource
from megaplan_sdk.resources.finance import FinAccountsResource, FinOperationsResource
from megaplan_sdk.resources.history import HistoryResource
from megaplan_sdk.resources.invoices import InvoicesResource
from megaplan_sdk.resources.knowledge_article import KnowledgeArticleResource
from megaplan_sdk.resources.knowledge_base import KnowledgeBaseResource
from megaplan_sdk.resources.mass_actions import MassActionsResource
from megaplan_sdk.resources.notifications import NotificationsResource
from megaplan_sdk.resources.offers import OffersResource
from megaplan_sdk.resources.payers import PayersResource
from megaplan_sdk.resources.programs import ProgramsResource
from megaplan_sdk.resources.projects import ProjectsResource
from megaplan_sdk.resources.search import SearchResource
from megaplan_sdk.resources.stock import ConsignmentsResource, WarehousesResource
from megaplan_sdk.resources.tasks import TasksResource
from megaplan_sdk.resources.todos import TodosResource
from megaplan_sdk.types import TokenRefreshCallback

_ENTITY_BATCH_SIZE = 25


class MegaplanClient:
    """Main client for Megaplan API.

    Coordinates all resources and handles authentication.
    """

    def __init__(
        self,
        base_url: str,
        username: str | None = None,
        password: str | None = None,
        access_token: str | None = None,
        refresh_token: str | None = None,
        on_token_refresh: TokenRefreshCallback | None = None,
        timeout: float = 30.0,
        max_retries: int = 3,
        allow_http: bool = False,
        log_level: str = "WARNING",
        enable_cache: bool = True,
        cache_ttl: int = 300,
        cache_max_size: int = 1000,
        default_comments_limit: int | None = None,
        default_history_limit: int | None = None,
        proxy: str | None = None,
    ) -> None:
        """Initialize Megaplan client.

        Args:
            base_url: Base URL for Megaplan API (e.g., https://example.megaplan.ru).
            username: Username for authentication (optional if access_token provided).
            password: Password for authentication (optional if access_token provided).
                Note: Password is NOT stored in memory for security reasons.
            access_token: Pre-obtained access token (optional).
            refresh_token: Pre-obtained refresh token (optional). Lets the SDK
                renew the access token on its own after a process restart.
                Note that the server rotates the refresh token on every
                refresh — persist the new one via on_token_refresh.
            on_token_refresh: Called with every freshly issued token pair
                (AuthTokenResponse). The server rotates the refresh token on
                every refresh, so persisting the pair from here is the only
                way to survive a restart. May be sync or async; exceptions
                raised inside it are logged and swallowed. During an
                automatic refresh (proactive or reactive, inside
                ``_request()``) a failing callback loses the rotated pair
                permanently: nothing else returns it to the caller, and the
                previous refresh token is already dead server-side — so make
                the callback's persistence durable, not silently fallible.
                It is awaited while the internal refresh lock is held, so it
                must not call back into this client (a refresh-reachable call
                would deadlock) and should return quickly, since it
                serializes behind every other request.
            timeout: Request timeout in seconds.
            max_retries: Maximum number of retry attempts for 5xx errors.
            allow_http: Allow HTTP connections (insecure, only for dev/test).
            log_level: Logging level (DEBUG, INFO, WARNING, ERROR, CRITICAL).
            enable_cache: Enable entity caching (default: True).
            cache_ttl: Cache time-to-live in seconds (default: 300 = 5 minutes).
            cache_max_size: Maximum number of cached entities (default: 1000).
            default_comments_limit: Default limit for comments in get_full_details().
                None = use Megaplan API default (no explicit limit).
                This value is used only if comments_limit is not specified in method call.
            default_history_limit: Default limit for history in get_full_details().
                None = use Megaplan API default (no explicit limit).
                This value is used only if history_limit is not specified in method call.
            proxy: Proxy URL for HTTP requests (e.g., http://user:pass@proxy:8080).
                Supports HTTP, HTTPS, and SOCKS5 proxies.

        Security Note:
            For production use, it's recommended to use refresh tokens or pre-obtained
            access_token instead of username/password authentication.
        """
        # Setup logging
        setup_logging(log_level)
        logger.info(f"Initializing MegaplanClient for {base_url}")

        self.base_url = base_url
        self.username = username
        # Security: Do NOT store password in plain text
        self._http = HTTPClient(
            base_url,
            access_token=access_token,
            timeout=timeout,
            max_retries=max_retries,
            allow_http=allow_http,
            proxy=proxy,
        )
        self._auth_manager = AuthManager(
            self._http, on_token_refresh=on_token_refresh, on_session_change=self.clear_cache
        )
        self._http.set_token_provider(self._auth_manager)

        # Initialize entity cache
        self._cache = EntityCache(max_size=cache_max_size, ttl=cache_ttl) if enable_cache else None
        if self._cache:
            logger.debug(f"Entity cache enabled (max_size={cache_max_size}, ttl={cache_ttl}s)")

        if access_token or refresh_token:
            self._auth_manager.restore_token(access_token, refresh_token=refresh_token)
            logger.debug("MegaplanClient initialized with stored tokens")

        self.auth = AuthResource(self._http, cache=self._cache, auth_manager=self._auth_manager)
        self.tasks = TasksResource(
            self._http,
            cache=self._cache,
            default_comments_limit=default_comments_limit,
            default_history_limit=default_history_limit,
        )
        self.warehouses = WarehousesResource(self._http, cache=self._cache)
        self.consignments = ConsignmentsResource(self._http, cache=self._cache)
        self.fin_operations = FinOperationsResource(self._http, cache=self._cache)
        self.fin_accounts = FinAccountsResource(self._http, cache=self._cache)
        self.offers = OffersResource(self._http, cache=self._cache)
        self.invoices = InvoicesResource(self._http, cache=self._cache)
        self.programs = ProgramsResource(self._http, cache=self._cache)
        self.extra_fields = ExtraFieldsResource(self._http, cache=self._cache)
        self.projects = ProjectsResource(
            self._http,
            cache=self._cache,
            default_comments_limit=default_comments_limit,
            default_history_limit=default_history_limit,
        )
        self.deals = DealsResource(
            self._http,
            cache=self._cache,
            default_comments_limit=default_comments_limit,
            default_history_limit=default_history_limit,
        )
        self.mass_actions = MassActionsResource(
            self._http, self.deals, self.programs, cache=self._cache
        )
        self.history = HistoryResource(self._http)
        self.search = SearchResource(self._http)
        self.comments = CommentsResource(self._http, cache=self._cache)
        self.contractors = ContractorsResource(self._http, cache=self._cache)
        self.payers = PayersResource(self._http, cache=self._cache)
        self.employees = EmployeesResource(self._http, cache=self._cache)
        self.departments = DepartmentsResource(self._http, cache=self._cache)
        self.filters = FiltersResource(self._http, cache=self._cache)
        self.attachments = AttachmentsResource(self._http, cache=self._cache)
        self.docs = DocsResource(self._http, self.attachments)
        self.notifications = NotificationsResource(self._http, cache=self._cache)
        self.todos = TodosResource(self._http, cache=self._cache)
        self.knowledge_article = KnowledgeArticleResource(self._http, cache=self._cache)
        self.knowledge_base = KnowledgeBaseResource(
            self._http, cache=self._cache, article_resource=self.knowledge_article
        )

        # Security: Store password only for initial authentication if provided
        self._initial_password = password if (username and password) else None
        if self._initial_password:
            logger.debug("MegaplanClient initialized with username/password")

    async def __aenter__(self) -> "MegaplanClient":
        """Async context manager entry."""
        logger.debug("Entering MegaplanClient context")
        await self._http.open()

        # Perform initial authentication if credentials provided
        if self._initial_password and self.username:
            try:
                await self._auth_manager.authenticate(self.username, self._initial_password)
            except BaseException:
                await self.close()
                raise
            finally:
                self._initial_password = None

        logger.debug("MegaplanClient context ready")
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Async context manager exit."""
        await self.close()

    async def authenticate(self, username: str, password: str) -> AuthTokenResponse:
        """Manually authenticate with username and password.

        Args:
            username: User email or username.
            password: User password.

        Returns:
            Full token response. Persist ``.refresh_token`` — the server
            rotates it on every refresh and the returned one is the only
            guaranteed-valid token (FR-A).

        Note:
            For security, password is not stored. Use refresh tokens for
            subsequent authentications.
        """
        return await self._auth_manager.authenticate(username, password)

    async def raw(
        self,
        method: str,
        path: str,
        query: dict[str, Any] | None = None,
        json: dict[str, Any] | list[Any] | None = None,
        *,
        compact: bool = False,
    ) -> dict[str, Any]:
        """Call an API endpoint that has no dedicated resource yet.

        Keeps token refresh, retries and ``meta.errors`` handling — the reason
        to use this instead of a second HTTP client alongside the SDK. ``query``
        is encoded into Megaplan's query literal (``?{"limit": 60}``); do not
        build that literal yourself.

        Args:
            method: HTTP method (GET, POST, PUT, PATCH, DELETE).
            path: Full API path, e.g. ``/api/v3/notification``.
            query: Query parameters, encoded as the Megaplan JSON literal.
            json: Request body for POST/PUT/PATCH.
            compact: Shorten nested employee links in the returned data.

        Returns:
            Parsed response body including ``meta`` and ``data``.

        Examples:
            >>> body = await client.raw("GET", "/api/v3/notification", query={"limit": 60})
            >>> notifications = body["data"]
        """
        cache = self._cache if method.upper() in {"POST", "PUT", "PATCH", "DELETE"} else None
        with invalidate_after_write(cache, path):
            response = await self._http._request(
                method.upper(),
                path,
                params=query,
                json_data=json,
                retry_on_error=method.upper() in {"GET", "HEAD", "OPTIONS", "PUT", "DELETE"},
            )
        if compact and "data" in response:
            return {**response, "data": compact_employee_refs(response["data"])}
        return response

    async def bulk(self, calls: list[Any]) -> list[BulkCallResult]:
        """Send several API calls in one HTTP request (``POST /api/v3/bulk``).

        Use it when the same call has to be made for many entities — links of N
        deals, cards of N tasks — instead of a loop of N requests. Results keep
        the order of ``calls``; each one carries its own status, so handle them
        per element, not per batch.

        Args:
            calls: ApiCall models or dicts with method/url[/body].

        Returns:
            One result per call, in the same order.

        Raises:
            MegaplanError: The response cannot be matched one-to-one to calls.
                Verify writes before retrying an incomplete batch.

        Examples:
            >>> results = await client.bulk(
            ...     [{"method": "GET", "url": f"/api/v3/deal/{i}/linkedDeals"} for i in (86, 219)]
            ... )
            >>> [r.status for r in results]
            [200, 200]
        """
        return await self.deals._bulk_calls(calls)

    async def iter_bulk_get(
        self, paths: Iterable[str], *, batch_size: int = 10
    ) -> AsyncIterator[BulkCallResult]:
        """Read API paths in sequential batches, yielding per-call statuses in input order.

        A short or oversized response raises MegaplanError before yielding that batch.
        Results from earlier batches have already been delivered.
        """
        if type(batch_size) is not int or batch_size < 1:
            raise ValueError("batch_size must be a positive integer")
        if isinstance(paths, str):
            raise ValueError("Expected an iterable of API paths")
        iterator = iter(paths)
        while batch := list(islice(iterator, batch_size)):
            for path in batch:
                if not isinstance(path, str) or not path.startswith("/api/v3/"):
                    raise ValueError("Expected a local /api/v3/ path")
                segments = path.partition("?")[0].split("/")[3:]
                if (
                    "#" in path
                    or not path.isprintable()
                    or any(
                        not part
                        or part in {".", ".."}
                        or not part.isprintable()
                        or any(c in part for c in "/\\%?#")
                        for part in map(unquote, segments)
                    )
                ):
                    raise ValueError("Invalid API path")
            results = await self.bulk([{"method": "GET", "url": path} for path in batch])
            for result in results:
                yield result

    async def get_entities_by_links(
        self,
        links: Iterable[BaseModel | dict[str, Any]],
        *,
        keep_order: bool = True,
        on_missing: Literal["report", "skip", "raise"] = "report",
    ) -> BulkEntitiesResult:
        """Resolve mixed links, using individual reads for employees.

        Args:
            links: Entity models or dictionaries with contentType and a numeric id.
            keep_order: Reproduce input positions including duplicates. If false,
                return each resolved card once in retrieval order.
            on_missing: Report distinct missing links, omit them, or raise
                MegaplanError with the missing links in its errors attribute.

        Returns:
            Full cards, missing links, and the resolution method for each card.
        """
        if on_missing not in ("report", "skip", "raise"):
            raise ValueError("on_missing must be 'report', 'skip' or 'raise'")
        keys: list[tuple[str, int]] = []
        for link in links:
            ref = BaseEntity.model_validate(link, from_attributes=True)
            keys.append((ref.content_type, ref.id))
        unique = dict.fromkeys(keys)
        bulk_links = [{"contentType": ct, "id": i} for ct, i in unique if ct != "Employee"]
        cards: dict[tuple[str, int], dict[str, Any]] = {}
        for start in range(0, len(bulk_links), _ENTITY_BATCH_SIZE):
            batch = bulk_links[start : start + _ENTITY_BATCH_SIZE]
            for card in await self.deals._bulk_get_entities_by_links(batch):
                key = (card["contentType"], int(card["id"]))
                if key in unique and key[0] != "Employee":
                    cards[key] = card

        employees = [i for ct, i in unique if ct == "Employee"]
        for start in range(0, len(employees), _EMPLOYEE_CONCURRENCY):
            ids = employees[start : start + _EMPLOYEE_CONCURRENCY]
            results = await asyncio.gather(
                *(self._http.get(f"/api/v3/employee/{i}") for i in ids), return_exceptions=True
            )
            for employee_id, response in zip(ids, results, strict=True):
                if isinstance(response, NotFoundError):
                    continue
                if isinstance(response, BaseException):
                    raise response
                cards[("Employee", employee_id)] = response["data"]

        missing = [{"contentType": ct, "id": i} for ct, i in unique if (ct, i) not in cards]
        if missing and on_missing == "raise":
            raise MegaplanError(f"Entity links missing from response: {missing}", errors=missing)
        return BulkEntitiesResult(
            items=[cards[key] for key in keys if key in cards]
            if keep_order
            else list(cards.values()),
            missing=missing if on_missing == "report" else [],
            resolved_via={key: "get" if key[0] == "Employee" else "bulk" for key in cards},
        )

    async def close(self) -> None:
        """Close client and cleanup resources."""
        logger.debug("Closing MegaplanClient")
        await self._http.close()
        logger.debug("MegaplanClient closed")

    def set_access_token(self, access_token: str) -> None:
        """Set access token manually.

        Also clears any known expiry (delegates to ``restore_token()``
        without ``expires_at``), which disables proactive refresh for the
        rest of the session: the SDK no longer knows when this token
        expires, so it is only replaced reactively, after a 401.

        Args:
            access_token: OAuth2 access token.
        """
        self._auth_manager.restore_token(access_token)

    def clear_cache(self) -> None:
        """Clear all cached entities.

        Examples:
            >>> async with MegaplanClient(...) as client:
            ...     await client.tasks.list()  # Caches employees
            ...     client.clear_cache()  # Clear all cache
        """
        if self._cache:
            self._cache.clear()
            logger.debug("Entity cache cleared")

    def clear_cache_type(self, content_type: str) -> None:
        """Clear cache for specific entity type.

        Args:
            content_type: Entity type to clear (e.g., "Employee", "Contractor").

        Examples:
            >>> async with MegaplanClient(...) as client:
            ...     await client.employees.list()  # Caches employees
            ...     client.clear_cache_type("Employee")  # Clear only employees
        """
        if self._cache:
            self._cache.clear_type(content_type)
            logger.debug(f"Entity cache cleared for type: {content_type}")
