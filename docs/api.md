# API Konecty utilizada pelo SDK

Este documento descreve a API REST do Konecty que o SDK Python utiliza. A referência é o código-fonte do Konecty e a collection Postman quando disponível.

## Base URL e autenticação

- **Base URL:** Configurável via variável de ambiente `KONECTY_URL`. Valor padrão: `http://localhost:3000`.
- **Autenticação:** O SDK envia o token no header `Authorization`. O valor do token é definido pela variável de ambiente `KONECTY_TOKEN`. O header é enviado literalmente (sem prefixo "Bearer") em todas as requisições.

## Formato de resposta padrão

As respostas da API Konecty seguem um formato comum:

- **success:** booleano indicando se a operação foi bem-sucedida.
- **data:** payload da resposta (lista de registros, objeto criado/atualizado, etc.).
- **errors:** presente em caso de falha; lista de objetos com informações de erro.

Quando `success` é falso, o SDK converte a resposta em exceção `KonectyAPIError` com os erros retornados.

## Endpoints utilizados pelo SDK

| Endpoint                                                          | Método | Propósito                                                                                                              | Uso no SDK                                          |
| ----------------------------------------------------------------- | ------ | ---------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------- |
| `/rest/data/{module}/find`                                        | GET    | Buscar registros com filtro, ordenação, paginação e projeção de campos.                                                | `find`, `find_sync`, `count_documents` em client.py |
| `/rest/data/{module}/lookup/{lookup_field}`                       | GET    | Buscar opções de lookup por campo de relacionamento com os mesmos parâmetros de find e termo livre de busca.         | `lookup` em client.py                               |
| `/rest/data/{module}/{id}`                                        | GET    | Obter um registro pelo identificador.                                                                                  | `find_by_id` em client.py                           |
| `/rest/data/{module}/{id}/history`                                | GET    | Histórico de alterações de um registro. `{success: false, errors}` (FORBIDDEN; NOT_FOUND com o registro fora do `readFilter`) vira `KonectyAPIError` com os mesmos `errors`. | `get_history` em client.py                          |
| `/rest/dream-report/{activity_id}/items/{item_id}/undo`           | POST   | Desfaz um item do relatório do dream; só o dono do relatório. Devolve o item com `undoneAt`/`undoneBy`. `{success: false, errors}` (NOT_FOUND, FORBIDDEN, VALIDATION_ERROR) vira `KonectyAPIError` com os mesmos `errors`. | `undo_dream_item` em client.py                      |
| `/rest/data/{module}`                                             | POST   | Criar um novo registro. Corpo: objeto com os campos do documento.                                                      | `create` em client.py                               |
| `/rest/data/{module}`                                             | PUT    | Atualizar um ou mais registros. Corpo: objeto com `ids` (lista de `_id` e `_updatedAt`) e `data` (campos a atualizar). | `update_one`, `update` em client.py                 |
| `/rest/data/{module}`                                             | DELETE | Excluir registros. Corpo: objeto com `ids` (lista de `_id` e `_updatedAt`).                                            | `delete_one` em client.py                           |
| `/rest/menu/documents/{document_id}`                              | GET    | Obter metadados do documento (schema/menu).                                                                            | `get_document`, `get_schema` em client.py           |
| `/rest/file/upload/ns/access/{module}/{record_code}/{field_name}` | POST   | Upload de arquivo para um campo de um registro. Multipart/form-data.                                                   | FileManager e `upload_file` em client.py            |
| `/api/auth/google/start`                                          | GET    | Inicia o login Google (authorization code hospedado pelo Konecty). Query: `client_id`, `redirect_uri`, `state`. Responde 302 para o Google — o SDK apenas monta a URL. | `google_login_url` em client.py (não faz request)   |
| `/api/auth/google/session`                                        | POST   | Troca o código de uso único (TTL 60s) do callback pela sessão. Corpo: `code` e telemetria opcional (`geolocation`, `resolution`, `source`, `fingerprint`). Retorna `authId` e `user`. | `exchange_google_code` em client.py                 |
| `/api/auth/impersonate`                                            | POST   | Emite sessão de suporte (1 h) para outro usuário; exige admin com sessão first-party. Corpo: exatamente um de `userId` ou `code` (inteiro). Retorna `authId`, `expiresAt` (ISO) e `user` (`_id`, `name`, `username`); o `authId` não é adotado pelo client. Erros com `code`: `IMPERSONATE_FORBIDDEN`, `IMPERSONATE_INVALID_TARGET`, `IMPERSONATE_TARGET_NOT_FOUND`, `IMPERSONATE_TARGET_NOT_ALLOWED`, `IMPERSONATED_SESSION_FORBIDDEN`, `admin-credential-routes-require-session`; `failed` sem código reconhecido. | `impersonate` em client.py                          |
| `/api/auth/login-options`                                         | GET    | Flags de métodos de login do namespace (`passwordEnabled`, `emailOtpEnabled`, `whatsAppOtpEnabled`, `webauthnEnabled`, `webauthnRequired`, `googleEnabled`), `authCookieSuffix` e `authCookieHttpOnly` (o servidor grava o cookie de sessão com `HttpOnly`; `exchange_google_code` e `info` trazem `authCookieHttpOnly: true`, e o app web que repassa a sessão ao navegador grava o dele também com `HttpOnly`). | `get_login_options` em client.py                    |
| `/api/document`                                                    | POST   | Aplica um lote de metadados numa transação (`apply_meta_bulk`). Corpo: `items` e, opcionais, `deleteRemoved`, `dryRun` (devolve `plan` sem gravar; com `namespacePatch`, `plan.namespace.keys` traz as chaves do Namespace que mudariam), `hookMode` (`preserve`/`replace`) e `namespacePatch`. Resposta **sem** envelope: `{applied, created, updated, deleted, warnings, preservedHooks, plan?}`. Admin ou service account com `capabilities: ["metaApply"]`. Erros em quatro formatos (`{errors}`, `{error}`, 413 do Fastify, texto puro) viram `KonectyMetaBulkError` com `status` e `errors: [{message, code?}]`. | `apply_meta_bulk` em client.py |
| `/api/admin/service-accounts`                                     | POST   | Cria service account (`create_service_account`). Corpo: `name`, `username`, `accessMap?`, `capabilities?` (`metaApply` e `checkAccess`), `group?` (`{_id}`, só na criação). Valor do `accessMap`: `read`, `readWrite` ou `{profile}`; perfil com `changePassword` é recusado (400). Antes de mandar `group`, confira se o `GET /rest/features` traz `admin.serviceAccounts.createWithGroup`: um backend anterior o ignora sem erro. | `create_service_account` em client.py |
| `/api/admin/meta/{document}` | GET | Metadado de um documento (`read_meta`), com sessão de admin. `version`, ao lado de `data`, é a do histórico (`0` sem histórico); não vem com `METADATA_DIR` nem de servidor anterior. | `read_meta` em client.py |
| `/api/admin/meta/{document}/{type}` | PUT | Grava o metadado (`upsert_meta`), com sessão de admin. Com `expected_version`, se o metadado mudou depois dessa versão nada é gravado: `KonectyConflictError`, com o `_id` do metadado em `record_ids`. Sem ela, a última gravação vence. `INTERNAL_ERROR` ou resposta perdida: leia antes de repetir, porque pode ter gravado. Um servidor anterior ignora o parâmetro sem avisar; confira `admin.meta.upsert.expectedVersion` em `GET /rest/features`. | `upsert_meta` em client.py |
| `/rest/auth/info`                                                 | GET    | Usuário da sessão e namespace: `logged` e `user` (`_id`, `name`, `email`, `login`, `group`, `role`, `access`, `locale`, `namespace`, `redirectURL` — página para abrir a interface, ou `null`; em sessão de suporte, também `impersonatedBy` `{_id, name}` e `impersonationExpiresAt`, ISO). Sem token não faz request; 401 vira `{"logged": False}`; outro 4xx/5xx traz também `errors`, porque não deu para saber e a sessão pode seguir viva. | `info` em client.py                                 |

