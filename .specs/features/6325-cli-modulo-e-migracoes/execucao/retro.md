# Retro · 6325 CLI · konecty-cli metas instala o módulo com as migrações

## Tempo (do marcos.tsv)

| Trecho | De → até (UTC, 21/12/2026) | Duração |
|---|---|---|
| Reserva, aviso e spec provisória | 20:27 → 20:31 | 4 min |
| Construção até o roteiro verde | 20:36 → 20:38 | 3 min |
| Demo e PR em rascunho | 20:38 → 20:41 | 3 min |
| Espera da homologação (noite autônoma) | 20:41 → 22:22 | 1 h 41 min |
| Qualidade (testes, correção do 4xx, mutantes) | 22:22 → 22:31 | 9 min |
| Obrigações (docs, skill, changelog, e2e) | 22:31 → 22:32 | 1 min |
| Julgador, passada 1 | 22:32 → 22:34 | 2 min |
| PR pronto | 22:34 → 22:35 | 1 min |

Os marcos até o `pr-rascunho` foram gravados em sequência no fim de cada passo, e o trabalho real
da spec ao roteiro levou mais do que os minutos mostram: o relógio mede quando o marco foi escrito,
não quando o passo começou. A espera pela aprovação domina o ciclo.

## O que funcionou

- Subir um Konecty real (Mongo efêmero, worktree da ponta da pilha) dentro do roteiro: a demo e o
  julgador rodaram o mesmo script, e o 403 de script e o 422 vieram do servidor de verdade.
- Medir com mutantes as linhas de uma expressão: dois sobreviveram (`version` e `undo` no critério de
  nada a fazer), porque o `metadataVersion` do Namespace já forçava a aplicação. Os dois testes novos
  cobrem o caso em que o Namespace está em dia e o registro não.
- Julgador limpo na primeira passada.

## O que custou tempo

- O falso do Konecty lia o corpo da requisição duas vezes (`can_read_body` fica falso no aiohttp
  depois da primeira leitura) e o pytest ficou pendurado em retry com espera real até o timeout.
- O tratamento do 4xx no `list_modules` só apareceu depois da demo, na lista do que verificar à mão.
- Brain compartilhado entre sessões na mesma pasta: um `git add -A wiki` levou para o commit
  `7addb4c` a edição ainda não commitada de outra sessão (B1a, #6408). O conteúdo estava certo e
  ficou no `main`; a mensagem do commit é a do CLI.

## O que o repo cobrou além da entrega

- `docs/cli-metas.md`, a skill `.cursor/skills/konecty-sdk-python/` e o changelog.
- Justificar a paridade com o SDK TypeScript (não há `metas aplicar` lá).

## Sugestões de melhoria do processo

1. **`ciclo`, passo 8.1 (registro no cérebro):** commitar só os arquivos tocados
   (`git commit -- <arquivos>`), nunca `git add -A`, e conferir `git status` antes. Brains
   compartilhados recebem edições de várias sessões na mesma pasta.
2. **`spec`, passo 3 (varredura "valor estranho"):** para cada chamada nova de leitura que a entrega
   faz antes da escrita, perguntar o que acontece num 4xx dela. Aqui virou a R-8 só na qualidade.
3. **`ciclo`, passo 5 (qualidade):** rodar a primeira execução de testes novos com `timeout` e
   `-x`, porque um falso que quebra pode cair num retry com espera real e travar a sessão.
4. **`ciclo`, passo 5:** registrar no marco `qualidade` o número de mutantes, como aqui, para o
   julgador comparar com a sua própria amostra.

Quais destas viram PR no `konecty/fastk`?

## Ambiente desligado

Removida a worktree destacada do Konecty no scratchpad
(`git -C ~/dev/konecty/Konecty worktree remove --force`). Nenhum `konecty_local.mjs` nem roteiro
no ar, e as portas 4510 e 4511 estão livres.
