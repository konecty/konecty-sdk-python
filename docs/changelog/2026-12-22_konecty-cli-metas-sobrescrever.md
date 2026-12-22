# 2026-12-22 — `apply_meta_bulk` com `overwrite` e `metas aplicar --sobrescrever`

Konecty #6324 (VM2): com `module`, o apply compara cada meta com a última aplicação do módulo e não sobrescreve, calado, o que o tenant alterou desde então.

- SDK: `apply_meta_bulk(..., overwrite=[...])`, o tipo `TenantChange` de `plan.tenantChanged` e a constante `TENANT_CHANGED` (o `code` do 409 chega em `KonectyMetaBulkError.errors[n]["code"]`). Paridade com `src/__test__/api/adminMetaBulk.test.ts` do `konecty-sdk`, mesmos CASE.
- CLI: `metas aplicar` loga cada meta de `plan.tenantChanged` e sai com **código 4**, sem gravar, enquanto alguma não vier em `--sobrescrever <_id>` (repetível); com todas, a aplicação leva `overwrite`. O 409 `TENANT_CHANGED` da aplicação também dá 4.
