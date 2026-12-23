# 2026-12-23: permissão de outra pessoa (`check_access`)

- **`KonectyClient.check_access(user_id, document, record_id, *, fields=None)`**: método novo sobre
  `POST /api/access/check`, par do `checkAccess` do SDK TypeScript. Devolve `data` com `canRead` e `canUpdate`.
- **Para autorizar uma ação, exija os dois valores e mande os `fields` dela.** Um perfil pode alterar um registro que
  não lê, e sem `fields` o `canUpdate` só diz que há algum campo alterável.
- Exige o PAT de uma service account criada com `capabilities=["checkAccess"]` e um Konecty que conheça a rota.
- Recusa e falha levantam `KonectyAPIError`: nunca viram "não pode".
- Paridade: `tests/test_check_access.py` e `src/__test__/api/checkAccess.test.ts` usam a mesma entrada.
