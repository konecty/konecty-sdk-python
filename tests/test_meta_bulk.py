"""Tests for `apply_meta_bulk` (POST /api/document) and `capabilities` on `create_service_account`.

Backend: `src/server/routes/api/document/index.ts` and `src/imports/meta/applyBulk.ts` in the Konecty
core repo (MBD-06..08). The route answers errors in four shapes (``{errors}``, ``{error}``, Fastify's
413 body and plain text); every case below pins how each one reaches the caller.

Parity: `src/__test__/api/adminMetaBulk.test.ts` in `konecty/konecty-sdk` runs the same table, same
input and same expected output, case by case (``CASE`` names match).
Os casos de módulo e migração (``module-*``, ``list-modules-*``) seguem a mesma regra; ver a tabela
equivalente em ``src/__test__/api/adminMetaBulk.test.ts`` do ``konecty/konecty-sdk``.
"""

import socket
from typing import Any, Dict, List, get_type_hints

import pytest
from aiohttp import web

from KonectySdkPython.lib.client import KonectyClient
from KonectySdkPython.lib.exceptions import KonectyAPIError, KonectyMetaBulkError
from KonectySdkPython.lib.feature_types import modules as module_types
from KonectySdkPython.lib.feature_types.modules import TENANT_CHANGED, TenantChange, UpdateManyOp

FAKE_AUTH_ID = "fake-admin-auth-id-not-a-real-token"
ITEM: Dict[str, Any] = {"_id": "Product", "type": "document", "name": "Product"}


def _client(stub_server) -> KonectyClient:
    return KonectyClient(base_url=stub_server.base_url, token=FAKE_AUTH_ID)


@pytest.mark.asyncio
async def test_dry_run_sends_only_given_options_and_returns_plan(stub_server) -> None:
    """CASE dry-run: corpo só com items + dryRun; devolve o corpo da rota sem envelope."""
    plan = {"created": ["Product"], "updated": [], "unchanged": 0, "hooksRemoved": {}}
    stub_server.route(
        "POST",
        "/api/document",
        {"applied": 0, "created": 0, "updated": 0, "deleted": 0, "warnings": [], "preservedHooks": {}, "plan": plan},
    )

    result = await _client(stub_server).apply_meta_bulk([ITEM], dry_run=True)

    assert result["plan"] == plan
    assert result["applied"] == 0
    request = stub_server.requests[0]
    assert request["method"] == "POST"
    assert request["path"] == "/api/document"
    assert request["json"] == {"items": [ITEM], "dryRun": True}
    assert request["authorization"] == FAKE_AUTH_ID


@pytest.mark.asyncio
async def test_dry_run_with_namespace_patch_returns_namespace_keys(stub_server) -> None:
    """CASE dry-run-namespace: namespacePatch vai com dryRun e plan.namespace volta como veio."""
    patch = {"metadataVersion": {"cliente": "auxiliadora", "versaoCliente": "v1.2.0"}}
    plan = {"created": [], "updated": [], "unchanged": 1, "hooksRemoved": {}, "namespace": {"keys": ["metadataVersion"]}}
    stub_server.route(
        "POST",
        "/api/document",
        {"applied": 0, "created": 0, "updated": 0, "deleted": 0, "warnings": [], "preservedHooks": {}, "plan": plan},
    )

    result = await _client(stub_server).apply_meta_bulk([ITEM], dry_run=True, namespace_patch=patch)

    assert stub_server.requests[0]["json"] == {"items": [ITEM], "dryRun": True, "namespacePatch": patch}
    assert result["plan"]["namespace"]["keys"] == ["metadataVersion"]


@pytest.mark.asyncio
async def test_options_map_to_camel_case_body(stub_server) -> None:
    """CASE options: delete_removed, hook_mode e namespace_patch viram deleteRemoved, hookMode e namespacePatch."""
    stub_server.route(
        "POST",
        "/api/document",
        {"applied": 1, "created": 0, "updated": 1, "deleted": 0, "warnings": [], "preservedHooks": {}},
    )
    patch = {"metadataVersion": {"cliente": "auxiliadora", "versaoCliente": "v1.2.0"}}

    result = await _client(stub_server).apply_meta_bulk(
        [ITEM], delete_removed=False, hook_mode="replace", namespace_patch=patch
    )

    assert result["updated"] == 1
    assert "plan" not in result
    assert stub_server.requests[0]["json"] == {
        "items": [ITEM],
        "deleteRemoved": False,
        "hookMode": "replace",
        "namespacePatch": patch,
    }


