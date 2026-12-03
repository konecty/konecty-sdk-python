"""
Pull de view, list, pivot e access pelo `konecty-cli pull`.

O servidor do Konecty grava `_updatedAt` como Date quando o metadado é salvo
pela API de metadados. Com `json.dumps` cru, o pull morria com
`TypeError: Object of type datetime is not JSON serializable`. Os campos de
auditoria (`_createdAt`, `_updatedAt`, `_createdBy`, `_updatedBy`) são do
servidor: o `apply` já os ignora na comparação, e no arquivo eles voltariam
para o Mongo no `$set` do apply com o tipo errado. Por isso o pull não os grava.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import pytest

from KonectySdkPython.cli import pull as pull_module

UPDATED_AT = datetime(2026, 12, 2, 18, 43, 59, 508000, tzinfo=timezone.utc)


class FakeCursor(list):
    def sort(self, *_args: Any) -> "FakeCursor":
        return self


class FakeCollection:
    def __init__(self, docs: List[Dict[str, Any]]) -> None:
        self.docs = docs

    def find(self, query: Dict[str, Any], *_projection: Any) -> FakeCursor:
        def casa(doc: Dict[str, Any]) -> bool:
            for chave, valor in query.items():
                if isinstance(valor, dict) and "$in" in valor:
                    if doc.get(chave) not in valor["$in"]:
                        return False
                elif doc.get(chave) != valor:
                    return False
            return True

        return FakeCursor(d for d in self.docs if casa(d))


class FakeClient:
    def __init__(self, docs: List[Dict[str, Any]]) -> None:
        self.collection = FakeCollection(docs)

    def __getitem__(self, _database: str) -> Dict[str, FakeCollection]:
        return {"MetaObjects": self.collection}

    def close(self) -> None:
        pass


LISTA = {
    "_id": "Product:list:Default",
    "name": "Default",
    "type": "list",
    "document": "Product",
    "columns": {"code": {"name": "code", "visible": True}},
    "_createdAt": UPDATED_AT,
    "_updatedAt": UPDATED_AT,
    "_createdBy": {"_id": "u1", "name": "Admin"},
    "_updatedBy": {"_id": "u1", "name": "Admin", "ts": UPDATED_AT},
}


@pytest.mark.asyncio
async def test_pull_de_list_com_data_grava_o_arquivo_sem_os_campos_de_auditoria(
    tmp_path: Path, monkeypatch
) -> None:
    docs = [{"_id": "Product", "name": "Product", "type": "document", "_updatedAt": UPDATED_AT}, LISTA]
    monkeypatch.setattr(pull_module, "MongoClient", lambda *a, **k: FakeClient(docs))

    await pull_module._pull_command(
        host="localhost",
        port=27017,
        database="auxiliadora",
        output=str(tmp_path),
        username=None,
        password=None,
        replicaset=None,
        document="Product",
        view=None,
        list_param="Default",
        pivot=None,
        access=None,
        hook=None,
        mongo_url="mongodb://fake",
        extract_all=False,
    )

    gravado = json.loads((tmp_path / "Product" / "list" / "Default.json").read_text())
    assert gravado == {
        "_id": "Product:list:Default",
        "name": "Default",
        "type": "list",
        "document": "Product",
        "columns": {"code": {"name": "code", "visible": True}},
    }


def _lista(documento: str, coluna: str) -> Dict[str, Any]:
    return {
        "_id": f"{documento}:list:Default",
        "name": "Default",
        "type": "list",
        "document": documento,
        "columns": {coluna: {"name": coluna}},
    }


async def _pull(tmp_path: Path, **opcoes: Any) -> None:
    padrao: Dict[str, Any] = {
        "host": "localhost",
        "port": 27017,
        "database": "auxiliadora",
        "output": str(tmp_path),
        "username": None,
        "password": None,
        "replicaset": None,
        "document": None,
        "view": None,
        "list_param": None,
        "pivot": None,
        "access": None,
        "hook": None,
        "mongo_url": "mongodb://fake",
        "extract_all": False,
    }
    await pull_module._pull_command(**{**padrao, **opcoes})


def _docs_com_duas_listas_default() -> List[Dict[str, Any]]:
    # Contact vem depois de Product na coleção: sem o filtro por documento, a list dele
    # sobrescrevia a do Product no mesmo arquivo.
    return [
        {"_id": "Product", "name": "Product", "type": "document"},
        {"_id": "Contact", "name": "Contact", "type": "document"},
        _lista("Product", "code"),
        _lista("Contact", "email"),
    ]


@pytest.mark.asyncio
async def test_pull_de_um_documento_grava_so_a_list_dele(tmp_path: Path, monkeypatch) -> None:
    docs = _docs_com_duas_listas_default()
    monkeypatch.setattr(pull_module, "MongoClient", lambda *a, **k: FakeClient(docs))

    await _pull(tmp_path, document="Product", list_param="Default")

    gravado = json.loads((tmp_path / "Product" / "list" / "Default.json").read_text())
    assert gravado == _lista("Product", "code")
    assert not (tmp_path / "Contact").exists()


@pytest.mark.asyncio
async def test_pull_all_grava_em_cada_documento_so_as_metas_dele(tmp_path: Path, monkeypatch) -> None:
    docs = _docs_com_duas_listas_default()
    monkeypatch.setattr(pull_module, "MongoClient", lambda *a, **k: FakeClient(docs))

    await _pull(tmp_path, extract_all=True)

    for documento, coluna in (("Product", "code"), ("Contact", "email")):
        gravado = json.loads((tmp_path / documento / "list" / "Default.json").read_text())
        assert gravado == _lista(documento, coluna)
