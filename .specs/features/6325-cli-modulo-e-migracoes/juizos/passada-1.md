# Passada 1 — limpo

Commit julgado: 49c2cf2

## Portões
- Cobertura do diff: 100% (178/178 linhas; ramos 64/64; backend 100%, frontend não se aplica), comando do marco `qualidade` repetido (coverage --branch --source=KonectySdkPython/cli/metas sobre tests/cli_metas, 798 testes verdes; cobertura-do-diff.py contra origin/feat/6098-module-migrations). Sem pragma de exclusão no diff.
- E2E: `scripts/e2e/6325_cli_modulo.py` — verde (24 s, porta 4511, Mongo efêmero e Konecty real), passos do roteiro cobertos 7/7, cada um com valor e código de saída conferidos. O repo não tem config de e2e; o script é o executor, aceito pelo autor.
- Mutação de verificação (revertida, árvore limpa): tirar `undo` do critério de nada a fazer, enviar só os mudados com módulo e ignorar `status == ok` no registro derrubam cada um um teste.

## Bloqueia
Nenhum.

## Refatorar
Nenhum.

## Conferido sem achado
- Regras: R-1/R-2 `modulo.py:44-122`; R-3 `artefato.py:61-70,87-90`, `montar.py:386-418`; R-4 `aplicar.py:285-286`; R-5 `aplicar.py:264-267` e `modulo_em_dia`; R-6 `aplicar.py:128-129`, `comandos.py:176-178`; R-7 `aplicar.py:130-134` (sem retry: `_reprovavel` só 0 e 5xx); R-8 `aplicar.py:modulo_em_dia`; N-1 `artefato.py:87-90`; N-2 `sha256_total` sem módulo; N-3 nenhuma execução no CLI, token só no client; N-4 mensagem do 422 sem "nada foi gravado". Cada uma tem teste em `tests/cli_metas/test_modulo.py` e `test_aplicar_modulo.py`.
- Reuso: `apply_meta_bulk(module=)`, `list_modules()`, `MetaModule`, `sha256_total`, `escrever_tar`, `chamar_com_retry`, `erro_do_lote` usados; `MigracaoFalhouError` criado como a spec manda.
- Permissão: 403 de script e 409 saem com código 1 e a dica de admin; o CLI não decide acesso.
- Cérebro: sem brain declarado (repo de plataforma, `.agents/repo.json` sem `brains`); decisões lidas na seção "Já decidido" da spec.
- Ofício: SOLID, DRY, KISS, YAGNI e testes em `modulo.py`, `aplicar.py`, `artefato.py`, `montar.py`, `comandos.py`, `erros.py` e nos dois arquivos de teste. As regras de formato repetem as do servidor de propósito (para citar o arquivo), declarado no docstring. Observação sem custo nomeado, fora do parecer: `montar.py` tem `modulo is not None and modulo_bytes is not None` redundante.
- Design e cadastro: entrega sem tela. Registros: `docs/cli-metas.md`, `.cursor/skills/konecty-sdk-python/SKILL.md`, `docs/changelog/README.md` e a entrada nova; SDK TypeScript justificado na spec como sem `metas`.
