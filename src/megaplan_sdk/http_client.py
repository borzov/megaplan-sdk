"""HTTP client for Megaplan API."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import quote

import httpx

from megaplan_sdk.exceptions import AuthenticationError, raise_for_status
from megaplan_sdk.logging_config import logger, sanitize_dict
from megaplan_sdk.types import TokenProvider


class HTTPClient:
    """HTTP client with authentication, retry logic, and response validation.

    Handles:
    - Automatic access token injection
    - JSON parameters in query string
    - Retry logic with exponential backoff
    - Response validation
    - Error handling
    """

    def __init__(
        self,
        base_url: str,
        access_token: str | None = None,
        timeout: float = 30.0,
        max_retries: int = 3,
        allow_http: bool = False,
        proxy: str | None = None,
    ) -> None:
        """Initialize HTTP client.

        Args:
            base_url: Base URL for Megaplan API (e.g., https://example.megaplan.ru).
            access_token: Optional access token for authentication.
            timeout: Request timeout in seconds.
            max_retries: Maximum number of retry attempts for 5xx errors.
            allow_http: Allow HTTP connections (insecure, only for dev/test).
            proxy: Proxy URL for HTTP requests (e.g., http://user:pass@proxy:8080).
                Supports HTTP, HTTPS, and SOCKS5 proxies.

        Raises:
            ValueError: If base_url is not HTTPS and allow_http is False.
        """
        # Security: Validate HTTPS URL
        if not base_url.startswith("https://") and not allow_http:
            raise ValueError(
                f"Only HTTPS URLs are allowed for security. Got: {base_url}. "
                f"Use allow_http=True only for development/testing."
            )

        self.base_url = base_url.rstrip("/")
        self._access_token: str | None = access_token
        self.timeout = timeout
        self.max_retries = max_retries
        self._allow_http = allow_http
        self._proxy = proxy
        self._client: httpx.AsyncClient | None = None
        self._token_provider: TokenProvider | None = None

    @property
    def access_token(self) -> str | None:
        """Access token for authentication (read-only)."""
        return self._access_token

    async def __aenter__(self) -> "HTTPClient":
        """Async context manager entry."""
        await self._ensure_client()
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Async context manager exit."""
        await self.close()

    async def _ensure_client(self) -> None:
        """Ensure HTTP client is initialized."""
        if self._client is None:
            # Configure connection pooling for better performance
            limits = httpx.Limits(
                max_connections=100,  # Maximum total connections
                max_keepalive_connections=20,  # Keep 20 connections alive
                keepalive_expiry=30.0,  # Keep connections alive for 30 seconds
            )

            # No client-level default Content-Type: _build_headers() already sets
            # it per-request, and a sticky default here would survive the
            # multipart pop in _request() below, forcing "application/json" onto
            # files= uploads instead of httpx's auto-computed multipart boundary.
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.timeout,
                limits=limits,
                follow_redirects=True,
                proxy=self._proxy,
            )

    async def close(self) -> None:
        """Close HTTP client."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def set_access_token(self, access_token: str | None) -> None:
        """Set access token for authentication.

        Args:
            access_token: OAuth2 access token (or None to clear).
        """
        self._access_token = access_token

    def set_token_provider(self, provider: TokenProvider | None) -> None:
        """Wire the transport to a token source for automatic refresh.

        Without a provider the transport keeps its pre-0.6.2 behaviour: the
        token is whatever was last set, and a 401 surfaces to the caller.

        Args:
            provider: Token provider (normally the AuthManager), or None to
                detach.
        """
        self._token_provider = provider

    async def _refresh_after_401(self, rejected_token: str | None) -> str | None:
        """Ask the token provider for a replacement after a rejected request.

        Args:
            rejected_token: The token that was actually sent with the
                rejected request (captured by the caller at send time, not
                re-read from ``self._access_token`` — a concurrent refresh
                may have already replaced it by the time this runs).

        Returns:
            The new token, or None when there is no provider or refreshing
            is impossible — the caller then surfaces the original 401.

        Raises:
            AuthenticationError: If the provider's refresh token was itself
                rejected; the message explains how to recover.
        """
        if self._token_provider is None:
            return None

        logger.info("Request rejected with 401; attempting token refresh")
        return await self._token_provider.refresh_expired_token(rejected_token)

    def _build_url(self, path: str, params: dict[str, Any] | None = None) -> str:
        """Build URL with JSON parameters in query string.

        Megaplan API expects JSON parameters in query string format:
        /api/v3/task?{"limit":5}

        Args:
            path: API path (e.g., /api/v3/task).
            params: Query parameters as dictionary.

        Returns:
            Full URL with query string.
        """
        url = f"{self.base_url}{path}"

        if params:
            params_json = json.dumps(params, ensure_ascii=False)
            url = f"{url}?{quote(params_json, safe='')}"

        return url

    def _build_headers(self, extra_headers: dict[str, str] | None = None) -> dict[str, str]:
        """Build request headers with authentication.

        Args:
            extra_headers: Additional headers to include.

        Returns:
            Headers dictionary.
        """
        headers: dict[str, str] = {"Content-Type": "application/json"}

        if self._access_token:
            headers["Authorization"] = f"Bearer {self._access_token}"

        if extra_headers:
            headers.update(extra_headers)

        return headers

    async def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_data: dict[str, Any] | list[Any] | None = None,
        files: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        retry_on_error: bool = False,
    ) -> dict[str, Any]:
        """Make HTTP request with retry logic.

        Args:
            method: HTTP method (GET, POST, DELETE, etc.).
            path: API path.
            params: Query parameters.
            json_data: JSON body data.
            files: Files for multipart/form-data.
            headers: Additional headers.
            retry_on_error: Replay network/5xx/429 failures. Disable for writes
                whose outcome may be unknown. A rejected 401 still permits
                one replay after authentication refresh.

        Returns:
            Response JSON as dictionary.

        Raises:
            MegaplanError: For various error conditions.
        """
        await self._ensure_client()
        assert self._client is not None  # For mypy: ensured by _ensure_client()

        if self._token_provider is not None:
            await self._token_provider.ensure_valid_token()

        url = self._build_url(path, params)

        attempt = 0
        # The auth retry gets its own budget: max_retries is documented as the
        # 5xx/network budget, and max_retries=0 must not disable auto-refresh.
        max_attempt = self.max_retries if retry_on_error else 0
        auth_retried = False

        while attempt <= max_attempt:
            # Headers are rebuilt every attempt: a refresh between attempts
            # changes the token, and a stale Authorization header would make
            # the replay fail exactly like the original request did.
            request_headers = self._build_headers(headers)
            if files:
                request_headers.pop("Content-Type", None)
            sent_token = self._access_token

            try:
                logger.debug(
                    f"Making {method} request to {path}",
                    extra={
                        "method": method,
                        "path": path,
                        "params": sanitize_dict(params) if params else None,
                        "attempt": attempt + 1,
                    },
                )

                response = await self._client.request(
                    method=method,
                    url=url,
                    headers=request_headers,
                    json=json_data,
                    files=files,
                )

                response.raise_for_status()
                response_data: dict[str, Any] = response.json()

                meta = response_data.get("meta", {})
                status = meta.get("status", response.status_code)

                # Megaplan reports some failures with HTTP 200 and a status
                # inside the envelope, so the 401 branch must cover both.
                if status == 401 and not auth_retried:
                    new_token = await self._refresh_after_401(sent_token)
                    if new_token is not None:
                        auth_retried = True
                        max_attempt += 1
                        attempt += 1
                        continue

                if status != 200:
                    raise_for_status(status, response_data)

                logger.debug(
                    f"{method} {path} succeeded",
                    extra={"status_code": response.status_code, "attempt": attempt + 1},
                )

                return response_data

            except httpx.HTTPStatusError as e:
                status_code = e.response.status_code

                logger.warning(
                    f"HTTP error {status_code} on {method} {path}",
                    extra={"status_code": status_code, "attempt": attempt + 1},
                )

                if status_code == 401 and not auth_retried:
                    new_token = await self._refresh_after_401(sent_token)
                    if new_token is not None:
                        auth_retried = True
                        max_attempt += 1
                        attempt += 1
                        continue

                # Handle 429 Rate Limit
                if status_code == 429:
                    retry_after = e.response.headers.get("Retry-After", "60")
                    try:
                        wait_time = int(retry_after)
                    except ValueError:
                        # Retry-After might be a date string, default to 60s
                        wait_time = 60

                    logger.warning(
                        f"Rate limit exceeded (429). Retry after {wait_time}s",
                        extra={"wait_time": wait_time, "attempt": attempt + 1},
                    )

                    if attempt < max_attempt:
                        await asyncio.sleep(wait_time)
                        attempt += 1
                        continue

                # Handle 5xx Server Errors
                if 500 <= status_code < 600 and attempt < max_attempt:
                    # Check Retry-After header
                    retry_after_header = e.response.headers.get("Retry-After")
                    if retry_after_header:
                        try:
                            wait_time = int(retry_after_header)
                        except ValueError:
                            wait_time = 2**attempt
                    else:
                        wait_time = 2**attempt

                    logger.info(
                        f"Retrying after {wait_time}s (attempt {attempt + 1}/{max_attempt})",
                        extra={"wait_time": wait_time, "attempt": attempt + 1},
                    )
                    await asyncio.sleep(wait_time)
                    attempt += 1
                    continue

                # Parse error response
                response_data = {}
                if e.response:
                    try:
                        response_data = e.response.json()
                    except json.JSONDecodeError:
                        logger.warning("Failed to parse error response as JSON")
                        response_data = {"meta": {"errors": [{"message": e.response.text[:200]}]}}

                raise_for_status(status_code, response_data)

            except httpx.RequestError as e:
                logger.warning(
                    f"Request error on {method} {path}: {str(e)}",
                    extra={"error_type": type(e).__name__, "attempt": attempt + 1},
                )

                if attempt < max_attempt:
                    wait_time = 2**attempt
                    logger.info(
                        f"Retrying after {wait_time}s (attempt {attempt + 1}/{max_attempt})",
                        extra={"wait_time": wait_time, "attempt": attempt + 1},
                    )
                    await asyncio.sleep(wait_time)
                    attempt += 1
                    continue
                raise

        raise RuntimeError("Unexpected error in request")

    async def get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Make GET request.

        Args:
            path: API path.
            params: Query parameters.
            headers: Additional headers.

        Returns:
            Response JSON as dictionary.
        """
        return await self._request("GET", path, params=params, headers=headers, retry_on_error=True)

    async def post(
        self,
        path: str,
        json_data: dict[str, Any] | list[Any] | None = None,
        files: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        *,
        retry_on_error: bool = False,
    ) -> dict[str, Any]:
        """Make POST request.

        Args:
            path: API path.
            json_data: JSON body data.
            files: Files for multipart/form-data.
            params: Query parameters.
            headers: Additional headers.
            retry_on_error: Whether to replay network/5xx/429 failures.

        Returns:
            Response JSON as dictionary.
        """
        return await self._request(
            "POST",
            path,
            json_data=json_data,
            files=files,
            params=params,
            headers=headers,
            retry_on_error=retry_on_error,
        )

    async def put(
        self,
        path: str,
        json_data: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Make PUT request.

        Args:
            path: API path.
            json_data: JSON body data.
            params: Query parameters.
            headers: Additional headers.

        Returns:
            Response JSON as dictionary.
        """
        return await self._request(
            "PUT", path, json_data=json_data, params=params, headers=headers, retry_on_error=True
        )

    async def delete(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        *,
        retry_on_error: bool = True,
    ) -> dict[str, Any]:
        """Make DELETE request.

        Args:
            path: API path.
            params: Query parameters.
            headers: Additional headers.
            retry_on_error: Retry on network/5xx/429 errors (disable for
                non-idempotent or reviewed mutations).

        Returns:
            Response JSON as dictionary.
        """
        return await self._request(
            "DELETE",
            path,
            params=params,
            headers=headers,
            retry_on_error=retry_on_error,
        )

    async def open(self) -> None:
        """Open the underlying HTTP connection pool.

        Public counterpart of the async context manager entry, for callers
        managing the lifecycle manually. Pair with close().
        """
        await self._ensure_client()

    async def post_form(
        self,
        url: str,
        data: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Make POST request with form data (OAuth token endpoints).

        Exists solely for authentication: no token injection, no Megaplan
        envelope validation. Owns the transport entirely — failures surface
        as AuthenticationError, so callers never handle httpx.

        Args:
            url: Full URL (not just path).
            data: Form data dictionary.
            headers: Optional headers.

        Returns:
            Parsed response JSON.

        Raises:
            AuthenticationError: On HTTP error status, network failure,
                or a non-JSON response body.
        """
        await self._ensure_client()
        assert self._client is not None  # For mypy: ensured by _ensure_client()
        try:
            response = await self._client.post(url, data=data, headers=headers)
            response.raise_for_status()
            return response.json()  # type: ignore[no-any-return]
        except httpx.HTTPStatusError as e:
            raise AuthenticationError(
                f"Authentication request failed with status {e.response.status_code}"
            ) from e
        except (httpx.HTTPError, json.JSONDecodeError) as e:
            raise AuthenticationError(f"Authentication request failed: {e}") from e

    def _binary_url(self, path: str) -> str:
        """Join an attachment path to base_url; pass same-origin URLs through.

        Same-origin policy: an absolute URL is only followed if it uses
        the same scheme, hostname and effective port as ``base_url``. This
        keeps the Bearer token from being sent to an arbitrary third-party
        host or over plaintext HTTP. Relative paths are always joined to
        ``base_url`` and carry no such risk.

        Args:
            path: Relative path or absolute ``http(s)://`` URL.

        Returns:
            Full URL to request.

        Raises:
            ValueError: If an absolute URL uses ``http://`` without
                ``allow_http=True``, or targets a host different from
                ``base_url``.
        """
        if path.startswith("//"):
            raise ValueError("File path must be relative to this account or use its full origin")
        if path.startswith(("http://", "https://")):
            try:
                target = httpx.URL(path)
            except httpx.InvalidURL as exc:
                raise ValueError("Invalid download path") from exc
            if target.scheme == "http" and not self._allow_http:
                raise ValueError("Download path must use the client HTTPS origin")
            origin = httpx.URL(self.base_url)
            if (target.scheme, target.host, target.port) != (
                origin.scheme,
                origin.host,
                origin.port,
            ):
                raise ValueError(
                    "Binary download URL must have the same origin (scheme, host and port) as the client"
                )
            return path
        return f"{self.base_url}{path}"

    @asynccontextmanager
    async def stream_binary(self, path: str) -> AsyncIterator[httpx.Response]:
        """Stream an authorized binary resource (attachments; #FR-C).

        Args:
            path: Relative path from an ``Attache``/``File`` model (e.g.
                ``/attach/SdfFileM_File/File/1/2/x.png``) or an absolute URL.
                Absolute URLs must be same-origin with ``base_url`` and use
                HTTPS (unless ``allow_http=True``); see :meth:`_binary_url`.

        Yields:
            The open streaming ``httpx.Response``; iterate ``aiter_bytes()``.

        Raises:
            ValueError: If ``path`` is an absolute URL that fails the
                same-origin/HTTPS policy (see :meth:`_binary_url`).
            MegaplanError: Subclasses mapped from the HTTP status code.

        Note:
            Only the proactive half of auto-refresh applies here: a 401 on an
            already-open stream is not retried, because replaying it means
            re-opening the connection. Call the method again after
            re-authenticating.
        """
        await self._ensure_client()
        assert self._client is not None  # For mypy: ensured by _ensure_client()

        if self._token_provider is not None:
            await self._token_provider.ensure_valid_token()

        headers = self._build_headers()
        headers.pop("Content-Type", None)

        async with self._client.stream("GET", self._binary_url(path), headers=headers) as response:
            if response.status_code >= 400:
                await response.aread()
                raise_for_status(
                    response.status_code,
                    {},
                    f"Binary download failed for {path}",
                )
            yield response

    async def get_binary(self, path: str) -> bytes:
        """Download an authorized binary resource fully into memory (#FR-C).

        For large files prefer :meth:`stream_binary`. Absolute ``path``
        values are subject to the same-origin/HTTPS policy documented on
        :meth:`stream_binary`.

        Raises:
            ValueError: If ``path`` is an absolute URL that fails the
                same-origin/HTTPS policy (see :meth:`_binary_url`).
            MegaplanError: Subclasses mapped from the HTTP status code.
        """
        async with self.stream_binary(path) as response:
            return await response.aread()
