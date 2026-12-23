"""Envelope dos eventos que o Konecty manda às filas e webhooks das regras ``events[]``.

Konecty #5991 (``.specs/features/5991-envelope-do-evento/spec.md``): as chaves do envelope
chegam ao lado de ``metaName``, ``operation``, ``data``, ``original`` e ``full``.

Paridade com o SDK TypeScript (``konecty/konecty-sdk``, ``src/sdk/events.ts``): a mesma
mensagem dá o mesmo evento. Os testes ``tests/test_events.py`` e
``src/__test__/events/parseKonectyEvent.test.ts`` usam as mesmas entradas e saídas.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal, Optional, Union

ActorKind = Literal["user", "serviceAccount", "system"]
ActorVia = Literal["session", "oauth", "pat"]


@dataclass(frozen=True)
class KonectyEventImpersonator:
    """O suporte que agiu em nome da pessoa (impersonate)."""

    id: Optional[str]
    name: Optional[str]


@dataclass(frozen=True)
class KonectyEventActor:
    """Quem gravou. ``via`` é ``None`` em ``system`` ou quando o Konecty não sabe a origem."""

    kind: ActorKind
    id: Optional[str]
    name: Optional[str]
    via: Optional[ActorVia]
    impersonated_by: Optional[KonectyEventImpersonator]


@dataclass(frozen=True)
class KonectyEvent:
    """Evento lido de uma fila ou webhook.

    ``event_id`` é igual em todas as regras que a mesma mudança dispara, e no reenvio:
    use-o para descartar repetidos. Mensagem de antes do envelope traz os campos novos em ``None``.
    """

    meta_name: str
    operation: str
    data: dict[str, Any]
    original: Optional[dict[str, Any]]
    full: Optional[dict[str, Any]]
    event_id: Optional[str]
    occurred_at: Optional[str]
    tenant: Optional[str]
    actor: Optional[KonectyEventActor]
    schema_version: Optional[int]


def _text_or_none(value: Any) -> Optional[str]:
    return value if isinstance(value, str) else None


def _dict_or_none(value: Any) -> Optional[dict[str, Any]]:
    return value if isinstance(value, dict) else None


def _parse_actor(value: Any) -> Optional[KonectyEventActor]:
    if not isinstance(value, dict) or not isinstance(value.get("kind"), str):
        return None
    impersonator = value.get("impersonatedBy")
    return KonectyEventActor(
        kind=value["kind"],
        id=_text_or_none(value.get("_id")),
        name=_text_or_none(value.get("name")),
        via=_text_or_none(value.get("via")),  # type: ignore[arg-type]
        impersonated_by=(
            KonectyEventImpersonator(id=_text_or_none(impersonator.get("_id")), name=_text_or_none(impersonator.get("name")))
            if isinstance(impersonator, dict)
            else None
        ),
    )


def parse_konecty_event(raw: Union[str, bytes, dict[str, Any]]) -> KonectyEvent:
    """Lê a mensagem crua (texto JSON, ``bytes`` ou ``dict`` já decodificado) e devolve o evento."""
    message = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    if (
        not isinstance(message, dict)
        or not isinstance(message.get("metaName"), str)
        or not isinstance(message.get("operation"), str)
    ):
        raise ValueError("Not a Konecty event: metaName and operation are required")
    schema_version = message.get("schemaVersion")
    return KonectyEvent(
        meta_name=message["metaName"],
        operation=message["operation"],
        data=_dict_or_none(message.get("data")) or {},
        original=_dict_or_none(message.get("original")),
        full=_dict_or_none(message.get("full")),
        event_id=_text_or_none(message.get("eventId")),
        occurred_at=_text_or_none(message.get("occurredAt")),
        tenant=_text_or_none(message.get("tenant")),
        actor=_parse_actor(message.get("actor")),
        schema_version=schema_version if isinstance(schema_version, int) and not isinstance(schema_version, bool) else None,
    )
