"""Task 6325: `module.json` e `migrations/` no repositório e no artefato (R-1, R-2, R-3, N-1, N-2)."""

from __future__ import annotations

import hashlib
import json
import tarfile
from pathlib import Path

import pytest
from click.testing import CliRunner

from KonectySdkPython.cli import cli
from KonectySdkPython.cli.metas.artefato import ler_artefato, sha256_total
from KonectySdkPython.cli.metas.erros import MetasInvalidasError
from KonectySdkPython.cli.metas.modulo import ler_modulo, resumo_modulo, serializar_modulo
from KonectySdkPython.cli.metas.montar import montar

from apoio_metas import escrever

INDICE = [{"createIndex": {"document": "Product", "keys": {"level": 1}}}]
SCRIPT_UP = "await Models.Product.updateMany({}, { $set: { level: 1 } });\n"
SCRIPT_DOWN = "await Models.Product.updateMany({}, { $unset: { level: 1 } });\n"


def com_modulo(repo: Path, versao: str = "1.0.0", nome: str = "modulo-demo") -> Path:
    escrever(repo, "module.json", {"name": nome, "version": versao})
    return repo


# ------------------------------------------------------------------ R-1: formato


def test_sem_module_json_nao_ha_modulo(tmp_path: Path) -> None:
    assert ler_modulo(tmp_path) is None


def test_modulo_sem_pasta_de_migracoes_nao_leva_migrations(tmp_path: Path) -> None:
    assert ler_modulo(com_modulo(tmp_path)) == {"name": "modulo-demo", "version": "1.0.0"}


def test_migracoes_em_json_e_script_na_ordem_do_id(tmp_path: Path) -> None:
    com_modulo(tmp_path)
    escrever(tmp_path, "migrations/0002-nivel-padrao.js", SCRIPT_UP)
    escrever(tmp_path, "migrations/0002-nivel-padrao.down.js", SCRIPT_DOWN)
    escrever(tmp_path, "migrations/0001-indice-por-nivel.json", {"up": INDICE, "down": {"script": "x"}})
    escrever(tmp_path, "migrations/0003-sem-volta.js", "1")
    escrever(tmp_path, "migrations/.DS_Store", "lixo")

    modulo = ler_modulo(tmp_path)

    assert modulo["migrations"] == [
        {"id": "0001-indice-por-nivel", "up": INDICE, "down": {"script": "x"}},
        {"id": "0002-nivel-padrao", "up": {"script": SCRIPT_UP}, "down": {"script": SCRIPT_DOWN}},
        {"id": "0003-sem-volta", "up": {"script": "1"}},
    ]
    assert resumo_modulo(modulo) == {
        "name": "modulo-demo",
        "version": "1.0.0",
        "migracoes": ["0001-indice-por-nivel", "0002-nivel-padrao", "0003-sem-volta"],
    }


def test_resumo_de_modulo_sem_migracoes_tem_lista_vazia() -> None:
    assert resumo_modulo({"name": "a", "version": "1.0.0"})["migracoes"] == []


def test_serializacao_e_estavel() -> None:
    a = serializar_modulo({"version": "1.0.0", "name": "a"})
    b = serializar_modulo({"name": "a", "version": "1.0.0"})
    assert a == b and a.endswith(b"\n")


# ------------------------------------------------------------------ R-2: recusas citando o arquivo


@pytest.mark.parametrize(
    "conteudo, trecho",
    [
        ({"version": "1.0.0"}, "'name'"),
        ({"name": "Crm", "version": "1.0.0"}, "'name'"),
        ({"name": 7, "version": "1.0.0"}, "'name'"),
        ({"name": "core", "version": "1.0.0"}, "reservado"),
        ({"name": "seed", "version": "1.0.0"}, "reservado"),
        ({"name": "crm"}, "'version'"),
        ({"name": "crm", "version": "1.0"}, "'version'"),
        ({"name": "crm", "version": 1}, "'version'"),
        (["crm"], "esperado"),
        ("{nao e json", "JSON inválido"),
    ],
)
def test_module_json_invalido_falha_citando_o_arquivo(tmp_path: Path, conteudo: object, trecho: str) -> None:
    escrever(tmp_path, "module.json", conteudo)
    with pytest.raises(MetasInvalidasError) as erro:
        ler_modulo(tmp_path)
    assert trecho in str(erro.value)
    assert "module.json" in str(erro.value)


