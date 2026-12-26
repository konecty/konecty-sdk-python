"""Task 6325: `metas aplicar` com módulo (R-4 a R-7, N-3, N-4) contra um Konecty falso por HTTP.

O falso estende o do T18 com o contrato do módulo no Konecty (`moduleApply.ts`): o dryRun devolve
`module: {name, version, pending, undo}`; a aplicação grava as metas, roda as pendentes e devolve
`module.migrations: [{id, direction}]`; uma migração que falha dá 422 com as metas já gravadas;
`GET /api/modules` devolve o registro.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
import pytest_asyncio
from aiohttp import web
from apoio_metas import TOKEN, KonectyFalso, escrever
from click.testing import CliRunner

from KonectySdkPython.cli import cli
from KonectySdkPython.cli.metas.aplicar import (
    DICA_422,
    DICA_422_INDICE,
    DICA_SCRIPT,
    DICA_SOBRESCREVER,
    aplicar,
    erro_do_lote,
)
from KonectySdkPython.cli.metas.erros import AlteradoNoTenantError, LoteRecusadoError, MigracaoFalhouError
from KonectySdkPython.cli.metas.montar import montar
from KonectySdkPython.lib.client import KonectyClient
from KonectySdkPython.lib.exceptions import KonectyMetaBulkError

INDICE = [{"createIndex": {"document": "Product", "keys": {"level": 1}}}]


class KonectyComModulo(KonectyFalso):
    def __init__(self) -> None:
        super().__init__()
        #: nome → {name, version, status, aplicadas: [ids]}
        self.registro: Dict[str, Dict[str, Any]] = {}
        self.falhar_em: Optional[str] = None
        #: Como o Konecty da pilha (#6352): migração `script` pendente com PAT dá 403.
        self.exigir_admin = False
        #: (status, corpo) devolvido na aplicação, antes de gravar (409 de trava, por exemplo).
        self.recusa: Optional[tuple] = None
        #: Status devolvidos em ordem pelo `GET /api/modules` antes de responder.
        self.falhas_registro: List[int] = []
        #: Como o Konecty do #6324: `plan.tenantChanged` no dryRun e 409 TENANT_CHANGED na aplicação
        #: enquanto alguma não vier em `overwrite`.
        self.alteradas: List[Dict[str, Any]] = []
        #: Alteradas que só aparecem na aplicação (o tenant editou entre o dryRun e a aplicação).
        self.alteradas_depois_do_dry_run: List[Dict[str, Any]] = []
        self.app = web.Application()
        self.app.router.add_route("*", "/{tail:.*}", self._atender_modulo)

    @property
    def leituras_do_registro(self) -> int:
        return sum(1 for r in self.requisicoes if r["path"] == "/api/modules")

    def _plano_do_modulo(self, modulo: Dict[str, Any]) -> Dict[str, Any]:
        aplicadas = self.registro.get(modulo["name"], {}).get("aplicadas", [])
        ids = [m["id"] for m in modulo.get("migrations", [])]
        return {
            "name": modulo["name"],
            "version": modulo["version"],
            "pending": [i for i in ids if i not in aplicadas],
            "undo": [i for i in reversed(aplicadas) if i not in ids],
        }

    async def _atender_modulo(self, request: web.Request) -> web.Response:
        if request.path == "/api/modules":
            self.requisicoes.append({"method": request.method, "path": request.path, "json": None, "authorization": request.headers.get("Authorization")})
            if self.falhas_registro:
                return web.Response(text="Forbidden", status=self.falhas_registro.pop(0))
            return web.json_response(
                [{k: v for k, v in r.items() if k != "aplicadas"} for r in self.registro.values()]
            )
        corpo = await request.json() if request.can_read_body else None
        modulo = (corpo or {}).get("module")
        if request.path != "/api/document" or modulo is None:
            return self._responder(request, corpo)
        plano = self._plano_do_modulo(modulo)
        if corpo.get("dryRun"):
            resposta = self._responder(request, corpo)
            if resposta.status != 200:
                return resposta
            corpo_simulado = json.loads(resposta.body)
            corpo_simulado["plan"]["tenantChanged"] = self.alteradas
            return web.json_response({**corpo_simulado, "module": plano})
        sem_decisao = [
            a for a in self.alteradas + self.alteradas_depois_do_dry_run if a["_id"] not in (corpo.get("overwrite") or [])
        ]
        if sem_decisao:
            self.requisicoes.append({"method": "POST", "path": request.path, "json": corpo, "authorization": None})
            erros = [
                {
                    "code": "TENANT_CHANGED",
                    "message": f"{a['_id']}: alterado no tenant desde a última aplicação ({a['since']}) em "
                    f"{', '.join(a['keys'])}; envie overwrite {json.dumps([a['_id']])} para sobrescrever",
                }
                for a in sem_decisao
            ]
            return web.json_response({"success": False, "errors": erros}, status=409)
        if self.recusa is not None:
            self.requisicoes.append({"method": "POST", "path": request.path, "json": corpo, "authorization": None})
            status, texto = self.recusa
            return web.json_response(texto, status=status)
        scripts = [m["id"] for m in modulo.get("migrations", []) if m["id"] in plano["pending"] and isinstance(m["up"], dict)]
        if self.exigir_admin and scripts:
            self.requisicoes.append({"method": "POST", "path": request.path, "json": corpo, "authorization": None})
            return web.json_response({"success": False, "errors": [{"message": f"migração {scripts[0]}: passo script exige admin"}]}, status=403)
        resposta = self._responder(request, corpo)
        if resposta.status != 200:
            return resposta
        registro = self.registro.setdefault(modulo["name"], {"name": modulo["name"], "version": None, "status": "ok", "aplicadas": []})
        rodadas: List[Dict[str, str]] = []
        for migracao_id in plano["undo"]:
            registro["aplicadas"].remove(migracao_id)
            rodadas.append({"id": migracao_id, "direction": "down"})
        for migracao_id in plano["pending"]:
            if migracao_id == self.falhar_em:
                registro["status"] = f"falhou em {migracao_id}"
                return web.json_response(
                    {"success": False, "error": f"metas aplicadas; migração {migracao_id} falhou; detalhe no log do servidor"},
                    status=422,
                )
            registro["aplicadas"].append(migracao_id)
            rodadas.append({"id": migracao_id, "direction": "up"})
        registro.update(version=modulo["version"], status="ok")
        return web.json_response({**json.loads(resposta.body), "module": {"name": modulo["name"], "version": modulo["version"], "migrations": rodadas}})


@pytest_asyncio.fixture
async def konecty():
    falso = KonectyComModulo()
    runner = web.AppRunner(falso.app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    falso.base_url = f"http://127.0.0.1:{runner.addresses[0][1]}"
    try:
        yield falso
    finally:
        await runner.cleanup()


class Relogio:
    def __init__(self) -> None:
        self.esperas: List[float] = []

    async def __call__(self, segundos: float) -> None:
        self.esperas.append(segundos)


def client(konecty: KonectyFalso) -> KonectyClient:
    return KonectyClient(base_url=konecty.base_url, token=TOKEN)


def montar_modulo(repo: Path, base_dir: Path, saida: Path, versao: str, migracoes: Dict[str, Any]) -> Path:
    escrever(repo, "module.json", {"name": "modulo-demo", "version": versao})
    pasta = repo / "migrations"
    if pasta.is_dir():
        for arquivo in pasta.iterdir():
            arquivo.unlink()
    for nome, conteudo in migracoes.items():
        escrever(repo, f"migrations/{nome}", conteudo)
    montar(repo, "dev", saida, base_dir=base_dir, versao="v1.0.0")
    return saida


@pytest.fixture
def v1(repo_cliente: Path, base_dir: Path, tmp_path: Path) -> Path:
    return montar_modulo(
        repo_cliente, base_dir, tmp_path / "v1", "1.0.0", {"0001-indice.json": {"up": INDICE}, "0002-nivel.json": {"up": []}}
    )


def todos_os_ids(pasta: Path) -> List[str]:
    return sorted(i["_id"] for i in json.loads((pasta / "itens.json").read_text("utf-8")))


async def cli_aplicar(konecty: KonectyFalso, pasta: Path, *extra: str):
    return await asyncio.to_thread(
        CliRunner().invoke,
        cli,
        ["metas", "aplicar", str(pasta), "--url", konecty.base_url, *extra],
        env={"KONECTY_TOKEN": TOKEN, "TENANT_ENV": "dev"},
    )


# ------------------------------------------------------------------ R-4: o módulo vai junto


@pytest.mark.asyncio
async def test_dry_run_e_aplicacao_levam_o_module_do_artefato(
    konecty: KonectyComModulo, v1: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="konecty.cli.metas.aplicar"):
        resultado = await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())

    modulo = json.loads((v1 / "module.json").read_text("utf-8"))
    assert konecty.simulacoes[0]["module"] == modulo
    assert konecty.escritas[0]["module"] == modulo
    assert "dryRun: módulo modulo-demo 1.0.0: pendentes 0001-indice, 0002-nivel" in caplog.text
    assert "a desfazer" not in caplog.text
    assert resultado.modulo == "modulo-demo@1.0.0"
    assert resultado.migracoes == ["0001-indice", "0002-nivel"]
    assert konecty.registro["modulo-demo"]["status"] == "ok"


@pytest.mark.asyncio
async def test_com_modulo_a_aplicacao_leva_todos_os_itens(konecty: KonectyComModulo, v1: Path) -> None:
    """R-4: o Konecty monta o registro do módulo a partir dos `items`; com um só alterado, vão todos."""
    konecty.metas = {i["_id"]: i for i in json.loads((v1 / "itens.json").read_text("utf-8"))}
    konecty.metas["Product"] = {**konecty.metas["Product"], "name": "Antigo"}

    resultado = await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())

    assert [i["_id"] for i in konecty.escritas[0]["items"]] == todos_os_ids(v1)
    assert resultado.aplicados == 1
    assert resultado.atualizados == ["Product"]


@pytest.mark.asyncio
async def test_sem_modulo_nao_ha_module_nem_leitura_do_registro(
    konecty: KonectyComModulo, artefato_sem_modulo: Path
) -> None:
    resultado = await aplicar(artefato_sem_modulo, client(konecty), tenant_env="dev", dormir=Relogio())
    segunda = await aplicar(artefato_sem_modulo, client(konecty), tenant_env="dev", dormir=Relogio())

    assert all("module" not in r for r in konecty.simulacoes + konecty.escritas)
    assert konecty.leituras_do_registro == 0
    assert resultado.modulo is None and segunda.aplicados == 0


@pytest.fixture
def artefato_sem_modulo(repo_cliente: Path, base_dir: Path, tmp_path: Path) -> Path:
    montar(repo_cliente, "dev", tmp_path / "dist", base_dir=base_dir, versao="v1.0.0")
    return tmp_path / "dist"


# ------------------------------------------------------------------ R-5: nada a fazer


@pytest.mark.asyncio
async def test_reaplicar_com_o_registro_em_dia_nao_escreve(konecty: KonectyComModulo, v1: Path) -> None:
    await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())
    escritas = len(konecty.escritas)

    segunda = await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())

    assert len(konecty.escritas) == escritas
    assert segunda.aplicados == 0 and segunda.versao_gravada is False
    assert segunda.migracoes == []
    assert konecty.leituras_do_registro == 1


@pytest.mark.asyncio
async def test_versao_nova_sem_migracao_nova_aplica_para_gravar_a_versao(
    konecty: KonectyComModulo, v1: Path, repo_cliente: Path, base_dir: Path, tmp_path: Path
) -> None:
    await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())
    v11 = montar_modulo(
        repo_cliente, base_dir, tmp_path / "v11", "1.1.0", {"0001-indice.json": {"up": INDICE}, "0002-nivel.json": {"up": []}}
    )

    resultado = await aplicar(v11, client(konecty), tenant_env="dev", dormir=Relogio())

    assert resultado.versao_gravada is True and resultado.migracoes == []
    assert konecty.registro["modulo-demo"]["version"] == "1.1.0"


@pytest.mark.asyncio
async def test_registro_que_nao_esta_ok_aplica_de_novo(konecty: KonectyComModulo, v1: Path) -> None:
    await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())
    konecty.registro["modulo-demo"]["status"] = "falhou em 0003-x"

    resultado = await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())

    assert resultado.versao_gravada is True
    assert konecty.registro["modulo-demo"]["status"] == "ok"


@pytest.mark.asyncio
async def test_registro_em_outra_versao_aplica_mesmo_com_o_namespace_em_dia(konecty: KonectyComModulo, v1: Path) -> None:
    """O `metadataVersion` do Namespace confere, mas o registro ficou em outra versão: aplica."""
    await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())
    konecty.registro["modulo-demo"]["version"] = "0.9.0"

    resultado = await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())

    assert resultado.versao_gravada is True
    assert konecty.registro["modulo-demo"]["version"] == "1.0.0"


@pytest.mark.asyncio
async def test_migracao_a_desfazer_aplica_mesmo_com_o_resto_em_dia(konecty: KonectyComModulo, v1: Path) -> None:
    await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())
    konecty.registro["modulo-demo"]["aplicadas"].append("0009-sobra")

    resultado = await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())

    assert resultado.migracoes == ["0009-sobra (down)"]


@pytest.mark.asyncio
async def test_migracao_removida_e_desfeita_e_sai_como_down(
    konecty: KonectyComModulo, v1: Path, repo_cliente: Path, base_dir: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())
    sem_a_2 = montar_modulo(repo_cliente, base_dir, tmp_path / "v12", "1.2.0", {"0001-indice.json": {"up": INDICE}})

    with caplog.at_level(logging.INFO, logger="konecty.cli.metas.aplicar"):
        resultado = await aplicar(sem_a_2, client(konecty), tenant_env="dev", dormir=Relogio())

    assert "pendentes nenhuma; a desfazer 0002-nivel" in caplog.text
    assert resultado.migracoes == ["0002-nivel (down)"]


# ------------------------------------------------------------------ R-6, N-4: 422


@pytest.mark.asyncio
async def test_422_sobe_como_migracao_falhou_sem_dizer_que_nada_foi_gravado(
    konecty: KonectyComModulo, v1: Path
) -> None:
    konecty.falhar_em = "0002-nivel"
    relogio = Relogio()

    with pytest.raises(MigracaoFalhouError) as erro:
        await aplicar(v1, client(konecty), tenant_env="dev", dormir=relogio)

    mensagem = str(erro.value)
    assert mensagem == f"metas aplicadas; migração 0002-nivel falhou; detalhe no log do servidor; {DICA_422}"
    assert "nada foi gravado" not in mensagem
    assert relogio.esperas == [] and len(konecty.escritas) == 1
    assert konecty.registro["modulo-demo"]["status"] == "falhou em 0002-nivel"


@pytest.mark.asyncio
async def test_5xx_esgotado_na_aplicacao_com_modulo_diz_como_conferir(konecty: KonectyComModulo, v1: Path) -> None:
    """O Konecty grava as metas antes das migrações: uma migração longa estoura o gateway com as metas gravadas."""
    konecty.gateway_estoura = True
    relogio = Relogio()

    with pytest.raises(LoteRecusadoError) as erro:
        await aplicar(v1, client(konecty), tenant_env="dev", dormir=relogio)

    assert str(erro.value) == (
        "aplicação do lote: HTTP 504 depois de 4 tentativas; não dá para saber se o lote foi gravado: "
        "confira as metas com `metas deriva` e o módulo em `GET /api/modules`"
    )
    assert relogio.esperas == [5.0, 15.0, 45.0]
    assert sorted(konecty.metas) == todos_os_ids(v1)


@pytest.mark.asyncio
async def test_cli_422_sai_com_codigo_3(konecty: KonectyComModulo, v1: Path) -> None:
    konecty.falhar_em = "0001-indice"
    resultado = await cli_aplicar(konecty, v1)
    assert resultado.exit_code == 3
    assert "Erro: metas aplicadas; migração 0001-indice falhou" in resultado.output
    assert TOKEN not in resultado.output


SEM_MONGOT = "DemoChunk declara índices de busca e este Mongo não tem mongot"
INDICE_FALHOU = "metas aplicadas; índice DemoChunk.demo_vetor falhou; detalhe no log do servidor"
DOWN_FALHOU = "metas não aplicadas; migração 0002-nivel falhou; detalhe no log do servidor"


def erro_422(mensagem: str, com_modulo: bool = True) -> Exception:
    return erro_do_lote(KonectyMetaBulkError(422, [{"message": mensagem}]), [], {}, com_modulo=com_modulo)


def test_422_antes_de_gravar_e_lote_recusado() -> None:
    """Konecty #6481: sem mongot, o lote é recusado antes de gravar (o dryRun também). Nenhuma migração falhou."""
    erro = erro_422(SEM_MONGOT)
    assert isinstance(erro, LoteRecusadoError)
    assert str(erro) == f"o Konecty recusou o lote de metas (HTTP 422): {SEM_MONGOT}; nada foi gravado"


