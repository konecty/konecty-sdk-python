# `KonectyFieldNotReadableError` (2026-12-25)

O Konecty ganha o código `FIELD_NOT_READABLE`, da recusa do filtro ou da ordenação por um campo que o perfil não lê. O SDK
levanta `KonectyFieldNotReadableError`, subclasse de `KonectyAPIError`, em todos os caminhos de leitura.

- `find_stream`, `get_graph`, `export_list`, `execute_query_json` e `execute_query_sql` levantavam
  `aiohttp.ClientResponseError` sem ler o corpo. Agora levantam o erro próprio dos códigos que têm classe, também
  `KonectySortLimitError` e os de `within_radius`. **Quem captura só `ClientResponseError` nesses métodos precisa capturar
  `KonectyAPIError` também.** As outras falhas seguem como antes.
- `get_kpi`, `get_pivot` e `count_stream` já levantavam `KonectyAPIError`; nesses códigos levantam a subclasse, com a
  mensagem em `args[0]`, e não mais a lista de `errors`.
- A documentação avisa que o campo sem leitura não vem no `lookup`, e que `create` recusa chave com ponto.

Mudança equivalente no SDK TypeScript, com os mesmos casos de teste.
