# `konecty-cli metas`: metadado de base + delta por cliente

Implementa o componente M da feature `metadados-base-e-delta` do `konecty/Konecty`
(`.specs/features/metadados-base-e-delta/`). O repositório do cliente guarda só o que difere da
`metadata/base`; a CLI monta o metadado final, compara, confere e aplica pela API, sem Mongo.

Só existe no SDK Python. O SDK TypeScript (`@konecty/sdk`) não tem CLI de metadado; o que os dois
compartilham é `apply_meta_bulk` / `applyMetaBulk`, que este comando usa.

## Repositório do cliente

```
metadados.yaml           # cliente, base, konecty, versao?, removidos[], naoMigrados[]
delta/<Módulo>/...       # mesma árvore da base: .json = Merge Patch (RFC 7386); hook/*.js substitui
delta/Namespace.json     # Merge Patch sobre o Namespace.json da base
delta/Namespace.<amb>.json # Merge Patch só do ambiente <amb>, aplicado depois do delta/Namespace.json
modulos/<Módulo>/...     # módulo só do cliente, árvore completa (ou cópia integral de um naoMigrados)
env/<ambiente>.env       # CHAVE=valor para os placeholders __CHAVE__, sem segredo
module.json              # opcional: {"name": "crm-app", "version": "1.2.0"} — o pacote é um módulo
migrations/              # opcional, só com module.json: uma migração por arquivo, na ordem do id
  0001-indice-por-nivel.json   # {"up": [operações] | {"script": "…"}, "down"?: idem}
  0002-nivel-padrao.js         # up em script
  0002-nivel-padrao.down.js    # down do .js, opcional
```

```yaml
cliente: auxiliadora
base: base-metas/v2.9.0
konecty: ">=3.19.0"
removidos:              # por _id de meta, não por módulo
  - Product:access:Corretor
naoMigrados: []         # módulos da base substituídos inteiros pela cópia em modulos/
```

Regras do delta:

- `null` apaga a chave; `{"$null": true}` grava `null` literal; lista é substituída inteira.
- `"$ordem": [chaves]` num objeto fixa a ordem das chaves do resultado (as listadas primeiro, as
  demais na ordem que tinham). O Merge Patch puro segue a ordem da base, e no Konecty a ordem é
  comportamento (condições de filtro, colunas de lista, campos). O `gerar-delta` emite `$ordem`
  só onde a ordem do cliente difere da que o merge daria.
- `delta/<M>/hook/<nome>.js` troca o hook; `hook/<nome>.json` é Merge Patch sobre o hook da base.
  Para tirar um hook da base, ponha `"<nome>": null` no `delta/<M>/document.json`.
- Um `.json` do delta num caminho que a base não tem é um meta novo inteiro (precisa de `_id`).
- `delta/Namespace.json` com `null` numa chave tira a chave do patch do Namespace: ela fica como
  está no tenant (é o jeito de não gerenciar chaves com segredo, como `emailServers`).
- `delta/Namespace.<ambiente>.json` (ex.: `Namespace.dev.json`) é um segundo Merge Patch, aplicado depois do
  `delta/Namespace.json` e só na montagem daquele ambiente. É para o que difere em estrutura entre ambientes
  (uma fila que só existe em prod, chaves presentes só num deles): o `__X__` do `env/<ambiente>.env` troca só
  texto. O arquivo de outro ambiente é ignorado.

## Módulo e migrações

Com `module.json` na raiz, o pacote é um **módulo** do Konecty (`POST /api/document` com `module`;
`GET /api/modules` mostra o registro). O CLI não executa migração: monta e envia, e quem executa é o
Konecty, na ordem do id, depois de gravar as metas.

- `name` segue `^[a-z][a-z0-9-]*$`; `core` e `seed` são reservados. `version` é `x.y.z` e vem só do
  `module.json` (não do `versao` do `metadados.yaml` nem da tag da imagem).
- O id da migração é o nome do arquivo sem extensão, `^\d{4}-[a-z0-9-]+$`. O passo é uma lista de
  operações declarativas ou `{"script": "…"}`. Migração editada depois de aplicada dá 409 no Konecty:
  corrija com uma migração nova.
- O `montar` recusa, citando o arquivo: `module.json` com nome ou versão inválidos, `migrations/` sem
  `module.json`, id repetido (`0001-x.json` e `0001-x.js`), nome fora do padrão, `.down.js` sem o `.js`,
  JSON inválido, `up` ausente ou chave além de `up`/`down`.