def test_422_do_indice_retoma_do_indice_e_nao_de_uma_migracao() -> None:
    erro = erro_422(INDICE_FALHOU)
    assert isinstance(erro, MigracaoFalhouError)
    assert str(erro) == f"{INDICE_FALHOU}; {DICA_422_INDICE}"


def test_422_do_indice_sem_modulo_nao_fala_de_modulo() -> None:
    erro = erro_422(INDICE_FALHOU, com_modulo=False)
    assert isinstance(erro, MigracaoFalhouError)
    assert str(erro) == INDICE_FALHOU


def test_422_do_down_diz_que_as_metas_nao_entraram() -> None:
    """Konecty #6360: na volta, o `down` roda antes das metas; os anteriores ao que falhou ficam desfeitos."""
    erro = erro_422(DOWN_FALHOU)
    assert isinstance(erro, MigracaoFalhouError)
    assert str(erro) == f"{DOWN_FALHOU}; {DICA_422}"


@pytest.mark.asyncio
@pytest.mark.parametrize(("mensagem", "codigo"), [(SEM_MONGOT, 1), (INDICE_FALHOU, 3), (DOWN_FALHOU, 3)])
async def test_cli_422_codigo_de_saida_por_causa(konecty: KonectyComModulo, v1: Path, mensagem: str, codigo: int) -> None:
    konecty.recusa = (422, {"error": mensagem})
    resultado = await cli_aplicar(konecty, v1)
    assert resultado.exit_code == codigo
    assert mensagem in resultado.output


