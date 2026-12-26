"""Tests for the connector credential methods on KonectyClient (Konecty ADR-0031, Hub #6111).

Parity with the TypeScript SDK (`konecty/konecty-sdk`, branch `feat/6111-credenciais-de-conectores`):
`src/__test__/api/credentials.test.ts` asserts the same input and output as the tests below — same
URL byte for byte (`conta 1` → `conta%201`), same wire body, same error code.
"""

import pytest
from aiohttp import web

from KonectySdkPython.lib.client import KonectyClient
from KonectySdkPython.lib.exceptions import (
    KonectyAPIError,
    KonectyAuditNotRecordedError,
    KonectyCredentialError,
)
from KonectySdkPython.lib.services.credentials import credential_path

FAKE_AUTH_ID = "fake-session-auth-id"
SLOT = "/rest/data/DemoConta/conta 1/credential/github"
RAW_SLOT = "/rest/data/DemoConta/conta%201/credential/github"


def _client(stub_server) -> KonectyClient:
    return KonectyClient(base_url=stub_server.base_url, token=FAKE_AUTH_ID)


def test_credential_path_encodes_like_encode_uri_component() -> None:
    assert credential_path("DemoConta", "conta 1", "github") == RAW_SLOT
    assert (
        credential_path("Doc", "a/b+c", "f!*'()~")
        == "/rest/data/Doc/a%2Fb%2Bc/credential/f!*'()~"
    )


@pytest.mark.asyncio
async def test_set_credential_puts_the_input_and_returns_the_presence(
    stub_server,
) -> None:
    """Equivalent TS test: it('setCredential PUTs the input to the credential route and returns the presence')."""
    presence = {
        "isSet": True,
        "kind": "apiKey",
        "updatedAt": "2026-12-21T00:00:00.000Z",
    }
    stub_server.route("PUT", SLOT, {"success": True, "data": presence})

    result = await _client(stub_server).set_credential(
        "DemoConta",
        "conta 1",
        "github",
        {"kind": "apiKey", "apiKey": "fake-api-key-value"},
    )

    request = stub_server.requests[0]
    assert request["method"] == "PUT"
    assert request["raw_path"] == RAW_SLOT
    assert request["json"] == {"kind": "apiKey", "apiKey": "fake-api-key-value"}
    assert result == {"success": True, "data": presence}


@pytest.mark.asyncio
async def test_set_credential_sends_the_oauth2_input_as_given(stub_server) -> None:
    """Equivalent TS test: it('setCredential sends the oauth2 input as given')."""
    stub_server.route(
        "PUT",
        SLOT,
        {
            "success": True,
            "data": {
                "isSet": True,
                "kind": "oauth2",
                "updatedAt": "2026-12-21T00:00:00.000Z",
            },
        },
    )
    credential = {
        "kind": "oauth2",
        "accessToken": "fake-access",
        "refreshToken": "fake-refresh",
        "expiresIn": 3600,
        "tokenUrl": "https://provider.example/oauth/token",
        "clientId": "fake-client",
        "clientSecret": "fake-client-secret",
    }

    await _client(stub_server).set_credential(
        "DemoConta", "conta 1", "github", credential
    )

    assert stub_server.requests[0]["json"] == credential


@pytest.mark.asyncio
async def test_remove_credential_deletes_the_credential_route(stub_server) -> None:
    """Equivalent TS test: it('removeCredential DELETEs the credential route')."""
    stub_server.route("DELETE", SLOT, {"success": True})

    result = await _client(stub_server).remove_credential(
        "DemoConta", "conta 1", "github"
    )

    request = stub_server.requests[0]
    assert request["method"] == "DELETE"
    assert request["raw_path"] == RAW_SLOT
    assert result == {"success": True}


