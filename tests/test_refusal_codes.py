"""
Código das recusas de gravação (Konecty #6741): chega a quem chama, e nenhuma recusa passa por sucesso.

Os corpos são os do servidor. Os mesmos, com as mesmas operações, estão em
``src/__test__/api/refusalCodes.test.ts`` no SDK TypeScript, que devolve o código em ``errors``
onde este levanta.
"""

from datetime import datetime, timezone

import aiohttp
import pytest
from aiohttp import web

from KonectySdkPython.lib.client import KonectyClient, KonectyDateTime, KonectyUpdateId
from KonectySdkPython.lib.exceptions import KonectyAPIError
from KonectySdkPython.lib.file_manager import FileManager

REFUSALS = [
    ("insufficient_scope", 403, "The OAuth token does not have the scope this operation requires: write"),
    ("session_required", 403, "This route requires a user session; an OAuth token cannot be used"),
    ("oauth_not_supported", 403, "This route does not accept OAuth tokens"),
    ("MALFORMED_REQUEST", 400, "ids must be a list"),
    ("A_CODE_THE_SDK_DOES_NOT_KNOW", 403, "no"),
]
WHEN = datetime(2026, 1, 1, tzinfo=timezone.utc)
DATA = "/rest/data/Product"
UPLOAD = "/rest/file/upload/ns/access/Product/p1/pictures"

WRITES = [
    ("POST", DATA, lambda c: c.create("Product", {"name": "a"})),
    ("PUT", DATA, lambda c: c.update_one("Product", "p1", WHEN, {"name": "a"})),
    ("PUT", DATA, lambda c: c.update("Product", [KonectyUpdateId(id="p1", updatedAt=KonectyDateTime.from_datetime(WHEN))], {"name": "a"})),
    ("DELETE", DATA, lambda c: c.delete_one("Product", "p1", WHEN)),
    ("POST", "/rest/changeUser/Product/add", lambda c: c.change_user_add("Product", [], [])),
    ("POST", "/rest/comment/Product/p1", lambda c: c.create_comment("Product", "p1", "oi")),
    ("POST", "/rest/subscriptions/Product/p1", lambda c: c.subscribe("Product", "p1")),
]
WRITE_IDS = ["create", "update_one", "update", "delete_one", "change_user_add", "create_comment", "subscribe"]


def _body(code: str, message: str) -> dict:
    return {"success": False, "error": code, "error_description": message, "errors": [{"message": message, "code": code}]}


def _client(stub_server) -> KonectyClient:
    return KonectyClient(base_url=stub_server.base_url, token="fake-token")


def _uploads(stub_server) -> list:
    files = FileManager(stub_server.base_url, {"Authorization": "fake-token"})
    return [
        lambda: files.upload_file("Product", "p1", "pictures", b"x", "a.txt", "text/plain"),
        lambda: files.upload_file_post("Product", "p1", "pictures", b"x", "a.txt"),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("code,status,message", REFUSALS)
@pytest.mark.parametrize("method,path,run", WRITES, ids=WRITE_IDS)
async def test_refused_write_raises_with_the_server_errors(stub_server, method, path, run, code, status, message) -> None:
    stub_server.route(method, path, _body(code, message), status=status)
    with pytest.raises(KonectyAPIError) as caught:
        await run(_client(stub_server))
    assert caught.value.args[0] == [{"message": message, "code": code}]


@pytest.mark.asyncio
@pytest.mark.parametrize("errors", [[{"message": "no", "code": "FORBIDDEN"}], [{"message": "no"}]], ids=["coded", "uncoded"])
@pytest.mark.parametrize("method,path,run", WRITES, ids=WRITE_IDS)
async def test_refusal_in_http_200_raises_too(stub_server, method, path, run, errors) -> None:
    stub_server.route(method, path, {"success": False, "errors": errors})
    with pytest.raises(KonectyAPIError) as caught:
        await run(_client(stub_server))
    assert caught.value.args[0] == errors


@pytest.mark.asyncio
async def test_delete_one_accepted_returns_the_record(stub_server) -> None:
    stub_server.route("DELETE", DATA, {"success": True, "data": [{"_id": "p1"}]})
    assert await _client(stub_server).delete_one("Product", "p1", WHEN) == {"_id": "p1"}


@pytest.mark.asyncio
@pytest.mark.parametrize("code,status,message", REFUSALS)
@pytest.mark.parametrize("which", [0, 1], ids=["upload_file", "upload_file_post"])
async def test_refused_upload_raises_with_the_server_errors(stub_server, which, code, status, message) -> None:
    """Também é ``ClientResponseError``, que é o que o envio levantava, para quem já o captura."""
    stub_server.route("POST", UPLOAD, _body(code, message), status=status)
    with pytest.raises(KonectyAPIError) as caught:
        await _uploads(stub_server)[which]()
    assert caught.value.args[0] == [{"message": message, "code": code}]
    assert isinstance(caught.value, aiohttp.ClientResponseError)
    assert caught.value.status == status
    assert message in str(caught.value)
    assert "fake-token" not in f"{caught.value} {caught.value!r}"


@pytest.mark.asyncio
@pytest.mark.parametrize("which", [0, 1], ids=["upload_file", "upload_file_post"])
@pytest.mark.parametrize("text", ['{"success": false, "errors": [{"message": "no"}]}', "[]", "x"])
async def test_uncoded_upload_refusal_stays_as_it_was(stub_server, which, text) -> None:
    stub_server.route("POST", UPLOAD, web.Response(text=text, status=403))
    with pytest.raises(aiohttp.ClientResponseError) as caught:
        await _uploads(stub_server)[which]()
    assert not isinstance(caught.value, KonectyAPIError)
    assert caught.value.status == 403
