"""Admin API: cross-user PAT/legacy-token management and Service Accounts.

Mirrors the backend's `src/server/routes/api/admin/credentials.ts` and
`src/server/routes/api/admin/serviceAccounts.ts` (Konecty core repo). Every route here
requires an admin session — a regular user gets 403.
"""

import json
from typing import Any, Dict, List, Literal, Optional, Union
from urllib.parse import quote

import aiohttp

from ..exceptions import KonectyAPIError, KonectyMetaBulkError, raise_for_update_errors
from ..feature_types.modules import MetaModule, ModuleRecord
from ..http import request_raw
from .base import BaseService

ADMIN_PATS_PATH = "/api/admin/pats"
ADMIN_LEGACY_TOKENS_PATH = "/api/admin/legacy-tokens"
ADMIN_SERVICE_ACCOUNTS_PATH = "/api/admin/service-accounts"
ADMIN_MCP_ACCESS_PATH = "/api/admin/mcp-access"
ADMIN_META_PATH = "/api/admin/meta"
META_BULK_PATH = "/api/document"
MODULES_PATH = "/api/modules"

HookMode = Literal["preserve", "replace"]

#: O que a service account recebe num módulo: `"read"`, `"readWrite"` ou `{"profile": "<nome>"}`.
AccessGrant = Union[str, Dict[str, str]]

#: `409` — o deployment carrega metadados de um diretório (`METADATA_DIR`); nada é gravável.
META_ADMIN_CONFIG_READ_ONLY_CODE = "meta-admin-config-read-only"

#: `403` — a rota exige sessão first-party; PAT e token OAuth são recusados.
ADMIN_ROUTES_REQUIRE_SESSION_CODE = "admin-credential-routes-require-session"


def _meta_bulk_errors(status: int, text: str) -> List[Dict[str, Any]]:
    """
    Normaliza o corpo de erro de ``POST /api/document`` numa lista ``[{message, code?}]``.

    A ordem importa e é a mesma do ``toBulkErrors`` no SDK TypeScript: ``errors`` primeiro, depois
    ``message`` (o 413 do Fastify traz ``error`` **e** ``message``, e o útil é o ``message`` com o
    ``code``), depois ``error``, depois o texto cru.
    """
    try:
        body: Any = json.loads(text) if text else None
    except ValueError:
        body = None

    if isinstance(body, dict):
        errors = body.get("errors")
        if isinstance(errors, list) and len(errors) > 0:
            return errors
        message = body.get("message")
        if isinstance(message, str) and message:
            error: Dict[str, Any] = {"message": message}
            if isinstance(body.get("code"), str):
                error["code"] = body["code"]
            return [error]
        if isinstance(body.get("error"), str) and body["error"]:
            return [{"message": body["error"]}]

    if body is None and text.strip():
        return [{"message": text.strip()}]
    return [{"message": str(status)}]


def _segment(value: str) -> str:
    """Codifica UM segmento de path.

    `safe=""` de propósito, e **não** `quote_plus`: o TS usa `encodeURIComponent`, que produz `%20`
    para espaço enquanto `quote_plus` produziria `+` — as duas URLs deixariam de bater byte a byte,
    que é exatamente a classe de divergência que já mordeu este time. Codifica por segmento porque
    um `_id` de meta carrega `:` (`Product:list:Default`) e codificar o caminho inteiro escaparia as
    barras que o separam.

    Diferente dos ids de PAT/service account acima, aqui o valor é nome de documento ou `_id` de
    meta — entrada livre, não identificador gerado pelo servidor.
    """
    return quote(value, safe="")