@pytest.mark.asyncio
async def test_request_with_credential_posts_the_provider_request(stub_server) -> None:
    """Equivalent TS test: it('requestWithCredential POSTs the provider request and returns the redacted answer')."""
    answer = {
        "status": 200,
        "headers": {"content-type": "application/json"},
        "body": {"login": "ana", "echoed": "Bearer [redacted]"},
    }
    stub_server.route("POST", f"{SLOT}/request", {"success": True, "data": answer})
    provider_request = {
        "method": "POST",
        "url": "https://provider.example/me",
        "headers": {"accept": "application/json"},
        "body": {"q": 1},
    }

    result = await _client(stub_server).request_with_credential(
        "DemoConta", "conta 1", "github", provider_request
    )

    request = stub_server.requests[0]
    assert request["method"] == "POST"
    assert request["raw_path"] == f"{RAW_SLOT}/request"
    assert request["json"] == provider_request
    assert result == {"success": True, "data": answer}


@pytest.mark.asyncio
async def test_rekey_credentials_posts_an_empty_body(stub_server) -> None:
    """Equivalent TS test: it('rekeyCredentials POSTs an empty body to /rest/credentials/rekey')."""
    stub_server.route(
        "POST",
        "/rest/credentials/rekey",
        {"success": True, "data": {"rekeyed": 2, "keyId": "k2"}},
    )

    result = await _client(stub_server).rekey_credentials()

    request = stub_server.requests[0]
    assert request["raw_path"] == "/rest/credentials/rekey"
    assert request["json"] == {}
    assert result == {"success": True, "data": {"rekeyed": 2, "keyId": "k2"}}


@pytest.mark.asyncio
async def test_errors_come_back_with_the_server_code(stub_server) -> None:
    """Equivalent TS test: it('returns the server errors with their code (403 credential-oauth-forbidden)')."""
    message = "Credentials cannot be written or used with an OAuth token"
    stub_server.route(
        "POST",
        f"{SLOT}/request",
        {
            "success": False,
            "errors": [{"message": message, "code": "credential-oauth-forbidden"}],
        },
        status=403,
    )

    with pytest.raises(KonectyCredentialError, match=message) as raised:
        await _client(stub_server).request_with_credential(
            "DemoConta", "conta 1", "github", {"url": "https://provider.example/me"}
        )

    assert raised.value.code == "credential-oauth-forbidden"
    assert isinstance(raised.value, KonectyAPIError)


@pytest.mark.asyncio
async def test_unknown_error_code_becomes_failed(stub_server) -> None:
    """Equivalent TS test: it('turns a code outside CREDENTIAL_ERROR_CODES into failed')."""
    stub_server.route(
        "DELETE",
        SLOT,
        {"success": False, "errors": [{"message": "boom", "code": "something-else"}]},
        status=500,
    )

    with pytest.raises(KonectyCredentialError, match="boom") as raised:
        await _client(stub_server).remove_credential("DemoConta", "conta 1", "github")

    assert (raised.value.code, raised.value.status) == ("failed", 500)


@pytest.mark.asyncio
async def test_conflict_comes_back_as_credential_conflict(stub_server) -> None:
    """Equivalent TS test: it('returns a 409 credential-conflict when the credential changed in another request')."""
    message = "Credential was changed by another request; try again"
    stub_server.route("PUT", SLOT, {"success": False, "errors": [{"message": message, "code": "credential-conflict"}]}, status=409)

    with pytest.raises(KonectyCredentialError, match=message) as raised:
        await _client(stub_server).set_credential("DemoConta", "conta 1", "github", {"kind": "apiKey", "apiKey": "fake-api-key-value"})

    assert raised.value.code == "credential-conflict"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "code", "message"),
    [
        (
            403,
            "credential-address-not-allowed",
            "Address of mcp.internal is not reachable by credential calls on this server",
        ),
        (
            403,
            "IMPERSONATED_SESSION_FORBIDDEN",
            "Impersonated support sessions cannot write or use credentials",
        ),
        (
            502,
            "credential-response-too-large",
            "Response from https://mcp.internal is larger than the limit",
        ),
    ],
)
async def test_proxy_refusals_come_back_with_their_code(
    stub_server, status: int, code: str, message: str
) -> None:
    """Equivalent TS test: it.each('returns the %i %s and lists it as a credential code')."""
    stub_server.route(
        "POST",
        f"{SLOT}/request",
        {"success": False, "errors": [{"message": message, "code": code}]},
        status=status,
    )

    with pytest.raises(KonectyCredentialError, match=message) as raised:
        await _client(stub_server).request_with_credential(
            "DemoConta", "conta 1", "github", {"url": "https://mcp.internal/mcp"}
        )

    assert raised.value.code == code