# ------------------------------------------------------------------ R-7: 403 e 409


@pytest.mark.asyncio
async def test_403_de_script_ganha_a_dica_do_token_de_admin_sem_nova_tentativa(
    konecty: KonectyComModulo, repo_cliente: Path, base_dir: Path, tmp_path: Path
) -> None:
    konecty.exigir_admin = True
    pasta = montar_modulo(repo_cliente, base_dir, tmp_path / "script", "1.0.0", {"0001-script.js": "1"})
    relogio = Relogio()

    with pytest.raises(LoteRecusadoError) as erro:
        await aplicar(pasta, client(konecty), tenant_env="dev", dormir=relogio)

    assert str(erro.value) == (
        "o Konecty recusou o lote de metas (HTTP 403): migração 0001-script: passo script exige admin; " + DICA_SCRIPT
    )
    assert relogio.esperas == [] and len(konecty.escritas) == 1


@pytest.mark.asyncio
async def test_409_leva_a_mensagem_do_konecty_sem_nova_tentativa(konecty: KonectyComModulo, v1: Path) -> None:
    konecty.recusa = (409, {"success": False, "errors": [{"message": "módulo modulo-demo sendo aplicado por outro pod"}]})
    relogio = Relogio()

    with pytest.raises(LoteRecusadoError) as erro:
        await aplicar(v1, client(konecty), tenant_env="dev", dormir=relogio)

    assert str(erro.value) == "o Konecty recusou o lote de metas (HTTP 409): módulo modulo-demo sendo aplicado por outro pod"
    assert DICA_SCRIPT not in str(erro.value)
    assert relogio.esperas == []