def test_migracoes_sem_module_json_falham(tmp_path: Path) -> None:
    escrever(tmp_path, "migrations/0001-a.json", {"up": []})
    with pytest.raises(MetasInvalidasError, match="sem module.json"):
        ler_modulo(tmp_path)


@pytest.mark.parametrize(
    "arquivos, trecho, citado",
    [
        ({"0001-a.json": {"up": []}, "0001-a.js": "1"}, "já existe", "0001-a"),
        ({"1-a.json": {"up": []}}, "NNNN-nome", "1-a.json"),
        ({"0001-A.json": {"up": []}}, "NNNN-nome", "0001-A.json"),
        ({"0001-a.yaml": "up: []"}, ".json, .js ou .down.js", "0001-a.yaml"),
        ({"0001-a.down.js": "1"}, "down sem a migração 0001-a.js", "0001-a.down.js"),
        ({"0001-a.json": {"up": []}, "0001-a.down.js": "1"}, "down sem a migração", "0001-a.down.js"),
        ({"0001-a.json": "{quebrado"}, "JSON inválido", "0001-a.json"),
        ({"0001-a.json": {"down": []}}, "sem 'up'", "0001-a.json"),
        ({"0001-a.json": []}, "sem 'up'", "0001-a.json"),
        ({"0001-a.json": {"up": [], "dwon": []}}, "chave desconhecida dwon", "0001-a.json"),
        ({"0001-a.json": {"up": {"createIndex": {}}}}, "'up' tem de ser", "0001-a.json"),
        ({"0001-a.json": {"up": {"script": "x", "extra": 1}}}, "'up' tem de ser", "0001-a.json"),
        ({"0001-a.json": {"up": {"script": 1}}}, "'up' tem de ser", "0001-a.json"),
        ({"0001-a.json": {"up": [], "down": "x"}}, "'down' tem de ser", "0001-a.json"),
    ],
)
def test_migracao_fora_do_formato_falha_citando_o_arquivo(
    tmp_path: Path, arquivos: dict, trecho: str, citado: str
) -> None:
    com_modulo(tmp_path)
    for nome, conteudo in arquivos.items():
        escrever(tmp_path, f"migrations/{nome}", conteudo)
    with pytest.raises(MetasInvalidasError) as erro:
        ler_modulo(tmp_path)
    assert trecho in str(erro.value)
    assert citado in str(erro.value)


# ------------------------------------------------------------------ R-3, N-1, N-2: artefato


def test_montar_grava_module_json_e_o_resumo_no_manifesto(repo_cliente: Path, base_dir: Path, tmp_path: Path) -> None:
    com_modulo(repo_cliente)
    escrever(repo_cliente, "migrations/0001-indice-por-nivel.json", {"up": INDICE})
    saida = tmp_path / "dist"

    manifesto = montar(repo_cliente, "dev", saida, base_dir=base_dir, tar=True)

    gravado = json.loads((saida / "module.json").read_text("utf-8"))
    assert gravado == {
        "name": "modulo-demo",
        "version": "1.0.0",
        "migrations": [{"id": "0001-indice-por-nivel", "up": INDICE}],
    }
    assert manifesto["modulo"] == {"name": "modulo-demo", "version": "1.0.0", "migracoes": ["0001-indice-por-nivel"]}
    artefato = ler_artefato(saida)
    assert artefato.modulo == gravado
    assert artefato.sha256_confere()
    with tarfile.open(next(saida.glob("*.tar.gz"))) as tar:
        assert "metas/module.json" in tar.getnames()


def test_sha256_inclui_o_module_json(repo_cliente: Path, base_dir: Path, tmp_path: Path) -> None:
    com_modulo(repo_cliente)
    saida = tmp_path / "dist"
    manifesto = montar(repo_cliente, "dev", saida, base_dir=base_dir)
    itens, namespace = (saida / "itens.json").read_bytes(), (saida / "namespace.json").read_bytes()
    modulo = (saida / "module.json").read_bytes()

    esperado = hashlib.sha256(itens + namespace + b"\ndev\n" + modulo).hexdigest()
    assert manifesto["sha256Total"] == esperado
    assert manifesto["sha256Total"] != sha256_total(itens, namespace, "dev")


def test_migracao_editada_depois_do_montar_quebra_o_sha256(repo_cliente: Path, base_dir: Path, tmp_path: Path) -> None:
    com_modulo(repo_cliente)
    escrever(repo_cliente, "migrations/0001-a.js", "1")
    saida = tmp_path / "dist"
    montar(repo_cliente, "dev", saida, base_dir=base_dir)
    (saida / "module.json").write_text((saida / "module.json").read_text("utf-8").replace('"1"', '"2"'), "utf-8")
    assert ler_artefato(saida).sha256_confere() is False