O parâmetro `module` (ou `document`) identifica o tipo de documento no Konecty (ex.: Contact, User, Setting).

`GET /api/auth/google/callback` é chamado pelo Google, nunca pelo SDK: ele redireciona para o `redirect_uri` do app com `code` + `state` (ou `error` + `state`, com códigos `access_denied`, `provider_error`, `email_not_verified`, `user_not_found`, `user_inactive`, `ambiguous_user`). O `authId` nunca transita em URL — existe apenas no corpo da resposta de `POST /api/auth/google/session`.

## Ordenação acima de 1000 registros

O Konecty recusa ordenação arbitrária quando `limit` passa de 1000 — e também no
caso sem limite (`limit=-1`). A resposta é HTTP 400 com o código
`SORT_ABOVE_MAX_PAGE_SIZE`. Antes de 2026-09 a API trocava o `sort` pedido por
`{_id: 1}` em silêncio e devolvia 200 com os dados fora de ordem.

O SDK levanta `KonectySortLimitError` (subclasse de `KonectyAPIError`, com
`.code`), preservando a mensagem do servidor — que diz como corrigir a chamada:

```python
from KonectySdkPython.lib.exceptions import KonectySortLimitError

try:
    await client.find("Product", KonectyFindParams(filter=f, sort=[...], limit=5000))
except KonectySortLimitError as error:
    # ordene por _id (asc ou desc) e pagine por faixa de _id,
    # ou peça no máximo 1000 registros
    print(error.code)  # SORT_ABOVE_MAX_PAGE_SIZE
```

