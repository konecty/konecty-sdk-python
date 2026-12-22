"""Leitor do corpo do webhook do Namespace do Konecty (#6340).

Paridade com o SDK TypeScript (``konecty/konecty-sdk``):
``src/__test__/events/parseNamespaceWebhook.test.ts`` lê os mesmos corpos e espera os mesmos
resultados, campo a campo (nomes em snake_case aqui, camelCase lá).
"""

import json
from pathlib import Path

import pytest

from KonectySdkPython.lib import NamespaceWebhook, parse_namespace_webhook
from KonectySdkPython.lib.events import KonectyEventActor, KonectyEventImpersonator

COM_ENVELOPE = {
    "action": "update",
    "ns": "foxter",
    "documentName": "Contact",
    "user": {"_id": "u1", "name": "Ana", "username": "ana"},
    "data": [{"_id": "c1", "status": "spam"}, {"_id": "c2", "status": "spam"}],
    "eventId": "6f1c2a3b-0d4e-4f5a-9b6c-7d8e9f0a1b2c",
    "occurredAt": "2026-12-21T23:30:00.000Z",
    "tenant": "foxter",
    "schemaVersion": 1,
    "actor": {"_id": "u1", "name": "Ana", "kind": "user", "via": "oauth"},
}

ESPERADO_COM_ENVELOPE = NamespaceWebhook(
    action="update",
    ns="foxter",
    document_name="Contact",
    user={"_id": "u1", "name": "Ana", "username": "ana"},
    data=[{"_id": "c1", "status": "spam"}, {"_id": "c2", "status": "spam"}],
    event_id="6f1c2a3b-0d4e-4f5a-9b6c-7d8e9f0a1b2c",
    occurred_at="2026-12-21T23:30:00.000Z",
    tenant="foxter",
    schema_version=1,
    actor=KonectyEventActor(kind="user", id="u1", name="Ana", via="oauth", impersonated_by=None),
)

ERRO = "Not a Konecty Namespace webhook: action, ns and documentName are required"


def test_le_o_corpo_com_envelope_texto_json():
    assert parse_namespace_webhook(json.dumps(COM_ENVELOPE)) == ESPERADO_COM_ENVELOPE


def test_le_o_corpo_cru_bytes():
    assert parse_namespace_webhook(json.dumps(COM_ENVELOPE).encode()) == ESPERADO_COM_ENVELOPE


def test_le_o_suporte_em_impersonate():
    corpo = {
        **COM_ENVELOPE,
        "actor": {"_id": "u1", "name": "Ana", "kind": "user", "via": "session", "impersonatedBy": {"_id": "s1", "name": "Suporte"}},
    }
    assert parse_namespace_webhook(corpo).actor == KonectyEventActor(
        kind="user", id="u1", name="Ana", via="session", impersonated_by=KonectyEventImpersonator(id="s1", name="Suporte")
    )


def test_corpo_de_antes_do_envelope_volta_com_os_campos_novos_em_none():
    corpo = {"action": "delete", "ns": "foxter", "documentName": "Contact", "user": {"_id": "u1"}, "data": [{"_id": "c1"}]}
    assert parse_namespace_webhook(corpo) == NamespaceWebhook(
        action="delete",
        ns="foxter",
        document_name="Contact",
        user={"_id": "u1"},
        data=[{"_id": "c1"}],
        event_id=None,
        occurred_at=None,
        tenant=None,
        actor=None,
        schema_version=None,
    )


def test_sem_data_nem_user_volta_lista_vazia_e_user_none():
    corpo = parse_namespace_webhook({"action": "delete", "ns": "foxter", "documentName": "Contact"})
    assert corpo.data == []
    assert corpo.user is None


@pytest.mark.parametrize(
    "corpo",
    [
        {"action": "upsert", "ns": "foxter", "documentName": "Contact"},
        {"metaName": "Contact", "operation": "update", "data": {}},
    ],
)
def test_recusa_o_que_nao_e_webhook_do_namespace(corpo):
    with pytest.raises(ValueError, match=ERRO):
        parse_namespace_webhook(corpo)


def test_le_o_corpo_real_que_o_konecty_mandou_no_roteiro_da_demo():
    """O corpo que o passo 1 do roteiro do Konecty #6340 recebeu em ``/update-a``.

    O mesmo arquivo está em ``src/__test__/events/fixtures/`` do SDK TypeScript.
    """
    corpo = parse_namespace_webhook((Path(__file__).parent / "fixtures" / "webhook-namespace-passo-1.json").read_bytes())
    assert (corpo.action, corpo.ns, corpo.document_name) == ("update", "konecty", "Contact")
    assert corpo.event_id == "ad537afe-45db-46f0-9064-f3c337d00e2d"
    assert corpo.occurred_at == "2026-12-21T22:46:13.064Z"
    assert (corpo.tenant, corpo.schema_version) == ("konecty", 1)
    assert corpo.actor == KonectyEventActor(kind="user", id="w8kR3PqaPbruJa5Xo", name="Ana", via="session", impersonated_by=None)
    assert corpo.user is not None and corpo.user["username"] == "ana"
    assert len(corpo.data) == 1
    assert "services" not in corpo.data[0]