class AdminService(BaseService):
    """Service for namespace-wide credential and Service Account administration.

    `user_id`/`pat_id`/`fingerprint`/`service_account_id` below are server-generated
    identifiers (Mongo-style hex ids or slug-like alphanumeric/hyphen strings) —
    interpolated raw into the path with an f-string, no percent-encoding, matching
    the TS SDK's equivalent path-templating in adminCredentials.ts/
    adminServiceAccounts.ts. They are never free-form user input.
    """

    async def list_all_pats(self) -> Dict[str, Any]:
        """GET /api/admin/pats. Returns `data`: {pats: [...], legacyTokens: [...]} for the whole namespace."""
        return await self._get(ADMIN_PATS_PATH)

    async def revoke_user_pat(self, user_id: str, pat_id: str) -> Dict[str, Any]:
        """DELETE /api/admin/pats/{user_id}/{pat_id}. Revokes a PAT belonging to any user."""
        path = f"{ADMIN_PATS_PATH}/{user_id}/{pat_id}"
        return await self._delete(path)

    async def revoke_legacy_token(self, user_id: str, fingerprint: str) -> Dict[str, Any]:
        """DELETE /api/admin/legacy-tokens/{user_id}/{fingerprint}. `fingerprint` comes from `list_all_pats`'s `legacyTokens` entries."""
        path = f"{ADMIN_LEGACY_TOKENS_PATH}/{user_id}/{fingerprint}"
        return await self._delete(path)

    async def create_service_account(
        self,
        name: str,
        username: str,
        access_map: Optional[Dict[str, AccessGrant]] = None,
        *,
        capabilities: Optional[List[str]] = None,
        group: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """
        POST /api/admin/service-accounts. Wire body: {name, username, accessMap?, capabilities?, group?}.

        `capabilities` grants the account something beyond its access map: `metaApply` (apply
        metadata through `apply_meta_bulk` without data access) and `checkAccess` (ask, through
        `check_access`, whether another person can read and update a record). An unknown
        capability is refused with 400 and nothing is created. Omitted from the body when `None`.

        `group` is `{"_id": ...}` of an active Group and is only accepted on creation. Omitted
        from the body when `None`. Before sending it, check that `GET /rest/features` lists
        `admin.serviceAccounts.createWithGroup`: an older backend ignores it without an error.

        `access_map` maps document name -> 'read' | 'readWrite' | {"profile": name}, where
        `profile` is an access profile of the module itself (`<Document>:access:<name>`); when omitted the
        `accessMap` key itself is left out of the request body (matching the TS SDK,
        which passes `accessMap: undefined` and drops it on `JSON.stringify`) — the
        backend treats a missing map the same as an empty one: no access to anything. A profile
        with `changePassword` is refused with 400, including the module's own profile behind
        `read` or `readWrite`.
        Returns `data`: {_id, username, role, group?, access, mcpRoleHint?} — 201 on success,
        409 if the username is already in use.
        """
        payload: Dict[str, Any] = {"name": name, "username": username}
        if access_map is not None:
            payload["accessMap"] = access_map
        if capabilities is not None:
            payload["capabilities"] = capabilities
        if group is not None:
            payload["group"] = group
        return await self._post(ADMIN_SERVICE_ACCOUNTS_PATH, json=payload)

    async def list_service_accounts(self) -> Dict[str, Any]:
        """GET /api/admin/service-accounts. Returns `data`: list of {_id, name, username, active, group?, access, pats}."""
        return await self._get(ADMIN_SERVICE_ACCOUNTS_PATH)

    async def update_service_account_access(
        self, service_account_id: str, access_map: Dict[str, AccessGrant]
    ) -> Dict[str, Any]:
        """
        PUT /api/admin/service-accounts/{id}/access. Wire body: {accessMap}.

        Replaces the whole access map (a document omitted from `access_map` loses
        access). Values are the same as on creation, but the backend refuses here a named
        profile that gives more than `readWrite` gives in that module (deleting, changing the
        owner, using a stored credential, a field `readWrite` closes, or a filter different from
        the one it has there for an action the profile allows). Changing another person's password
        is refused as on creation, unless the account already has that profile in the module.
        A 409 means the map changed during the check: read the
        account again and retry. Returns `data`: {_id, access}.
        """
        path = f"{ADMIN_SERVICE_ACCOUNTS_PATH}/{service_account_id}/access"
        return await self._put(path, json={"accessMap": access_map})

    async def create_service_account_pat(
        self,
        service_account_id: str,
        name: str,
        *,
        expires_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        POST /api/admin/service-accounts/{id}/pats. Wire body: {name, expiresAt?}.

        Mints a PAT on behalf of a Service Account (never a human user — the backend
        rejects that with 403, ADM-02). Returns `data`: {_id, token} — 201 on success.
        """
        payload: Dict[str, Any] = {"name": name}
        if expires_at is not None:
            payload["expiresAt"] = expires_at
        path = f"{ADMIN_SERVICE_ACCOUNTS_PATH}/{service_account_id}/pats"
        return await self._post(path, json=payload)

    async def get_mcp_access(self) -> Dict[str, Any]:
        """
        GET /api/admin/mcp-access. Returns `data`: {roles, readRoleIds, writeRoleIds,
        activeUsersByRoleSet, readOnlyConfig}.

        `roles` is every role a picker needs from one call, each `{_id, name?, admin?,
        registered?}`: the roles registered in `Role` (`registered: True`), plus the roles
        active users carry (`user.role` / `user.roles[]`) and the ids already in the lists,
        even when they are not registered (`registered: False`). An unregistered role takes
        its `name` from the users that carry it, and has no `name` when only the lists
        reference it. Roles carried only by inactive users are left out.

        `readRoleIds` are the roles allowed to reach the MCP; `writeRoleIds` the subset
        also allowed to use write/destructive tools (a role listed there reads too, whether
        or not it also appears in `readRoleIds`).

        `activeUsersByRoleSet` is `[{roleIds, count}]`: active users per distinct combination
        of roles — counts only, never who they are — so a caller can tell before saving how
        many active users would lose MCP access (or only write access) without counting twice
        a user with two roles.

        `registered` and `activeUsersByRoleSet` are absent on servers older than these fields.

        `readOnlyConfig` is true when the deployment loads its namespace config from a
        metadata directory — `update_mcp_access` then refuses with 409.
        """
        return await self._get(ADMIN_MCP_ACCESS_PATH)

    async def update_mcp_access(
        self, read_role_ids: List[str], write_role_ids: List[str]
    ) -> Dict[str, Any]:
        """
        PUT /api/admin/mcp-access. Wire body: {readRoleIds, writeRoleIds}.

        Replaces both lists wholesale (a role omitted loses access). Any id `get_mcp_access`
        lists in `roles` is accepted — registered, carried by an active user, or already in
        the lists. Only an id none of those sources know is rejected, with 400
        `Unknown role: <id>`, and nothing is written; a deployment configured by a metadata
        directory answers 409 with code `mcp-access-config-read-only`.
        """
        return await self._put(
            ADMIN_MCP_ACCESS_PATH,
            json={"readRoleIds": read_role_ids, "writeRoleIds": write_role_ids},
        )
    # --- Meta Admin API (fatia mínima) ---------------------------------------------------------
    #
    # Seis métodos, não os 17 que `docs/features.json` declara. As demais rotas existem no core e
    # ficam sem método de SDK até haver consumidor — YAGNI. Cada teste em `tests/test_admin.py`
    # cita o equivalente em `src/__test__/api/adminMeta.test.ts` do `konecty-sdk`.
    #
    # Todas exigem **sessão first-party de admin**: PAT e token OAuth são recusados com `403` e o
    # código `admin-credential-routes-require-session` — metadado decide quem lê e escreve o quê.

    async def list_meta_documents(self) -> Dict[str, Any]:
        """GET /api/admin/meta. Returns `data`: [{_id, name, type, label}] do namespace."""
        return await self._get(ADMIN_META_PATH)

    async def read_meta(self, document: str) -> Dict[str, Any]:
        """
        GET /api/admin/meta/:document. `404` quando o metadado não existe.

        `version`, ao lado de `data`, é a do histórico (`0` sem histórico) e vale como
        `expected_version` de `upsert_meta`. Ausente com `METADATA_DIR` e em servidor anterior.
        """
        return await self._get(f"{ADMIN_META_PATH}/{_segment(document)}")

    async def upsert_meta(
        self,
        document: str,
        type: str,
        body: Dict[str, Any],
        *,
        expected_version: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        PUT /api/admin/meta/:document/:type — grava o metadado singleton de um tipo
        (`document`, `composite`, `namespace`).

        Returns `data`: {matchedCount, modifiedCount, upsertedCount, versioned, version,
        preservedHooks, searchIndexes?}. Escrita idêntica ao estado atual não cria versão (`versioned: False`).
        `searchIndexes` (task 6481) lista as ações sobre os índices de busca do meta `document`
        (`SearchIndexAction`); sem mongot a escrita volta `422` com `errors[0].code == "search-index"`.
        Num deployment com `METADATA_DIR` responde `409` com `META_ADMIN_CONFIG_READ_ONLY_CODE`.

        `preservedHooks` lista os campos de hook (`scriptBeforeValidation`, `validationScript`,
        `scriptAfterSave`, `validationData`) que o `body` **omitiu** e vieram do metadado já
        gravado. Hook é campo do metadado, mas nos repositórios de metadados ele vive em
        `MetaObjects/<Doc>/hook/<nome>.js|json` e nunca aparece no `document.json`; por isso o core
        preserva o hook cuja chave o payload não menciona, em vez de apagá-lo. Para remover um
        hook, envie `None` explícito naquele campo. A chave está **ausente** quando o deployment é
        anterior ao contrato — ausente significa "este servidor não informa", não "nada foi
        preservado".

        Com `expected_version` (a `version` de `read_meta`), nada é gravado se o metadado mudou
        depois dela: `KonectyConflictError`, com o `_id` do metadado em `record_ids`. Sem ela, a
        última gravação vence. Um servidor anterior a ignora sem avisar: confira
        `admin.meta.upsert.expectedVersion` em `GET /rest/features`.
        """
        try:
            return await self._put(
                f"{ADMIN_META_PATH}/{_segment(document)}/{_segment(type)}",
                params=None if expected_version is None else {"expectedVersion": expected_version},
                json=body,
            )
        except KonectyAPIError as error:
            if error.args and isinstance(error.args[0], list):
                raise_for_update_errors(error.args[0])
            raise

    async def delete_meta(self, document: str, type: str) -> Dict[str, Any]:
        """
        DELETE /api/admin/meta/:document/:type — remove e versiona a remoção.

        Returns `data`: {deletedCount, version, searchIndexes?}. O documento `Namespace` não é deletável.
        """
        return await self._delete(f"{ADMIN_META_PATH}/{_segment(document)}/{_segment(type)}")

    async def list_meta_history(
        self,
        meta_id: str,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        GET /api/admin/meta/:metaId/history — versões, mais recentes primeiro.

        `limit`/`offset` são omitidos da query quando não informados, igual ao TS. Um metadado nunca
        escrito desde o deploy devolve **lista vazia**, não `404`: ausência de histórico não é
        ausência de metadado.
        """
        params: Dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        if offset is not None:
            params["offset"] = offset

        return await self._get(
            f"{ADMIN_META_PATH}/{_segment(meta_id)}/history",
            params=params or None,
        )

    async def rollback_meta(self, meta_id: str, version: int) -> Dict[str, Any]:
        """
        POST /api/admin/meta/:metaId/rollback — restaura o conteúdo de uma versão anterior.

        Returns `data`: {version, restoredFrom, searchIndexes?}. Forward-only: restaurar a v2 **cria** a v5 e nunca
        reescreve nem apaga versão anterior.
        """
        return await self._post(f"{ADMIN_META_PATH}/{_segment(meta_id)}/rollback", json={"version": version})

    async def apply_meta_bulk(
        self,
        items: List[Dict[str, Any]],
        *,
        delete_removed: Optional[bool] = None,
        dry_run: Optional[bool] = None,
        hook_mode: Optional[HookMode] = None,
        namespace_patch: Optional[Dict[str, Any]] = None,
        module: Optional[MetaModule] = None,
    ) -> Dict[str, Any]:
        """
        POST /api/document — aplica um lote de metadados numa transação.

        Wire body: ``{items, deleteRemoved?, dryRun?, hookMode?, namespacePatch?, module?}``; opção ``None``
        fica fora do corpo e o servidor usa o padrão (``deleteRemoved`` falso, ``hookMode``
        ``'preserve'``).

        Returns o corpo da rota, **sem** envelope ``{success, data}``: ``{applied, created, updated,
        deleted, warnings, preservedHooks}``, mais ``plan: {created, updated: [{_id, keys}],
        unchanged, hooksRemoved, namespace?}`` quando ``dry_run=True`` (nada é gravado). ``namespace:
        {keys}`` só vem com ``namespace_patch``: as chaves do patch cujo valor difere do Namespace
        gravado; ``[]`` quer dizer que o patch não muda nada (um PAT não lê o Namespace).

        ``module`` (:class:`MetaModule`: ``name``, ``version`` semver e ``migrations`` opcionais) versiona
        o lote como módulo e roda as migrações pendentes depois dos metadados. A resposta ganha
        ``module``: ``{name, version, previousVersion, migrations: [{id, direction}]}`` numa aplicação
        real, ou ``{name, version, pending: [ids], undo: [ids]}`` com ``dry_run=True``.

        Índices de busca (``searchIndexes`` do meta ``document``, task 6481): a resposta ganha
        ``searchIndexes: [{document, name, action}]`` (:class:`SearchIndexAction`; ``action`` é ``created``,
        ``updated``, ``dropped`` ou ``unchanged``), inclusive com ``dry_run=True`` (aí é o plano) e com
        ``module``. Sem mongot o servidor responde 422 ``{"error": "<Documento> declara índices de busca e
        este Mongo não tem mongot"}``, antes de gravar; índice que falha depois das metas dá 422
        ``metas aplicadas; índice <Doc>.<nome> …``, e com ``module`` as migrações não rodam.
        O 422 pode trazer ``searchIndexes`` com as ações feitas antes da falha, mas o SDK o reduz a
        ``errors``, como já faz com o ``module`` do 422 de migração.

        Operação declarativa sobre o documento ``User`` é recusada com 400 ("module.migrations.N.up...: document User is not allowed in a migration").

        Aceita sessão ou PAT de admin, ou PAT de service account criada com
        ``capabilities=["metaApply"]``. Recusas, todas como :class:`KonectyMetaBulkError` com
        ``status`` e ``errors``: 400 (item inválido, opção com tipo errado, ``dry_run`` ou
        ``namespace_patch`` junto com ``delete_removed``; ``module`` inválido, ex.: ``{"error": "migração
        0002-x: operação `dropCollection` não permitida"}``), 401, 403 (também ``{"error"}`` para migração
        com ``script`` sem token de admin; nada foi gravado), 409 (``{"error"}``: módulo sendo aplicado por
        outro pod, migração já aplicada com outro conteúdo, ou downgrade sem ``down``; ou a trava perdida no
        meio do apply, quando parte pode ter sido gravada: confira em ``list_modules``), 413 (corpo acima de
        16 MiB), 422 (uma migração falhou; ``errors`` fica ``[{message: error}]`` e a mensagem diz se as metas
        entraram: ``metas aplicadas; …`` quando falha um ``up``, ``metas não aplicadas; …`` quando falha um
        ``down`` da volta), 5xx e, com
        ``status`` 0, falha de rede.

        Paridade: ``applyMetaBulk`` no SDK TypeScript; ``tests/test_meta_bulk.py`` e
        ``src/__test__/api/adminMetaBulk.test.ts`` (konecty-sdk) usam a mesma tabela de casos.
        """
        payload: Dict[str, Any] = {"items": items}
        if delete_removed is not None:
            payload["deleteRemoved"] = delete_removed
        if dry_run is not None:
            payload["dryRun"] = dry_run
        if hook_mode is not None:
            payload["hookMode"] = hook_mode
        if namespace_patch is not None:
            payload["namespacePatch"] = namespace_patch
        if module is not None:
            payload["module"] = module

        try:
            status, text = await request_raw(self._client, "POST", META_BULK_PATH, json=payload)
        except aiohttp.ClientError as error:
            raise KonectyMetaBulkError(0, [{"message": str(error) or type(error).__name__}]) from error
        if status >= 400:
            raise KonectyMetaBulkError(status, _meta_bulk_errors(status, text))
        return json.loads(text)

    async def list_modules(self) -> List[ModuleRecord]:
        """
        GET /api/modules — registro dos módulos aplicados (admin ou PAT de service account com ``metaApply``).

        Returns o array puro, **sem** envelope, de :class:`ModuleRecord`; ``core`` também aparece
        (``hash`` None nas migrações, ``appliedBy.name`` do tipo ``sistema (boot pod-a)``).

        Erros 401/403 chegam em texto puro. Sobem como :class:`KonectyMetaBulkError` (``status`` e
        ``errors``), a mesma exceção de ``apply_meta_bulk``, de propósito: é a mesma família de rotas
        de metadado (mesma credencial ``metaApply``, mesmos formatos de erro e falha de rede com
        ``status`` 0), então quem trata a aplicação trata a leitura com um só ``except``.

        Paridade: ``listModules`` no SDK TypeScript; ``tests/test_meta_bulk.py`` e
        ``src/__test__/api/adminMetaBulk.test.ts`` (konecty-sdk) usam a mesma tabela de casos.
        """
        try:
            status, text = await request_raw(self._client, "GET", MODULES_PATH)
        except aiohttp.ClientError as error:
            raise KonectyMetaBulkError(0, [{"message": str(error) or type(error).__name__}]) from error
        if status >= 400:
            raise KonectyMetaBulkError(status, _meta_bulk_errors(status, text))
        return json.loads(text)
