"""Desfazer um item do relatório do dream: POST /rest/dream-report/{activity}/items/{item}/undo.

Backend: `undoDreamItem` em `src/imports/dreamReport/undoDreamItem.ts` (repo konecty/Konecty,
Hub #6107). Só o dono do relatório desfaz; a recusa vem como `{success: false, errors}` com o
`code`, em geral com HTTP 200.

Paridade com o SDK TypeScript (`konecty/konecty-sdk`): `src/__test__/api/dreamReport.test.ts`
usa a mesma entrada. O TS devolve o envelope `{success, data | errors}`; este SDK devolve o item
e lança KonectyAPIError com os mesmos `errors` (ver `tests/test_history.py`).
"""

import pytest
from aiohttp import ClientResponseError, web

from KonectySdkPython.lib.client import KonectyClient
from KonectySdkPython.lib.exceptions import KonectyAPIError

UNDO_PATH = "/rest/dream-report/act-1/items/nome/undo"

UNDONE_ITEM = {
    "id": "nome",
    "kind": "judgment",
    "target": {"document": "Contact", "_id": "contato-1"},
    "changes": {"name": {"from": "Ana Cliente", "to": "Ana Cliente Silva"}},
    "undoneAt": "2026-12-22T10:00:00.000Z",
    "undoneBy": {"_id": "ana", "name": "Ana"},
}
ALREADY_UNDONE = [
    {"message": "[Atividade] Dream item already undone", "code": "VALIDATION_ERROR"}
]
FORBIDDEN = [
    {
        "message": "[Atividade] Only the report owner can undo its items",
        "code": "FORBIDDEN",
    }
]


def _client(stub_server) -> KonectyClient:
    return KonectyClient(base_url=stub_server.base_url, token="fake-token")


@pytest.mark.asyncio
async def test_undo_dream_item_posts_with_session_and_returns_item(stub_server) -> None:
    stub_server.route(
        "POST", UNDO_PATH, {"success": True, "data": {"item": UNDONE_ITEM}}
    )

    result = await _client(stub_server).undo_dream_item("act-1", "nome")

    assert result == UNDONE_ITEM
    request = stub_server.requests[0]
    assert request["method"] == "POST"
    assert request["raw_path"] == UNDO_PATH
    assert request["authorization"] == "fake-token"


@pytest.mark.asyncio
async def test_undo_dream_item_raises_on_success_false_with_http_200(
    stub_server,
) -> None:
    stub_server.route("POST", UNDO_PATH, {"success": False, "errors": ALREADY_UNDONE})

    with pytest.raises(KonectyAPIError) as excinfo:
        await _client(stub_server).undo_dream_item("act-1", "nome")

    assert excinfo.value.args[0] == ALREADY_UNDONE


@pytest.mark.asyncio
async def test_undo_dream_item_keeps_error_code_from_4xx_body(stub_server) -> None:
    stub_server.route(
        "POST", UNDO_PATH, {"success": False, "errors": FORBIDDEN}, status=403
    )

    with pytest.raises(KonectyAPIError) as excinfo:
        await _client(stub_server).undo_dream_item("act-1", "nome")

    assert excinfo.value.args[0] == FORBIDDEN


@pytest.mark.asyncio
async def test_undo_dream_item_encodes_ids_like_encode_uri_component(
    stub_server,
) -> None:
    stub_server.route(
        "POST",
        "/rest/dream-report/act 1/items/a/b/undo",
        {"success": True, "data": {"item": UNDONE_ITEM}},
    )

    await _client(stub_server).undo_dream_item("act 1", "a/b")

    assert (
        stub_server.requests[0]["raw_path"]
        == "/rest/dream-report/act%201/items/a%2Fb/undo"
    )


@pytest.mark.asyncio
async def test_undo_dream_item_raises_on_non_json_error(stub_server) -> None:
    stub_server.route("POST", UNDO_PATH, web.Response(status=502, text="bad gateway"))

    with pytest.raises(ClientResponseError) as excinfo:
        await _client(stub_server).undo_dream_item("act-1", "nome")

    assert excinfo.value.status == 502