@pytest.mark.asyncio
async def test_declared_response_headers_come_back(stub_server) -> None:
    """Equivalent TS test: it('requestWithCredential returns the response headers the field declares')."""
    headers = {"content-type": "application/json", "mcp-session-id": "sessao-1"}
    answer = {"status": 200, "headers": headers, "body": {}}
    stub_server.route("POST", f"{SLOT}/request", {"success": True, "data": answer})

    result = await _client(stub_server).request_with_credential(
        "DemoConta", "conta 1", "github", {"url": "https://provider.example/mcp"}
    )

    assert result == {"success": True, "data": answer}


GATEWAY_HTML = "<html><body><h1>Gateway error</h1></body></html>"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "content_type", "body", "message"),
    [
        (502, "text/html", GATEWAY_HTML, "502 - Bad Gateway"),
        (504, "text/html", GATEWAY_HTML, "504 - Gateway Timeout"),
        (502, "application/json", GATEWAY_HTML, "502 - Bad Gateway"),
        (200, "text/html", GATEWAY_HTML, "200 - OK"),
        (404, "application/json", '{"statusCode": 404, "error": "Not Found"}', "404 - Not Found"),
    ],
)
async def test_answers_without_an_errors_list_become_failed_with_the_status(
    stub_server, status: int, content_type: str, body: str, message: str
) -> None:
    """Equivalent TS test: it.each('returns failed with the status for %i %s without an errors list')."""
    stub_server.route(
        "POST",
        f"{SLOT}/request",
        web.Response(status=status, text=body, content_type=content_type),
    )

    with pytest.raises(KonectyCredentialError) as raised:
        await _client(stub_server).request_with_credential(
            "DemoConta", "conta 1", "github", {"url": "https://provider.example/me"}
        )

    assert (raised.value.code, raised.value.status) == ("failed", status)
    assert str(raised.value) == message


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "error", "code"),
    [
        (409, {"message": "changed", "code": "credential-conflict"}, "credential-conflict"),
        (401, {"message": "Unauthorized"}, "failed"),
        (200, {"message": "refused", "code": "credential-invalid"}, "credential-invalid"),
    ],
)
async def test_server_errors_carry_the_http_status(
    stub_server, status: int, error: dict, code: str
) -> None:
    """Equivalent TS test: it.each('carries the HTTP status %i with the server errors')."""
    stub_server.route("DELETE", SLOT, {"success": False, "errors": [error]}, status=status)

    with pytest.raises(KonectyCredentialError, match=error["message"]) as raised:
        await _client(stub_server).remove_credential("DemoConta", "conta 1", "github")

    assert (raised.value.code, raised.value.status) == (code, status)


@pytest.mark.asyncio
async def test_no_answer_becomes_failed_with_status_zero() -> None:
    """Equivalent TS test: it('returns failed with status 0 when there is no answer')."""
    client = KonectyClient(base_url="http://127.0.0.1:1", token=FAKE_AUTH_ID)

    with pytest.raises(KonectyCredentialError) as raised:
        await client.rekey_credentials()

    assert (raised.value.code, raised.value.status) == ("failed", 0)


@pytest.mark.asyncio
async def test_audit_not_recorded_keeps_its_own_error(stub_server) -> None:
    """Equivalent TS test: it('keeps AUDIT_NOT_RECORDED, which says the same request can be repeated')."""
    stub_server.route(
        "PUT",
        SLOT,
        {"success": False, "errors": [{"message": "audit", "code": "AUDIT_NOT_RECORDED"}]},
        status=503,
    )

    with pytest.raises(KonectyAuditNotRecordedError):
        await _client(stub_server).set_credential(
            "DemoConta", "conta 1", "github", {"kind": "apiKey", "apiKey": "fake-api-key-value"}
        )