@pytest.mark.asyncio
async def test_400_errors_list_is_kept(stub_server) -> None:
    """CASE 400-errors: `{errors: [...]}` chega como está."""
    errors = [{"index": 0, "path": "name", "message": "Required"}]
    stub_server.route("POST", "/api/document", {"errors": errors}, status=400)

    with pytest.raises(KonectyMetaBulkError) as caught:
        await _client(stub_server).apply_meta_bulk([ITEM])

    assert caught.value.status == 400
    assert caught.value.errors == errors


@pytest.mark.asyncio
async def test_400_error_string_becomes_list(stub_server) -> None:
    """CASE 400-error: `{error: '...'}` vira `[{message}]`."""
    stub_server.route("POST", "/api/document", {"error": "dryRun must be a boolean"}, status=400)

    with pytest.raises(KonectyMetaBulkError) as caught:
        await _client(stub_server).apply_meta_bulk([ITEM])

    assert caught.value.status == 400
    assert caught.value.errors == [{"message": "dryRun must be a boolean"}]
    assert str(caught.value) == "dryRun must be a boolean"


@pytest.mark.asyncio
async def test_403_plain_text(stub_server) -> None:
    """CASE 403-text: `Forbidden` em texto puro, com espaço em volta, vira `[{message: 'Forbidden'}]`."""
    stub_server.route("POST", "/api/document", web.Response(text="  Forbidden\n", status=403))

    with pytest.raises(KonectyMetaBulkError) as caught:
        await _client(stub_server).apply_meta_bulk([ITEM])

    assert caught.value.status == 403
    assert caught.value.errors == [{"message": "Forbidden"}]


@pytest.mark.asyncio
async def test_413_fastify_body_keeps_message_and_code(stub_server) -> None:
    """CASE 413-fastify: o corpo do Fastify traz `error` e `message`; vale `message` com `code`."""
    stub_server.route(
        "POST",
        "/api/document",
        {
            "statusCode": 413,
            "code": "FST_ERR_CTP_BODY_TOO_LARGE",
            "error": "Payload Too Large",
            "message": "Request body is too large",
        },
        status=413,
    )

    with pytest.raises(KonectyMetaBulkError) as caught:
        await _client(stub_server).apply_meta_bulk([ITEM])

    assert caught.value.status == 413
    assert caught.value.errors == [{"message": "Request body is too large", "code": "FST_ERR_CTP_BODY_TOO_LARGE"}]


@pytest.mark.asyncio
async def test_500_plain_text_is_a_konecty_api_error(stub_server) -> None:
    """CASE 500-text: texto puro no 5xx; a exceção também é um KonectyAPIError."""
    stub_server.route("POST", "/api/document", web.Response(text="Internal server error", status=500))

    with pytest.raises(KonectyAPIError) as caught:
        await _client(stub_server).apply_meta_bulk([ITEM])

    assert isinstance(caught.value, KonectyMetaBulkError)
    assert caught.value.status == 500
    assert caught.value.errors == [{"message": "Internal server error"}]


@pytest.mark.asyncio
async def test_empty_error_body_uses_status(stub_server) -> None:
    """CASE empty: sem corpo, a mensagem é o status."""
    stub_server.route("POST", "/api/document", web.Response(text="", status=502))

    with pytest.raises(KonectyMetaBulkError) as caught:
        await _client(stub_server).apply_meta_bulk([ITEM])

    assert caught.value.status == 502
    assert caught.value.errors == [{"message": "502"}]


@pytest.mark.asyncio
async def test_create_service_account_sends_capabilities(stub_server) -> None:
    """CASE sa-capabilities: `capabilities` vai no corpo quando informado."""
    stub_server.route(
        "POST",
        "/api/admin/service-accounts",
        {"success": True, "data": {"_id": "sa-1", "username": "metas-aux", "role": {"_id": "r", "name": "r"}, "access": {}}},
        status=201,
    )

    await _client(stub_server).create_service_account("Metas Aux", "metas-aux", capabilities=["metaApply"])

    assert stub_server.requests[0]["json"] == {
        "name": "Metas Aux",
        "username": "metas-aux",
        "capabilities": ["metaApply"],
    }


@pytest.mark.asyncio
async def test_create_service_account_omits_capabilities_when_not_given(stub_server) -> None:
    """CASE sa-no-capabilities: sem `capabilities`, a chave não vai no corpo."""
    stub_server.route(
        "POST",
        "/api/admin/service-accounts",
        {"success": True, "data": {"_id": "sa-1", "username": "x", "role": {"_id": "r", "name": "r"}, "access": {}}},
        status=201,
    )

    await _client(stub_server).create_service_account("X", "x")

    assert "capabilities" not in stub_server.requests[0]["json"]


