"""
Auditoria não gravada (Hub #6105): o código do servidor chega a quem chama.

O corpo é o do servidor. O mesmo, com as mesmas operações, está em
``src/__test__/api/auditNotRecorded.test.ts`` no SDK TypeScript, que devolve o código em
``errors`` onde este levanta.
"""

from datetime import datetime, timezone

import pytest

from KonectySdkPython.lib.client import KonectyClient, KonectyDateTime, KonectyUpdateId
from KonectySdkPython.lib.exceptions import (
    AUDIT_NOT_RECORDED,
    KonectyAPIError,
    KonectyAuditNotRecordedError,
)
from KonectySdkPython.lib.file_manager import FileManager

MESSAGE = "The action was not performed because its audit record could not be saved. Nothing was changed; try again."
BODY = {"success": False, "errors": [{"message": MESSAGE, "code": "AUDIT_NOT_RECORDED"}]}
WHEN = datetime(2026, 1, 1, tzinfo=timezone.utc)
PRODUCT = "/rest/data/Product"

CASES = [
    ("POST", PRODUCT, lambda c: c.create("Product", {"name": "a"})),
    ("PUT", PRODUCT, lambda c: c.update_one("Product", "p1", WHEN, {"name": "a"})),
    ("PUT", PRODUCT, lambda c: c.update("Product", [KonectyUpdateId(id="p1", updatedAt=KonectyDateTime.from_datetime(WHEN))], {"name": "a"})),
    ("DELETE", PRODUCT, lambda c: c.delete_one("Product", "p1", WHEN)),
    ("POST", "/rest/comment/Product/p1", lambda c: c.create_comment("Product", "p1", "oi")),
    ("POST", "/rest/changeUser/Product/add", lambda c: c.change_user_add("Product", [], [])),
    ("POST", "/rest/subscriptions/Product/p1", lambda c: c.subscribe("Product", "p1")),
]


def _client(stub_server) -> KonectyClient:
    return KonectyClient(base_url=stub_server.base_url, token="fake-token")


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,run", CASES)
async def test_refusal_raises_its_own_error(stub_server, method, path, run) -> None:
    stub_server.route(method, path, BODY, status=503)
    with pytest.raises(KonectyAuditNotRecordedError) as caught:
        await run(_client(stub_server))
    assert caught.value.code == AUDIT_NOT_RECORDED
    assert str(caught.value) == MESSAGE
    assert isinstance(caught.value, KonectyAPIError)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [503, 200])
async def test_file_upload_raises_it_too(stub_server, status) -> None:
    """200: storage ``server``, quando a auditoria falha na volta do servidor de arquivos."""
    stub_server.route("POST", "/rest/file/upload/ns/access/Product/p1/pictures", BODY, status=status)
    files = FileManager(stub_server.base_url, {"Authorization": "fake-token"})
    with pytest.raises(KonectyAuditNotRecordedError):
        await files.upload_file("Product", "p1", "pictures", b"x", "a.txt", "text/plain")


@pytest.mark.asyncio
async def test_other_refusals_stay_as_they_were(stub_server) -> None:
    other = {"success": False, "errors": [{"message": "no", "code": "FORBIDDEN"}]}
    stub_server.route("POST", PRODUCT, other)
    with pytest.raises(KonectyAPIError) as caught:
        await _client(stub_server).create("Product", {"name": "a"})
    assert not isinstance(caught.value, KonectyAuditNotRecordedError)
