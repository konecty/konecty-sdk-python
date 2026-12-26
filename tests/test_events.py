"""Leitor do envelope do evento do Konecty (#5991).

Paridade com o SDK TypeScript (``konecty/konecty-sdk``):
``src/__test__/events/parseKonectyEvent.test.ts`` lê as mesmas mensagens e espera os mesmos
eventos, campo a campo (nomes em snake_case aqui, camelCase lá).
"""

import json
from pathlib import Path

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
    "tenant": "demo",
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
    tenant="demo",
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


def test_impersonate_incompleto_mantem_o_que_veio() -> None:
    """TS: it('impersonate incompleto mantém o que veio, com null no que falta')."""
    ator = {"_id": "u1", "name": "Ana", "kind": "user", "via": "session"}
    parcial = parse_konecty_event({**COM_ENVELOPE, "actor": {**ator, "impersonatedBy": {"_id": "s1"}}}).actor
    vazio = parse_konecty_event({**COM_ENVELOPE, "actor": {**ator, "impersonatedBy": {}}}).actor
    assert parcial is not None and parcial.impersonated_by == KonectyEventImpersonator(id="s1", name=None)
    assert vazio is not None and vazio.impersonated_by == KonectyEventImpersonator(id=None, name=None)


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


def test_le_a_mensagem_real_do_roteiro_da_demo() -> None:
    """TS: it('lê a mensagem real que o Konecty mandou à fila no roteiro da demo').

    Passo 8 do roteiro do Konecty #5991: a mensagem que o passo 1 (``scripts/e2e/5991-envelope.mjs``)
    recebeu da fila, gravada byte a byte. O mesmo arquivo está em ``src/__test__/events/fixtures/`` do SDK TS.
    """
    corpo = (Path(__file__).parent / "fixtures" / "evento-passo-1.json").read_bytes()
    evento = parse_konecty_event(corpo)
    assert (evento.meta_name, evento.operation) == ("Contact", "update")
    assert evento.event_id == "32ac89d6-b662-438f-bda9-44c5f0f97076"
    assert evento.occurred_at == "2026-12-18T15:15:26.678Z"
    assert evento.tenant == "konecty"
    assert evento.schema_version == 1
    assert evento.actor == KonectyEventActor(kind="user", id="HgshHhoRvx3hH7oFY", name="Ana", via="session", impersonated_by=None)
    assert evento.data == {"_id": "8q4DKyAHtHqJsarD7", "phone": [{"countryCode": 55, "phoneNumber": "5199990000"}]}



def test_le_o_user_create_da_regra_que_observa_outro_documento() -> None:
    """TS: it('lê o create de User que a regra de outro documento mandou à fila').

    Passo 10 do roteiro do Konecty #6480 (``scripts/e2e/6480-regra-observa-documento.mjs``): a regra
    ``events[]`` da meta ``Brain`` de um módulo observa ``User`` (``document: "User"``), e a criação do Davi
    chega com ``metaName`` igual ao documento observado. O mesmo arquivo está em
    ``src/__test__/events/fixtures/`` do SDK TS.
    """
    corpo = (Path(__file__).parent / "fixtures" / "evento-6480-user-create.json").read_bytes()
    evento = parse_konecty_event(corpo)
    assert (evento.meta_name, evento.operation) == ("User", "create")
    assert evento.event_id == "1dee4cde-f031-4f5a-8ee5-b04ef8222ecf"
    assert evento.occurred_at == "2026-12-22T17:48:36.918Z"
    assert evento.tenant == "konecty"
    assert evento.schema_version == 1
    assert evento.actor == KonectyEventActor(kind="user", id="r45oAH46qXE6LGamZ", name="Administrador", via="session", impersonated_by=None)
    assert evento.full is not None
    assert (evento.full["_id"], evento.full["username"]) == ("z3KS6ZbHbf9EmpphE", "davi")
    assert "services" not in evento.full
