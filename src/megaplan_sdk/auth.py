"""OAuth2 authentication for Megaplan API."""

import asyncio
import inspect
import time
from collections.abc import Callable
from typing import cast

from pydantic import ValidationError as PydanticValidationError

from megaplan_sdk.exceptions import AuthenticationError
from megaplan_sdk.http_client import HTTPClient
from megaplan_sdk.logging_config import logger
from megaplan_sdk.models.auth import AuthTokenResponse
from megaplan_sdk.types import AuthTokenPayload, TokenRefreshCallback


class AuthManager:
    """Manages OAuth2 authentication and token lifecycle.

    Handles token acquisition, refresh, and expiration tracking.
    Transport concerns live behind HTTPClient.post_form — this module
    only interprets token payloads.
    """

    _REAUTH_HINT = (
        "The refresh token was rejected by the server. Refresh tokens are "
        "single-use and rotate on every refresh, so a stale one always fails. "
        "Re-authenticate with client.authenticate(username, password)."
    )

    def __init__(
        self,
        http_client: HTTPClient,
        on_token_refresh: TokenRefreshCallback | None = None,
        *,
        on_session_change: Callable[[], None] | None = None,
    ) -> None:
        """Initialize auth manager.

        Args:
            http_client: HTTP client for making requests.
            on_token_refresh: Optional hook called with every freshly issued
                token pair, so the application can persist the rotated
                refresh token. May be sync or async.
            on_session_change: Clear session data on login, token replacement or logout.
        """
        self._http = http_client
        self._on_session_change = on_session_change
        self._on_token_refresh = on_token_refresh
        self._access_token: str | None = None
        self._refresh_token: str | None = None
        self._expires_at: float | None = None
        self._refresh_lock = asyncio.Lock()

    def _apply_token_response(self, token_data: AuthTokenPayload) -> AuthTokenResponse:
        """Store a token endpoint payload and propagate the token to HTTP.

        Args:
            token_data: Parsed token endpoint response.

        Returns:
            The parsed token response (FR-A/FR-B).

        Raises:
            pydantic.ValidationError: If the payload lacks ``access_token``.
        """
        token_response = AuthTokenResponse(**token_data)
        self._access_token = token_response.access_token
        self._refresh_token = token_response.refresh_token
        self._expires_at = time.time() + token_response.expires_in
        self._http.set_access_token(self._access_token)
        return token_response

    async def _emit_token_refresh(self, token_response: AuthTokenResponse) -> None:
        """Hand a freshly issued token pair to the application hook.

        Failures are logged and swallowed: the refresh itself succeeded, and
        the caller still receives the token response as a return value, so
        killing an otherwise-successful request would be the worse outcome.

        Args:
            token_response: The token pair just issued by the server.
        """
        if self._on_token_refresh is None:
            return

        try:
            result = self._on_token_refresh(token_response)
            if inspect.isawaitable(result):
                await result
        except Exception:
            logger.exception("on_token_refresh callback failed; token pair was not persisted")

    async def authenticate(self, username: str, password: str) -> AuthTokenResponse:
        """Authenticate with username and password.

        Args:
            username: User email or username.
            password: User password.

        Returns:
            Full token response (access_token, refresh_token, expires_in).

        Raises:
            AuthenticationError: If authentication fails.
        """
        logger.info("Authentication attempt")

        try:
            response = await self._http.post_form(
                f"{self._http.base_url}/api/v3/auth/access_token",
                data={
                    "username": username,
                    "password": password,
                    "grant_type": "password",
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            token_data = cast(AuthTokenPayload, response)
            token_response = self._apply_token_response(token_data)
        except (KeyError, PydanticValidationError):
            raise AuthenticationError("Invalid authentication response") from None

        if self._on_session_change:
            self._on_session_change()
        await self._emit_token_refresh(token_response)
        logger.info("Authentication successful")
        return token_response

    async def refresh(self, refresh_token: str | None = None) -> AuthTokenResponse:
        """Refresh access token.

        Args:
            refresh_token: Optional refresh token. Uses stored token if not provided.

        Returns:
            Full token response (access_token, refresh_token, expires_in).

        Raises:
            AuthenticationError: If refresh fails.
        """
        token = refresh_token or self._refresh_token
        if not token:
            logger.error("No refresh token available for token refresh")
            raise AuthenticationError("No refresh token available")

        logger.info("Refreshing access token")

        try:
            response = await self._http.post_form(
                f"{self._http.base_url}/api/v3/auth/access_token",
                data={
                    "refresh_token": token,
                    "grant_type": "refresh_token",
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            token_data = cast(AuthTokenPayload, response)
            token_response = self._apply_token_response(token_data)
        except (KeyError, PydanticValidationError):
            raise AuthenticationError("Invalid token refresh response") from None

        await self._emit_token_refresh(token_response)
        logger.info("Token refresh successful")
        return token_response

    def restore_token(
        self,
        access_token: str | None = None,
        expires_at: float | None = None,
        refresh_token: str | None = None,
    ) -> None:
        """Restore previously issued tokens.

        The public way to seed the manager with externally stored tokens
        (e.g. MegaplanClient(access_token=..., refresh_token=...)) — callers
        must not write private attributes.

        Args:
            access_token: OAuth2 access token, if one was persisted.
            expires_at: Unix timestamp of expiry; None if unknown. An unknown
                expiry disables proactive refresh for this token (a 401 is
                then the only reliable signal).
            refresh_token: OAuth2 refresh token, if one was persisted.
        """
        self._access_token = access_token
        if refresh_token:
            self._refresh_token = refresh_token

        if expires_at is not None:
            self._expires_at = expires_at
        elif access_token is None and refresh_token:
            # Refresh-token-only restart: treat the absent access token as
            # expired so the first request refreshes proactively instead of
            # spending a 401 to discover what we already know.
            self._expires_at = 0.0
        else:
            self._expires_at = None

        self._http.set_access_token(access_token)
        if self._on_session_change:
            self._on_session_change()

    def get_access_token(self) -> str | None:
        """Get current access token.

        Returns:
            Access token or None if not authenticated.
        """
        return self._access_token

    def is_token_expired(self, buffer_seconds: int = 60) -> bool:
        """Check if token is expired or will expire soon.

        Args:
            buffer_seconds: Seconds before expiration to consider token expired.

        Returns:
            True if token is expired or will expire within buffer.
        """
        if not self._expires_at:
            return True
        return time.time() >= (self._expires_at - buffer_seconds)

    async def _refresh_or_explain(self) -> str:
        """Refresh the access token, translating failures into actionable errors.

        Returns:
            The new access token.

        Raises:
            AuthenticationError: If the server rejected the refresh token.
        """
        try:
            return (await self.refresh()).access_token
        except AuthenticationError as e:
            logger.error("Token refresh rejected by the server")
            raise AuthenticationError(self._REAUTH_HINT) from e

    async def ensure_valid_token(self) -> str | None:
        """Return the token to send with a new request (TokenProvider).

        Returns:
            The token to send, or None when the client is unauthenticated.

        Raises:
            AuthenticationError: If the token is known to be expired and
                cannot be refreshed.
        """
        if self._expires_at is None:
            # Expiry unknown (token restored from outside): refreshing on a
            # guess would break clients constructed with access_token only.
            return self._access_token

        if not self.is_token_expired():
            return self._access_token

        async with self._refresh_lock:
            # Re-check: a concurrent request may have refreshed while waiting.
            if not self.is_token_expired():
                return self._access_token

            if not self._refresh_token:
                raise AuthenticationError(
                    "Access token has expired and no refresh token is available. "
                    "Re-authenticate with client.authenticate(username, password)."
                )

            return await self._refresh_or_explain()

    async def refresh_expired_token(self, rejected_token: str | None) -> str | None:
        """Replace a token the server rejected with 401 (TokenProvider).

        Args:
            rejected_token: The token that was sent and rejected.

        Returns:
            A usable token, or None when there is no refresh token.

        Raises:
            AuthenticationError: If the server rejected the refresh token.
        """
        async with self._refresh_lock:
            if self._access_token and self._access_token != rejected_token:
                # A concurrent request already refreshed; reuse its result
                # instead of spending a second refresh (and rotating twice).
                logger.debug("Token already refreshed by a concurrent request")
                return self._access_token

            if not self._refresh_token:
                return None

            return await self._refresh_or_explain()

    async def ensure_authenticated(self, username: str, password: str) -> str:
        """Ensure we have a valid access token.

        Prefers refreshing over re-sending the password: the refresh token
        is the cheaper and less sensitive credential. Falls back to
        username/password only when there is no refresh token or the server
        rejected it.

        Args:
            username: Username for authentication.
            password: Password for authentication.

        Returns:
            Valid access token.

        Raises:
            AuthenticationError: If neither refresh nor password succeeds.
        """
        if self._access_token and not self.is_token_expired():
            return self._access_token

        async with self._refresh_lock:
            # Double-check: another coroutine may have refreshed already.
            if self._access_token and not self.is_token_expired():
                return self._access_token

            if self._refresh_token:
                try:
                    return (await self.refresh()).access_token
                except AuthenticationError:
                    logger.warning(
                        "Refresh token rejected; falling back to password authentication"
                    )

            return (await self.authenticate(username, password)).access_token

    def clear_tokens(self) -> None:
        """Clear stored tokens."""
        self._access_token = None
        self._refresh_token = None
        self._expires_at = None
        self._http.set_access_token(None)
        if self._on_session_change:
            self._on_session_change()
