# `konecty-cli metas`: módulo e migrações

## Resumo

O repositório de metadado pode declarar um **módulo** (`module.json` com nome e versão) e uma pasta
`migrations/`. O `metas montar` leva os dois para o artefato e o `metas aplicar` envia o campo
`module` do `POST /api/document`, que o Konecty usa para registrar o módulo e rodar as migrações
pendentes (task 6325 do Hub).

## O que mudou

- `KonectySdkPython/cli/metas/modulo.py`: leitura e validação de `module.json` e `migrations/`
  (`.json` com `up`/`down`, `.js` e `.down.js`).
- Artefato: `module.json` opcional, `manifesto.modulo` e `sha256Total` com o módulo quando ele existe.
  Artefato sem módulo mantém o hash de antes.
- `metas aplicar`: `module` no dryRun e na aplicação, todos os itens quando há módulo, log das
  migrações pendentes e a desfazer, `aplicados=0` só com o registro (`GET /api/modules`) em dia,
  código 3 no 422 de migração ou índice que falhou (código 1 se a recusa vem antes de gravar), 403 e 409 sem nova tentativa, dica de token de admin no 403 de migração `script`
  e mensagem (código 1) quando a leitura do registro é recusada.
- Documentação em `docs/cli-metas.md` e na skill.

## Impacto técnico

O SDK (`apply_meta_bulk`, `list_modules`) não muda. Só Python: o SDK TypeScript não tem CLI de metadado.
Requer um Konecty com `module` no `POST /api/document` (konecty/Konecty#1052).
