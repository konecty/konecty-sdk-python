"""Módulo versionado e migrações do ``POST /api/document`` e registro do ``GET /api/modules``.

Espelha os tipos de módulo do SDK TypeScript (``konecty/konecty-sdk``); o backend é
``konecty/Konecty`` (task 6098 do Hub). Regras que o servidor aplica e recusa com 400:

- ``name``: ``^[a-z][a-z0-9-]*$``; ``core`` e ``seed`` são reservados.
- ``version``: semver ``x.y.z``.
- ``MetaModuleMigration.id``: ``NNNN-kebab`` (ex.: ``0001-indice-por-nivel``).
- Operação declarativa sobre o documento ``User`` é recusada com 400 ("module.migrations.N.up...: document User is not allowed in a migration").
"""

from typing import Any, Dict, List, Literal, NotRequired, Optional, TypedDict, Union


class CreateIndexOptions(TypedDict):
    """As opções que o servidor aceita; qualquer outra (``expireAfterSeconds``, por exemplo) dá 400."""

    name: NotRequired[str]
    unique: NotRequired[bool]
    sparse: NotRequired[bool]
    partialFilterExpression: NotRequired[Dict[str, Any]]


class CreateIndexOp(TypedDict):
    op: Literal["createIndex"]
    document: str
    keys: Dict[str, Any]
    options: NotRequired[CreateIndexOptions]


class DropIndexOp(TypedDict):
    op: Literal["dropIndex"]
    document: str
    name: str


class UpdateManyOp(TypedDict):
    op: Literal["updateMany"]
    document: str
    filter: Dict[str, Any]
    set: NotRequired[Dict[str, Any]]
    unset: NotRequired[List[str]]


# `from` é palavra reservada: só a sintaxe funcional do TypedDict aceita essa chave.
RenameFieldOp = TypedDict(
    "RenameFieldOp",
    {"op": Literal["renameField"], "document": str, "from": str, "to": str},
)

MigrationOp = Union[CreateIndexOp, DropIndexOp, UpdateManyOp, RenameFieldOp]


class MigrationScript(TypedDict):
    """Roda no servidor como o ``scriptAfterSave``, com ``Models``, ``console`` e ``moment``.

    O servidor só roda script com token de admin; com ``metaApply``, responde 403.
    """

    script: str


#: Lista de operações declarativas ou um script.
MigrationStep = Union[List[MigrationOp], MigrationScript]


class MetaModuleMigration(TypedDict):
    id: str
    up: MigrationStep
    down: NotRequired[MigrationStep]


class MetaModule(TypedDict):
    name: str
    version: str
    migrations: NotRequired[List[MetaModuleMigration]]


class ModuleMigrationApplied(TypedDict):
    id: str
    direction: Literal["up", "down"]


class ModuleMigrationRecord(TypedDict):
    id: str
    hash: Optional[str]
    direction: Literal["up", "down"]
    appliedAt: str
    appliedBy: Dict[str, Any]
    down: NotRequired[Any]


class MetaSearchIndex(TypedDict):
    """Item de ``searchIndexes`` do meta ``document`` (índice de busca do mongot; task 6481 do Hub).

    ``name`` casa ``^[A-Za-z0-9_-]+$`` e é único no documento.
    """

    name: str
    type: Literal["search", "vectorSearch"]
    definition: Dict[str, Any]


class SearchIndexAction(TypedDict):
    """O que o lote (ou a rota admin de meta) fez, ou faria no ``dry_run``, com um índice de busca.

    Vem em ``searchIndexes`` da resposta de ``apply_meta_bulk`` e em ``data["searchIndexes"]`` de
    ``upsert_meta``/``delete_meta``/``rollback_meta``. Ausente num servidor anterior à 6481.
    """

    document: str
    name: str
    action: Literal["created", "updated", "dropped", "unchanged"]


class ModuleSearchIndex(TypedDict):
    """Índice de busca de um módulo, com o estado no mongot."""

    document: str
    name: str
    #: ``'search'`` ou ``'vectorSearch'``.
    type: str
    #: Estado do mongot (``BUILDING``, ``READY``, ...), ``DOES_NOT_EXIST`` ou ``indisponível``.
    status: str
    queryable: bool


class ModuleRecord(TypedDict):
    """Item do array devolvido por ``GET /api/modules`` (``core`` também aparece, com ``hash`` None)."""

    name: str
    version: Optional[str]
    #: ``'ok'``, ``'em andamento em <id>'``, ``'interrompido em <id>'`` (o pod que aplicava morreu),
    #: ``'falhou em <id>'``, ``'falhou nas metas'`` ou ``'falhou no índice <Doc>.<nome>'``.
    status: str
    #: Texto genérico montado do ``status``; o detalhe fica só no log do servidor.
    error: NotRequired[str]
    metas: List[str]
    hooks: Dict[str, List[str]]
    migrations: List[ModuleMigrationRecord]
    #: Ausente num servidor anterior à 6481.
    searchIndexes: NotRequired[List[ModuleSearchIndex]]
    updatedAt: str