Ordenar por `_id` — ascendente **ou** descendente — é sempre aceito, em qualquer
volume, e é o caminho recomendado para leitura em volume. `sort` vazio significa
"sem ordenação" e não é recusado.

### Erros com corpo chegam legíveis em todos os caminhos de leitura

Vale para **qualquer** 400 com envelope `{success: false, errors: [...]}`, não só
para a recusa de sort: `find`, `find_sync`, `lookup`, `find_by_id` e
`count_documents` leem o corpo **antes** de olhar o status, então a mensagem e o
`code` do servidor chegam ao chamador como `KonectyAPIError` (ou a subclasse
específica). Antes, `lookup`, `find_by_id` e `count_documents` levantavam
`aiohttp.ClientResponseError` cru — sem mensagem, sem código e sem a saída que a
mensagem indica.

Quando a resposta não traz JSON de objeto (proxy devolvendo HTML, string ou
lista), o SDK cai no tratamento por status, preservando o comportamento antigo.

Equivalente TypeScript: `KonectySortLimitError` exportado de `@konecty/sdk/Client`.

## Filtro de busca por raio geográfico (`within_radius`)

Filtra registros cujo campo `address` esteja dentro de um raio, em **metros**, a
partir de um centro. O `term` é o campo `address` puro — o sufixo `.geolocation`
é acrescentado pelo servidor, não pelo cliente.

```python
from KonectySdkPython.lib.filters import KonectyFilter, KonectyFindParams

# Porto Alegre, 5 km. As coordenadas vão NOMEADAS: não há ordem a errar.
find_filter = KonectyFilter().add_within_radius(
    "address", lat=-30.0346, lng=-51.2177, radius=5000
)

await client.find("Product", KonectyFindParams(filter=find_filter))
```

`within_radius_condition("address", lat=-30.0346, lng=-51.2177, radius=5000)`
monta a mesma condição avulsa, para compor à mão. O valor enviado é
`{"lat": -30.0346, "lng": -51.2177, "radius": 5000}`.

`lat` vai de -90 a 90 e `lng` de -180 a 180, ambos números finitos. A forma
antiga `add_within_radius("address", (lng, lat), radius)` **deixou de existir**:
os parâmetros depois de `term` são só nomeados (a chamada posicional levanta
`TypeError`), e o servidor recusa a chave `center` com
`WITHIN_RADIUS_INVALID_VALUE`.

O centro também pode vir de outro registro — "perto do empreendimento X" — sem
uma ida e volta para descobrir as coordenadas antes:

```python
KonectyFilter().add_within_radius(
    "address",
    record={"document": "Development", "_id": "<id>", "field": "address"},
    radius=2000,
)
```

O servidor lê o registro-centro sob controle de acesso completo. `field` é
obrigatório porque um documento pode ter mais de um campo `address`. As duas
formas — `lat`/`lng` e `record` — são mutuamente exclusivas.

### Distância (`_distance`) e ordenação por distância

Quando o filtro tem **exatamente um** `within_radius` habilitado no caminho AND
(fora de qualquer nó `or`), cada registro devolvido por `find` traz
`_distance`: a distância até o centro em **metros**, inteira. Com zero ou duas+
condições nessa posição, ou quando o usuário não pode ler o campo `address`, o
campo simplesmente não vem — não é erro. `_distance` é calculado, nunca gravado:
não o devolva num `update`.

```python
from KonectySdkPython.lib.filters import DISTANCE_FIELD, SortDirection, SortOrder

records = await client.find(
    "Product",
    KonectyFindParams(
        filter=find_filter,
        sort=[SortOrder(property=DISTANCE_FIELD, direction=SortDirection.ASC)],
    ),
)
records[0][DISTANCE_FIELD]  # 850
```

