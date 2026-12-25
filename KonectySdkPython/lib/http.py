"""HTTP helpers for Konecty API requests. Used by KonectyClient and services."""

import asyncio
import json as jsonlib
import logging
from typing import Any, Dict, Optional, Tuple, Union

import aiohttp

from .exceptions import (
    KonectyAPIError,
    error_with_errors_list,
    raise_if_audit_not_recorded,
    typed_konecty_error,
)

logger = logging.getLogger(__name__)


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


class _KonectyResponseError(aiohttp.ClientResponseError):
    """
    A metade ``ClientResponseError`` da recusa com exceção própria, para quem já capturava essa.

    ``code`` é o do servidor: em ``aiohttp`` é um apelido obsoleto de ``status``, e atribuir a ele
    trocaria o status. O ``repr`` de ``aiohttp`` mostra os cabeçalhos do pedido; este, só a mensagem.
    """

    code = None
    __str__ = Exception.__str__
    __repr__ = Exception.__repr__

    def __init__(self, message: str) -> None:
        self.args = (message,)


def _as_response_error(error: KonectyAPIError, response: aiohttp.ClientResponse) -> KonectyAPIError:
    """O mesmo erro, que também é ``ClientResponseError``, com ``status``, ``headers`` e ``request_info``."""
    message = str(error)
    error_class = type(error)
    both_class = type(
        error_class.__name__,
        (error_class, _KonectyResponseError),
        {"__module__": error_class.__module__, "__doc__": error_class.__doc__},
    )
    both = both_class(message)
    aiohttp.ClientResponseError.__init__(
        both,
        response.request_info,
        response.history,
        status=response.status,
        message=message,
        headers=response.headers,
    )
    both.args = (message,)
    return both


async def _raise_for_status(response: aiohttp.ClientResponse) -> None:
    """
    ``raise_for_status`` das rotas cuja resposta de sucesso não é JSON (stream e bytes).

    Lê o corpo antes: a recusa com código da tabela levanta a exceção própria, que também é
    ``ClientResponseError``. As outras, e o corpo que não chega inteiro ou não é JSON, seguem com
    ``ClientResponseError``. A consulta cruzada traz os ``errors`` dentro de ``_meta``.
    """
    if response.status < 400:
        return
    try:
        body = jsonlib.loads(await response.text())
    except (ValueError, RecursionError, aiohttp.ClientError, asyncio.TimeoutError):
        body = None
    if isinstance(body, dict):
        meta = body.get("_meta")
        errors = meta.get("errors") if isinstance(meta, dict) else None
        error = typed_konecty_error(body.get("errors") if errors is None else errors)
        if error is not None:
            raise _as_response_error(error, response)
    response.raise_for_status()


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
            await _raise_for_status(response)
        except BaseException:
            await session.close()
            raise
        return StreamResponse(session, response)

    async with aiohttp.ClientSession() as session:
        async with session.request(method, url, **kwargs) as response:
            if return_bytes:
                await _raise_for_status(response)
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
                error = error_with_errors_list(errors)
                error.status = response.status
                raise error
            if isinstance(body, dict) and body.get("success") is False:
                errors = body.get("errors", [])
                logger.error(errors)
                raise error_with_errors_list(errors)
            return body
