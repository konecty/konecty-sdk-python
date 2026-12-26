"""`metas aplicar`: leva um artefato a um tenant pela API, sem Mongo (MBD-06, 08, 09).

1. confere o sha256 do artefato e o `ambiente` do manifesto contra `TENANT_ENV` (código 2);
2. faz o `dryRun` do lote (`hookMode: 'replace'`, o artefato traz o documento completo) com o
   `namespacePatch` de identidade (`namespace.json` mais `metadataVersion`). O PAT não lê o
   Namespace: quem diz se ele muda é o `plan.namespace.keys` do core (AD-MBD-003);
3. sem item a criar ou alterar e com `plan.namespace.keys` vazio, termina com `aplicados=0`;
4. senão envia só os documentos criados ou alterados, com `hookMode: 'replace'` e o
   `namespacePatch` mais `metadataAplicacao` (data, quem aplicou, commit), `deleteRemoved` nunca;
5. 5xx ou falha de rede: 3 novas tentativas, depois de 5, 15 e 45 s;
6. 400: os erros vêm mapeados para o `_id` e o arquivo de origem (código 1).

Com `module.json` no artefato (task 6325), o `module` vai no dryRun e na aplicação, o log mostra
as migrações pendentes e a desfazer, e a aplicação leva **todos** os itens: o Konecty monta o
registro do módulo a partir dos `items`. Só não aplica quando nada muda e o registro
(`GET /api/modules`) já tem o módulo nessa versão, `ok`. 422 de migração ou
índice de busca que falhou sobe como `MigracaoFalhouError`; 403, 409 e o 422 anterior à gravação (Mongo sem
mongot) sobem como `LoteRecusadoError`. Nenhum se tenta de novo.

Meta alterada no tenant (#6324): com módulo, o dryRun traz `plan.tenantChanged`, as metas que o tenant
mudou desde a última aplicação do módulo e que o artefato sobrescreveria. Cada uma sai no log, e a
aplicação só segue quando todas vêm em `sobrescrever` (`--sobrescrever <_id>`), que vai ao Konecty como
`overwrite`; senão sobe `AlteradoNoTenantError` antes de gravar. O 409 `TENANT_CHANGED` da aplicação (o
tenant editou entre o dryRun e a aplicação) sobe igual.

O token vai só no header `Authorization` do `KonectyClient`: nunca em log nem em mensagem.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence

from ...lib.exceptions import KonectyMetaBulkError
from .artefato import Artefato, ler_artefato, sha256_documento
from ...lib.feature_types.modules import TENANT_CHANGED
from .erros import AlteradoNoTenantError, AplicacaoRecusadaError, LoteRecusadoError, MigracaoFalhouError

logger = logging.getLogger("konecty.cli.metas.aplicar")

ESPERAS_PADRAO = (5.0, 15.0, 45.0)
_INDICE_EM_DETALHE = re.compile(r"index (\d+)")

Dormir = Callable[[float], Awaitable[Any]]

@dataclass
class ResultadoAplicacao:
    aplicados: int
    criados: List[str] = field(default_factory=list)
    atualizados: List[str] = field(default_factory=list)
    versao_gravada: bool = False
    preserved_hooks: Dict[str, List[str]] = field(default_factory=dict)
    hooks_removidos: Dict[str, List[str]] = field(default_factory=dict)
    #: `<name>@<version>` quando o artefato traz módulo.
    modulo: Optional[str] = None
    #: Migrações que rodaram, em ordem; a volta sai como `<id> (down)`.
    migracoes: List[str] = field(default_factory=list)


# --------------------------------------------------------------------------- guardas


def conferir_artefato(artefato: Artefato, tenant_env: Optional[str]) -> None:
    """sha256 e ambiente. Falha com `AplicacaoRecusadaError` antes de qualquer chamada."""
    if not artefato.sha256_confere():
        raise AplicacaoRecusadaError("sha256 do artefato não confere com o manifesto (sha256Total)")
    documentos = artefato.manifesto.get("documentos") or {}
    divergentes = [str(i["_id"]) for i in artefato.itens if documentos.get(str(i["_id"])) != sha256_documento(i)]
    if divergentes or len(documentos) != len(artefato.itens):
        raise AplicacaoRecusadaError(
            f"sha256 por documento não confere com o manifesto: {', '.join(divergentes) or 'contagem diferente'}"
        )
    if not tenant_env:
        raise AplicacaoRecusadaError("TENANT_ENV não definido: o ambiente do tenant é obrigatório")
    ambiente = artefato.manifesto.get("ambiente")
    if ambiente != tenant_env:
        raise AplicacaoRecusadaError(f"artefato de ambiente '{ambiente}' recusado no tenant de ambiente '{tenant_env}'")


# --------------------------------------------------------------------------- chamadas


def _reprovavel(erro: KonectyMetaBulkError) -> bool:
    return erro.status == 0 or erro.status >= 500


#: Depois de uma chamada que só lê (dryRun, registro de módulos).
NADA_GRAVADO = "nada foi gravado"
#: Depois da aplicação sem resposta: o 5xx pode ser do gateway, com o Konecty já tendo gravado.
GRAVACAO_INCERTA = "não dá para saber se o lote foi gravado: confira as metas com `metas deriva`"
#: Com módulo, as metas são gravadas antes das migrações, e o registro diz a versão e o status.
GRAVACAO_INCERTA_MODULO = f"{GRAVACAO_INCERTA} e o módulo em `GET /api/modules`"


async def chamar_com_retry(
    chamada: Callable[[], Awaitable[Dict[str, Any]]],
    descricao: str,
    esperas: Sequence[float],
    dormir: Dormir,
    ao_esgotar: str = NADA_GRAVADO,
) -> Dict[str, Any]:
    """Tenta de novo em 5xx ou falha de rede, uma vez por item de `esperas`. `ao_esgotar` diz, no erro, o que
    se sabe da gravação: o padrão só vale para chamada que não grava."""
    tentativas = len(esperas) + 1
    for numero in range(1, tentativas + 1):
        try:
            return await chamada()
        except KonectyMetaBulkError as erro:
            if not _reprovavel(erro):
                raise
            situacao = "sem resposta" if erro.status == 0 else f"HTTP {erro.status}"
            if numero == tentativas:
                raise LoteRecusadoError(
                    f"{descricao}: {situacao} depois de {tentativas} tentativas; {ao_esgotar}"
                ) from erro
            espera = esperas[numero - 1]
            logger.warning("%s: %s; nova tentativa em %ss (%d/%d)", descricao, situacao, espera, numero, tentativas)
            await dormir(espera)
    raise AssertionError("inalcançável")


#: O 403 do Konecty (#6352) quando o plano rodaria uma migração `script` com PAT `metaApply`.
_SCRIPT_EXIGE_ADMIN = "passo script exige admin"
#: O que o CLI acrescenta à mensagem: a saída é trocar de token, não mexer no pacote.
DICA_SCRIPT = "migração com script exige token de admin"
#: O que vale depois do 422 de uma migração: a que falhou volta no próximo apply.
DICA_422 = "o módulo fica na versão anterior e a próxima aplicação retoma dessa migração"
#: O mesmo para o 422 de um índice de busca (Konecty #6481), que para o módulo antes das migrações.
DICA_422_INDICE = "o módulo fica na versão anterior e a próxima aplicação retoma desse índice"
#: Como o Konecty começa o 422 de um lote que já passou da gravação ou dos `down`. Sem um destes, a
#: recusa veio antes de gravar (meta com `searchIndexes` num Mongo sem mongot, também no dryRun).
_INICIOS_422_PARCIAL = ("metas aplicadas;", "metas não aplicadas;")
_INICIO_422_INDICE = "metas aplicadas; índice "
#: O que fazer com a meta alterada no tenant: decidir, meta a meta, sobrescrever.
DICA_SOBRESCREVER = "para sobrescrever, rode de novo com --sobrescrever"


def _mensagens(erro: KonectyMetaBulkError) -> str:
    """As mensagens do Konecty numa linha; sem nenhuma, o status."""
    mensagens = "; ".join(str(e.get("message", e)) if isinstance(e, dict) else str(e) for e in erro.errors)
    return mensagens or f"HTTP {erro.status}"


def erro_do_lote(
    erro: KonectyMetaBulkError, enviados: List[str], origens: Dict[str, List[str]], *, com_modulo: bool = False
) -> Exception:
    """O erro do lote. 400 com cada erro apontando o `_id` e o arquivo de origem; 422 depois de
    gravar vira `MigracaoFalhouError`, e antes de gravar, `LoteRecusadoError`; 403 de script ganha a dica do token de admin."""
    if erro.status == 422:
        mensagem = _mensagens(erro)
        if not mensagem.startswith(_INICIOS_422_PARCIAL):
            return LoteRecusadoError(f"o Konecty recusou o lote de metas (HTTP 422): {mensagem}; nada foi gravado")
        if not com_modulo:
            return MigracaoFalhouError(mensagem)
        dica = DICA_422_INDICE if mensagem.startswith(_INICIO_422_INDICE) else DICA_422
        return MigracaoFalhouError(f"{mensagem}; {dica}")
    if erro.status == 409 and erro.errors and all(isinstance(e, dict) and e.get("code") == TENANT_CHANGED for e in erro.errors):
        return AlteradoNoTenantError(f"o Konecty recusou o lote de metas (HTTP 409): {_mensagens(erro)}; nada foi gravado")
    if erro.status in (403, 409):
        mensagem = _mensagens(erro)
        if _SCRIPT_EXIGE_ADMIN in mensagem:
            mensagem = f"{mensagem}; {DICA_SCRIPT}"
        return LoteRecusadoError(f"o Konecty recusou o lote de metas (HTTP {erro.status}): {mensagem}")
    linhas: List[str] = []
    for item in erro.errors:
        if not isinstance(item, dict):
            linhas.append(str(item))
            continue
        indice = item.get("index")
        caminho = item.get("path", "")
        if not isinstance(indice, int):
            detalhe = str(item.get("details", ""))
            achado = _INDICE_EM_DETALHE.search(detalhe)
            indice = int(achado.group(1)) if achado else None
            if not caminho and "path:" in detalhe:
                caminho = detalhe.split("path:", 1)[1].strip()
        if isinstance(indice, int) and 0 <= indice < len(enviados):
            meta_id = enviados[indice]
            origem = " + ".join(origens.get(meta_id) or ["?"])
            linhas.append(f"{meta_id} ({origem}): {caminho} {item.get('message', '')}".strip())
        else:
            linhas.append(f"{caminho} {item.get('message', '')}".strip())
    detalhe = "; ".join(linhas) or f"HTTP {erro.status}"
    return LoteRecusadoError(f"o Konecty recusou o lote de metas (HTTP {erro.status}): {detalhe}")


# --------------------------------------------------------------------------- versão


async def quem_aplica(client: Any) -> str:
    try:
        info = await client.info()
    except Exception:  # noqa: BLE001
        return "desconhecido"
    usuario = info.get("user") if isinstance(info, dict) else None
    return str(usuario.get("_id")) if isinstance(usuario, dict) and usuario.get("_id") else "desconhecido"


def versao_do_artefato(artefato: Artefato) -> Dict[str, Any]:
    """A identidade do artefato. Estável: aplicar o mesmo artefato de novo dá o mesmo valor."""
    m = artefato.manifesto
    return {
        "cliente": m.get("cliente"),
        "versaoCliente": m.get("versaoCliente"),
        "base": m.get("base"),
        "sha256": m.get("sha256Total"),
        "ambiente": m.get("ambiente"),
    }


def aplicacao(aplicado_por: str, origem: Optional[str], agora: datetime) -> Dict[str, Any]:
    """Quando, por quem e de qual commit. Fica fora do `metadataVersion` para não sujar o dryRun."""
    dados: Dict[str, Any] = {
        "aplicadoEm": agora.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "aplicadoPor": aplicado_por,
    }
    if origem:
        dados["origem"] = origem
    return dados


# --------------------------------------------------------------------------- módulo


def _lista(ids: Sequence[str]) -> str:
    return ", ".join(ids) or "nenhuma"


def logar_plano_do_modulo(plano_modulo: Dict[str, Any]) -> None:
    pendentes = [str(i) for i in plano_modulo.get("pending") or []]
    desfazer = [str(i) for i in plano_modulo.get("undo") or []]
    linha = f"dryRun: módulo {plano_modulo.get('name')} {plano_modulo.get('version')}: pendentes {_lista(pendentes)}"
    if desfazer:
        linha += f"; a desfazer {_lista(desfazer)}"
    logger.info(linha)


def recusar_alteradas_no_tenant(alteradas: Sequence[Dict[str, Any]], sobrescrever: Sequence[str]) -> None:
    """Loga cada meta alterada no tenant e recusa as que não vieram em `sobrescrever`."""
    for mudanca in alteradas:
        logger.warning(
            "dryRun: %s alterado no tenant desde %s em %s",
            mudanca.get("_id"),
            mudanca.get("since"),
            ", ".join(mudanca.get("keys") or []),
        )
    decididas = set(sobrescrever)
    pendentes = [m for m in alteradas if str(m.get("_id")) not in decididas]
    if not pendentes:
        return
    metas = "; ".join(
        f"{m.get('_id')} ({', '.join(m.get('keys') or [])}, desde {m.get('since')})" for m in pendentes
    )
    opcoes = " ".join(f"--sobrescrever {m.get('_id')}" for m in pendentes)
    raise AlteradoNoTenantError(
        f"metas alteradas no tenant desde a última aplicação do módulo: {metas}; {DICA_SOBRESCREVER} "
        f"({opcoes}); nada foi gravado"
    )


async def modulo_em_dia(client: Any, modulo: Dict[str, Any], esperas: Sequence[float], dormir: Dormir) -> bool:
    """O registro já tem o módulo nesta versão e `ok`? Só então reaplicar não muda nada.

    Um 4xx da leitura (PAT sem `metaApply`, sessão vencida) sobe como `LoteRecusadoError`: só o
    dryRun rodou até aqui, então nada foi gravado.
    """
    try:
        registro = await chamar_com_retry(client.list_modules, "leitura do registro de módulos", esperas, dormir)
    except KonectyMetaBulkError as erro:
        raise LoteRecusadoError(
            f"o Konecty recusou a leitura do registro de módulos (HTTP {erro.status}): {_mensagens(erro)}; nada foi gravado"
        ) from None
    achado = next((m for m in registro if m.get("name") == modulo["name"]), None)
    return bool(achado) and achado.get("version") == modulo["version"] and achado.get("status") == "ok"


def migracoes_aplicadas(resposta: Dict[str, Any]) -> List[str]:
    aplicadas = (resposta.get("module") or {}).get("migrations") or []
    return [m["id"] if m.get("direction") != "down" else f"{m['id']} (down)" for m in aplicadas]


# --------------------------------------------------------------------------- aplicar


async def aplicar(
    pasta: Path,
    client: Any,
    *,
    tenant_env: Optional[str],
    origem: Optional[str] = None,
    sobrescrever: Sequence[str] = (),
    esperas: Sequence[float] = ESPERAS_PADRAO,
    dormir: Optional[Dormir] = None,
    agora: Optional[Callable[[], datetime]] = None,
) -> ResultadoAplicacao:
    dormir = dormir or asyncio.sleep
    artefato = ler_artefato(Path(pasta))
    conferir_artefato(artefato, tenant_env)
    origens: Dict[str, List[str]] = artefato.manifesto.get("origens") or {}
    todos = [str(item["_id"]) for item in artefato.itens]
    por_id = artefato.por_id
    patch_identidade = {**artefato.namespace, "metadataVersion": versao_do_artefato(artefato)}
    modulo = artefato.modulo

    try:
        simulado = await chamar_com_retry(
            lambda: client.apply_meta_bulk(
                artefato.itens, dry_run=True, hook_mode="replace", namespace_patch=patch_identidade, module=modulo
            ),
            "dryRun do lote",
            esperas,
            dormir,
        )
    except KonectyMetaBulkError as erro:
        raise erro_do_lote(erro, todos, origens, com_modulo=modulo is not None) from None

    plano = simulado.get("plan") or {}
    criados = sorted(plano.get("created") or [])
    atualizados = sorted(str(u.get("_id")) for u in plano.get("updated") or [])
    hooks_removidos = plano.get("hooksRemoved") or {}
    logger.info(
        "dryRun: %d criados, %d alterados, %s iguais", len(criados), len(atualizados), plano.get("unchanged", "?")
    )
    if hooks_removidos:
        logger.warning("dryRun: hooks que o artefato remove: %s", hooks_removidos)

    chaves_namespace = sorted((plano.get("namespace") or {}).get("keys") or [])
    if chaves_namespace:
        logger.info("dryRun: Namespace muda em %s", ", ".join(chaves_namespace))

    plano_modulo = simulado.get("module") or {}
    if modulo is not None:
        logar_plano_do_modulo(plano_modulo)
    recusar_alteradas_no_tenant(plano.get("tenantChanged") or [], sobrescrever)

    mudados = criados + atualizados
    resultado = ResultadoAplicacao(
        aplicados=0,
        criados=criados,
        atualizados=atualizados,
        hooks_removidos=hooks_removidos,
        modulo=f"{modulo['name']}@{modulo['version']}" if modulo is not None else None,
    )
    nada_no_modulo = modulo is None or (
        not plano_modulo.get("pending")
        and not plano_modulo.get("undo")
        and await modulo_em_dia(client, modulo, esperas, dormir)
    )
    if not mudados and not chaves_namespace and nada_no_modulo:
        logger.info("aplicados=0: o tenant já está no artefato %s", artefato.manifesto.get("sha256Total"))
        return resultado

    # Com módulo vão todos os itens: o registro do módulo lista as metas que o request trouxe.
    # Sem módulo, só os mudados; o lote recusa `items` vazio, então vai um documento igual (no-op).
    enviados = sorted(todos) if modulo is not None else (sorted(mudados) or [todos[0]])
    momento = (agora or (lambda: datetime.now(timezone.utc)))()
    patch_namespace = {
        **patch_identidade,
        "metadataAplicacao": aplicacao(await quem_aplica(client), origem, momento),
    }
    try:
        resposta = await chamar_com_retry(
            lambda: client.apply_meta_bulk(
                [por_id[meta_id] for meta_id in enviados],
                hook_mode="replace",
                namespace_patch=patch_namespace,
                module=modulo,
                overwrite=sorted(set(sobrescrever)) or None,
            ),
            "aplicação do lote",
            esperas,
            dormir,
            ao_esgotar=GRAVACAO_INCERTA if modulo is None else GRAVACAO_INCERTA_MODULO,
        )
    except KonectyMetaBulkError as erro:
        raise erro_do_lote(erro, enviados, origens, com_modulo=modulo is not None) from None

    resultado.aplicados = len(mudados)
    resultado.versao_gravada = True
    resultado.preserved_hooks = resposta.get("preservedHooks") or {}
    resultado.migracoes = migracoes_aplicadas(resposta)
    for aviso in resposta.get("warnings") or []:
        logger.warning("Konecty: %s", aviso)
    if resultado.preserved_hooks:
        logger.info("preservedHooks: %s", resultado.preserved_hooks)
    logger.info(
        "aplicados=%d (criados=%d, alterados=%d), metadataVersion=%s",
        resultado.aplicados,
        len(criados),
        len(atualizados),
        artefato.manifesto.get("sha256Total"),
    )
    return resultado
