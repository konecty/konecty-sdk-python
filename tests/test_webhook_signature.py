"""Conferência da assinatura do webhook do Konecty (#6341).

Paridade com o SDK TypeScript (``konecty/konecty-sdk``): ``src/__test__/events/verifyWebhookSignature.test.ts``
usa as mesmas entradas e espera os mesmos resultados. O vetor é o mesmo que ``__test__/lib/EventManager.test.ts``
do Konecty fixa para o lado que assina.
"""

import json

from KonectySdkPython.lib import KONECTY_SIGNATURE_HEADER, verify_webhook_signature

SEGREDO = "segredo-de-teste"
CORPO = '{"metaName":"Contact","operation":"update","eventId":"6f1c2a3b-0d4e-4f5a-9b6c-7d8e9f0a1b2c"}'
ASSINATURA = "sha256=3f73fbbcc3fe7e810f776c0e84d8d74b644aafd5d2fb0854f543c86c296eaab0"


def test_confere_a_assinatura_do_corpo_com_o_segredo() -> None:
    """TS: it('confere a assinatura do corpo com o segredo')."""
    assert verify_webhook_signature(SEGREDO, CORPO, ASSINATURA) is True


def test_confere_o_corpo_em_bytes() -> None:
    """TS: it('confere o corpo em bytes')."""
    assert verify_webhook_signature(SEGREDO, CORPO.encode("utf-8"), ASSINATURA) is True


def test_aceita_hexadecimal_em_maiusculas_e_espaco_nas_pontas() -> None:
    """TS: it('aceita o hexadecimal em maiúsculas e espaço nas pontas')."""
    assinatura = " " + ASSINATURA.upper().replace("SHA256=", "sha256=") + " "
    assert verify_webhook_signature(SEGREDO, CORPO, assinatura) is True


def test_recusa_outro_segredo() -> None:
    """TS: it('recusa outro segredo')."""
    assert verify_webhook_signature("outro-segredo", CORPO, ASSINATURA) is False


def test_recusa_o_corpo_reserializado_com_outro_espacamento() -> None:
    """TS: it('recusa o corpo reserializado com outro espaçamento')."""
    assert verify_webhook_signature(SEGREDO, json.dumps(json.loads(CORPO), indent=1), ASSINATURA) is False


def test_recusa_assinatura_ausente_vazia_sem_prefixo_ou_truncada() -> None:
    """TS: it('recusa assinatura ausente, vazia, sem prefixo ou truncada')."""
    assert verify_webhook_signature(SEGREDO, CORPO, None) is False
    assert verify_webhook_signature(SEGREDO, CORPO, "") is False
    assert verify_webhook_signature(SEGREDO, CORPO, ASSINATURA[len("sha256="):]) is False
    assert verify_webhook_signature(SEGREDO, CORPO, ASSINATURA[:-1]) is False


def test_recusa_segredo_vazio() -> None:
    """TS: it('recusa segredo vazio')."""
    assert verify_webhook_signature("", CORPO, ASSINATURA) is False


def test_expoe_o_nome_do_cabecalho() -> None:
    """TS: it('expõe o nome do cabeçalho')."""
    assert KONECTY_SIGNATURE_HEADER == "X-Konecty-Signature"
