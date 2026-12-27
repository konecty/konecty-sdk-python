"""Auth API: Google hosted authorization code flow, login options and session info."""

from http import HTTPStatus
from typing import Any, Dict, Optional, Union
from urllib.parse import quote, urlencode

import aiohttp

from ..exceptions import (
    KonectyAPIError,
    KonectyGoogleSessionError,
    KonectyImpersonateError,
)
from .base import BaseService

GOOGLE_START_PATH = "/api/auth/google/start"
# Conjunto que `encodeURIComponent` deixa passar além de [A-Za-z0-9_.-~], que o
# `quote` já preserva por padrão. Usado para que a URL montada aqui seja
# byte a byte igual à do SDK TypeScript — ver `_encode_query` abaixo.
_ENCODE_URI_COMPONENT_SAFE = "!*'()"
GOOGLE_SESSION_PATH = "/api/auth/google/session"
LOGIN_OPTIONS_PATH = "/api/auth/login-options"
USER_INFO_PATH = "/rest/auth/info"
IMPERSONATE_PATH = "/api/auth/impersonate"


_GOOGLE_SESSION_ERROR_CODES = (
    "invalid_code",
    "expired_code",
    "user_not_found",
    "user_inactive",
)


_IMPERSONATE_ERROR_CODES = (
    "IMPERSONATE_FORBIDDEN",
    "IMPERSONATE_INVALID_TARGET",
    "IMPERSONATE_TARGET_NOT_FOUND",
    "IMPERSONATE_TARGET_NOT_ALLOWED",
    "IMPERSONATED_SESSION_FORBIDDEN",
    "admin-credential-routes-require-session",
    "session_required",
)


def _first_error_code(
    error: KonectyAPIError, recognised: tuple = _GOOGLE_SESSION_ERROR_CODES
) -> str:
    """
    Extract the first recognised ``errors[].code``; ``failed`` when there is none.

    Same set and same fallback as the TypeScript SDK, so both raise the same code
    for the same response.
    """
    errors = error.args[0] if error.args else None
    if isinstance(errors, list):
        for item in errors:
            if isinstance(item, dict) and item.get("code") in recognised:
                return str(item["code"])
    return "failed"


def _first_error_message(error: KonectyAPIError) -> str:
    """Extract errors[0].message from a KonectyAPIError raised by the HTTP layer."""
    errors = error.args[0] if error.args else None
    if isinstance(errors, list) and errors:
        first = errors[0]
        if isinstance(first, dict):
            message = first.get("message")
            if isinstance(message, str) and message:
                return message
    return str(error)


def _info_without_user(status: Optional[int], errors: Any) -> Dict[str, Any]:
    """
    Resposta de ``info`` sem usuário: ``errors`` só quando não deu para saber da sessão.

    Como ``errorItemsFromResponseBody`` do SDK TypeScript, os erros do corpo só passam quando algum
    traz ``code``; o resto vira ``"<status> - <motivo>"``.
    """
    if status is None or status == HTTPStatus.UNAUTHORIZED:
        return {"logged": False}
    if isinstance(errors, list) and any(isinstance(item, dict) and item.get("code") for item in errors):
        return {"logged": False, "errors": errors}
    reason = next((known.phrase for known in HTTPStatus if known == status), "")
    return {"logged": False, "errors": [{"message": f"{status} - {reason}"}]}


def _encode_query(params: list) -> str:
    """
    Codifica o query string como `encodeURIComponent` do SDK TypeScript.

    O default do `urlencode` é `quote_plus`, que transforma espaço em `+`;
    `encodeURIComponent` produz `%20`. Os dois decodificam para o mesmo valor no
    servidor, mas a spec pede URLs idênticas entre os SDKs.
    """
    return urlencode(params, quote_via=quote, safe=_ENCODE_URI_COMPONENT_SAFE)


