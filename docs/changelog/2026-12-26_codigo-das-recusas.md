# Código das recusas do servidor (2026-12-26, Konecty #6741)

- **`delete_one`** levanta `KonectyAPIError` quando o servidor recusa a exclusão, como `create` e `update_one`. Antes devolvia `None`, e a recusa passava por sucesso.
- **`upload_file` e `upload_file_post`**: a recusa com `code` levanta `KonectyUploadRefusedError`, com os itens do servidor em `args[0]`. Ela também é `ClientResponseError`, com `status`, então quem já capturava essa continua capturando.
- **`impersonate`**: `session_required`, a recusa do token OAuth, chega em `code`. Antes virava `failed`.
- **Quem precisa agir:** quem conferia `None` para saber que a exclusão falhou passa a capturar `KonectyAPIError`.
- Paridade: `tests/test_refusal_codes.py` e `src/__test__/api/refusalCodes.test.ts` do SDK TypeScript usam a mesma entrada.