`DISTANCE_FIELD` é `"_distance"`. O `sort` vai ao servidor sem transformação; o
empate é resolvido pelo servidor por `_id`. Ordenar por distância segue o teto
de página de qualquer ordenação arbitrária (`SORT_ABOVE_MAX_PAGE_SIZE`).

### Códigos de erro

Chegam como exceção própria, com a mensagem do servidor preservada (todas
subclasses de `KonectyAPIError`) — em HTTP 400 e também em 200 com
`success: false` (servidores anteriores à mudança para 400):

| Código | Exceção | Quando |
| --- | --- | --- |
| `WITHIN_RADIUS_INVALID_VALUE` | `KonectyWithinRadiusValueError` | forma ou faixa do valor recusada (chave ausente ou desconhecida, `lat`/`lng` e `record` juntos, coordenada fora de faixa, string numérica, raio ≤ 0 ou acima do teto) |
| `WITHIN_RADIUS_CENTER_UNRESOLVED` | `KonectyWithinRadiusCenterError` | o registro-centro não existe, não é legível, ou não tem geolocalização |
| `DISTANCE_SORT_UNAVAILABLE` | `KonectyDistanceSortUnavailableError` | `sort` por `_distance` sem exatamente um `within_radius` no caminho AND, ou sem leitura (plena) do campo `address` |

O SDK **não** valida faixa nem teto de raio: quem decide é o servidor, e um
limite copiado aqui passaria a mentir assim que o backend mudasse. Em particular
string numérica **não** é coagida para número — o servidor a recusa de propósito.

### `WITHIN_RADIUS_CENTER_UNRESOLVED`: o id de correlação é o caminho de suporte

Três causas produzem esse código — o registro-centro **não existe**, existe mas
**não é legível** para o usuário da requisição, ou é legível mas **não tem
geolocalização** gravada. A resposta não diz qual: distinguí-las transformaria o
filtro num oráculo, e quem não pode ler o registro descobriria se ele existe e
onde fica variando o raio até a resposta mudar.

A causa real fica no **log do servidor**, e a mensagem devolvida termina com o id
que aponta para a linha correspondente:

```
Could not resolve the center record for operator within_radius on term "address". Correlation id: 7b3f2a9c41d8
```

O id tem doze caracteres hexadecimais, ou 32 quando há tracing ativo (aí ele **é**
o `traceId` do span, e serve direto como chave de busca no log). O SDK entrega a
mensagem **inteira** em `str(exc)` — não a trunca nem a reescreve. Ao reportar o
problema, **mande o id**: sem ele não há como achar a linha, e o suporte terá de
pedir data, hora aproximada e namespace.

Nem toda mensagem com esse código traz um id. O mesmo código recusa também um
centro por referência que chega por um caminho que **não hidrata** — `update` e
`findById`, contra `find`, stream/export e lookup, que hidratam — e essa recusa
tem texto próprio, sem id:

```
Could not resolve the center record for operator within_radius on term "address". A center by record reference is resolved only on read paths (find, stream/export and lookup) and is not supported here.
```

Ou seja: ramifique pelo `.code`, e **mostre a mensagem** ao usuário em vez de
casar com o texto dela.

Equivalente TypeScript: `withinRadiusCondition`, `DISTANCE_FIELD` e os códigos
exportados de `@konecty/sdk/Client`; exceções `KonectyWithinRadiusValueError`,
`KonectyWithinRadiusCenterError` e `KonectyDistanceSortUnavailableError`.

## Parâmetros do find (GET /rest/data/{module}/find)

Os parâmetros são enviados como query string. O SDK monta esses parâmetros a partir de `KonectyFindParams` e `KonectyFilter` (módulo filters).

- **filter:** objeto de filtro em JSON (match, conditions, filters aninhados). No Konecty o filtro usa estrutura com `match` (and/or), `conditions` (term, operator, value, disabled) e `filters` para filtros aninhados. O SDK serializa o filtro com `json_serial` (datas no formato `$date` ISO8601).
- **start:** índice inicial para paginação (skip).
- **limit:** quantidade máxima de registros.
- **sort:** ordenação, em geral array JSON de objetos com propriedade e direção (ASC/DESC).
- **fields:** lista de nomes de campos a retornar; no SDK é enviada como string separada por vírgula.

A API do Konecty aceita ainda parâmetros opcionais como `displayName`, `displayType` e `withDetailFields`; o SDK atual não os expõe diretamente nos métodos de find.

### Busca sem contagem total (`get_total=False`)

