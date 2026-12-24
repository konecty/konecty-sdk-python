# 2026-12-24: conferência de conflito no `update`

- **`update(..., check_updated_at=True)`** e **`update_one(..., check_updated_at=True)`**: se um registro mudou depois do `_updatedAt` enviado, nada é gravado e o SDK levanta `KonectyConflictError`, com `code="CONFLICT"` e `record_ids`.
- Sem a opção, o corpo enviado e o comportamento não mudam: a última gravação vence. A documentação dizia que o Konecty recusava.
- Exige um Konecty com `data.update.checkUpdatedAt` em `GET /rest/features`.
- Paridade: `tests/test_update_conflict.py` e `src/__test__/api/updateConflict.test.ts` do SDK TypeScript usam a mesma entrada.
