"""Exceptions for the Konecty SDK."""

from typing import Any, Dict, List, Optional


class KonectyError(Exception):
    """Base exception for Konecty errors."""

    pass


class KonectyAPIError(KonectyError):
    """Raised when the API returns success=false or a non-2xx status."""

    #: Status HTTP da resposta de erro, quando a exceção vem de ``lib/http.py``.
    status: Optional[int] = None

    #: Mensagem do servidor, quando ``args[0]`` é a lista de ``errors`` (ver ``error_with_errors_list``).
    _text: Optional[str] = None

    def __str__(self) -> str:
        return self._text if self._text is not None else super().__str__()


class KonectyGoogleSessionError(KonectyAPIError):
    """
    Raised by exchange_google_code. Carries the machine-readable ``code`` from
    ``errors[0].code`` so callers can branch or translate without parsing the
    message; ``failed`` covers unreadable or unrecognised bodies.

    Subclasses KonectyAPIError so existing ``except KonectyAPIError`` keeps working.

    Mirrors KonectyGoogleSessionError in the TypeScript SDK — keep both in sync.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class KonectyImpersonateError(KonectyAPIError):
    """
    Raised by impersonate. Carries the machine-readable ``code`` from ``errors[0].code``
    (``IMPERSONATE_FORBIDDEN``, ``IMPERSONATE_INVALID_TARGET``,
    ``IMPERSONATE_TARGET_NOT_FOUND``, ``IMPERSONATE_TARGET_NOT_ALLOWED``,
    ``IMPERSONATED_SESSION_FORBIDDEN``, ``admin-credential-routes-require-session``);
    ``failed`` covers transport errors, unreadable bodies and answers without a recognised
    code, e.g. a plain 401. ``IMPERSONATE_INVALID_TARGET`` is also raised locally, with no
    request, when the target does not have exactly one of ``user_id`` or ``code``.

    Subclasses KonectyAPIError so existing ``except KonectyAPIError`` keeps working.

    Mirrors KonectyImpersonateError in the TypeScript SDK — keep both in sync.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class KonectyMetaBulkError(KonectyAPIError):
    """
    Raised by ``apply_meta_bulk`` when ``POST /api/document`` answers 4xx/5xx.

    Carries the HTTP ``status`` and ``errors`` as a list of ``{message, code?, ...}``. The route
    answers in four shapes and every one of them becomes this list:

    - ``{"errors": [...]}`` (item fails the schema, or the lot is refused): kept as is.
    - Fastify's ``{"statusCode", "code", "error", "message"}`` (413 above 16 MiB): ``[{message, code}]``.
    - ``{"error": "..."}`` (option with a wrong type, empty ``items``): ``[{message}]``.
    - plain text (``Unauthorized``, ``Forbidden``, ``Internal server error``): ``[{message: text}]``.

    An empty body becomes ``[{message: "<status>"}]``. A request that gets no answer at all (connection
    refused, DNS, timeout) raises this error with ``status`` 0, like the TypeScript SDK's ``status: 0``,
    so a retry can catch one exception. Subclasses KonectyAPIError so existing
    ``except KonectyAPIError`` keeps working.

    Mirrors ``applyMetaBulk``'s ``{success: false, status, errors}`` in the TypeScript SDK
    (``src/sdk/domains/adminMetaBulk.ts``) — keep both in sync.
    """

    def __init__(self, status: int, errors: List[Dict[str, Any]]) -> None:
        super().__init__(
            "; ".join(str(error.get("message", "")) if isinstance(error, dict) else str(error) for error in errors)
        )
        self.status = status
        self.errors = errors


#: Código devolvido pelo Konecty quando a requisição pede ordenação arbitrária
#: acima do teto de página. Espelha ``SORT_ABOVE_MAX_PAGE_SIZE`` no SDK
#: TypeScript — manter os dois em sincronia.
SORT_ABOVE_MAX_PAGE_SIZE = "SORT_ABOVE_MAX_PAGE_SIZE"