@pytest.mark.asyncio
async def test_409_sem_corpo_cita_o_status(konecty: KonectyComModulo, v1: Path) -> None:
    konecty.recusa = (409, {})
    with pytest.raises(LoteRecusadoError, match=r"HTTP 409\): 409$"):
        await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())


@pytest.mark.asyncio
async def test_cli_403_sai_com_1_e_a_dica(
    konecty: KonectyComModulo, repo_cliente: Path, base_dir: Path, tmp_path: Path
) -> None:
    konecty.exigir_admin = True
    pasta = montar_modulo(repo_cliente, base_dir, tmp_path / "script", "1.0.0", {"0001-script.js": "1"})
    resultado = await cli_aplicar(konecty, pasta)
    assert resultado.exit_code == 1
    assert DICA_SCRIPT in resultado.output


# ------------------------------------------------------------------ leitura do registro


@pytest.mark.asyncio
async def test_registro_com_5xx_tenta_de_novo(konecty: KonectyComModulo, v1: Path) -> None:
    await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())
    konecty.falhas_registro = [503]
    relogio = Relogio()

    resultado = await aplicar(v1, client(konecty), tenant_env="dev", dormir=relogio)

    assert relogio.esperas == [5.0]
    assert resultado.aplicados == 0


@pytest.mark.asyncio
async def test_registro_recusado_falha_com_mensagem_e_sem_gravar(konecty: KonectyComModulo, v1: Path) -> None:
    await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())
    escritas = len(konecty.escritas)
    konecty.falhas_registro = [403]
    relogio = Relogio()

    with pytest.raises(LoteRecusadoError) as erro:
        await aplicar(v1, client(konecty), tenant_env="dev", dormir=relogio)

    assert str(erro.value) == (
        "o Konecty recusou a leitura do registro de módulos (HTTP 403): Forbidden; nada foi gravado"
    )
    assert relogio.esperas == [] and len(konecty.escritas) == escritas


