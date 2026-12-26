"""HTTP helpers for Konecty API requests. Used by KonectyClient and services."""

import logging
from http import HTTPStatus
from typing import Any, Dict, Optional, Tuple, Union

import aiohttp

from .exceptions import KonectyAPIError, raise_if_audit_not_recorded

logger = logging.getLogger(__name__)


def status_line(status: int) -> str:
    """``"502 - Bad Gateway"``, the message the TypeScript SDK gives an error without a usable body."""
    reason = next((known.phrase for known in HTTPStatus if known == status), "")
    return f"{status} - {reason}"


class StreamResponse:
    """
    Wrapper for streaming HTTP response. Caller can read headers and iterate body by line.
    Must be used as async context manager so the session and response are closed on exit.
    """

    __slots__ = ("_session", "_response")

    def __init__(self, session: aiohttp.ClientSession, response: aiohttp.ClientResponse) -> None:
        self._session = session
        self._response = response

    @property
    def headers(self) -> Dict[str, str]:
        return dict(self._response.headers)

    async def readline(self) -> bytes:
        """Read one line (including newline). Returns empty bytes when done."""
        return await self._response.content.readline()

    async def __aenter__(self) -> "StreamResponse":
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self._response.release()
        await self._session.close()


async def request_raw(
    client: Any,
    method: str,
    path: str,
    *,
    json: Optional[Dict[str, Any]] = None,
) -> Tuple[int, str]:
    """
    Perform an HTTP request and return ``(status, body text)`` without raising on 4xx/5xx.

    For routes that answer errors in shapes ``request`` cannot read, like a plain-text ``Forbidden``
    from ``POST /api/document``. The caller parses the body and decides what to raise.
    """
    url = f"{client.base_url.rstrip('/')}{path}"
    kwargs: Dict[str, Any] = {"headers": client.headers}
    if json is not None:
        kwargs["json"] = json

    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as response:
        return response.status, await response.text()


async def request(
    client: Any,
    method: str,
    path: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    json: Optional[Dict[str, Any]] = None,
    stream: bool = False,
    return_bytes: bool = False,
) -> Union[Dict[str, Any], StreamResponse, bytes]:
    """
    Perform an HTTP request using the client's base_url and headers.

    Args:
        client: KonectyClient (must have base_url and headers).
        method: HTTP method (GET, POST, PUT, DELETE, etc.).
        path: Path (e.g. /rest/data/Contact/find). Must not include base_url.
        params: Optional query parameters.
        json: Optional JSON body.
        stream: If True, return StreamResponse for reading body by line; do not parse JSON.
        return_bytes: If True (and not stream), return response body as bytes; do not parse JSON.

    Returns:
        If stream=True: StreamResponse (use as async with). Has .headers and .readline().
        If return_bytes=True: bytes.
        Else: parsed JSON dict. Raises KonectyAPIError if success is false.
    """
    url = f"{client.base_url.rstrip('/')}{path}"
    kwargs: Dict[str, Any] = {"headers": client.headers}
    if params is not None:
        kwargs["params"] = params
    if json is not None:
        kwargs["json"] = json

    if stream:
        session = aiohttp.ClientSession()
        # Until StreamResponse owns the session, a failure here must close it or it leaks.
        try:
            response = await session.request(method, url, **kwargs)
            response.raise_for_status()
        except BaseException:
            await session.close()
            raise
        return StreamResponse(session, response)

    async with aiohttp.ClientSession() as session:
        async with session.request(method, url, **kwargs) as response:
            if return_bytes:
                response.raise_for_status()
                return await response.read()
            try:
                body = await response.json()
            except ValueError as error:
                # O corpo diz ser JSON e não é. O tipo da exceção fica, para quem já o captura; `info` precisa do status.
                error.status = response.status
                raise
            raise_if_audit_not_recorded(body)
            if response.status >= 400:
                errors = body.get("errors", []) if isinstance(body, dict) else []
                logger.error("API error %s: %s", response.status, errors)
                error = KonectyAPIError(errors)
                error.status = response.status
                raise error
            if isinstance(body, dict) and body.get("success") is False:
                errors = body.get("errors", [])
                logger.error(errors)
                raise KonectyAPIError(errors)
            return body