#: Teto do servidor. Informativo: quem decide é a API, este valor só evita adivinhação.
MAX_SORTED_PAGE_SIZE = 1000


class KonectySortLimitError(KonectyAPIError):
    """
    Raised when the request asks for arbitrary ordering above the page cap.

    Acima de ``MAX_SORTED_PAGE_SIZE`` registros — e no caso sem limite
    (``limit=-1``) — o ``$sort`` teria de terminar antes de o primeiro documento
    sair do cursor, então a API recusa com HTTP 400 em vez de trocar a ordenação
    em silêncio, como fazia antes.

    Carrega o ``code`` legível por máquina para o chamador ramificar sem
    inspecionar a mensagem, como ``KonectyGoogleSessionError``. Subclasse de
    ``KonectyAPIError``, então ``except KonectyAPIError`` existente continua
    pegando.

    A saída é ordenar por ``_id`` (ascendente ou descendente) e paginar por faixa
    de ``_id``, ou pedir no máximo ``MAX_SORTED_PAGE_SIZE`` registros.

    Espelha ``KonectySortLimitError`` no SDK TypeScript — manter os dois em sincronia.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.code = SORT_ABOVE_MAX_PAGE_SIZE


#: Códigos do operador de filtro ``within_radius``. Espelham as constantes de
#: mesmo nome no SDK TypeScript (``src/sdk/filters/withinRadius.ts``) e no
#: servidor (``src/imports/data/filters/withinRadius.ts`` no repo Konecty).
#:
#: Recusa de forma ou de faixa do valor: ``lat``/``lng`` (ou ``record``) ou
#: ``radius`` ausente, as duas formas juntas, chave desconhecida, coordenada fora
#: da faixa, string numérica no lugar de número, raio não positivo ou acima do
#: teto do servidor.
#: Nome do operador, usado nas mensagens default. Espelha `WITHIN_RADIUS` no SDK TS.
WITHIN_RADIUS_OPERATOR = "within_radius"

WITHIN_RADIUS_INVALID_VALUE = "WITHIN_RADIUS_INVALID_VALUE"

#: O centro por referência a registro não pôde ser resolvido. Um código só para
#: os três casos (registro inexistente, ilegível, ou sem geolocalização) é
#: decisão do servidor: distinguí-los na resposta transformaria o filtro num
#: oráculo de localização para quem não pode ler o registro.
WITHIN_RADIUS_CENTER_UNRESOLVED = "WITHIN_RADIUS_CENTER_UNRESOLVED"

#: A cadeia de centros por referência passou do teto de profundidade do servidor.
#: Acontece quando um centro aponta para um registro cujo filtro de leitura tem, ele
#: próprio, um `within_radius` com centro por referência — a resolução é recursiva e o
#: servidor corta. Não é erro do valor enviado: é configuração de metadado do documento
#: alvo. Espelha `WITHIN_RADIUS_CENTER_DEPTH_EXCEEDED` no SDK TS.
WITHIN_RADIUS_CENTER_DEPTH_EXCEEDED = "WITHIN_RADIUS_CENTER_DEPTH_EXCEEDED"

#: A requisição pediu mais centros por referência do que o servidor resolve de uma vez.
#: O SDK **não** duplica o teto: quem decide é o servidor, e um número copiado aqui
#: passaria a mentir assim que o backend mudasse. Espelha `WITHIN_RADIUS_TOO_MANY_CENTERS`
#: no SDK TS.
WITHIN_RADIUS_TOO_MANY_CENTERS = "WITHIN_RADIUS_TOO_MANY_CENTERS"

#: Recusa de ordenação por ``_distance``: o filtro não tem exatamente um
#: ``within_radius`` no caminho AND, ou o usuário não pode ler (ou só lê sob
#: condição) o campo ``address`` do centro. O servidor responde HTTP 400; a mensagem
#: diz qual dos dois casos é. Espelha ``DISTANCE_SORT_UNAVAILABLE`` no SDK TS.
DISTANCE_SORT_UNAVAILABLE = "DISTANCE_SORT_UNAVAILABLE"


class KonectyWithinRadiusValueError(KonectyAPIError):
    """
    Raised when the server refuses the shape or range of a ``within_radius`` value.

    Carrega o ``code`` legível por máquina e preserva a mensagem do servidor, que
    nomeia o termo e a chave exata que falhou. Subclasse de ``KonectyAPIError``,
    então ``except KonectyAPIError`` existente continua pegando.

    O SDK **não** duplica a validação de faixa nem o teto de raio: quem decide é
    o servidor, e um teto copiado no cliente passa a mentir assim que o backend
    muda. Mesma postura do ``SORT_ABOVE_MAX_PAGE_SIZE``.

    Espelha ``KonectyWithinRadiusValueError`` no SDK TypeScript — manter os dois
    em sincronia.
    """

    #: Default idêntico ao do SDK TS (`message ?? \`Invalid value for operator ${WITHIN_RADIUS}\``
    #: em `src/sdk/filters/withinRadius.ts`), para que um erro sem `message` produza a MESMA
    #: frase nos dois — antes o Python levantava com a string literal "None".
    def __init__(self, message: Optional[str] = None) -> None:
        super().__init__(
            message or f"Invalid value for operator {WITHIN_RADIUS_OPERATOR}"
        )
        self.code = WITHIN_RADIUS_INVALID_VALUE


class KonectyWithinRadiusCenterError(KonectyAPIError):
    """
    Raised when a ``within_radius`` center given as a record reference could not
    be resolved — the record does not exist, is not readable, or has no geolocation.

    Espelha ``KonectyWithinRadiusCenterError`` no SDK TypeScript — manter os dois
    em sincronia.
    """

    #: Mesmo default do SDK TS — ver `KonectyWithinRadiusValueError` acima.
    def __init__(self, message: Optional[str] = None) -> None:
        super().__init__(
            message
            or f"Could not resolve the center record for operator {WITHIN_RADIUS_OPERATOR}"
        )
        self.code = WITHIN_RADIUS_CENTER_UNRESOLVED


class KonectyWithinRadiusCenterDepthError(KonectyWithinRadiusCenterError):
    """
    Raised when the chain of center-by-reference resolutions exceeds the server depth cap.

    **Herda de ``KonectyWithinRadiusCenterError`` de propósito**, como no SDK TS: é uma
    falha de resolução de centro, e a própria mensagem do servidor começa com "Could not
    resolve the center record". Quem escreveu ``except KonectyWithinRadiusCenterError``
    antes deste código existir continua pegando.

    Espelha ``KonectyWithinRadiusCenterDepthError`` no SDK TypeScript.
    """

    def __init__(self, message: Optional[str] = None) -> None:
        super().__init__(
            message
            or f"Center hydration exceeded the maximum depth for operator {WITHIN_RADIUS_OPERATOR}"
        )
        self.code = WITHIN_RADIUS_CENTER_DEPTH_EXCEEDED


class KonectyWithinRadiusTooManyCentersError(KonectyAPIError):
    """
    Raised when the request asks for more center records than the server resolves at once.

    **NÃO** herda de ``KonectyWithinRadiusCenterError``: nenhum centro específico falhou —
    a requisição inteira foi recusada antes de qualquer leitura. Tratar cota como falha de
    centro levaria o chamador a procurar um registro culpado que não existe.

    Espelha ``KonectyWithinRadiusTooManyCentersError`` no SDK TypeScript.
    """

    def __init__(self, message: Optional[str] = None) -> None:
        super().__init__(
            message
            or f"Too many center records requested for operator {WITHIN_RADIUS_OPERATOR}"
        )
        self.code = WITHIN_RADIUS_TOO_MANY_CENTERS


class KonectyDistanceSortUnavailableError(KonectyAPIError):
    """
    Raised when the server refuses a sort by ``_distance``.

    **NÃO** herda de ``KonectySortLimitError``: não é teto de página, e a saída não é
    ordenar por ``_id`` — é acertar o filtro (um ``within_radius`` só, no caminho AND)
    ou a permissão de leitura do campo ``address``.

    Espelha ``KonectyDistanceSortUnavailableError`` no SDK TypeScript.
    """

    #: Mesmo default do SDK TS (`src/sdk/filters/withinRadius.ts`).
    def __init__(self, message: Optional[str] = None) -> None:
        super().__init__(
            message or "Sorting by _distance is not available for this query"
        )
        self.code = DISTANCE_SORT_UNAVAILABLE


#: A ação de uma conta de serviço não foi feita porque o Konecty não conseguiu gravar a
#: auditoria dela (HTTP 503). Espelha ``AUDIT_NOT_RECORDED`` no SDK TypeScript — manter os
#: dois em sincronia.
AUDIT_NOT_RECORDED = "AUDIT_NOT_RECORDED"


class KonectyAuditNotRecordedError(KonectyAPIError):
    """
    Raised when a service account's action was not performed because its audit record could
    not be saved. Nothing was written or sent: repeat the same request.

    The server announces the rule in ``GET /rest/features`` as ``audit.serviceAccounts.blocking``.
    Mirrors KonectyAuditNotRecordedError in the TypeScript SDK (``src/sdk/errors.ts``).
    """

    def __init__(self, message: Optional[str] = None) -> None:
        super().__init__(
            message
            or "The action was not performed because its audit record could not be saved"
        )
        self.code = AUDIT_NOT_RECORDED


#: O filtro ou a ordenação usa um campo que o perfil não lê. Espelha ``FIELD_NOT_READABLE`` no
#: SDK TypeScript — manter os dois em sincronia.
FIELD_NOT_READABLE = "FIELD_NOT_READABLE"


class KonectyFieldNotReadableError(KonectyAPIError):
    """
    Raised when the filter or the sort uses a field the profile cannot read. No record is
    returned. The message names the fields: remove them from the request.

    Mirrors KonectyFieldNotReadableError in the TypeScript SDK (``src/sdk/errors.ts``).
    """

    def __init__(self, message: Optional[str] = None) -> None:
        super().__init__(
            message or "The filter or the sort uses a field the profile cannot read"
        )
        self.code = FIELD_NOT_READABLE


#: Códigos que o SDK promove a exceção própria. A tabela existe para que um
#: código novo seja UMA linha em vez de mais um ``if`` no meio do fluxo — e para
#: que a lista de códigos suportados seja legível de uma vez, ao lado da lista
#: equivalente no SDK TypeScript (``ERROR_BY_CODE`` em ``src/sdk/errors.ts``).
#:
#: Todo código ausente daqui continua virando ``KonectyAPIError`` genérico.
_ERROR_BY_CODE = {
    AUDIT_NOT_RECORDED: KonectyAuditNotRecordedError,
    SORT_ABOVE_MAX_PAGE_SIZE: KonectySortLimitError,
    WITHIN_RADIUS_INVALID_VALUE: KonectyWithinRadiusValueError,
    WITHIN_RADIUS_CENTER_UNRESOLVED: KonectyWithinRadiusCenterError,
    WITHIN_RADIUS_CENTER_DEPTH_EXCEEDED: KonectyWithinRadiusCenterDepthError,
    WITHIN_RADIUS_TOO_MANY_CENTERS: KonectyWithinRadiusTooManyCentersError,
    DISTANCE_SORT_UNAVAILABLE: KonectyDistanceSortUnavailableError,
    FIELD_NOT_READABLE: KonectyFieldNotReadableError,
}


def raise_if_audit_not_recorded(body: object) -> None:
    """Lança ``KonectyAuditNotRecordedError`` se o corpo da resposta traz essa recusa."""
    errors = body.get("errors") if isinstance(body, dict) else None
    for error in errors if isinstance(errors, list) else []:
        if isinstance(error, dict) and error.get("code") == AUDIT_NOT_RECORDED:
            raise KonectyAuditNotRecordedError(error.get("message"))


def typed_konecty_error(errors: object) -> Optional[KonectyAPIError]:
    """A exceção própria do primeiro erro com código da tabela, ou ``None``."""
    for error in errors if isinstance(errors, list) else []:
        if not isinstance(error, dict):
            continue
        code = error.get("code")
        exception_class = _ERROR_BY_CODE.get(code) if isinstance(code, str) else None
        if exception_class is not None:
            # `message` ausente OU `None`: cai no default da própria exceção, como o SDK
            # TS faz (`new Klass(message ?? undefined)` usa o default do construtor).
            # `str(None)` produziria a string literal "None" na mensagem do chamador.
            message = error.get("message")
            return exception_class(message) if message else exception_class()
    return None


def error_with_errors_list(errors: object) -> KonectyAPIError:
    """
    O erro das rotas em que ``args[0]`` sempre foi a lista de ``errors``. A exceção própria também
    a leva ali, para quem lê ``error.args[0][0]["code"]``; ``str(error)`` é a mensagem do servidor.
    """
    error = typed_konecty_error(errors)
    if error is None:
        return KonectyAPIError(errors)
    error._text = str(error)
    error.args = (errors,)
    return error


def raise_for_konecty_errors(errors: object) -> None:
    """
    Lança a exceção mais específica que a lista de ``errors`` da API permitir.

    Existe porque os caminhos de find liam o corpo só para logar e lançavam
    ``KonectyAPIError`` genérico — e, no caso de HTTP 400, o
    ``response.raise_for_status()`` disparava ANTES de o corpo ser lido, então
    nem a mensagem nem o código chegavam a quem chamou.
    """
    raise typed_konecty_error(errors) or KonectyAPIError(errors)


#: Código da recusa do ``update`` com ``check_updated_at``: o registro mudou depois
#: do ``_updatedAt`` enviado, e nada foi gravado. Espelha ``CONFLICT`` no SDK
#: TypeScript — manter os dois em sincronia.
CONFLICT = "CONFLICT"


class KonectyConflictError(KonectyAPIError):
    """
    Raised by ``update`` and ``update_one`` with ``check_updated_at=True`` when a record
    changed after the given ``_updatedAt``. Nothing in the request was written.

    ``record_ids`` lists the records that changed. Read them again and reapply the change
    on the current values. The TypeScript SDK returns the same ``errors`` instead of raising.
    """

    def __init__(self, errors: List[Dict[str, Any]]) -> None:
        super().__init__(errors)
        self.code = CONFLICT
        self.record_ids = [error["recordId"] for error in errors]


def raise_for_update_errors(errors: List[Dict[str, Any]]) -> None:
    """Lança ``KonectyConflictError`` no conflito e ``KonectyAPIError`` nas outras recusas."""
    conflicts = [
        error
        for error in errors
        if isinstance(error, dict) and error.get("code") == CONFLICT
    ]
    if conflicts:
        raise KonectyConflictError(conflicts)
    raise KonectyAPIError(errors)


class PivotJobError(KonectyAPIError):
    """
    Raised by run_pivot_job when the job ends ``failed`` or ``canceled``.

    ``code`` is the server's ``error.code`` (``interrupted``, ``too-many-cells``,
    ``python-memory``, ``timeout``, ``internal``) or ``"canceled"``; ``job`` is the
    final PivotJob document. Subclasses KonectyAPIError.

    Mirrors PivotJobError in the TypeScript SDK (src/sdk/domains/pivotJobs.ts).
    """

    def __init__(self, job: dict) -> None:
        error = job.get("error") or {}
        code = "canceled" if job.get("status") == "canceled" else error.get("code") or "internal"
        super().__init__(error.get("message") or f"pivot job {job.get('status')}")
        self.code = code
        self.job = job


class KonectyValidationError(KonectyError):
    """Raised for validation errors."""

    pass


class KonectySerializationError(KonectyError):
    """Raised when a value is not serializable."""

    def __init__(self) -> None:
        super().__init__("Tipo não serializável")
