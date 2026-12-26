# `KonectyAuditNotRecordedError` (2026-12-24)

O servidor só faz a ação de uma conta de serviço depois de gravar a auditoria dela (ciclo 6105 do Konecty). Quando não consegue, responde HTTP 503 com `AUDIT_NOT_RECORDED`, e o SDK levanta `KonectyAuditNotRecordedError`. Nada foi gravado: repita o mesmo pedido.

- `delete_one` também levanta nesse caso. Nas outras recusas ele continua devolvendo `None`, como antes.
- O envio de arquivo levanta o erro próprio, e não o `ClientResponseError` do 503.