Por padrão o Konecty conta quantos registros batem com o filtro e devolve o
número em `total`. Em coleções grandes essa contagem é a parte cara da busca.
Quando o total não é necessário — paginação "carregar mais", rolagem infinita,
"pegue os próximos N" — passe `get_total=False` para `find` ou `find_sync`: o SDK
acrescenta `getTotal=false` à query, o servidor não conta e a resposta vem sem
`total`.

```python
params = KonectyFindParams(filter=f, start=100, limit=50)
data = await client.find("Contact", params, get_total=False)
```

Só o desligamento vai para a rede: com o padrão (`get_total=True`) nada é
enviado e a URL é a mesma de antes. `find`/`find_sync` devolvem apenas a lista de
registros, então o retorno não muda; `count_documents`, que depende do `total`,
continua sempre pedindo a contagem.

Equivalente TypeScript: `getTotal: false` em `KonectyClient.find` e
`KonectyModule.find` (`@konecty/sdk`).

## Parâmetros do lookup (GET /rest/data/{module}/lookup/{lookup_field})

O método assíncrono `lookup` usa a mesma estrutura de parâmetros de `KonectyFindParams` (filter, start, limit, sort e fields), com serialização idêntica ao find:

- **fields:** enviado como lista separada por vírgula.
- **demais parâmetros estruturados:** enviados em JSON na query string.
- **search:** string opcional para busca textual livre no lookup.

O endpoint retorna uma lista no campo `data` e segue o mesmo contrato de erros (`success` e `errors`) dos demais endpoints de dados.

## Formato de filtro (Konecty)

O filtro segue o modelo do Konecty (Filter/KonFilter): `match` (and ou or), `conditions` (array de condições com term, operator, value, disabled) e `filters` (array de filtros aninhados com a mesma estrutura). Operadores típicos incluem equals, not_equals, in, not_in, less_than, greater_than, between, exists, etc., alinhados ao enum `FilterOperator` no SDK.

## Criação de registros (POST)

O corpo da requisição é um único objeto com os campos do documento. O SDK remove antes do envio os campos listados em `KONECTY_CREATE_IGNORE_FIELDS` (\_updatedAt, \_createdAt, \_updatedBy, \_createdBy). Datas são serializadas no formato `$date` em ISO8601.

## Atualização de registros (PUT)

O corpo contém:

- **ids:** lista de objetos com `_id` (identificador do registro) e `_updatedAt` (data da última atualização no formato Konecty `$date`).
- **data:** objeto com apenas os campos a serem atualizados.

- **checkUpdatedAt:** só com `check_updated_at=True`.

Por padrão a última gravação vence: um `_updatedAt` antigo grava por cima do que outra pessoa gravou. Com `check_updated_at=True` em `update` ou `update_one`, se algum registro mudou depois do `_updatedAt` enviado, **nenhum** é gravado e o SDK levanta `KonectyConflictError` (`code="CONFLICT"`, `record_ids`), subclasse de `KonectyAPIError`:

```python
from KonectySdkPython.lib.exceptions import KonectyConflictError

try:
    saved = await client.update_one("Product", record_id, updated_at, {"credits": 9}, check_updated_at=True)
    updated_at = datetime.fromisoformat(saved["_updatedAt"].replace("Z", "+00:00"))  # para a próxima gravação
except KonectyConflictError as conflict:
    ...  # leia conflict.record_ids de novo e refaça a mudança sobre o valor atual
```

- A data precisa de fuso: com `datetime` sem fuso, o servidor responde `VALIDATION_ERROR`.
- `KonectyAPIError` com `code` `INTERNAL_ERROR` em `args[0]`, ou sem `code`, tempo esgotado e conexão caída não dizem se a gravação aconteceu: leia o registro antes de repetir. Tratar só `KonectyConflictError` não cobre esses casos.
- Exige um Konecty com `data.update.checkUpdatedAt` em `GET /rest/features`. O anterior ignora a opção.

O SDK não envia no `data` os campos em `KONECTY_UPDATE_IGNORE_FIELDS` (\_id, code, \_updatedAt, \_createdAt, \_createdBy). O tipo `KonectyUpdateId` e `KonectyDateTime` em types.py garantem o formato correto.

`_updatedBy` **é enviado**: no update ele é a sobrescrita de autoria aceita pelo backend para chamadas admin — `{"_updatedBy": {"_id": "<userId>"}}` credita a escrita (e o histórico) àquele usuário, em vez do dono do token. Serve para automações que concluem um registro em nome de quem o executou de fato. Vindo de um chamador não-admin, o Konecty ignora o campo. No create ele continua sendo removido (o backend não aceita sobrescrita de autoria na criação).