@pytest.mark.asyncio
async def test_cli_registro_recusado_sai_com_1_sem_traceback(konecty: KonectyComModulo, v1: Path) -> None:
    await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())
    konecty.falhas_registro = [401]
    resultado = await cli_aplicar(konecty, v1)
    assert resultado.exit_code == 1
    assert "leitura do registro de módulos (HTTP 401)" in resultado.output
    assert resultado.exception is None or isinstance(resultado.exception, SystemExit)
    assert TOKEN not in resultado.output


# ------------------------------------------------------------------ linha final


@pytest.mark.asyncio
async def test_cli_linha_final_traz_o_modulo_e_as_migracoes(konecty: KonectyComModulo, v1: Path) -> None:
    primeira = await cli_aplicar(konecty, v1)
    segunda = await cli_aplicar(konecty, v1)

    assert primeira.exit_code == 0, primeira.output
    assert primeira.output.rstrip().endswith(" módulo=modulo-demo@1.0.0 migrações=0001-indice,0002-nivel")
    assert segunda.output.rstrip().endswith(" módulo=modulo-demo@1.0.0 migrações=nenhuma")
    assert "aplicados=0" in segunda.output


@pytest.mark.asyncio
async def test_cli_sem_modulo_a_linha_final_e_a_de_hoje(konecty: KonectyComModulo, artefato_sem_modulo: Path) -> None:
    resultado = await cli_aplicar(konecty, artefato_sem_modulo)
    assert resultado.exit_code == 0, resultado.output
    assert resultado.output.rstrip().endswith("metadataVersion=gravado")
    assert "módulo=" not in resultado.output


