"""Módulo para gerenciar configurações do Konecty."""

import json
import logging
from datetime import datetime
from typing import Any, AsyncGenerator, Dict, List, Literal, Optional, Union, cast
from urllib.parse import quote

import aiohttp

from .exceptions import (
    KonectyAPIError,
    KonectyError,
    KonectyValidationError,
    raise_if_audit_not_recorded,
    raise_for_konecty_errors,
    raise_for_update_errors,
)
from .feature_types.kpi import KpiConfig
from .feature_types.pivot_jobs import CreatePivotJobParams, PivotJob, PivotJobResult
from .file_manager import FileManager
from .filters import KonectyFilter, KonectyFindParams
from .http import StreamResponse
from .http import request as _http_request
from .serialization import json_serial
from .services.admin import AccessGrant, AdminService
from .services.aggregation import AggregationService
from .services.auth import _ENCODE_URI_COMPONENT_SAFE, AuthService
from .services.change_user import ChangeUserService
from .services.check_access import CheckAccessService
from .services.comments import CommentsService
from .services.credentials import CredentialsService
from .services.export import ExportService
from .services.files import FilesService
from .services.notifications import NotificationsService
from .services.mcp_status import McpStatusService
from .services.pat import PatService
from .services.pivot_jobs import PivotJobsService
from .services.query import QueryResult, QueryService
from .services.queue import QueueService, QueueStatus
from .services.stream import FindStreamResult, StreamService
from .services.subscriptions import SubscriptionsService
from .types import KonectyDateTime, KonectyDict, KonectyUpdateId

# Configura o logger do urllib3 para mostrar apenas erros
logging.getLogger("urllib3.connectionpool").setLevel(logging.ERROR)

logger = logging.getLogger(__name__)

# `_updatedBy` is NOT stripped: the backend accepts it on update as an explicit
# authorship override for admin callers (automations crediting a write to the user
# it acted on behalf of). Non-admin callers have it ignored server-side, so letting
# it through costs nothing. See "Autoria da escrita" in docs/pt-BR/api.md (konecty/Konecty).
KONECTY_UPDATE_IGNORE_FIELDS = [
    "_id",
    "code",
    "_updatedAt",
    "_createdAt",
    "_createdBy",
]
KONECTY_CREATE_IGNORE_FIELDS = ["_updatedAt", "_createdAt", "_updatedBy", "_createdBy"]


def _find_query_params(options: KonectyFindParams, get_total: bool) -> Dict[str, str]:
    """Query string de /rest/data/{module}/find.

    `getTotal=false` só vai para a rede quando a contagem é desligada: com o
    padrão a query fica idêntica à de antes. Paridade com `KonectyClient.find` do
    SDK TypeScript, que também só envia o desligamento, sempre no fim da query.
    """
    params: Dict[str, str] = {}
    for key, value in options.model_dump(exclude_none=True).items():
        params[key] = (
            json.dumps(value, default=json_serial)
            if key != "fields"
            else ",".join(value)
        )
    if get_total is False:
        params["getTotal"] = "false"
    return params


def get_first_dict(items: List[Any]) -> Optional[KonectyDict]:
    """Retorna o primeiro item de uma lista como dicionário ou None se estiver vazia."""
    if not items:
        return None
    first = items[0]
    if isinstance(first, dict):
        return cast(KonectyDict, first)
    return None


async def _read_json_body(response: "aiohttp.ClientResponse") -> Optional[Dict[str, Any]]:
    """
    Lê o corpo como JSON sem explodir quando não é JSON (proxy, gateway, HTML).

    Devolve ``None`` nesse caso, e o chamador cai no tratamento por status.

    Também devolve ``None`` quando o corpo é JSON válido mas **não é objeto** —
    uma string ou lista, que é o que alguns proxies devolvem. O ``cast`` não
    verifica nada em runtime, então sem esta checagem o chamador fazia
    ``result.get(...)`` num ``str`` e recebia ``AttributeError`` no lugar do erro
    de API.
    """
    try:
        body = await response.json(content_type=None)
    except Exception:  # noqa: BLE001 - corpo não-JSON é caso esperado aqui
        return None
    if not isinstance(body, dict):
        return None
    return cast(Dict[str, Any], body)