@pytest.mark.asyncio
async def test_401_plain_text(stub_server) -> None:
    """CASE 401-text: `Unauthorized` em texto puro."""
    stub_server.route("POST", "/api/document", web.Response(text="Unauthorized", status=401))

    with pytest.raises(KonectyMetaBulkError) as caught:
        await _client(stub_server).apply_meta_bulk([ITEM])

    assert caught.value.status == 401
    assert caught.value.errors == [{"message": "Unauthorized"}]


@pytest.mark.asyncio
async def test_network_error_has_status_zero() -> None:
    """CASE network: sem resposta (conexão recusada), a exceção é a mesma, com status 0."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    client = KonectyClient(base_url=f"http://127.0.0.1:{port}", token=FAKE_AUTH_ID)

    with pytest.raises(KonectyMetaBulkError) as caught:
        await client.apply_meta_bulk([ITEM])

    assert caught.value.status == 0
    assert caught.value.errors[0]["message"] != ""


MODULE: Dict[str, Any] = {
    "name": "modulo-demo",
    "version": "1.0.0",
    "migrations": [
        {
            "id": "0001-indice-por-nivel",
            "up": [{"op": "createIndex", "document": "DemoItem", "keys": {"level": 1}}],
            "down": [{"op": "dropIndex", "document": "DemoItem", "name": "level_1"}],
        }
    ],
}
BULK_OK: Dict[str, Any] = {"applied": 1, "created": 1, "updated": 0, "deleted": 0, "warnings": [], "preservedHooks": {}}


@pytest.mark.asyncio
async def test_module_goes_in_body(stub_server) -> None:
    """CASE module-body: `module` vai no corpo como veio."""
    stub_server.route("POST", "/api/document", BULK_OK)

    await _client(stub_server).apply_meta_bulk([ITEM], module=MODULE)  # type: ignore[arg-type]

    assert stub_server.requests[0]["json"] == {"items": [ITEM], "module": MODULE}


@pytest.mark.asyncio
async def test_module_absent_when_none(stub_server) -> None:
    """CASE module-absent: sem `module`, a chave não existe no corpo."""
    stub_server.route("POST", "/api/document", BULK_OK)

    await _client(stub_server).apply_meta_bulk([ITEM])
    await _client(stub_server).apply_meta_bulk([ITEM], module=None)

    assert [r["json"] for r in stub_server.requests] == [{"items": [ITEM]}, {"items": [ITEM]}]


@pytest.mark.asyncio
async def test_module_result_passthrough(stub_server) -> None:
    """CASE module-result: o `module` da resposta (real e dry-run) volta como veio."""
    applied = {"name": "modulo-demo", "version": "1.0.0", "previousVersion": None, "migrations": [{"id": "0001-indice-por-nivel", "direction": "up"}]}
    stub_server.route("POST", "/api/document", {**BULK_OK, "module": applied})
    result = await _client(stub_server).apply_meta_bulk([ITEM], module=MODULE)  # type: ignore[arg-type]
    assert result["module"] == applied

    dry = {"name": "modulo-demo", "version": "1.0.0", "pending": ["0001-indice-por-nivel"], "undo": []}
    stub_server.route("POST", "/api/document", {**BULK_OK, "module": dry})
    result = await _client(stub_server).apply_meta_bulk([ITEM], dry_run=True, module=MODULE)  # type: ignore[arg-type]
    assert result["module"] == dry


@pytest.mark.asyncio
async def test_409_module_busy(stub_server) -> None:
    """CASE module-409: `{error}` do 409 vira `[{message}]` com status 409."""
    message = "modulo-demo está sendo aplicado por pod-a desde 2026-12-17T14:02:00.000Z; tente de novo"
    stub_server.route("POST", "/api/document", {"error": message}, status=409)

    with pytest.raises(KonectyMetaBulkError) as caught:
        await _client(stub_server).apply_meta_bulk([ITEM], module=MODULE)  # type: ignore[arg-type]

    assert caught.value.status == 409
    assert caught.value.errors == [{"message": message}]


@pytest.mark.asyncio
async def test_422_migration_failed(stub_server) -> None:
    """CASE module-422: metas aplicadas, migração falhou; `error` vira `[{message}]`."""
    message = "metas aplicadas; migração 0004-codigo-unico falhou; detalhe no log do servidor"
    stub_server.route(
        "POST",
        "/api/document",
        {
            "applied": 1,
            "created": 0,
            "updated": 1,
            "deleted": 0,
            "warnings": [],
            "preservedHooks": {},
            "error": message,
            "module": {"name": "modulo-demo", "version": "1.0.1", "previousVersion": "1.0.1", "migrations": []},
        },
        status=422,
    )

    with pytest.raises(KonectyMetaBulkError) as caught:
        await _client(stub_server).apply_meta_bulk([ITEM], module=MODULE)  # type: ignore[arg-type]

    assert caught.value.status == 422
    assert caught.value.errors == [{"message": message}]


@pytest.mark.asyncio
async def test_422_down_failed(stub_server) -> None:
    """CASE module-422-down: falhou um `down` da volta; a mensagem diz que as metas não entraram."""
    message = "metas não aplicadas; migração 0002-nivel falhou; detalhe no log do servidor"
    stub_server.route(
        "POST",
        "/api/document",
        {"error": message, "module": {"name": "modulo-demo", "version": "1.0.0", "previousVersion": "1.1.0", "migrations": []}},
        status=422,
    )

    with pytest.raises(KonectyMetaBulkError) as caught:
        await _client(stub_server).apply_meta_bulk([ITEM], module=MODULE)  # type: ignore[arg-type]

    assert caught.value.status == 422
    assert caught.value.errors == [{"message": message}]


@pytest.mark.asyncio
async def test_403_script_needs_admin(stub_server) -> None:
    """CASE module-403-script: migração com script e token `metaApply`; `{error}` vira `[{message}]`."""
    message = "migração 0002-nivel: passo script exige admin"
    stub_server.route("POST", "/api/document", {"error": message}, status=403)

    with pytest.raises(KonectyMetaBulkError) as caught:
        await _client(stub_server).apply_meta_bulk([ITEM], module=MODULE)  # type: ignore[arg-type]

    assert caught.value.status == 403
    assert caught.value.errors == [{"message": message}]


def test_migration_op_types_match_the_server() -> None:
    """CASE module-op-types: `unset` é lista de campos e `options` só tem o que o servidor aceita (o resto dá 400)."""
    assert get_type_hints(UpdateManyOp)["unset"] == List[str]
    assert set(get_type_hints(module_types.CreateIndexOptions)) == {"name", "unique", "sparse", "partialFilterExpression"}


MODULE_RECORDS = [
    {
        "name": "core",
        "version": "1.0.0",
        "status": "ok",
        "metas": [],
        "hooks": {},
        "migrations": [
            {
                "id": "0001-base",
                "hash": None,
                "direction": "up",
                "appliedAt": "2026-12-17T14:00:00.000Z",
                "appliedBy": {"_id": "system", "name": "sistema (boot pod-a)"},
            }
        ],
        "updatedAt": "2026-12-17T14:00:00.000Z",
    },
    {
        "name": "modulo-demo",
        "version": "1.0.0",
        "status": "falhou em 0004-codigo-unico",
        "error": "migração 0004-codigo-unico falhou; detalhe no log do servidor",
        "metas": ["DemoItem"],
        "hooks": {"DemoItem": ["scriptAfterSave"]},
        "migrations": [
            {
                "id": "0001-indice-por-nivel",
                "hash": "abc123",
                "direction": "up",
                "appliedAt": "2026-12-17T14:02:00.000Z",
                "appliedBy": {"_id": "u1", "name": "Admin"},
                "down": [{"op": "dropIndex", "document": "DemoItem", "name": "level_1"}],
            }
        ],
        "updatedAt": "2026-12-17T14:02:00.000Z",
    },
]


@pytest.mark.asyncio
async def test_list_modules_success(stub_server) -> None:
    """CASE list-modules-ok: GET /api/modules devolve o array puro, sem envelope."""
    stub_server.route("GET", "/api/modules", MODULE_RECORDS)

    result = await _client(stub_server).list_modules()

    assert result == MODULE_RECORDS
    request = stub_server.requests[0]
    assert request["method"] == "GET"
    assert request["path"] == "/api/modules"
    assert request["authorization"] == FAKE_AUTH_ID


@pytest.mark.asyncio
async def test_list_modules_403_plain_text(stub_server) -> None:
    """CASE list-modules-403: `Forbidden` em texto puro vira `[{message: 'Forbidden'}]`."""
    stub_server.route("GET", "/api/modules", web.Response(text="Forbidden", status=403))

    with pytest.raises(KonectyMetaBulkError) as caught:
        await _client(stub_server).list_modules()

    assert caught.value.status == 403
    assert caught.value.errors == [{"message": "Forbidden"}]


@pytest.mark.asyncio
async def test_list_modules_network_error_has_status_zero() -> None:
    """CASE list-modules-network: sem resposta, a exceção é a mesma, com status 0."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    client = KonectyClient(base_url=f"http://127.0.0.1:{port}", token=FAKE_AUTH_ID)

    with pytest.raises(KonectyMetaBulkError) as caught:
        await client.list_modules()

    assert caught.value.status == 0
    assert caught.value.errors[0]["message"] != ""


