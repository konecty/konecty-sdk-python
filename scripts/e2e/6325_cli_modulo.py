"""Roteiro da demo do ciclo 6325: `konecty-cli metas montar/aplicar` com módulo e migrações.

Contra um Konecty de verdade, sem docker e sem `.env`: sobe o `konecty_local.mjs` (Mongo efêmero e um
processo do Konecty a partir de KONECTY_DIR, na porta PORT) e roda cada passo da spec
(`.specs/features/6325-cli-modulo-e-migracoes/spec.md`) conferindo a saída literal e o código de
saída. Desliga tudo no fim, passe ou falhe.

Uso:
    KONECTY_DIR=<checkout do Konecty com node_modules> uv run python scripts/e2e/6325_cli_modulo.py

Env:
    PORT=4510                porta do Konecty local (4500–4599 nas sessões de ciclo)
    KONECTY_CRED=<arquivo>   reaproveita um `konecty_local.mjs` já no ar (não sobe nem desliga)
    ROTEIRO_SAIDA=<arquivo>  grava a saída também num arquivo (a demo de entrega sem tela)
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

from KonectySdkPython.lib.client import KonectyClient  # noqa: E402

PORT = int(os.environ.get("PORT", "4510"))
SAIDA = os.environ.get("ROTEIRO_SAIDA")
_linhas: List[str] = []
_falhas: List[str] = []
#: A pasta temporária do roteiro, trocada por `$PASTA` na saída para ela caber na leitura.
_pasta: List[str] = []


def log(texto: str = "") -> None:
    for pasta in _pasta:
        texto = texto.replace(pasta, "$PASTA")
    print(texto, flush=True)
    _linhas.append(texto)


def passo(numero: int, titulo: str) -> None:
    log()
    log(f"## Passo {numero} — {titulo}")


def confere(ok: bool, descricao: str, detalhe: Any = None) -> None:
    log(f"{'✅' if ok else '❌'} {descricao}" + ("" if ok or detalhe is None else f"\n   obtido: {detalhe}"))
    if not ok:
        _falhas.append(descricao)


# --------------------------------------------------------------------------- pacote fictício

DEMO_ITEM = {
    "_id": "DemoItem",
    "type": "document",
    "name": "DemoItem",
    "icon": "random",
    "label": {"en": "Demo item", "pt_BR": "Item de demonstração"},
    "plurals": {"en": "Demo items", "pt_BR": "Itens de demonstração"},
    "menuSorter": 1,
    "fields": {},
}
M0001 = {
    "up": [{"op": "createIndex", "document": "DemoItem", "keys": {"level": 1}, "options": {"name": "level_1"}}],
    "down": [{"op": "dropIndex", "document": "DemoItem", "name": "level_1"}],
}
M0002 = {"up": [{"op": "updateMany", "document": "DemoItem", "filter": {"level": {"$exists": False}}, "set": {"level": "equipe"}}]}
# Falha de propósito: o nome `level_1` já existe com outra chave.
M0003 = {"up": [{"op": "createIndex", "document": "DemoItem", "keys": {"code": 1}, "options": {"name": "level_1"}}]}
M0004_JS = "await Models.DemoItem.updateMany({}, { $set: { revisado: true } });\n"


def escrever(raiz: Path, relativo: str, conteudo: Any) -> None:
    caminho = raiz / relativo
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(conteudo if isinstance(conteudo, str) else json.dumps(conteudo, indent=2, ensure_ascii=False))


def repo_do_modulo(raiz: Path, versao: str, migracoes: Dict[str, Any]) -> Path:
    """Repositório de metadado do cliente fictício `demo`, com `module.json` e `migrations/`."""
    if raiz.exists():
        shutil.rmtree(raiz)
    escrever(raiz, "metadados.yaml", "cliente: demo\nbase: base-metas/v0.0.0\n")
    escrever(raiz, "env/dev.env", "")
    escrever(raiz, "modulos/DemoItem/document.json", DEMO_ITEM)
    escrever(raiz, "module.json", {"name": "modulo-demo", "version": versao})
    for nome, conteudo in migracoes.items():
        escrever(raiz, f"migrations/{nome}", conteudo)
    return raiz


# --------------------------------------------------------------------------- CLI e Konecty


def cli(*args: str, token: str, url: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "KONECTY_URL": url, "KONECTY_TOKEN": token, "TENANT_ENV": "dev"}
    comando = [sys.executable, "-c", "from KonectySdkPython.cli import main; main()", "metas", *args]
    resultado = subprocess.run(comando, cwd=RAIZ, env=env, capture_output=True, text=True, check=False)
    log(f"$ konecty-cli metas {' '.join(args)}")
    for linha in (resultado.stdout + resultado.stderr).splitlines():
        log(f"  {linha}")
    log(f"  (código de saída {resultado.returncode})")
    return resultado


async def _modulos(url: str, token: str) -> List[Dict[str, Any]]:
    client = KonectyClient(base_url=url, token=token)
    try:
        return await client.list_modules()
    finally:
        await client.close() if hasattr(client, "close") else None


def modulo_no_registro(url: str, token: str) -> Optional[Dict[str, Any]]:
    registro = asyncio.run(_modulos(url, token))
    achado = next((m for m in registro if m.get("name") == "modulo-demo"), None)
    resumo = None if achado is None else {k: achado.get(k) for k in ("version", "status")}
    log(f"  registro (GET /api/modules) modulo-demo: {resumo}")
    return achado


def subir_konecty(pasta: Path) -> tuple[Optional[subprocess.Popen], Dict[str, str]]:
    if os.environ.get("KONECTY_CRED"):
        return None, json.loads(Path(os.environ["KONECTY_CRED"]).read_text())
    konecty_dir = os.environ.get("KONECTY_DIR")
    if not konecty_dir:
        raise SystemExit("defina KONECTY_DIR (checkout do Konecty com node_modules) ou KONECTY_CRED")
    credenciais = pasta / "cred.json"
    env = {**os.environ, "KONECTY_DIR": konecty_dir, "PORT": str(PORT), "CREDENCIAIS": str(credenciais)}
    processo = subprocess.Popen(
        ["node", str(RAIZ / "scripts/e2e/konecty_local.mjs")], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    limite = time.time() + 240
    while time.time() < limite and not credenciais.exists():
        if processo.poll() is not None:
            raise SystemExit(f"o Konecty local não subiu: {processo.stdout.read().decode() if processo.stdout else ''}")
        time.sleep(1)
    if not credenciais.exists():
        processo.terminate()
        raise SystemExit("o Konecty local não ficou pronto em 4 min")
    return processo, json.loads(credenciais.read_text())


# --------------------------------------------------------------------------- roteiro


def roteiro(pasta: Path, cred: Dict[str, str]) -> None:
    url, pat = cred["url"], cred["metaApply"]
    repo, artefato = pasta / "metas-demo", pasta / "artefato"
    base = pasta / "base-vazia"
    base.mkdir(exist_ok=True)
    montar = ("montar", str(repo), "--ambiente", "dev", "--saida", str(artefato), "--base-dir", str(base))
    log(f"Konecty local em {url}; token: PAT de conta de serviço com `metaApply` (a do Job aplicar-metas)")

    passo(1, "Estado vazio: o registro não tem o módulo")
    confere(modulo_no_registro(url, pat) is None, "GET /api/modules não lista modulo-demo")

    passo(2, "montar leva module.json e migrations/ ao artefato")
    repo_do_modulo(repo, "1.0.0", {"0001-indice-por-nivel.json": M0001, "0002-nivel-padrao.json": M0002})
    r = cli(*montar, token=pat, url=url)
    confere(r.returncode == 0 and "módulo modulo-demo 1.0.0 (2 migrações)" in r.stdout, "montar: módulo modulo-demo 1.0.0 (2 migrações)")
    modulo = json.loads((artefato / "module.json").read_text()) if (artefato / "module.json").exists() else {}
    ids = [m.get("id") for m in modulo.get("migrations", [])]
    confere(ids == ["0001-indice-por-nivel", "0002-nivel-padrao"], "artefato/module.json com as duas migrações em ordem", ids)

    passo(3, "aplicar mostra as pendentes no plano e roda as duas")
    r = cli("aplicar", str(artefato), token=pat, url=url)
    confere("pendentes 0001-indice-por-nivel, 0002-nivel-padrao" in r.stderr, "log do dryRun: pendentes 0001-indice-por-nivel, 0002-nivel-padrao")
    confere(
        r.returncode == 0 and "módulo=modulo-demo@1.0.0 migrações=0001-indice-por-nivel,0002-nivel-padrao" in r.stdout,
        "saída: módulo=modulo-demo@1.0.0 migrações=0001-indice-por-nivel,0002-nivel-padrao, código 0",
    )
    registro = modulo_no_registro(url, pat) or {}
    confere(registro.get("version") == "1.0.0" and registro.get("status") == "ok", "registro: 1.0.0 ok")

    passo(4, "reaplicar o mesmo artefato não faz nada")
    r = cli("aplicar", str(artefato), token=pat, url=url)
    confere("pendentes nenhuma" in r.stderr, "log do dryRun: pendentes nenhuma")
    confere(r.returncode == 0 and r.stdout.startswith("aplicados=0") and "migrações=nenhuma" in r.stdout, "saída: aplicados=0 … migrações=nenhuma, código 0")

    passo(5, "versão 1.1.0 com uma migração que falha")
    repo_do_modulo(
        repo,
        "1.1.0",
        {"0001-indice-por-nivel.json": M0001, "0002-nivel-padrao.json": M0002, "0003-codigo-unico.json": M0003},
    )
    cli(*montar, token=pat, url=url)
    r = cli("aplicar", str(artefato), token=pat, url=url)
    confere(
        r.returncode == 3 and "metas aplicadas; migração 0003-codigo-unico falhou" in r.stderr
        and "o módulo fica na versão anterior e a próxima aplicação retoma dessa migração" in r.stderr,
        "código 3: metas aplicadas; migração 0003-codigo-unico falhou …; o módulo fica na versão anterior …",
    )
    registro = modulo_no_registro(url, pat) or {}
    confere(
        registro.get("version") == "1.0.0" and registro.get("status") == "falhou em 0003-codigo-unico",
        "registro: 1.0.0 falhou em 0003-codigo-unico",
    )

    passo(6, "artefato alterado depois do montar não chega ao Konecty")
    alterado = json.loads((artefato / "module.json").read_text())
    alterado["migrations"][0]["up"][0]["keys"] = {"level": -1}
    (artefato / "module.json").write_text(json.dumps(alterado))
    r = cli("aplicar", str(artefato), token=pat, url=url)
    confere(r.returncode == 2 and "sha256 do artefato não confere" in r.stderr, "código 2: sha256 do artefato não confere")

    passo(7, "permissão negada: migração com script e PAT metaApply")
    repo_do_modulo(
        repo,
        "1.2.0",
        {"0001-indice-por-nivel.json": M0001, "0002-nivel-padrao.json": M0002, "0004-revisado.js": M0004_JS},
    )
    cli(*montar, token=pat, url=url)
    r = cli("aplicar", str(artefato), token=pat, url=url)
    confere(
        r.returncode == 1 and "passo script exige admin; migração com script exige token de admin" in r.stderr,
        "código 1: … passo script exige admin; migração com script exige token de admin",
    )


def main() -> int:
    inicio = time.time()
    log(f"# Roteiro da demo — ciclo 6325 ({time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())})")
    with tempfile.TemporaryDirectory(prefix="roteiro-6325-") as temporario:
        pasta = Path(temporario)
        _pasta.extend([str(pasta.resolve()), str(pasta)])
        processo, cred = subir_konecty(pasta)
        try:
            roteiro(pasta, cred)
        except Exception as erro:  # noqa: BLE001
            confere(False, f"roteiro interrompido: {type(erro).__name__}: {erro}")
        finally:
            if processo is not None:
                processo.terminate()
                try:
                    processo.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    processo.kill()
    log()
    log(f"Resultado: {'VERDE' if not _falhas else f'VERMELHO ({len(_falhas)} falhas)'} em {time.time() - inicio:.0f}s")
    if SAIDA:
        Path(SAIDA).parent.mkdir(parents=True, exist_ok=True)
        Path(SAIDA).write_text("\n".join(_linhas) + "\n")
    return 1 if _falhas else 0


if __name__ == "__main__":
    sys.exit(main())