# ------------------------------------------------------------------ #6324: meta alterada no tenant

ALTERADA = {"_id": "Product", "keys": ["menuSorter", "scriptAfterSave"], "since": "modulo-demo@1.0.0"}


@pytest.mark.asyncio
async def test_meta_alterada_no_tenant_recusa_antes_de_gravar(
    konecty: KonectyComModulo, v1: Path, caplog: pytest.LogCaptureFixture
) -> None:
    konecty.alteradas = [ALTERADA]

    with caplog.at_level(logging.INFO, logger="konecty.cli.metas.aplicar"):
        with pytest.raises(AlteradoNoTenantError) as erro:
            await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())

    assert str(erro.value) == (
        "metas alteradas no tenant desde a última aplicação do módulo: Product (menuSorter, scriptAfterSave, "
        f"desde modulo-demo@1.0.0); {DICA_SOBRESCREVER} (--sobrescrever Product); nada foi gravado"
    )
    assert "dryRun: Product alterado no tenant desde modulo-demo@1.0.0 em menuSorter, scriptAfterSave" in caplog.text
    assert konecty.escritas == []


@pytest.mark.asyncio
async def test_sobrescrever_leva_overwrite_e_aplica(konecty: KonectyComModulo, v1: Path) -> None:
    konecty.alteradas = [ALTERADA]

    resultado = await aplicar(v1, client(konecty), tenant_env="dev", sobrescrever=["Product", "Product"], dormir=Relogio())

    assert konecty.escritas[0]["overwrite"] == ["Product"]
    assert resultado.versao_gravada is True