- Migração `script` exige token de admin: com o PAT `metaApply` do Job, o Konecty responde 403 e o
  `aplicar` acrescenta `; migração com script exige token de admin`.
- Placeholders `__X__` dentro das migrações não são resolvidos. `deriva` e `diff` ignoram o módulo.

## Comandos

| Comando | O que faz |
|---|---|
| `metas montar <repo> --ambiente dev\|prod --saida dist/ [--versao v1.2.0] [--base-dir D \| --base-repo URL] [--tar] [--arvore DIR]` | Baixa `metadata/base` da tag de `metadados.yaml` (ou usa `--base-dir`), aplica `naoMigrados`, `modulos/`, o delta e os `removidos`, resolve os `__X__` por `env/<ambiente>.env` e grava o artefato. Falha nomeando o arquivo, a tag ou o token; falha acima de 16 MiB com o tamanho. Com `--arvore DIR`, grava também a montagem no layout da base (`<Módulo>/document.json`, `view/`, `list/`, `access/`, `pivot/`..., hooks em `hook/<campo>.js` ou `.json` e `Namespace.json` do ambiente), para os testes de hook do cliente lerem o metadado montado; `ler_arvore(DIR)` devolve os itens do artefato, que não muda. A pasta é recriada a cada montagem (marca `.konecty-arvore`); pasta não vazia sem a marca faz a montagem falhar sem apagar nada |
| `metas gerar-delta <base-dir> <cópia> --saida <repo> --cliente X --base <tag>` | Migração inicial: escreve `delta/`, `modulos/` e `metadados.yaml` a partir de uma cópia completa. Garante `montar(gerar-delta(base, cópia)) == cópia`. Não migra o `Namespace.json` (segredos) |
| `metas linter <repo> [--base-dir D]` | Erro para patch que repete a base, `null` em chave que a base não tem, campo novo de `document` sem `type` (em `access` o campo é permissão e não leva `type`) e módulo de `modulos/` com nome da base fora de `naoMigrados`; aviso para lista igual à da base. Sai com 1 se houver erro |
| `metas diff <dist-a> <dist-b> [--markdown]` | Diff por documento e chave (`fields.<campo>`, hooks marcados). `--markdown` para comentário de PR |
<<<<<<< HEAD
| `metas aplicar <dist> [--url URL] [--sobrescrever _ID ...]` | Confere sha256 e `ambiente` contra `TENANT_ENV` (código 2, nada enviado); `dryRun` com `namespacePatch` (`namespace.json` + `metadataVersion`); nenhum item a criar ou alterar e `plan.namespace.keys` vazio: `aplicados=0`; senão aplica só o que mudou com `hookMode: 'replace'` e o mesmo `namespacePatch` mais `metadataAplicacao`. 5xx/rede: 3 novas tentativas (5, 15, 45 s). 400: erros mapeados para `_id` e arquivo (código 1). Com módulo: `module` vai no `dryRun` e na aplicação, o log mostra `dryRun: módulo <name> <version>: pendentes <ids> \| nenhuma; a desfazer <ids>`, a aplicação leva **todos** os itens (o registro do módulo lista as metas do request) e `aplicados=0` só sai se, além disso, não há pendentes nem a desfazer e `GET /api/modules` mostra o módulo nessa versão com `ok`. A linha final ganha `módulo=<name>@<version> migrações=<ids>\|nenhuma`. 403 e 409 (trava, migração editada, volta sem `down`): código 1, sem nova tentativa. 422 (metas gravadas, migração falhou): **código 3**; o módulo fica na versão anterior e a próxima aplicação retoma da migração que falhou. Meta alterada no tenant desde a última aplicação do módulo (`plan.tenantChanged` do `dryRun`, Konecty #6324): cada uma sai no log (`dryRun: <_id> alterado no tenant desde <módulo>@<versão> em <chaves>`) e, sem `--sobrescrever <_id>` para todas, **código 4** sem gravar, com a lista das que faltam; com elas, a aplicação leva `overwrite`. O 409 `TENANT_CHANGED` da aplicação (edição entre o `dryRun` e a aplicação) também dá código 4 |
=======
| `metas aplicar <dist> [--url URL]` | Confere sha256 e `ambiente` contra `TENANT_ENV` (código 2, nada enviado); `dryRun` com `namespacePatch` (`namespace.json` + `metadataVersion`); nenhum item a criar ou alterar e `plan.namespace.keys` vazio: `aplicados=0`; senão aplica só o que mudou com `hookMode: 'replace'` e o mesmo `namespacePatch` mais `metadataAplicacao`. 5xx/rede: 3 novas tentativas (5, 15, 45 s). 400: erros mapeados para `_id` e arquivo (código 1). Com módulo: `module` vai no `dryRun` e na aplicação, o log mostra `dryRun: módulo <name> <version>: pendentes <ids> \| nenhuma; a desfazer <ids>`, a aplicação leva **todos** os itens (o registro do módulo lista as metas do request) e `aplicados=0` só sai se, além disso, não há pendentes nem a desfazer e `GET /api/modules` mostra o módulo nessa versão com `ok`. A linha final ganha `módulo=<name>@<version> migrações=<ids>\|nenhuma`. 403 e 409 (trava, migração editada, volta sem `down`): código 1, sem nova tentativa. 422 de migração ou índice de busca que falhou (a mensagem do Konecty diz se as metas entraram): **código 3**; o módulo fica na versão anterior e a próxima aplicação retoma do que falhou. 422 antes de gravar (meta com `searchIndexes` num Mongo sem mongot): código 1 |
>>>>>>> feat/6325-cli-modulo-e-migracoes
| `metas deriva <dist> [--url URL] [--tenant T]` | Só `dryRun`. Imprime `konecty_metadata_drift_documents{tenant="T"} N` (linha para o Loki virar métrica) e a lista por documento e chave |

Variáveis de ambiente de `aplicar` e `deriva`: `KONECTY_URL` (ou `--url`), `KONECTY_TOKEN` (PAT de
service account com `metaApply`; vai só no header `Authorization`, nunca em log), `TENANT_ENV`
(`dev`/`prod`) e, opcional, `GIT_COMMIT` (vira `metadataAplicacao.origem`).

## Imagem

Cada publicação gera `konectypro/konecty-cli:<versão>` (`ENTRYPOINT ["konecty-cli"]`, usuário 10001, sem git: serve
para `aplicar` e `deriva`, não para `montar`). No Job: `args: [metas, aplicar, /shared/metas]`.

## Artefato

```
itens.json       # MetaObject[] completos, hooks embutidos, placeholders resolvidos, por _id
namespace.json   # patch do Namespace (sem _id, type, ns, que o core recusa no namespacePatch)
module.json      # só com módulo: o campo `module` do apply, {name, version, migrations: [{id, up, down?}]}
manifesto.json   # cliente, versaoCliente, base, konectyMin, ambiente, deltaBytes, deltaPct,
                 # naoMigrados, removidos, documentos {_id: sha256}, origens {_id: [arquivo]},
                 # sha256Total, modulo? {name, version, migracoes: [ids]}
```

- `sha256Total` = sha256 de `itens.json`, seguido de `namespace.json`, de `\n` e do `ambiente` e, só
  quando há módulo, de `\n` e do `module.json`. Com o
  ambiente no hash, editar só o `ambiente` do manifesto não leva um artefato de dev a prod; com o módulo,
  uma migração editada depois do `montar` sai com código 2. Artefato sem módulo mantém o hash de antes. O de cada documento é o do JSON
  canônico (chaves ordenadas, sem espaço, UTF-8).
- `deltaBytes` soma os bytes dos arquivos do delta que existem na base; `deltaPct` é a razão sobre
  os bytes desses mesmos arquivos na base (emenda E1).
- Duas montagens do mesmo commit dão os mesmos bytes, inclusive o `.tar.gz` de `--tar`.

Gravado no Namespace:

- `metadataVersion`: `{cliente, versaoCliente, base, sha256, ambiente}`, a identidade do artefato. É
  estável: reaplicar o mesmo artefato dá o mesmo valor.
- `metadataAplicacao`: `{aplicadoEm, aplicadoPor, origem?}`, quando, por quem e de qual commit.

O PAT da service account não lê o Namespace (`/api/admin/meta/*` recusa PAT). Por isso o `aplicar`
manda o `namespacePatch` de identidade já no `dryRun`, e o core devolve em `plan.namespace.keys` as
chaves que mudariam (Konecty com `plan.namespace`; AD-MBD-003). Data e autor ficam fora do
`metadataVersion` para que essa comparação dê vazio quando nada mudou. Um tenant com os itens iguais
ao artefato e sem `metadataVersion` recebe a versão; um que já tem tudo igual não recebe escrita.

Requer um Konecty cujo `dryRun` devolva `plan.namespace`. Num core sem isso, o plano não traz a
chave e o `aplicar` só escreve quando há item a criar ou alterar.
