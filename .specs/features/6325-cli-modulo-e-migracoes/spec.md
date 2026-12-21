# `konecty-cli metas aplicar` instala o módulo com as migrações

**Approved**: provisória — Silveira autorizou seguir até a demo sem aprovar a spec ("Seguir até a demo"), 21/12/2026

## Entrega
Quem mantém o repositório de metadado de um cliente ou produto (e o Job `aplicar-metas` do konecty-k8s, que roda com PAT `metaApply`) passa a versionar o pacote como **módulo**: um `module.json` com nome e versão e uma pasta `migrations/` na raiz do repositório. O `metas montar` leva os dois para o artefato, coberto pelo sha256, e o `metas aplicar` manda tudo no campo `module` do `POST /api/document`. No log aparecem as migrações pendentes do plano. A saída diz quais rodaram, e um erro diz qual migração falhou. Pacote sem `module.json` se comporta como hoje.

Branch empilhada sobre `feat/6098-module-migrations` (konecty/konecty-sdk-python#31, em rascunho), por "Pode empilhar".

## Perfis
- **Mantenedor do metadado** (roda `montar` na máquina ou no CI): escreve `module.json` e `migrations/` e recebe erro de montagem com o nome do arquivo quando algo está fora do formato.
- **Job `aplicar-metas`** (PAT `metaApply`): aplica o artefato, módulo incluído, sem credencial de banco. Uma migração `script` recebe 403 do Konecty, e o CLI diz que ela exige token de admin.
- **Admin** (token de sessão ou PAT de admin): aplica módulos com migração `script`.

## Telas
Entrega sem tela. A saída da CLI segue o padrão atual: logs `INFO konecty.cli.metas.aplicar: …` e uma linha final em `stdout`.

- `montar`: a linha final ganha `, módulo <name> <version> (<n> migrações)` quando há módulo.
- `aplicar`, depois do dryRun: `INFO … dryRun: módulo <name> <version>: pendentes <id, id> | nenhuma; a desfazer <id, …>` (o "a desfazer" só aparece quando não está vazio).
- `aplicar`, linha final: `aplicados=… criados=… alterados=… metadataVersion=… módulo=<name>@<version> migrações=<id,id>|nenhuma`. Sem módulo, a linha é a de hoje.

## Regras
- R-1 **Formato no repositório**: `module.json` = `{"name": "<^[a-z][a-z0-9-]*$>", "version": "<x.y.z>"}`. `core` e `seed` são reservados. Em `migrations/` cada migração é um arquivo: `NNNN-nome.json` = `{"up": <passo>, "down"?: <passo>}`, em que o passo é uma lista de operações ou `{"script": "…"}`; `NNNN-nome.js` = `up` em script; `NNNN-nome.down.js` = `down` do `.js`. O id é o nome sem extensão (`^\d{4}-[a-z0-9-]+$`), e a ordem é a do id.
- R-2 **Recusas do `montar`** (código 1, nada é gravado), cada uma citando o arquivo: `module.json` sem nome, com nome inválido ou reservado, ou com versão fora de `x.y.z`; `migrations/` sem `module.json`; id repetido (`0001-x.json` e `0001-x.js`); nome fora do padrão; `.down.js` sem o `.js`; JSON inválido; `up` ausente.
- R-3 **Artefato**: o `montar` grava `module.json` no artefato, com `{name, version, migrations: [{id, up, down?}]}` já montado, e no `.tar.gz`. O manifesto ganha `modulo: {name, version, migracoes: [ids]}`. O `sha256Total` passa a incluir os bytes do `module.json` **só quando ele existe**, e artefato sem módulo continua com o hash de antes.
- R-4 **Aplicar com módulo**: o dryRun e a aplicação levam `module`. Com módulo, a aplicação envia **todos** os itens do artefato, e não só os alterados, porque o Konecty monta o `metas` do registro do módulo (`ModuleRegistry`) a partir dos `items` do request. Sem módulo, continua mandando só os alterados.
- R-5 **Nada a fazer**: o `aplicados=0` só sai quando não há meta criada ou alterada, o Namespace não muda, `pending` e `undo` do plano estão vazios **e** o registro (`GET /api/modules`) já tem o módulo nessa versão com estado `ok`. Versão nova com metas iguais e sem migração nova aplica, para gravar a versão.
- R-6 **422** (as metas foram aplicadas e uma migração falhou): sai com **código 3** e `Erro: <mensagem do Konecty>; o módulo fica na versão anterior e a próxima aplicação retoma dessa migração`. O 422 não é tentado de novo.
- R-7 **409** (módulo sendo aplicado por outro pod, trava perdida, migração aplicada com outro conteúdo, volta sem `down`) e **403**: saem com código 1, levam a mensagem do Konecty e não são tentados de novo. No 403 de `passo script exige admin`, a mensagem acrescenta `; migração com script exige token de admin`.
- R-8 **Leitura do registro recusada** (4xx em `GET /api/modules` na conferência do R-5): código 1, `o Konecty recusou a leitura do registro de módulos (HTTP <n>): <mensagem>; nada foi gravado`, sem nova tentativa; 5xx e rede seguem o retry. Acrescentada na qualidade, depois da demo aprovada, a pedido da homologação.
- N-1 Nunca aplicar uma migração diferente da que foi montada: o conteúdo do módulo entra no `sha256Total`, e um artefato alterado depois do `montar` sai com código 2 sem chamar o Konecty.
- N-2 Nunca mudar o hash de um artefato sem módulo, porque artefatos já publicados nas imagens `metas-<cliente>` deixariam de aplicar.
- N-3 Nunca executar migração no CLI: quem executa é o Konecty. O token não vai para log nem para mensagem.
- N-4 Nunca dizer "nada foi gravado" num 422, porque as metas foram gravadas.

## Reuso
- `KonectySdkPython/lib/services/admin.py:292` `apply_meta_bulk(module=…)` e `list_modules()` (#31): reaproveitar, sem mudar o SDK.
- `KonectySdkPython/lib/feature_types/modules.py` `MetaModule`: tipo do que o `montar` grava.
- `KonectySdkPython/cli/metas/montar.py:133` `montar_metas` / `:406` manifesto e `sha256_total`: ponto de extensão do módulo.
- `KonectySdkPython/cli/metas/artefato.py` `ler_artefato`, `sha256_total`, `escrever_tar`: `module.json` opcional.
- `KonectySdkPython/cli/metas/aplicar.py` `aplicar`, `chamar_com_retry`, `erro_do_lote`: estender para o plano do módulo, os 403/409/422 e o critério de nada a fazer.
- `KonectySdkPython/cli/metas/erros.py`: criar `MigracaoFalhouError` (422), porque `LoteRecusadoError` promete que nada foi gravado.
- `tests/cli_metas/` (`apoio_metas.py`, stub server do `conftest.py`): testes da entrega.

## Fora de escopo
- `metas deriva` mostrar migrações pendentes: fica como está (dryRun sem `module`). Sugestão de task própria no fecho.
- Placeholders `__X__` dentro das migrações: não são resolvidos.
- Comando de CLI para listar o registro (`GET /api/modules`): a demo usa `list_modules()` do SDK.
- SDK TypeScript: não tem `metas montar/aplicar` (o CLI `konecty` tem `doc`, `export`, `login` e `type`), então não há o que espelhar. O SDK Python não muda.
- konecty-k8s: o Job continua com o mesmo comando, e o README dele ganha a nota sobre o 403 de script num PR à parte, se o autor quiser.

## Já decidido
- `module: {name, version, migrations}` no `POST /api/document`, migração declarativa ou script, metas primeiro — escritorio-virtual-brain/wiki/decisoes/versao-de-metas-e-migracoes-por-modulo.md (17/12/2026)
- Script de migração só com admin (403 `migração <id>: passo script exige admin`); erro de migração genérico — idem, #6352 (18/12/2026)
- 409 de trava perdida; toda migração idempotente — idem, #6359 (18/12/2026)
- Formato `metas-<modulo>/module.json` + `migrations/` (`.json` com up/down, `.js`, `.down.js`) proposto na demo do DBM — wiki/aplicacao/ciclo-cli-konecty-cli-envia-modulo-e-migracoes.md (17/12/2026)

## Decisões provisórias (noite autônoma, sem entrevista)
- P-1 O módulo viaja no artefato (R-3), e não numa pasta ao lado, porque o Job só recebe `/metas` da imagem `metas-<cliente>`.
- P-2 A versão vem do `module.json`, não do `versao` do `metadados.yaml` nem da tag da imagem.
- P-3 Código 3 para o 422 (R-6), para o Job distinguir "metas gravadas, migração pendente" de "nada gravado".
- P-4 Com módulo, todos os itens vão no apply (R-4).
- P-5 Não há flag nova de plano: as pendentes aparecem no log do dryRun, que o `aplicar` já faz.

## Respostas do autor
- P: empilhar sobre o #31 ainda em rascunho? → R: "Pode empilhar"
- P: parar para aprovar a spec? → R: "Seguir até a demo"
- P: a demo da rodada 1 (e as decisões provisórias P-1 a P-5) está aprovada? → R: "6404, 6015, 6408, 6325, 6326, 6111 aprovados" (21/12/2026)

## Roteiro da demo
Konecty local (worktree da ponta da pilha `feat/6323-historico-no-apply`, Mongo efêmero), porta 4510, PAT `metaApply` como a do Job. Pacote fictício `modulo-demo` com o documento `DemoItem`.
1. Estado vazio: `list_modules()` → não há `modulo-demo` no registro.
2. Mantenedor roda `metas montar` com `module.json` `1.0.0` e `0001-indice-por-nivel.json` (`createIndex`) e `0002-nivel-padrao.json` (`updateMany`) → `… módulo modulo-demo 1.0.0 (2 migrações)`; o artefato tem `module.json`.
3. Job roda `metas aplicar` → log `dryRun: módulo modulo-demo 1.0.0: pendentes 0001-indice-por-nivel, 0002-nivel-padrao`; final `… módulo=modulo-demo@1.0.0 migrações=0001-indice-por-nivel,0002-nivel-padrao`, código 0; o registro mostra `1.0.0` `ok` (o índice `level_1` criado pela 0001 é o que faz a 0003 falhar no passo 5).
4. Reaplicar o mesmo artefato → `aplicados=0 …`, `pendentes nenhuma`, código 0.
5. Versão `1.1.0` com `0003-codigo-unico.json` (`createIndex` de `code` com o nome `level_1`, que já existe com outra chave) → código 3, `Erro: metas aplicadas; migração 0003-codigo-unico falhou…; o módulo fica na versão anterior…`; o registro mostra `1.0.0` `falhou em 0003-codigo-unico`.
6. Artefato alterado depois do `montar` (migração editada) → código 2, `sha256 do artefato não confere…`, e nenhuma chamada ao Konecty.
7. Permissão negada: versão `1.2.0` sem a `0003` e com `0004-script.js` → código 1, `… passo script exige admin; migração com script exige token de admin`.