class AuthService(BaseService):
    """Service for the Google login flow (authorization code hosted by Konecty)."""

    def google_login_url(
        self,
        client_id: str,
        redirect_uri: Optional[str] = None,
        state: Optional[str] = None,
    ) -> str:
        """
        Build the absolute URL of GET /api/auth/google/start. Does not perform any request.

        The browser follows this URL; Konecty redirects to accounts.google.com and,
        after consent, back to redirect_uri with a single-use code (and the original state).
        """
        params = [("client_id", client_id)]
        if redirect_uri is not None:
            params.append(("redirect_uri", redirect_uri))
        if state is not None:
            params.append(("state", state))
        base_url = self._client.base_url.rstrip("/")
        return f"{base_url}{GOOGLE_START_PATH}?{_encode_query(params)}"

    async def exchange_google_code(
        self,
        code: str,
        *,
        geolocation: Optional[Union[Dict[str, Any], str]] = None,
        resolution: Optional[Union[Dict[str, Any], str]] = None,
        source: Optional[str] = None,
        fingerprint: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        POST /api/auth/google/session. Exchanges the single-use code (TTL 60s) for a session.

        On success the returned authId is adopted by the client, so following requests
        are authenticated. On error raises KonectyGoogleSessionError — errors[0].message
        as the message plus the machine-readable ``code`` — and leaves the client
        authentication state untouched. The error subclasses KonectyAPIError, so callers
        catching that keep working.

        The response carries ``authCookieHttpOnly: True`` when the namespace has the option on.
        A web app that relays the session to a browser must then write its own ``_authTokenId``
        with ``HttpOnly`` too, or it recreates the readable copy the option removes.
        """
        payload: Dict[str, Any] = {"code": code}
        if geolocation is not None:
            payload["geolocation"] = geolocation
        if resolution is not None:
            payload["resolution"] = resolution
        if source is not None:
            payload["source"] = source
        if fingerprint is not None:
            payload["fingerprint"] = fingerprint

        try:
            response = await self._post(GOOGLE_SESSION_PATH, json=payload)
        except KonectyAPIError as error:
            raise KonectyGoogleSessionError(
                _first_error_code(error), _first_error_message(error)
            ) from error

        auth_id = response.get("authId") if isinstance(response, dict) else None
        if not isinstance(auth_id, str) or not auth_id:
            raise KonectyGoogleSessionError(
                "failed", "Google session response has no authId"
            )

        self._client.set_auth_id(auth_id)
        return response

    async def impersonate(
        self, user_id: Optional[str] = None, code: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        POST /api/auth/impersonate. Issues a support session (1 h) for another user.

        Pass exactly one of ``user_id`` (the user's ``_id``, sent as ``userId``) or ``code``
        (the user's numeric code). The caller must be an admin authenticated with a
        first-party session. Returns ``{"authId", "expiresAt", "user"}`` (``expiresAt`` is
        ISO 8601). The returned ``authId`` is NOT adopted by this client — the admin session
        stays intact.

        Raises KonectyImpersonateError — errors[0].message as the message plus the
        machine-readable ``code`` — on any failure. Zero or two targets raise
        ``IMPERSONATE_INVALID_TARGET`` without sending a request. The error subclasses
        KonectyAPIError, so callers catching that keep working.
        """
        if (user_id is not None) == (code is not None):
            raise KonectyImpersonateError(
                "IMPERSONATE_INVALID_TARGET", "Pass exactly one of userId or code"
            )
        payload: Dict[str, Any] = (
            {"userId": user_id} if user_id is not None else {"code": code}
        )

        try:
            response = await self._post(IMPERSONATE_PATH, json=payload)
        except KonectyAPIError as error:
            raise KonectyImpersonateError(
                _first_error_code(error, _IMPERSONATE_ERROR_CODES),
                _first_error_message(error),
            ) from error

        data = response.get("data") if isinstance(response, dict) else None
        auth_id = data.get("authId") if isinstance(data, dict) else None
        if not isinstance(auth_id, str) or not auth_id:
            raise KonectyImpersonateError(
                "failed", "Impersonate response has no authId"
            )

        return {
            "authId": auth_id,
            "expiresAt": data.get("expiresAt"),
            "user": data.get("user"),
        }

    async def get_login_options(self) -> Dict[str, Any]:
        """GET /api/auth/login-options. Flags: passwordEnabled, emailOtpEnabled,
        whatsAppOtpEnabled, webauthnEnabled, webauthnRequired, googleEnabled. Also
        authCookieSuffix (str) and authCookieHttpOnly (bool: the server writes the session
        cookie with HttpOnly); both are absent on servers that do not know them."""
        return await self._get(LOGIN_OPTIONS_PATH)

    async def info(self) -> Dict[str, Any]:
        """
        GET /rest/auth/info. The session user and namespace: ``{"logged": True, "user": {...}}``.

        ``user`` carries ``_id``, ``name``, ``email``, ``login``, ``group``, ``role``, ``access``,
        ``locale``, ``namespace`` and ``redirectURL`` — the page to open the interface on, or
        None when the user record sets none. In a support session (see ``impersonate``) it also
        carries ``impersonatedBy`` (``{"_id", "name"}`` of the admin) and ``impersonationExpiresAt``
        (ISO 8601). Keys are the wire names, as in the TypeScript SDK. The top level carries
        ``authCookieHttpOnly: True`` when the namespace has the option on.

        Same contract as ``KonectyClient.info()`` in the TypeScript SDK: without a token there is
        no session to ask about, so no request goes out; that and a 401 return ``{"logged": False}``.
        Any other 4xx/5xx says nothing about the session, which may still be alive: the answer is
        ``{"logged": False, "errors": [{"message", "code"?}]}``. No answer at all (connection refused,
        timeout) raises the aiohttp error.
        """
        if not self._client.auth_id:
            return {"logged": False}
        try:
            return await self._get(USER_INFO_PATH)
        except KonectyAPIError as error:
            return _info_without_user(error.status, error.args[0])
        except (aiohttp.ContentTypeError, ValueError) as error:
            # Erro sem corpo JSON: o http layer tenta ler JSON antes de olhar o status.
            if getattr(error, "status", 0) >= 400:
                return _info_without_user(error.status, None)
            raise