class KonectyClient:
    def __init__(self, base_url: str, token: str = "") -> None:
        self.base_url = base_url
        self.headers = {"Authorization": f"{token}"}
        self.file_manager = FileManager(base_url=base_url, headers=self.headers)

    @property
    def auth_id(self) -> Optional[str]:
        """Current session token (authId) sent in the Authorization header, or None."""
        return self.headers.get("Authorization") or None

    def set_auth_id(self, auth_id: str) -> None:
        """Adopt a session token so following requests are authenticated."""
        # headers is shared with file_manager: mutate in place so both see the token.
        self.headers["Authorization"] = auth_id

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json: Optional[Dict[str, Any]] = None,
        stream: bool = False,
        return_bytes: bool = False,
    ) -> Any:
        """Internal HTTP request. Used by client methods and services."""
        return await _http_request(
            self,
            method,
            path,
            params=params,
            json=json,
            stream=stream,
            return_bytes=return_bytes,
        )

    @property
    def _stream(self) -> StreamService:
        if not hasattr(self, "_stream_service"):
            self._stream_service = StreamService(self)
        return self._stream_service

    async def find_stream(
        self,
        module: str,
        options: KonectyFindParams,
        *,
        include_total: bool = False,
    ) -> FindStreamResult:
        """
        Stream records as NDJSON. Returns result with .stream (async generator) and .total (when include_total).

        Example:
            result = await client.find_stream("Contact", options, include_total=True)
            async for record in result.stream:
                ...
            total = result.total
        """
        return await self._stream.find_stream(
            module, options, include_total=include_total
        )

    async def count_stream(
        self,
        module: str,
        filter_params: Optional[KonectyFilter] = None,
        **kwargs: Any,
    ) -> int:
        """Return total count for the module (GET /rest/stream/{module}/count)."""
        return await self._stream.count_stream(module, filter_params, **kwargs)

    @property
    def _files(self) -> FilesService:
        if not hasattr(self, "_files_service"):
            self._files_service = FilesService(self)
        return self._files_service

    async def download_file(
        self,
        module: str,
        record_code: str,
        field_name: str,
        file_name: str,
    ) -> bytes:
        """Download a file from a record field. Returns bytes."""
        return await self._files.download_file(
            module, record_code, field_name, file_name
        )

    async def download_image(
        self,
        module: str,
        record_id: str,
        field_name: str,
        file_name: str,
        *,
        style: Optional[Literal["full", "thumb", "wm"]] = None,
    ) -> bytes:
        """Download an image (optional style: full, thumb, wm). Returns bytes."""
        return await self._files.download_image(
            module, record_id, field_name, file_name, style=style
        )

    @property
    def _aggregation(self) -> AggregationService:
        if not hasattr(self, "_aggregation_service"):
            self._aggregation_service = AggregationService(self)
        return self._aggregation_service

    async def get_kpi(
        self,
        module: str,
        kpi_config: KpiConfig,
        *,
        filter_params: Optional[KonectyFilter] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Run KPI aggregation. Returns dict with value and count."""
        return await self._aggregation.get_kpi(
            module, kpi_config, filter_params=filter_params, **kwargs
        )

    async def get_graph(
        self,
        module: str,
        graph_config: Any,
        *,
        filter_params: Optional[KonectyFilter] = None,
        **kwargs: Any,
    ) -> str:
        """Get graph as SVG string. graph_config: type, xAxis, yAxis, series, etc."""
        return await self._aggregation.get_graph(
            module, graph_config, filter_params=filter_params, **kwargs
        )

    async def get_pivot(
        self,
        module: str,
        pivot_config: Any,
        *,
        filter_params: Optional[KonectyFilter] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Get pivot table result. pivot_config: rows, columns, values."""
        return await self._aggregation.get_pivot(
            module, pivot_config, filter_params=filter_params, **kwargs
        )

    @property
    def _pivot_jobs(self) -> PivotJobsService:
        if not hasattr(self, "_pivot_jobs_service"):
            self._pivot_jobs_service = PivotJobsService(self)
        return self._pivot_jobs_service

    async def create_pivot_job(self, params: CreatePivotJobParams) -> PivotJob:
        """Create a pivot job (POST /rest/pivot/jobs). Returns the job."""
        return await self._pivot_jobs.create_pivot_job(params)

    async def get_pivot_job(self, job_id: str) -> PivotJob:
        """Get a pivot job (GET /rest/pivot/jobs/{id})."""
        return await self._pivot_jobs.get_pivot_job(job_id)

    async def list_pivot_jobs(self) -> List[PivotJob]:
        """List the user's pivot jobs (GET /rest/pivot/jobs)."""
        return await self._pivot_jobs.list_pivot_jobs()

    async def get_pivot_job_result(self, job_id: str) -> PivotJobResult:
        """Get the result blob of a done job (GET /rest/pivot/jobs/{id}/result)."""
        return await self._pivot_jobs.get_pivot_job_result(job_id)

    async def cancel_pivot_job(self, job_id: str) -> PivotJob:
        """Cancel a pivot job (DELETE /rest/pivot/jobs/{id})."""
        return await self._pivot_jobs.cancel_pivot_job(job_id)

    async def run_pivot_job(
        self, params: CreatePivotJobParams, on_progress: Any = None, **kwargs: Any
    ) -> Dict[str, Any]:
        """Create a job and poll until done. Returns {"job", "result"}; raises PivotJobError."""
        return await self._pivot_jobs.run_pivot_job(params, on_progress, **kwargs)

    @property
    def _export(self) -> ExportService:
        if not hasattr(self, "_export_service"):
            self._export_service = ExportService(self)
        return self._export_service

    async def export_list(
        self,
        module: str,
        list_name: str,
        format: Literal["csv", "xlsx", "json", "xls"],
        *,
        filter_params: Optional[KonectyFilter] = None,
        **kwargs: Any,
    ) -> bytes:
        """Export list as CSV, XLSX, or JSON. Returns file bytes."""
        return await self._export.export_list(
            module, list_name, format, filter_params=filter_params, **kwargs
        )

    @property
    def _comments(self) -> CommentsService:
        if not hasattr(self, "_comments_service"):
            self._comments_service = CommentsService(self)
        return self._comments_service

    async def get_comments(self, module: str, data_id: str) -> Any:
        """Get comments for a record."""
        return await self._comments.get_comments(module, data_id)

    async def create_comment(
        self, module: str, data_id: str, text: str, parent_id: Optional[str] = None
    ) -> Any:
        """Create a comment (optionally reply via parent_id)."""
        return await self._comments.create_comment(
            module, data_id, text, parent_id=parent_id
        )

    async def update_comment(
        self, module: str, data_id: str, comment_id: str, text: str
    ) -> Any:
        """Update a comment."""
        return await self._comments.update_comment(module, data_id, comment_id, text)

    async def delete_comment(self, module: str, data_id: str, comment_id: str) -> Any:
        """Delete (soft) a comment."""
        return await self._comments.delete_comment(module, data_id, comment_id)

    async def search_comment_users(
        self, module: str, data_id: str, query: str = ""
    ) -> Any:
        """Search users for @mention autocomplete."""
        return await self._comments.search_comment_users(module, data_id, query)

    async def search_comments(
        self,
        module: str,
        data_id: str,
        *,
        query: Optional[str] = None,
        author_id: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        page: Optional[int] = None,
        limit: Optional[int] = None,
    ) -> Any:
        """Search comments with filters."""
        return await self._comments.search_comments(
            module,
            data_id,
            query=query,
            author_id=author_id,
            start_date=start_date,
            end_date=end_date,
            page=page,
            limit=limit,
        )

    @property
    def _subscriptions(self) -> SubscriptionsService:
        if not hasattr(self, "_subscriptions_service"):
            self._subscriptions_service = SubscriptionsService(self)
        return self._subscriptions_service

    async def get_subscription_status(self, module: str, data_id: str) -> Any:
        """Get subscription status for a record."""
        return await self._subscriptions.get_subscription_status(module, data_id)

    async def subscribe(self, module: str, data_id: str) -> Any:
        """Subscribe to record notifications."""
        return await self._subscriptions.subscribe(module, data_id)

    async def unsubscribe(self, module: str, data_id: str) -> Any:
        """Unsubscribe from record."""
        return await self._subscriptions.unsubscribe(module, data_id)

    @property
    def _notifications(self) -> NotificationsService:
        if not hasattr(self, "_notifications_service"):
            self._notifications_service = NotificationsService(self)
        return self._notifications_service

    async def list_notifications(
        self,
        *,
        read: Optional[bool] = None,
        page: Optional[int] = None,
        limit: Optional[int] = None,
    ) -> Any:
        """List user notifications."""
        return await self._notifications.list_notifications(
            read=read, page=page, limit=limit
        )

    async def get_unread_notifications_count(self) -> Any:
        """Get unread notifications count."""
        return await self._notifications.get_unread_count()

    async def mark_notification_read(self, notification_id: str) -> Any:
        """Mark a notification as read."""
        return await self._notifications.mark_notification_read(notification_id)

    async def mark_all_notifications_read(self) -> Any:
        """Mark all notifications as read."""
        return await self._notifications.mark_all_notifications_read()

    @property
    def _change_user(self) -> ChangeUserService:
        if not hasattr(self, "_change_user_service"):
            self._change_user_service = ChangeUserService(self)
        return self._change_user_service

    async def change_user_add(self, module: str, ids: List[Any], users: Any) -> Any:
        """Add users to records."""
        return await self._change_user.add_users(module, ids, users)

    async def change_user_remove(self, module: str, ids: List[Any], users: Any) -> Any:
        """Remove users from records."""
        return await self._change_user.remove_users(module, ids, users)

    async def change_user_define(self, module: str, ids: List[Any], users: Any) -> Any:
        """Define users on records."""
        return await self._change_user.define_users(module, ids, users)

    async def change_user_replace(
        self,
        module: str,
        ids: List[Any],
        *,
        from_user: Any = None,
        to_user: Any = None,
    ) -> Any:
        """Replace user on records."""
        return await self._change_user.replace_users(
            module, ids, from_user=from_user, to_user=to_user
        )

    async def change_user_count_inactive(self, module: str, ids: List[Any]) -> Any:
        """Count inactive users on records."""
        return await self._change_user.count_inactive(module, ids)

    async def change_user_remove_inactive(self, module: str, ids: List[Any]) -> Any:
        """Remove inactive users from records."""
        return await self._change_user.remove_inactive(module, ids)

    async def change_user_set_queue(
        self, module: str, ids: List[Any], queue: Any
    ) -> Any:
        """Set queue on records."""
        return await self._change_user.set_queue(module, ids, queue)

    @property
    def _queue(self) -> QueueService:
        if not hasattr(self, "_queue_service"):
            self._queue_service = QueueService(self)
        return self._queue_service

    async def get_next_on_queue(
        self,
        queue_id: str,
        *,
        active: Optional[bool] = None,
        queue_status: Optional[List[QueueStatus]] = None,
        exclude: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Next broker of a queue (GET /rest/data/Queue/queue/next/{queue_id}).

        Simultaneous calls get distinct turns. The filters skip whoever does not match
        without costing them their turn: ``active`` is the QueueUser's own flag,
        ``queue_status`` a list of ``Available``/``Busy``/``Paused`` and ``exclude`` up to
        200 User ids. The broker's User id is ``result["user"]["user"]["_id"]``.

        Raises KonectyAPIError with the server's ``errors``; when nobody matches,
        ``error.args[0][0]["code"]`` is ``QUEUE_NO_ELIGIBLE_USER``.
        """
        return await self._queue.get_next_on_queue(
            queue_id, active=active, queue_status=queue_status, exclude=exclude
        )

    @property
    def _auth(self) -> AuthService:
        if not hasattr(self, "_auth_service"):
            self._auth_service = AuthService(self)
        return self._auth_service

    def google_login_url(
        self,
        client_id: str,
        redirect_uri: Optional[str] = None,
        state: Optional[str] = None,
    ) -> str:
        """Build the URL of GET /api/auth/google/start. Pure, performs no request."""
        return self._auth.google_login_url(
            client_id, redirect_uri=redirect_uri, state=state
        )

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
        Exchange the single-use code from the callback for a session
        (POST /api/auth/google/session).

        On success adopts the returned authId in this client. On error raises
        KonectyAPIError with errors[0].message and keeps the client unauthenticated.
        """
        return await self._auth.exchange_google_code(
            code,
            geolocation=geolocation,
            resolution=resolution,
            source=source,
            fingerprint=fingerprint,
        )

    async def impersonate(
        self, user_id: Optional[str] = None, code: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Issue a support session (1 h) for another user (POST /api/auth/impersonate).

        Exactly one of ``user_id`` or ``code``. Requires an admin first-party session.
        Returns ``{"authId", "expiresAt", "user"}``; the returned authId is not adopted by
        this client. Raises KonectyImpersonateError with a machine-readable ``code``.
        """
        return await self._auth.impersonate(user_id=user_id, code=code)

    async def get_login_options(self) -> Dict[str, Any]:
        """Get login method flags for the namespace (GET /api/auth/login-options)."""
        return await self._auth.get_login_options()

    async def info(self) -> Dict[str, Any]:
        """
        Get the session user (GET /rest/auth/info), including ``user["redirectURL"]``.

        Returns ``{"logged": False}`` without a token or when the server refuses the session, and adds
        ``errors`` when the session state is unknown (server failure, gateway): it may still be alive.
        """
        return await self._auth.info()

    @property
    def _pat(self) -> PatService:
        if not hasattr(self, "_pat_service"):
            self._pat_service = PatService(self)
        return self._pat_service

    async def create_pat(
        self, name: str, *, expires_at: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Create a Personal Access Token for the caller (POST /rest/auth/pat).

        Requires a session/OAuth authentication (a PAT cannot mint another PAT). The
        plaintext token is only ever returned here — save it now, it is not recoverable
        afterwards. `expires_at` is an ISO date string; omit for a PAT that never expires.
        """
        return await self._pat.create_pat(name, expires_at=expires_at)

    async def list_pats(self) -> Dict[str, Any]:
        """List the caller's own Personal Access Tokens (GET /rest/auth/pat)."""
        return await self._pat.list_pats()

    async def revoke_pat(self, pat_id: str) -> Dict[str, Any]:
        """Revoke one of the caller's own Personal Access Tokens (DELETE /rest/auth/pat/{pat_id})."""
        return await self._pat.revoke_pat(pat_id)

    @property
    def _credentials(self) -> CredentialsService:
        if not hasattr(self, "_credentials_service"):
            self._credentials_service = CredentialsService(self)
        return self._credentials_service

    async def set_credential(
        self, document: str, record_id: str, field: str, credential: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Store the connector credential of a record field
        (PUT /rest/data/{document}/{record_id}/credential/{field}).

        ``credential`` is ``{"kind": "apiKey", "apiKey": ...}`` or ``{"kind": "oauth2",
        "accessToken", "refreshToken"?, "expiresIn"?, "expiresAt"?, "tokenUrl"?, "clientId"?,
        "clientSecret"?}``. Returns the presence ``{isSet, kind, updatedAt}`` in ``data``; the
        secret never comes back. Raises KonectyCredentialError with a ``code``.
        """
        return await self._credentials.set_credential(document, record_id, field, credential)

    async def remove_credential(self, document: str, record_id: str, field: str) -> Dict[str, Any]:
        """Remove the connector credential (DELETE .../credential/{field}). Raises KonectyCredentialError."""
        return await self._credentials.remove_credential(document, record_id, field)

    async def request_with_credential(
        self, document: str, record_id: str, field: str, request: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Have Konecty call the provider with the record's credential
        (POST .../credential/{field}/request). ``request`` is ``{"method"?, "url", "headers"?,
        "body"?}``; ``data`` is ``{status, headers, body}`` with any secret value replaced by
        ``[redacted]``. Raises KonectyCredentialError.
        """
        return await self._credentials.request_with_credential(document, record_id, field, request)

    async def rekey_credentials(self) -> Dict[str, Any]:
        """Re-encrypt every credential with the current server key (POST /rest/credentials/rekey). Admin only."""
        return await self._credentials.rekey_credentials()

    @property
    def _mcp_status(self) -> McpStatusService:
        if not hasattr(self, "_mcp_status_service"):
            self._mcp_status_service = McpStatusService(self)
        return self._mcp_status_service

    async def get_mcp_status(self) -> Dict[str, Any]:
        """
        The caller's MCP access level and OAuth-connected agents (GET /rest/auth/mcp/status).

        Requires a first-party session; a PAT or OAuth token raises KonectyAPIError whose
        errors carry the code ``mcp-status-requires-session``.
        """
        return await self._mcp_status.get_mcp_status()

    async def revoke_mcp_connection(self, connection_id: str) -> Dict[str, Any]:
        """Disconnect one of the caller's agents (DELETE /rest/auth/mcp/connections/{id})."""
        return await self._mcp_status.revoke_mcp_connection(connection_id)

    @property
    def _check_access(self) -> CheckAccessService:
        if not hasattr(self, "_check_access_service"):
            self._check_access_service = CheckAccessService(self)
        return self._check_access_service

    async def check_access(
        self,
        user_id: str,
        document: str,
        record_id: str,
        *,
        fields: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Ask whether another person can read and update a record (POST /api/access/check).

        Requires the PAT of a service account created with ``capabilities=["checkAccess"]``.
        To authorize an action, require both ``canRead`` and ``canUpdate`` and send the
        ``fields`` it writes: a profile may update a record it does not read. A refusal or a
        failure raises KonectyAPIError; it never reads as "not allowed".
        """
        return await self._check_access.check_access(
            user_id, document, record_id, fields=fields
        )

    @property
    def _admin(self) -> AdminService:
        if not hasattr(self, "_admin_service"):
            self._admin_service = AdminService(self)
        return self._admin_service

    async def list_all_pats(self) -> Dict[str, Any]:
        """Admin: list every PAT and legacy perpetual token in the namespace (GET /api/admin/pats)."""
        return await self._admin.list_all_pats()

    async def revoke_user_pat(self, user_id: str, pat_id: str) -> Dict[str, Any]:
        """
        Admin: revoke a PAT belonging to any user (DELETE /api/admin/pats/{user_id}/{pat_id}).

        Named `revoke_user_pat` — not `revoke_pat` — because that flat name is already
        taken by the self-service method above, and the two act on different resources
        (`user_id` + `pat_id` here vs. a caller-scoped `pat_id`). Mirrors the TypeScript
        SDK's equivalent method for the same reason.
        """
        return await self._admin.revoke_user_pat(user_id, pat_id)

    async def revoke_legacy_token(self, user_id: str, fingerprint: str) -> Dict[str, Any]:
        """Admin: revoke a legacy perpetual token by fingerprint (DELETE /api/admin/legacy-tokens/{user_id}/{fingerprint})."""
        return await self._admin.revoke_legacy_token(user_id, fingerprint)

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
        Admin: create a Service Account with a sovereign access map (POST /api/admin/service-accounts).

        `access_map` maps document name -> 'read' | 'readWrite' | {"profile": name}. `group={"_id": ...}`
        puts the account in an active Group, only on creation. `capabilities=["metaApply"]` lets
        the account call `apply_meta_bulk` without data access; `["checkAccess"]`, `check_access`.
        """
        return await self._admin.create_service_account(
            name, username, access_map, capabilities=capabilities, group=group
        )

    async def apply_meta_bulk(
        self,
        items: List[Dict[str, Any]],
        *,
        delete_removed: Optional[bool] = None,
        dry_run: Optional[bool] = None,
        hook_mode: Optional[Literal["preserve", "replace"]] = None,
        namespace_patch: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Admin ou SA com `metaApply`: aplica um lote de metadados numa transação (POST /api/document).

        `dry_run=True` devolve `plan` sem gravar. Erros sobem como `KonectyMetaBulkError` com
        `status` e `errors`. Ver `AdminService.apply_meta_bulk`.
        """
        return await self._admin.apply_meta_bulk(
            items,
            delete_removed=delete_removed,
            dry_run=dry_run,
            hook_mode=hook_mode,
            namespace_patch=namespace_patch,
        )

    async def list_meta_documents(self) -> Dict[str, Any]:
        """Admin: os documentos de metadado do namespace (GET /api/admin/meta)."""
        return await self._admin.list_meta_documents()

    async def read_meta(self, document: str) -> Dict[str, Any]:
        """Admin: o metadado de um documento (GET /api/admin/meta/{document})."""
        return await self._admin.read_meta(document)

    async def upsert_meta(
        self,
        document: str,
        type: str,
        body: Dict[str, Any],
        *,
        expected_version: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Admin: grava o metadado singleton de um tipo (PUT /api/admin/meta/{document}/{type}).

        Campo de hook que o `body` omite é preservado do metadado já gravado e volta nomeado em
        `data["preservedHooks"]`; para remover um hook, envie `None` naquele campo.

        Com `expected_version` (a `version` de `read_meta`), nada é gravado se o metadado mudou
        depois dela: `KonectyConflictError`. Sem ela, a última gravação vence.
        """
        return await self._admin.upsert_meta(
            document, type, body, expected_version=expected_version
        )

    async def delete_meta(self, document: str, type: str) -> Dict[str, Any]:
        """Admin: remove e versiona a remoção (DELETE /api/admin/meta/{document}/{type})."""
        return await self._admin.delete_meta(document, type)

    async def list_meta_history(
        self,
        meta_id: str,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Admin: versões de um metadado, mais recentes primeiro (GET /api/admin/meta/{metaId}/history)."""
        return await self._admin.list_meta_history(meta_id, limit, offset)

    async def rollback_meta(self, meta_id: str, version: int) -> Dict[str, Any]:
        """Admin: restaura o conteúdo de uma versão anterior (POST /api/admin/meta/{metaId}/rollback)."""
        return await self._admin.rollback_meta(meta_id, version)

    async def list_service_accounts(self) -> Dict[str, Any]:
        """Admin: list every Service Account and its PATs (GET /api/admin/service-accounts)."""
        return await self._admin.list_service_accounts()

    async def update_service_account_access(
        self, service_account_id: str, access_map: Dict[str, AccessGrant]
    ) -> Dict[str, Any]:
        """Admin: replace a Service Account's access map (PUT /api/admin/service-accounts/{id}/access)."""
        return await self._admin.update_service_account_access(
            service_account_id, access_map
        )

    async def create_service_account_pat(
        self,
        service_account_id: str,
        name: str,
        *,
        expires_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Admin: mint a PAT on behalf of a Service Account (POST /api/admin/service-accounts/{id}/pats)."""
        return await self._admin.create_service_account_pat(
            service_account_id, name, expires_at=expires_at
        )

    async def get_mcp_access(self) -> Dict[str, Any]:
        """Admin: read the roles allowed to reach the MCP, split into read and write (GET /api/admin/mcp-access)."""
        return await self._admin.get_mcp_access()

    async def update_mcp_access(
        self, read_role_ids: List[str], write_role_ids: List[str]
    ) -> Dict[str, Any]:
        """
        Admin: replace both MCP role lists (PUT /api/admin/mcp-access).

        A role in `write_role_ids` also gets read access. Mirrors the TypeScript SDK's
        `updateMcpAccess`.
        """
        return await self._admin.update_mcp_access(read_role_ids, write_role_ids)

    @property
    def _query(self) -> QueryService:
        if not hasattr(self, "_query_service"):
            self._query_service = QueryService(self)
        return self._query_service

    async def execute_query_json(
        self,
        body: Any,
        *,
        include_total: bool = True,
        include_meta: bool = False,
    ) -> QueryResult:
        """Execute cross-module query (POST /rest/query/json). Returns QueryResult with .stream, .total, .meta."""
        return await self._query.execute_query_json(
            body, include_total=include_total, include_meta=include_meta
        )

    async def execute_query_sql(
        self,
        sql: str,
        *,
        include_total: bool = True,
        include_meta: bool = False,
    ) -> QueryResult:
        """Execute SQL query (POST /rest/query/sql). Returns QueryResult. SQL parse errors return 400."""
        return await self._query.execute_query_sql(
            sql, include_total=include_total, include_meta=include_meta
        )

    async def list_saved_queries(self) -> Any:
        """List saved queries."""
        return await self._query.list_saved_queries()

    async def get_saved_query(self, query_id: str) -> Any:
        """Get a saved query by id."""
        return await self._query.get_saved_query(query_id)

    async def create_saved_query(
        self,
        name: str,
        query: Dict[str, Any],
        description: Optional[str] = None,
    ) -> Any:
        """Create a saved query."""
        return await self._query.create_saved_query(
            name, query, description=description
        )

    async def update_saved_query(
        self,
        query_id: str,
        *,
        name: Optional[str] = None,
        description: Optional[str] = None,
        query: Optional[Dict[str, Any]] = None,
    ) -> Any:
        """Update a saved query."""
        return await self._query.update_saved_query(
            query_id, name=name, description=description, query=query
        )

    async def delete_saved_query(self, query_id: str) -> Any:
        """Delete a saved query."""
        return await self._query.delete_saved_query(query_id)

    async def share_saved_query(
        self,
        query_id: str,
        shared_with: List[Dict[str, Any]],
        is_public: Optional[bool] = None,
    ) -> Any:
        """Share a saved query."""
        return await self._query.share_saved_query(
            query_id, shared_with, is_public=is_public
        )

    async def find(
        self, module: str, options: KonectyFindParams, get_total: bool = True
    ) -> List[KonectyDict]:
        """Busca registros em GET /rest/data/{module}/find.

        `get_total=False` pede ao servidor para não contar o total (a resposta vem
        sem `total`), o que acelera listagens grandes quando o total não é
        necessário. Com o padrão (`True`) nada é enviado e a URL é a mesma de antes.
        """
        params = _find_query_params(options, get_total)

        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{self.base_url}/rest/data/{module}/find",
                params=params,
                headers={"Authorization": self.headers["Authorization"]},
            ) as response,
        ):
            # O corpo é lido ANTES do raise_for_status: a recusa de sort acima do
            # teto chega como HTTP 400 com `errors[0].code`, e levantar pelo status
            # primeiro descartava mensagem e código, deixando só "400 Bad Request".
            result = await _read_json_body(response)
            if result is None:
                response.raise_for_status()
                raise KonectyAPIError(f"{response.status} {response.reason}")
            if not result.get("success", False):
                errors = result.get("errors", [])
                logger.error(errors)
                raise_for_konecty_errors(errors)
            response.raise_for_status()
            data = result.get("data", [])
            return cast(List[KonectyDict], data)
    
    async def lookup(self, module: str, lookup_field: str, options: KonectyFindParams, search: str = "") -> List[KonectyDict]:
        params: Dict[str, str] = {}
        for key, value in options.model_dump(exclude_none=True).items():
            params[key] = (
                json.dumps(value, default=json_serial)
                if key != "fields"
                else ",".join(value)
            )
        if search:
            params["search"] = search

        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{self.base_url}/rest/data/{module}/lookup/{lookup_field}",
                params=params,
                headers={"Authorization": self.headers["Authorization"]},
            ) as response,
        ):
            # Mesma ordem do `find`: corpo primeiro, status depois. Ver `find`.
            result = await _read_json_body(response)
            if result is None:
                response.raise_for_status()
                raise KonectyAPIError(f"{response.status} {response.reason}")
            if not result.get("success", False):
                errors = result.get("errors", [])
                logger.error(errors)
                raise_for_konecty_errors(errors)
            response.raise_for_status()
            data = result.get("data", [])
            return cast(List[KonectyDict], data)

    def find_sync(
        self, module: str, options: KonectyFindParams, get_total: bool = True
    ) -> List[KonectyDict]:
        """Versão síncrona de find (mesma semântica de `get_total`)."""
        params = _find_query_params(options, get_total)

        import requests

        response = requests.get(
            f"{self.base_url}/rest/data/{module}/find",
            params=params,
            headers={"Authorization": self.headers["Authorization"]},
        )
        # Mesma ordem do `find` assíncrono: corpo primeiro, status depois.
        try:
            result = response.json()
        except ValueError:
            result = None
        if result is None:
            response.raise_for_status()
            raise KonectyAPIError(f"{response.status_code} {response.reason}")
        if not result.get("success", False):
            errors = result.get("errors", [])
            logger.error(errors)
            raise_for_konecty_errors(errors)
        response.raise_for_status()
        data = result.get("data", [])
        return cast(List[KonectyDict], data)

    def find_one_sync(
        self, module: str, filter_params: KonectyFilter
    ) -> Optional[KonectyDict]:
        """Versão síncrona de find_one."""
        find_params = KonectyFindParams(filter=filter_params, limit=1)
        result = self.find_sync(module, find_params)
        if not result:
            return None
        return cast(KonectyDict, result[0]) if isinstance(result[0], dict) else None

    async def find_by_id(self, module: str, id: str) -> Optional[KonectyDict]:
        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{self.base_url}/rest/data/{module}/{id}",
                headers={"Authorization": self.headers["Authorization"]},
            ) as response,
        ):
            # Mesma ordem do `find`: corpo primeiro, status depois. Ver `find`.
            result = await _read_json_body(response)
            if result is None:
                response.raise_for_status()
                raise KonectyAPIError(f"{response.status} {response.reason}")
            if not result.get("success", False):
                errors = result.get("errors", [])
                logger.error(errors)
                raise_for_konecty_errors(errors)
            response.raise_for_status()
            data = result.get("data", [None])
            return get_first_dict(data)

    async def get_history(self, module: str, id: str) -> List[KonectyDict]:
        """Histórico de alterações de um registro: GET /rest/data/{module}/{id}/history.

        Espelha `getHistory` do SDK TypeScript. O servidor nega o histórico com
        `{success: false, errors}` (FORBIDDEN sem permissão de leitura; NOT_FOUND com o
        registro fora do `readFilter` do perfil), em geral com HTTP 200: isso vira
        `KonectyAPIError` com os mesmos `errors`, nunca uma lista vazia.
        """
        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{self.base_url}/rest/data/{module}/{id}/history",
                headers={"Authorization": self.headers["Authorization"]},
            ) as response,
        ):
            # Mesma ordem do `find`: corpo primeiro, status depois. Ver `find`.
            result = await _read_json_body(response)
            if result is None:
                response.raise_for_status()
                raise KonectyAPIError(f"{response.status} {response.reason}")
            if not result.get("success", False):
                errors = result.get("errors", [])
                logger.error(errors)
                raise_for_konecty_errors(errors)
            response.raise_for_status()
            data = result.get("data") or []
            return cast(List[KonectyDict], data)

    async def undo_dream_item(self, activity_id: str, item_id: str) -> KonectyDict:
        """Desfaz um item do relatório do dream: POST /rest/dream-report/{activity_id}/items/{item_id}/undo.

        Espelha `undoDreamItem` do SDK TypeScript. Só o dono do relatório desfaz. Devolve o
        item desfeito (com `undoneAt` e `undoneBy`). O servidor recusa com `{success: false,
        errors}` e o `code` (NOT_FOUND, FORBIDDEN, VALIDATION_ERROR), em geral com HTTP 200:
        isso vira `KonectyAPIError` com os mesmos `errors`. Os ids vão codificados como o
        `encodeURIComponent` do TS.
        """
        path = "/rest/dream-report/{}/items/{}/undo".format(
            quote(activity_id, safe=_ENCODE_URI_COMPONENT_SAFE),
            quote(item_id, safe=_ENCODE_URI_COMPONENT_SAFE),
        )
        async with (
            aiohttp.ClientSession() as session,
            session.post(
                f"{self.base_url}{path}",
                headers={"Authorization": self.headers["Authorization"]},
            ) as response,
        ):
            # Mesma ordem do `find`: corpo primeiro, status depois. Ver `find`.
            result = await _read_json_body(response)
            if result is None:
                response.raise_for_status()
                raise KonectyAPIError(f"{response.status} {response.reason}")
            if not result.get("success", False):
                errors = result.get("errors", [])
                logger.error(errors)
                raise_for_konecty_errors(errors)
            response.raise_for_status()
            data = result.get("data") or {}
            return cast(KonectyDict, data.get("item"))

    async def find_one(
        self, module: str, filter_params: KonectyFilter
    ) -> Optional[KonectyDict]:
        find_params = KonectyFindParams(filter=filter_params, limit=1)
        result = await self.find(module, find_params)
        if not result:
            return None
        return cast(KonectyDict, result[0]) if isinstance(result[0], dict) else None

    async def create(self, module: str, data: KonectyDict) -> Optional[KonectyDict]:
        endpoint = f"/rest/data/{module}"
        cleaned_data = {
            k: v for k, v in data.items() if k not in KONECTY_CREATE_IGNORE_FIELDS
        }
        async with (
            aiohttp.ClientSession(base_url=self.base_url) as session,
            session.post(
                endpoint,
                headers=self.headers,
                json=json.loads(json.dumps(cleaned_data, default=json_serial)),
            ) as response,
        ):
            result = await response.json()
            raise_if_audit_not_recorded(result)
            if not result.get("success", False):
                errors = result.get("errors", [])
                raise KonectyAPIError(errors)
            result_data: list[KonectyDict] = result.get("data", [])
            if not result_data:
                return None
            return result_data[0]

    async def update_one(
        self,
        module: str,
        id: str,
        updatedAt: datetime,
        data: KonectyDict,
        *,
        check_updated_at: bool = False,
    ) -> Optional[KonectyDict]:
        """Altera um registro. ``check_updated_at``: ver ``update``."""
        endpoint = f"/rest/data/{module}"
        cleaned_data = {
            k: v for k, v in data.items() if k not in KONECTY_UPDATE_IGNORE_FIELDS
        }
        payload = {
            "ids": [
                {
                    "_id": id,
                    "_updatedAt": KonectyDateTime.from_datetime(updatedAt).to_json(),
                }
            ],
            "data": json.loads(json.dumps(cleaned_data, default=json_serial)),
            **({"checkUpdatedAt": True} if check_updated_at else {}),
        }
        async with (
            aiohttp.ClientSession(base_url=self.base_url) as session,
            session.put(
                endpoint,
                headers=self.headers,
                json=json.loads(json.dumps(payload, default=json_serial)),
            ) as response,
        ):
            result = await response.json()
            raise_if_audit_not_recorded(result)
            if not result.get("success", False):
                raise_for_update_errors(result.get("errors", []))
            return result.get("data", [None])[0]

    async def update(
        self,
        module: str,
        ids: list[KonectyUpdateId],
        data: KonectyDict,
        *,
        check_updated_at: bool = False,
    ) -> list[KonectyDict]:
        """
        Altera os registros. Por padrão a última gravação vence, mesmo com ``_updatedAt`` antigo.

        Com ``check_updated_at=True``, se algum registro mudou depois do ``_updatedAt`` enviado,
        nada é gravado e levanta ``KonectyConflictError``, com os ``record_ids``. A data precisa
        de fuso. Servidor sem ``data.update.checkUpdatedAt`` em ``GET /rest/features`` ignora a opção.
        """
        endpoint = f"/rest/data/{module}"
        cleaned_data = {
            k: v for k, v in data.items() if k not in KONECTY_UPDATE_IGNORE_FIELDS
        }
        payload = {
            "ids": [id.to_dict() for id in ids],
            "data": json.loads(json.dumps(cleaned_data, default=json_serial)),
            **({"checkUpdatedAt": True} if check_updated_at else {}),
        }
        async with (
            aiohttp.ClientSession(base_url=self.base_url) as session,
            session.put(endpoint, headers=self.headers, json=payload) as response,
        ):
            result = await response.json()
            raise_if_audit_not_recorded(result)
            if not result.get("success", False):
                raise_for_update_errors(result.get("errors", []))
            return result.get("data", [])

    async def delete_one(
        self, module: str, id: str, updatedAt: datetime
    ) -> Optional[KonectyDict]:
        endpoint = f"/rest/data/{module}"
        payload = {
            "ids": [
                {
                    "_id": id,
                    "_updatedAt": KonectyDateTime.from_datetime(updatedAt).to_json(),
                }
            ],
        }
        async with (
            aiohttp.ClientSession(base_url=self.base_url) as session,
            session.delete(endpoint, headers=self.headers, json=payload) as response,
        ):
            result = await response.json()
            raise_if_audit_not_recorded(result)
            return result.get("data", [None])[0]

    async def get_document(self, document_id: str) -> Optional[KonectyDict]:
        """Obtém o documento do Konecty."""
        endpoint = f"/rest/menu/documents/{document_id}"
        async with (
            aiohttp.ClientSession(base_url=self.base_url) as session,
            session.get(endpoint, headers=self.headers) as response,
        ):
            result = await response.json()
            if result is None:
                logger.error(f"Documento {document_id} não encontrado")
                return None
            if isinstance(result, dict):
                return cast(KonectyDict, result)
            logger.error(f"Documento {document_id} retornou formato inválido")
            return None

    async def get_schema(self, document_id: str) -> Optional[KonectyDict]:
        """Obtém o schema do documento e gera um modelo Pydantic."""
        try:
            document = await self.get_document(document_id)
            if document is None:
                return None
            return document
        except Exception as e:
            logger.error(f"Erro ao obter schema do documento {document_id}: {e}")
            return None

    async def get_setting(self, key: str) -> Optional[str]:
        """Obtém uma configuração do Konecty."""
        setting = await self.find_one(
            "Setting", KonectyFilter.create().add_condition("name", "equals", key)
        )
        if setting is None:
            return None
        return cast(str, setting.get("value"))

    def get_setting_sync(self, key: str) -> Optional[str]:
        """Versão síncrona de get_setting."""
        setting = self.find_one_sync(
            "Setting", KonectyFilter.create().add_condition("name", "equals", key)
        )
        if setting is None:
            return None
        return cast(str, setting.get("value"))

    async def get_settings(
        self, keys: List[str], *, module: str | None = None
    ) -> Dict[str, str]:
        """Obtém múltiplas configurações do Konecty.

        Args:
            keys: Lista de chaves das configurações a serem obtidas

        Returns:
            Dicionário com as chaves e seus respectivos valores. Chaves não encontradas terão valor None.
        """
        if not keys:
            return {}

        filter_params = KonectyFilter.create().add_condition("name", "in", keys)
        if module:
            filter_params.add_condition("module", "equals", module)
        find_params = KonectyFindParams(filter=filter_params)

        settings = await self.find("Setting", find_params)

        result = {}

        for setting in settings:
            key = setting.get("name")
            value = setting.get("value")
            result[key] = cast(str, value)

        return result

    def get_settings_sync(
        self, keys: List[str], *, module: str | None = None
    ) -> Dict[str, str]:
        """Versão síncrona de get_settings.

        Args:
            keys: Lista de chaves das configurações a serem obtidas

        Returns:
            Dicionário com as chaves e seus respectivos valores. Chaves não encontradas terão valor None.
        """
        if not keys:
            return {}

        filter_params = KonectyFilter.create().add_condition("name", "in", keys)
        if module:
            filter_params.add_condition("module", "equals", module)
        find_params = KonectyFindParams(filter=filter_params)

        settings = self.find_sync("Setting", find_params)

        result = {}

        for setting in settings:
            key = setting.get("name")
            value = setting.get("value")
            result[key] = cast(str, value)

        return result

    async def count_documents(self, module: str, filter_params: KonectyFilter) -> int:
        params: Dict[str, str] = {}
        options = KonectyFindParams(
            filter=filter_params,
            fields=["_id"],
            limit=1,
        )

        for key, value in options.model_dump(exclude_none=True).items():
            params[key] = (
                json.dumps(value, default=json_serial)
                if key != "fields"
                else ",".join(value)
            )

        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{self.base_url}/rest/data/{module}/find",
                params=params,
                headers={"Authorization": self.headers["Authorization"]},
            ) as response,
        ):
            # Mesma ordem do `find`: corpo primeiro, status depois. Ver `find`.
            result = await _read_json_body(response)
            if result is None:
                response.raise_for_status()
                raise KonectyAPIError(f"{response.status} {response.reason}")
            if not result.get("success", False):
                errors = result.get("errors", [])
                logger.error(errors)
                raise_for_konecty_errors(errors)
            response.raise_for_status()
            count = result.get("total", 0)
            return count

    async def upload_file(
        self,
        module: str,
        record_code: str,
        field_name: str,
        file: Union[bytes, str, AsyncGenerator[bytes, None]],
        file_name: Optional[str] = None,
        file_type: Optional[str] = None,
    ) -> str:
        """
        Upload a file to a specific record field in Konecty.

        Parameters
        ----------
        module : str
            The module name where the record is located (e.g., 'Contact', 'User').
        record_code : str
            The unique identifier code of the record.
        field_name : str
            The name of the field where the file will be uploaded.
        file : Union[bytes, str]
            The file to upload. Can be:
                - bytes: Raw file content (file_name is required)
                - str: URL to the file (file_name is optional; if not provided, will use the last segment of the URL)
        file_name : Optional[str], default=None
            The name to use for the file when uploaded. Required when 'file' is bytes, optional otherwise.

        Returns
        -------
        str
            The file key (ID) assigned by Konecty, which can be used for referencing the file in future operations.

        Raises
        ------
        ValueError
            If file_name is not provided when file is bytes, or if the file is empty or invalid.
        TypeError
            If the file argument is not bytes or a URL string.
        KonectyError
            If the API returns an error response.
        HTTPError
            If there is an HTTP connection error.

        Limitations
        -----------
        - Maximum file size: 20 MB (enforced by server configuration; see nginx.conf).
        - Only one file per call is supported.
        - Progress tracking is not available in this version.

        Examples
        --------
        Upload a file using a file path as string:
            >>> file_id = await client.upload_file(
            ...     module='Contact',
            ...     record_code='ABC123',
            ...     field_name='attachments',
            ...     file='/path/to/document.pdf'
            ... )

        Upload a file using a Path object:
            >>> from pathlib import Path
            >>> file_path = Path('/path/to/image.jpg')
            >>> file_id = await client.upload_file(
            ...     module='Contact',
            ...     record_code='ABC123',
            ...     field_name='photo',
            ...     file=file_path
            ... )

        Upload file content from bytes with a custom filename:
            >>> with open('document.pdf', 'rb') as f:
            ...     file_content = f.read()
            >>> file_id = await client.upload_file(
            ...     module='Document',
            ...     record_code='XYZ789',
            ...     field_name='file',
            ...     file=file_content,
            ...     file_name='important_document.pdf'
            ... )

        Handling errors:
            >>> try:
            ...     file_id = await client.upload_file(
            ...         module='Contact',
            ...         record_code='INVALID',
            ...         field_name='attachments',
            ...         file='/invalid/path/to/file.pdf'
            ...     )
            ... except FileNotFoundError as e:
            ...     print(f"File not found: {e}")
            ... except ValueError as e:
            ...     print(f"Validation error: {e}")
            ... except KonectyError as e:
            ...     print(f"API error: {e}")

        """
        result = await self.file_manager.upload_file(
            module=module,
            record_code=record_code,
            field_name=field_name,
            file=file,
            file_name=file_name,
            file_type=file_type,
        )

        if not result.get("success", False):
            self.file_manager.handle_error_response(result)
        return result.get("key", "")