## Exclusão (DELETE)

O corpo contém **ids:** lista de objetos com `_id` e `_updatedAt`, no mesmo formato da atualização. O SDK envia um único item em `delete_one`.

## Upload de arquivo (POST)

O endpoint utilizado pelo SDK é da forma `/rest/file/upload/ns/access/{module}/{record_code}/{field_name}` (segmentos codificados para URL). O Konecty também expõe rotas com namespace e accessId variáveis; o SDK usa o path com "ns" e "access" fixos. A requisição é multipart/form-data. O servidor pode impor tamanho máximo de arquivo (ex.: configuração de storage no namespace). A resposta de sucesso inclui um identificador do arquivo (key) que o SDK retorna.

## Endpoints adicionais utilizados pelo SDK (stream, arquivos, agregação, comentários, etc.)

O SDK utiliza também os seguintes endpoints, expostos como métodos no `KonectyClient`:

| Endpoint                                                                                           | Método          | Uso no SDK                                                                                                                         |
| -------------------------------------------------------------------------------------------------- | --------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| `/rest/stream/{module}/findStream`                                                                 | GET             | `find_stream` — stream NDJSON; parâmetros análogos ao find; header `X-Total-Count` quando solicitado.                              |
| `/rest/stream/{module}/count`                                                                      | GET             | `count_stream` — contagem; parâmetros filter, displayName, displayType, sort, withDetailFields.                                    |
| `/rest/file/{module}/{code}/{field}/{fileName}`                                                    | GET             | `download_file` — retorno em bytes.                                                                                                |
| `/rest/image/{module}/{recordId}/{field}/{fileName}` ou `.../{style}/...` (style: full, thumb, wm) | GET             | `download_image` — retorno em bytes.                                                                                               |
| `/rest/data/{module}/list/{listName}/{type}`                                                       | GET             | `export_list` — type csv, xlsx ou json; retorno em bytes. Parâmetros filter, sort, fields, start, limit, displayName, displayType. |
| `/rest/data/{module}/kpi`                                                                          | GET             | `get_kpi` — query `kpiConfig` (JSON), filter, etc. Resposta: success, value, count.                                                |
| `/rest/data/{module}/graph`                                                                        | GET             | `get_graph` — query `graphConfig` (JSON), filter, etc. Resposta: corpo SVG.                                                        |
| `/rest/data/{module}/pivot`                                                                        | GET             | `get_pivot` — query `pivotConfig` (JSON), filter, etc. Resposta JSON.                                                              |
| `/rest/pivot/jobs` (+ `/{id}`, `/{id}/result`) | POST / GET / DELETE | `create_pivot_job`, `get_pivot_job`, `list_pivot_jobs`, `get_pivot_job_result`, `cancel_pivot_job`, `run_pivot_job(params, on_progress=None)` — pivô assíncrono; `run_pivot_job` faz polling (2 s, 5 s após 1 min) e devolve `{job, result}` ou levanta `PivotJobError` (`code`, `job`). |
| `/rest/comment/{module}/{dataId}`                                                                  | GET/POST        | `get_comments`, `create_comment`. POST: body text, parentId opcional.                                                              |
| `/rest/comment/{module}/{dataId}/{commentId}`                                                      | PUT/DELETE      | `update_comment`, `delete_comment`.                                                                                                |
| `/rest/comment/{module}/{dataId}/users/search`                                                     | GET             | `search_comment_users` — query q.                                                                                                  |
| `/rest/comment/{module}/{dataId}/search`                                                           | GET             | `search_comments` — query q, authorId, startDate, endDate, page, limit.                                                            |
| `/rest/subscriptions/{module}/{dataId}`                                                            | GET/POST/DELETE | `get_subscription_status`, `subscribe`, `unsubscribe`.                                                                             |
| `/rest/notifications`                                                                              | GET             | `list_notifications` — query read, page, limit.                                                                                    |
| `/rest/notifications/unread-count`                                                                 | GET             | `get_unread_notifications_count`.                                                                                                  |
| `/rest/notifications/{id}/read`                                                                    | PUT             | `mark_notification_read`.                                                                                                          |
| `/rest/notifications/read-all`                                                                     | PUT             | `mark_all_notifications_read`.                                                                                                     |
| `/rest/changeUser/{module}/add` (remove, define, replace, countInactive, removeInactive, setQueue) | POST            | `change_user_add`, `change_user_remove`, etc. — body ids e, quando aplicável, data.                                                |
| `/rest/data/Queue/queue/next/{queue_id}` | GET | `get_next_on_queue(queue_id, active=None, queue_status=None, exclude=None)` — próximo corretor da roleta; o `_id` do User está em `result["user"]["user"]["_id"]`. Os filtros (`exclude` recebe ids de **User**, até 200) pulam quem não passa sem tirar a vez; ninguém elegível levanta `KonectyAPIError` com `error.args[0][0]["code"] == "QUEUE_NO_ELIGIBLE_USER"`. |
| `/api/access/check` | POST | `check_access(user_id, document, record_id, fields=None)` — se outra pessoa pode ler e alterar um registro; `data` é `{canRead, canUpdate}`. Para autorizar uma ação, exija os dois e mande os `fields` dela. Exige service account com `capabilities: ["checkAccess"]`. Registro que não existe ou que a conta não lê é 404; toda recusa levanta `KonectyAPIError`. |
| `/rest/query/saved`                                                                                | GET/POST        | `list_saved_queries`, `create_saved_query`. POST: name, query (CrossModuleQuery), description opcional.                            |
| `/rest/query/saved/{id}`                                                                           | GET/PUT/DELETE  | `get_saved_query`, `update_saved_query`, `delete_saved_query`.                                                                     |
| `/rest/query/saved/{id}/share`                                                                     | PATCH           | `share_saved_query` — body sharedWith (array), isPublic opcional.                                                                  |