@pytest.mark.asyncio
async def test_sobrescrever_so_parte_recusa_a_que_falta(konecty: KonectyComModulo, v1: Path) -> None:
    konecty.alteradas = [ALTERADA, {"_id": "Contact", "keys": ["label"], "since": "modulo-demo@1.0.0"}]

    with pytest.raises(AlteradoNoTenantError, match=r"Contact \(label, desde modulo-demo@1.0.0\); .*\(--sobrescrever Contact\)"):
        await aplicar(v1, client(konecty), tenant_env="dev", sobrescrever=["Product"], dormir=Relogio())

    assert konecty.escritas == []


@pytest.mark.asyncio
async def test_sem_meta_alterada_o_overwrite_fica_fora_do_corpo(konecty: KonectyComModulo, v1: Path) -> None:
    await aplicar(v1, client(konecty), tenant_env="dev", dormir=Relogio())

    assert "overwrite" not in konecty.escritas[0]


@pytest.mark.asyncio
async def test_409_tenant_changed_da_aplicacao_sobe_como_alterado_no_tenant(konecty: KonectyComModulo, v1: Path) -> None:
    """O tenant editou entre o dryRun e a aplicação: o 409 do Konecty sobe igual, sem nova tentativa."""
    konecty.alteradas_depois_do_dry_run = [ALTERADA]
    relogio = Relogio()

    with pytest.raises(AlteradoNoTenantError) as erro:
        await aplicar(v1, client(konecty), tenant_env="dev", dormir=relogio)

    assert str(erro.value) == (
        "o Konecty recusou o lote de metas (HTTP 409): Product: alterado no tenant desde a última aplicação "
        '(modulo-demo@1.0.0) em menuSorter, scriptAfterSave; envie overwrite ["Product"] para sobrescrever; nada foi gravado'
    )
    assert relogio.esperas == []


@pytest.mark.asyncio
async def test_cli_meta_alterada_sai_com_4_e_com_sobrescrever_aplica(konecty: KonectyComModulo, v1: Path) -> None:
    konecty.alteradas = [ALTERADA]

    recusado = await cli_aplicar(konecty, v1)
    aplicado = await cli_aplicar(konecty, v1, "--sobrescrever", "Product")

    assert recusado.exit_code == 4
    assert "Erro: metas alteradas no tenant" in recusado.output and "--sobrescrever Product" in recusado.output
    assert TOKEN not in recusado.output
    assert aplicado.exit_code == 0, aplicado.output
    assert konecty.escritas[-1]["overwrite"] == ["Product"]
