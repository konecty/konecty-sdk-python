"""Erros do `konecty-cli metas`."""

from __future__ import annotations


class MetasInvalidasError(Exception):
    """A árvore de metas, o delta ou o artefato não monta. A mensagem nomeia o arquivo de origem."""


class AplicacaoRecusadaError(Exception):
    """O artefato não pode ir para este tenant (sha256 ou ambiente). Nada foi enviado ao Konecty."""


class LoteRecusadoError(Exception):
    """O Konecty recusou o lote ou não respondeu depois das tentativas. Na recusa, o lote é transacional e
    nada foi gravado. Sem resposta na aplicação, não dá para saber: a mensagem diz como conferir."""


class MigracaoFalhouError(Exception):
    """O Konecty parou no meio do lote (422): uma migração do módulo ou um índice de busca falhou. Ao
    contrário do `LoteRecusadoError`, algo pode ter sido gravado, e a mensagem do Konecty diz se as metas
    entraram. Com módulo, ele fica na versão anterior e o próximo apply retoma do que falhou."""
