"""Confere a assinatura do webhook das regras ``events[]`` com ``secret`` (Konecty #6341).

O Konecty manda ``X-Konecty-Signature: sha256=<HMAC-SHA256 do corpo, em hexadecimal>``.

Paridade com o SDK TypeScript (``konecty/konecty-sdk``, ``src/sdk/webhookSignature.ts``): as mesmas
entradas dão o mesmo resultado — ver ``src/__test__/events/verifyWebhookSignature.test.ts`` lá e
``tests/test_webhook_signature.py`` aqui.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Optional, Union

KONECTY_SIGNATURE_HEADER = "X-Konecty-Signature"


def verify_webhook_signature(secret: str, raw_body: Union[str, bytes], signature: Optional[str]) -> bool:
    """``True`` quando ``signature`` é a assinatura de ``raw_body`` com ``secret``.

    Passe o corpo **cru**, os bytes que chegaram: o JSON decodificado e serializado de novo pode mudar a
    ordem ou os espaços e não confere. Assinatura ausente, vazia ou de outro formato dá ``False``. A
    comparação leva o mesmo tempo para qualquer assinatura do mesmo tamanho.
    """
    if not secret or not isinstance(signature, str):
        return False
    body = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode("ascii"), signature.strip().lower().encode("utf-8"))
