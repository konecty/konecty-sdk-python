"""Leitor do envelope do evento do Konecty (#5991).

Paridade com o SDK TypeScript (``konecty/konecty-sdk``):
``src/__test__/events/parseKonectyEvent.test.ts`` lê as mesmas mensagens e espera os mesmos
eventos, campo a campo (nomes em snake_case aqui, camelCase lá).
"""

import json

import pytest

from KonectySdkPython.lib.events import (
    KonectyEvent,
    KonectyEventActor,
    KonectyEventImpersonator,
    parse_konecty_event,
)

COM_ENVELOPE = {
    "metaName": "Contact",
    "operation": "update",
    "data": {"_id": "c1", "status": "client"},
    "original": {"_id": "c1", "status": "lead"},
    "full": {"_id": "c1", "status": "client", "name": {"full": "Paulo Lima"}},
    "eventId": "6f1c2a3b-0d4e-4f5a-9b6c-7d8e9f0a1b2c",
    "occurredAt": "2026-12-18T14:30:00.000Z",
    "tenant": "foxter",
    "schemaVersion": 1,
    "actor": {"_id": "u1", "name": "Ana", "kind": "user", "via": "session", "impersonatedBy": {"_id": "s1", "name": "Suporte"}},
}

ESPERADO_COM_ENVELOPE = KonectyEvent(
    meta_name="Contact",
    operation="update",
    data={"_id": "c1", "status": "client"},
    original={"_id": "c1", "status": "lead"},
    full={"_id": "c1", "status": "client", "name": {"full": "Paulo Lima"}},
    event_id="6f1c2a3b-0d4e-4f5a-9b6c-7d8e9f0a1b2c",
    occurred_at="2026-12-18T14:30:00.000Z",
    tenant="foxter",
    schema_version=1,
    actor=KonectyEventActor(
        kind="user", id="u1", name="Ana", via="session", impersonated_by=KonectyEventImpersonator(id="s1", name="Suporte")
    ),
)


def test_le_a_mensagem_com_envelope_texto_json() -> None:
    """TS: it('lê a mensagem com envelope (texto JSON)')."""
    assert parse_konecty_event(json.dumps(COM_ENVELOPE)) == ESPERADO_COM_ENVELOPE


def test_le_o_corpo_cru_de_uma_fila_bytes() -> None:
    """TS: it('lê o corpo cru de uma fila (Buffer)')."""
    assert parse_konecty_event(json.dumps(COM_ENVELOPE).encode()) == ESPERADO_COM_ENVELOPE


def test_le_o_ator_de_uma_conta_de_servico_por_pat() -> None:
    """TS: it('lê o ator de uma conta de serviço por PAT, sem impersonate')."""
    evento = parse_konecty_event({**COM_ENVELOPE, "actor": {"_id": "sa1", "name": "Worker", "kind": "serviceAccount", "via": "pat"}})
    assert evento.actor == KonectyEventActor(kind="serviceAccount", id="sa1", name="Worker", via="pat", impersonated_by=None)


def test_le_o_ator_do_sistema() -> None:
    """TS: it('lê o ator do sistema, sem _id, nome nem via')."""
    evento = parse_konecty_event({**COM_ENVELOPE, "actor": {"kind": "system"}})
    assert evento.actor == KonectyEventActor(kind="system", id=None, name=None, via=None, impersonated_by=None)


def test_mensagem_de_antes_do_envelope_volta_com_campos_novos_em_none() -> None:
    """TS: it('mensagem de antes do envelope volta com os campos novos em null')."""
    assert parse_konecty_event({"metaName": "Contact", "operation": "delete", "data": {"_id": "c1"}}) == KonectyEvent(
        meta_name="Contact",
        operation="delete",
        data={"_id": "c1"},
        original=None,
        full=None,
        event_id=None,
        occurred_at=None,
        tenant=None,
        actor=None,
        schema_version=None,
    )


def test_recusa_o_que_nao_e_evento_do_konecty() -> None:
    """TS: it('recusa o que não é evento do Konecty')."""
    with pytest.raises(ValueError, match="Not a Konecty event: metaName and operation are required"):
        parse_konecty_event({"data": {}})