## Credenciais de conectores

O Konecty guarda o segredo que o servidor precisa usar (token OAuth com renovação, chave de API) de um campo do tipo `credential`, cifrado fora do registro (ADR-0031 do `konecty/Konecty`, Hub #6111). O registro só mostra a presença `{isSet, kind, updatedAt}`, e o segredo nunca volta ao chamador. Os segmentos do caminho são codificados como o `encodeURIComponent` do SDK TypeScript (`conta 1` → `conta%201`). Toda falha levanta `KonectyCredentialError` (subclasse de `KonectyAPIError`) com o `status` HTTP (`0` sem resposta) e o `code` de `CREDENTIAL_ERROR_CODES` (`services/credentials.py`), ou `failed` quando a resposta não traz um código dessa lista, o corpo não é JSON (o HTML de um gateway em 502/504) ou não houve resposta. A exceção é a auditoria não gravada, que segue como `KonectyAuditNotRecordedError`. Conflito com outra requisição (a credencial ou o registro mudou no meio) responde 409 `credential-conflict`: tente de novo. Resposta do servidor externo acima de 10 MB responde 502 `credential-response-too-large` (Hub #6709). Token OAuth (agente no `/mcp`) recebe `credential-oauth-forbidden`; usar ou trocar a credencial exige poder editar o registro e o campo, com um acesso do próprio documento. A origem permitida é a de `allowedOrigins` ou, com `originFields`, a dos campos do registro (Hub #6557): se o conector do registro mudar, a chamada responde `credential-origin-not-allowed` até gravar a credencial de novo. Rede interna responde `credential-address-not-allowed`, e sessão de suporte, `IMPERSONATED_SESSION_FORBIDDEN`.

| Endpoint | Método | Uso no SDK |
| --- | --- | --- |
| `/rest/data/{document}/{record_id}/credential/{field}` | PUT | `set_credential` — corpo `{"kind": "apiKey", "apiKey"}` ou `{"kind": "oauth2", "accessToken", "refreshToken"?, "expiresIn"?, "expiresAt"?, "tokenUrl"?, "clientId"?, "clientSecret"?}`; `data` é a presença. |
| `/rest/data/{document}/{record_id}/credential/{field}` | DELETE | `remove_credential` — apaga o segredo e limpa o campo. |
| `/rest/data/{document}/{record_id}/credential/{field}/request` | POST | `request_with_credential` — corpo `{"method"?, "url", "headers"?, "body"?}`; o Konecty chama o provedor (só origens permitidas, sem seguir redirect, renovando o OAuth quando preciso) e `data` é `{status, headers, body}` (`headers` traz `content-type`, `location` e os `responseHeaders` do campo), com o segredo trocado por `[redacted]`. |
| `/rest/credentials/rekey` | POST | `rekey_credentials` — só admin; recifra tudo com a chave atual; `data` é `{rekeyed, keyId}`. |

## Query customizada (JSON e SQL)

Além das consultas salvas, o Konecty expõe execução direta de consultas cross-module via dois endpoints. O SDK oferece `execute_query_json` e `execute_query_sql`; ambos retornam um objeto com stream (gerador assíncrono de registros), total (quando solicitado) e meta (quando solicitado).

### POST /rest/query/json

- **Corpo:** Objeto CrossModuleQuery: document (obrigatório), filter, fields, sort, limit (default 1000, máx. 100_000), start (default 0), relations (array, máx. 10), groupBy, aggregators, includeTotal (default true), includeMeta (default false). Cada relação: document, lookup, on (left/right opcional), filter, fields, sort, limit, start, aggregators (obrigatório, pelo menos um por relação), relations (aninhadas, máx. 10, profundidade máx. 2). Constantes do servidor: MAX_RELATIONS=10, MAX_NESTING_DEPTH=2, MAX_RELATION_LIMIT=100_000.
- **Resposta:** Content-Type application/x-ndjson. Primeira linha pode ser um objeto com chave \_meta (quando includeMeta é true), contendo success, document, relations, warnings, executionTimeMs, total. As demais linhas são um objeto JSON por registro. Header X-Total-Count quando includeTotal.
- **Erro:** Em falha o servidor pode retornar status 400 ou 500; o corpo em NDJSON contém uma linha com \_meta e success false e lista errors. O SDK converte em KonectyAPIError.

### POST /rest/query/sql

- **Corpo:** Objeto com sql (string obrigatória), includeTotal (boolean, default true), includeMeta (boolean, default false). O servidor converte a SQL em CrossModuleQuery (parser estilo MySQL; apenas SELECT; comprimento máximo 10_000 caracteres) e executa pelo mesmo motor.
- **Resposta:** Mesmo formato NDJSON e header X-Total-Count que query/json.
- **Erro:** SQL inválida ou erro de parse retornam 400 com linha NDJSON \_meta e success false e errors (ex.: mensagem SqlParseError). O SDK converte em KonectyAPIError.

### Uso e caveats

- Quando usar JSON: controle fino da estrutura CrossModuleQuery (relations, aggregators, groupBy). Quando usar SQL: consultas ad-hoc em linguagem familiar; sujeito a limites de comprimento e dialeto (apenas SELECT).
- Limites do servidor: MAX_RELATIONS, MAX_NESTING_DEPTH, MAX_RELATION_LIMIT; para SQL, comprimento máximo 10_000 caracteres.
- Permissões: aplicadas por documento; falhas de acesso podem aparecer em warnings na meta ou em erros.
- O stream retornado pelo SDK é um gerador assíncrono; consumir uma única vez; total e meta ficam disponíveis no objeto resultado (total também no header X-Total-Count).
- **Criador tipado:** O SDK expõe em `lib.feature_types.query_json` classes/dataclasses fortemente tipadas para montar o corpo da query sem builder: `QueryJson`, `QueryRelation`, `QueryFilter`, `QueryFilterCondition`, `QuerySortItem`, `AggregatorSpec`, `ExplicitJoinCondition`. Use propriedades para preencher e chame `to_dict()` no `QueryJson` (ou passe a instância diretamente para `execute_query_json`, que aceita objetos com `to_dict()` ou `model_dump()`). Tipos Literal para `AggregatorName`, `FilterMatch`, `SortDirection` garantem intellisense alinhado ao schema do Konecty.

## Auditoria de conta de serviço

O Konecty só faz a ação de uma conta de serviço depois de gravar a auditoria dela. Se não conseguir, responde HTTP 503 com o código `AUDIT_NOT_RECORDED`, e o SDK levanta `KonectyAuditNotRecordedError` (subclasse de `KonectyAPIError`, com `.code`), também em `delete_one` e no envio de arquivo. `upload_file_post` devolve a resposta sem ler o corpo, e por isso só levanta com o HTTP 503. `apply_meta_bulk` segue com `KonectyMetaBulkError`, com o código em `.errors`.

Nada foi gravado nem enviado: repita o mesmo pedido. O SDK não repete sozinho. O servidor anuncia a regra em `GET /rest/features` como `audit.serviceAccounts.blocking`. Equivalente TypeScript: `AUDIT_NOT_RECORDED` e `KonectyAuditNotRecordedError` em `@konecty/sdk/Client`.

## Outros endpoints do Konecty (não utilizados pelo SDK)

O Konecty expõe ainda, entre outros: Menu (list, documents), Data (history, relations, queue, lead/save), File (delete), Auth, health, process, etc. A documentação acima cobre o que o SDK utiliza e o contrato da query customizada.
