"""Connector credentials (Konecty ADR-0031, Hub #6111): set, remove, use and rekey.

The server keeps the secret encrypted outside the record; the record only carries the presence
``{isSet, kind, updatedAt}``. The secret is sent once, on ``set_credential``, and never comes
back: the provider is called through ``request_with_credential``, and the server puts the
credential in the request.

Mirrors ``src/sdk/domains/credentials.ts`` in the TypeScript SDK — same URLs byte for byte (path
segments encoded like ``encodeURIComponent``), same bodies, same error codes. Parity is locked by
``tests/test_credentials.py`` and ``src/__test__/api/credentials.test.ts``.
"""

import asyncio
from typing import Any, Dict, Optional
from urllib.parse import quote

import aiohttp

from ..exceptions import (
    KonectyAPIError,
    KonectyAuditNotRecordedError,
    KonectyCredentialError,
)
from ..http import status_line
from .base import BaseService

REKEY_PATH = "/rest/credentials/rekey"

# Além de [A-Za-z0-9_.-~], o `encodeURIComponent` do TS deixa passar estes; o `/` é codificado.
_ENCODE_URI_COMPONENT_SAFE = "!*'()"

CREDENTIAL_ERROR_CODES = (
    "credential-key-missing",
    "credential-decrypt-failed",
    "credential-oauth-forbidden",
    "credential-forbidden",
    "credential-conflict",
    "credential-not-found",
    "credential-field-not-found",
    "credential-invalid",
    "credential-origin-not-allowed",
    "credential-address-not-allowed",
    "credential-refresh-failed",
    "credential-request-failed",
    "credential-response-too-large",
    # Impersonated (support) sessions never write or use a credential.
    "IMPERSONATED_SESSION_FORBIDDEN",
)


def credential_path(document: str, record_id: str, field: str) -> str:
    """``/rest/data/{document}/{record_id}/credential/{field}``, each segment encoded like the TS SDK."""
    segments = [
        quote(part, safe=_ENCODE_URI_COMPONENT_SAFE)
        for part in (document, record_id, field)
    ]
    return "/rest/data/{}/{}/credential/{}".format(*segments)


def _credential_error(error: KonectyAPIError) -> KonectyCredentialError:
    errors = error.args[0] if error.args else None
    # `http.request` só deixa `status` vazio na recusa (`success: false`) que veio com 200.
    status = error.status or 200
    code, message = "failed", status_line(status)
    if isinstance(errors, list) and errors:
        first = errors[0]
        if isinstance(first, dict):
            message = str(first.get("message") or message)
        for item in errors:
            if isinstance(item, dict) and item.get("code") in CREDENTIAL_ERROR_CODES:
                code = str(item["code"])
                break
    return KonectyCredentialError(code, message, status)


def _unreadable_error(error: Exception) -> KonectyCredentialError:
    """An answer that is not JSON has the HTTP status; a request without an answer has ``0``."""
    status = getattr(error, "status", 0)
    message = status_line(status) if status else str(error) or type(error).__name__
    return KonectyCredentialError("failed", message, status)


class CredentialsService(BaseService):
    """Connector credentials of a record field of type ``credential``."""

    async def _call(
        self, method: str, path: str, json: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        try:
            return await self._client._request(method, path, json=json)
        except KonectyAuditNotRecordedError:
            raise
        except KonectyAPIError as error:
            raise _credential_error(error) from error
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
            raise _unreadable_error(error) from error

    async def set_credential(
        self, document: str, record_id: str, field: str, credential: Dict[str, Any]
    ) -> Dict[str, Any]:
        """PUT the credential. ``credential`` is ``{"kind": "apiKey", "apiKey"}`` or the oauth2 shape. Returns the presence in ``data``."""
        return await self._call(
            "PUT", credential_path(document, record_id, field), credential
        )

    async def remove_credential(
        self, document: str, record_id: str, field: str
    ) -> Dict[str, Any]:
        """DELETE the credential: the secret is removed and the field is cleared."""
        return await self._call("DELETE", credential_path(document, record_id, field))

    async def request_with_credential(
        self, document: str, record_id: str, field: str, request: Dict[str, Any]
    ) -> Dict[str, Any]:
        """POST ``{method?, url, headers?, body?}``; ``data`` is the provider answer ``{status, headers, body}``, redacted.

        ``headers`` has ``content-type``, ``location`` and the field's ``responseHeaders``, in lower case.
        """
        return await self._call(
            "POST", f"{credential_path(document, record_id, field)}/request", request
        )

    async def rekey_credentials(self) -> Dict[str, Any]:
        """POST /rest/credentials/rekey. Admin only. ``data`` is ``{rekeyed, keyId}``."""
        return await self._call("POST", REKEY_PATH, {})