def test_sem_modulo_o_hash_e_o_de_antes(repo_cliente: Path, base_dir: Path, tmp_path: Path) -> None:
    """N-2: a fórmula anterior à task, sem nada do módulo, ainda dá o `sha256Total`."""
    saida = tmp_path / "dist"
    manifesto = montar(repo_cliente, "dev", saida, base_dir=base_dir)
    itens, namespace = (saida / "itens.json").read_bytes(), (saida / "namespace.json").read_bytes()

    assert manifesto["sha256Total"] == hashlib.sha256(itens + namespace + b"\ndev").hexdigest()
    assert "modulo" not in manifesto
    assert not (saida / "module.json").exists()
    assert ler_artefato(saida).modulo is None


def test_montar_sem_modulo_apaga_o_module_json_de_uma_montagem_anterior(
    repo_cliente: Path, base_dir: Path, tmp_path: Path
) -> None:
    saida = tmp_path / "dist"
    com_modulo(repo_cliente)
    montar(repo_cliente, "dev", saida, base_dir=base_dir)
    (repo_cliente / "module.json").unlink()

    montar(repo_cliente, "dev", saida, base_dir=base_dir)

    assert not (saida / "module.json").exists()
    assert ler_artefato(saida).sha256_confere()


@pytest.mark.parametrize("conteudo, trecho", [("{quebrado", "JSON inválido"), ("[1]", "formato inesperado")])
def test_module_json_do_artefato_ilegivel_falha(
    repo_cliente: Path, base_dir: Path, tmp_path: Path, conteudo: str, trecho: str
) -> None:
    saida = tmp_path / "dist"
    montar(repo_cliente, "dev", saida, base_dir=base_dir)
    (saida / "module.json").write_text(conteudo, "utf-8")
    with pytest.raises(MetasInvalidasError, match=trecho):
        ler_artefato(saida)


def test_cli_montar_resume_o_modulo_e_recusa_o_invalido(repo_cliente: Path, base_dir: Path, tmp_path: Path) -> None:
    com_modulo(repo_cliente)
    escrever(repo_cliente, "migrations/0001-a.json", {"up": []})
    escrever(repo_cliente, "migrations/0002-b.js", "1")
    comando = ["metas", "montar", str(repo_cliente), "--ambiente", "dev", "--saida", str(tmp_path / "dist"), "--base-dir", str(base_dir)]

    ok = CliRunner().invoke(cli, comando)
    assert ok.exit_code == 0, ok.output
    assert ok.output.rstrip().endswith(", módulo modulo-demo 1.0.0 (2 migrações)")

    com_modulo(repo_cliente, nome="core")
    falha = CliRunner().invoke(cli, comando)
    assert falha.exit_code == 1
    assert "reservado" in falha.output


def test_cli_montar_sem_modulo_nao_fala_de_modulo(repo_cliente: Path, base_dir: Path, tmp_path: Path) -> None:
    comando = ["metas", "montar", str(repo_cliente), "--ambiente", "dev", "--saida", str(tmp_path / "dist"), "--base-dir", str(base_dir)]
    ok = CliRunner().invoke(cli, comando)
    assert ok.exit_code == 0, ok.output
    assert "módulo" not in ok.output


def test_module_json_conta_no_limite_de_tamanho(repo_cliente: Path, base_dir: Path, tmp_path: Path) -> None:
    sem = tmp_path / "sem"
    montar(repo_cliente, "dev", sem, base_dir=base_dir)
    tamanho_sem_modulo = len((sem / "itens.json").read_bytes()) + len((sem / "namespace.json").read_bytes())
    com_modulo(repo_cliente)
    escrever(repo_cliente, "migrations/0001-a.js", "x" * 64)
    modulo = serializar_modulo(ler_modulo(repo_cliente))

    with pytest.raises(MetasInvalidasError, match=f"artefato com {tamanho_sem_modulo + len(modulo)} bytes"):
        montar(repo_cliente, "dev", tmp_path / "com", base_dir=base_dir, limite_bytes=tamanho_sem_modulo + len(modulo) - 1)
    montar(repo_cliente, "dev", tmp_path / "com", base_dir=base_dir, limite_bytes=tamanho_sem_modulo + len(modulo))
