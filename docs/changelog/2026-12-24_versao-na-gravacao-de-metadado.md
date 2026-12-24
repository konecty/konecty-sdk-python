# 2026-12-24: conferência de versão em `upsert_meta`

- **`read_meta`** devolve `version` ao lado de `data`, e **`upsert_meta(document, type, body, expected_version=...)`** recusa a gravação se o metadado mudou depois dela: `KonectyAPIError` com `code` `CONFLICT` e `recordId`.
- Sem o parâmetro, a URL e o comportamento não mudam: a última gravação vence.
- Exige um Konecty com `admin.meta.upsert.expectedVersion` em `GET /rest/features`.
- Paridade: `tests/test_admin.py` e `src/__test__/api/adminMeta.test.ts` do SDK TypeScript conferem a mesma URL.