@pytest.mark.asyncio
async def test_400_module_invalid(stub_server) -> None:
    """CASE module-400: módulo inválido, `{error}` do 400 vira `[{message}]` com status 400."""
    message = "migração 0002-x: operação `dropCollection` não permitida"
    stub_server.route("POST", "/api/document", {"error": message}, status=400)

    with pytest.raises(KonectyMetaBulkError) as caught:
        await _client(stub_server).apply_meta_bulk([ITEM], module=MODULE)  # type: ignore[arg-type]

    assert caught.value.status == 400
    assert caught.value.errors == [{"message": message}]


# ------------------------------------------------------------------ #6324: meta alterada no tenant
# TS: src/__test__/api/adminMetaBulk.test.ts (konecty-sdk), mesmos CASE.

TENANT_MESSAGE = (
    'DemoItem: alterado no tenant desde a última aplicação (modulo-demo@1.1.0) em scriptAfterSave; '
    'envie overwrite ["DemoItem"] para sobrescrever'
)
EMPTY: Dict[str, Any] = {"applied": 0, "created": 0, "updated": 0, "deleted": 0, "warnings": [], "preservedHooks": {}}


@pytest.mark.asyncio
async def test_overwrite_goes_in_the_body_when_given(stub_server) -> None:
    """CASE overwrite-body: `overwrite` vai no corpo como veio."""
    stub_server.route("POST", "/api/document", EMPTY)

    await _client(stub_server).apply_meta_bulk([ITEM], module=MODULE, overwrite=["DemoItem"])  # type: ignore[arg-type]

    assert stub_server.requests[0]["json"] == {"items": [ITEM], "module": MODULE, "overwrite": ["DemoItem"]}


