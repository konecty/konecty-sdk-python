"""O módulo do repositório de metadado: `module.json` e `migrations/` (task 6325).

```
module.json                      {"name": "<modulo>", "version": "x.y.z"}
migrations/
  0001-indice-por-nivel.json     {"up": [operações] | {"script": "…"}, "down"?: idem}
  0002-nivel-padrao.js           up em script (Models, console, moment)
  0002-nivel-padrao.down.js      down opcional do script
```

O `montar` lê os dois e grava no artefato o `module.json` já montado, no formato do campo
`module` do `POST /api/document` (`MetaModule`). O CLI não executa migração: quem executa é o
Konecty. As regras de formato repetem as do servidor para a recusa citar o arquivo.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from ...lib.feature_types.modules import MetaModule, MetaModuleMigration
from .erros import MetasInvalidasError

ARQUIVO_MODULO = "module.json"
PASTA_MIGRACOES = "migrations"
NOME_RE = re.compile(r"^[a-z][a-z0-9-]*$")
VERSAO_RE = re.compile(r"^\d+\.\d+\.\d+$")
ID_RE = re.compile(r"^\d{4}-[a-z0-9-]+$")
#: Nomes que o Konecty reserva para o núcleo e o seed do tenant.
RESERVADOS = ("core", "seed")


def _ler_json(caminho: Path) -> Any:
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise MetasInvalidasError(f"JSON inválido em {caminho}: {exc.msg}") from None


def _passo(valor: Any, caminho: Path, chave: str) -> Any:
    script = isinstance(valor, dict) and isinstance(valor.get("script"), str) and set(valor) == {"script"}
    if isinstance(valor, list) or script:
        return valor
    raise MetasInvalidasError(f"{caminho}: '{chave}' tem de ser uma lista de operações ou {{\"script\": \"…\"}}")


def _migracao_json(caminho: Path, migracao_id: str) -> MetaModuleMigration:
    dados = _ler_json(caminho)
    if not isinstance(dados, dict) or "up" not in dados:
        raise MetasInvalidasError(f"{caminho}: migração sem 'up'")
    extras = set(dados) - {"up", "down"}
    if extras:
        raise MetasInvalidasError(f"{caminho}: chave desconhecida {', '.join(sorted(extras))} (só 'up' e 'down')")
    migracao: MetaModuleMigration = {"id": migracao_id, "up": _passo(dados["up"], caminho, "up")}
    if "down" in dados:
        migracao["down"] = _passo(dados["down"], caminho, "down")
    return migracao


def _migracoes(pasta: Path) -> List[MetaModuleMigration]:
    arquivos = sorted(p for p in pasta.iterdir() if p.is_file() and not p.name.startswith("."))
    downs = {p.name[: -len(".down.js")]: p for p in arquivos if p.name.endswith(".down.js")}
    por_id: Dict[str, MetaModuleMigration] = {}
    em_script: List[str] = []
    for caminho in arquivos:
        if caminho.name.endswith(".down.js"):
            continue
        if caminho.suffix not in (".json", ".js"):
            raise MetasInvalidasError(f"{caminho}: migração tem de ser .json, .js ou .down.js")
        migracao_id = caminho.stem
        if not ID_RE.match(migracao_id):
            raise MetasInvalidasError(f"{caminho}: o nome da migração tem de ser NNNN-nome (ex.: 0001-indice-por-nivel)")
        if migracao_id in por_id:
            raise MetasInvalidasError(f"{caminho}: a migração {migracao_id} já existe em outro arquivo")
        if caminho.suffix == ".json":
            por_id[migracao_id] = _migracao_json(caminho, migracao_id)
            continue
        em_script.append(migracao_id)
        migracao: MetaModuleMigration = {"id": migracao_id, "up": {"script": caminho.read_text(encoding="utf-8")}}
        if migracao_id in downs:
            migracao["down"] = {"script": downs[migracao_id].read_text(encoding="utf-8")}
        por_id[migracao_id] = migracao
    orfaos = sorted(nome for nome in downs if nome not in em_script)
    if orfaos:
        raise MetasInvalidasError(f"{downs[orfaos[0]]}: down sem a migração {orfaos[0]}.js")
    return [por_id[migracao_id] for migracao_id in sorted(por_id)]


def ler_modulo(repo: Path) -> Optional[MetaModule]:
    """O módulo do repositório, ou `None` sem `module.json` (o artefato fica como antes)."""
    repo = Path(repo)
    caminho = repo / ARQUIVO_MODULO
    pasta = repo / PASTA_MIGRACOES
    if not caminho.is_file():
        if pasta.is_dir():
            raise MetasInvalidasError(f"{pasta}: migrações sem {ARQUIVO_MODULO} na raiz do repositório")
        return None
    dados = _ler_json(caminho)
    if not isinstance(dados, dict):
        raise MetasInvalidasError(f"{caminho}: esperado {{\"name\", \"version\"}}")
    nome, versao = dados.get("name"), dados.get("version")
    if not isinstance(nome, str) or not NOME_RE.match(nome):
        raise MetasInvalidasError(f"{caminho}: 'name' tem de seguir {NOME_RE.pattern} (ex.: crm-app)")
    if nome in RESERVADOS:
        raise MetasInvalidasError(f"{caminho}: o nome '{nome}' é reservado pelo Konecty")
    if not isinstance(versao, str) or not VERSAO_RE.match(versao):
        raise MetasInvalidasError(f"{caminho}: 'version' tem de ser x.y.z (ex.: 1.0.0)")
    modulo: MetaModule = {"name": nome, "version": versao}
    if pasta.is_dir():
        modulo["migrations"] = _migracoes(pasta)
    return modulo


def serializar_modulo(modulo: MetaModule) -> bytes:
    return (json.dumps(modulo, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def resumo_modulo(modulo: MetaModule) -> Dict[str, Any]:
    """O que vai no manifesto: nome, versão e os ids das migrações, em ordem."""
    return {
        "name": modulo["name"],
        "version": modulo["version"],
        "migracoes": [m["id"] for m in modulo.get("migrations", [])],
    }