@pytest.mark.asyncio
async def test_overwrite_is_left_out_when_not_given(stub_server) -> None:
    """CASE overwrite-absent: sem `overwrite`, a chave não existe no corpo."""
    stub_server.route("POST", "/api/document", EMPTY)

    await _client(stub_server).apply_meta_bulk([ITEM], module=MODULE)  # type: ignore[arg-type]

    assert "overwrite" not in stub_server.requests[0]["json"]


@pytest.mark.asyncio
async def test_tenant_changed_409_keeps_the_code(stub_server) -> None:
    """CASE tenant-changed-409: o 409 mantém `code` TENANT_CHANGED."""
    stub_server.route(
        "POST",
        "/api/document",
        {"success": False, "errors": [{"code": "TENANT_CHANGED", "message": TENANT_MESSAGE}]},
        status=409,
    )

    with pytest.raises(KonectyMetaBulkError) as caught:
        await _client(stub_server).apply_meta_bulk([ITEM], module=MODULE)  # type: ignore[arg-type]

    assert caught.value.status == 409
    assert caught.value.errors == [{"code": "TENANT_CHANGED", "message": TENANT_MESSAGE}]
    assert caught.value.errors[0]["code"] == TENANT_CHANGED


@pytest.mark.asyncio
async def test_dry_run_plan_tenant_changed_comes_back(stub_server) -> None:
    """CASE tenant-changed-plan: `plan.tenantChanged` volta como veio."""
    tenant_changed: List[TenantChange] = [{"_id": "DemoItem", "keys": ["scriptAfterSave"], "since": "modulo-demo@1.1.0"}]
    plan = {"created": [], "updated": [{"_id": "DemoItem", "keys": ["scriptAfterSave"]}], "unchanged": 0, "hooksRemoved": {}, "tenantChanged": tenant_changed}
    stub_server.route("POST", "/api/document", {**EMPTY, "plan": plan})

    result = await _client(stub_server).apply_meta_bulk([ITEM], dry_run=True, module=MODULE)  # type: ignore[arg-type]

    assert result["plan"]["tenantChanged"] == tenant_changed
