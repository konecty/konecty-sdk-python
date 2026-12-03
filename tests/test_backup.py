"""
Backup do MetaObjects pelo `konecty-cli backup`.

O servidor do Konecty grava `_updatedAt` como Date quando um metadado é salvo
pela API de metadados. Com `json.dumps` cru, o backup morria com
`TypeError: Object of type datetime is not JSON serializable` no primeiro
metadado com data, e quem usa o backup como portão antes do apply (o
`apply-metas.sh` do gestor-auxiliadora) ficava sem conseguir aplicar nada.
"""

import json
import tarfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import pytest

from KonectySdkPython.cli import backup as backup_module

UPDATED_AT = datetime(2026, 12, 2, 18, 43, 59, 508000, tzinfo=timezone.utc)


class FakeCollection:
    def __init__(self, docs: List[Dict[str, Any]]) -> None:
        self.docs = docs

    def find(self, query: Dict[str, Any]) -> List[Dict[str, Any]]:
        if "type" in query:
            tipos = query["type"]["$in"]
            return [d for d in self.docs if d["type"] in tipos]
        return [d for d in self.docs if d.get("document") == query["document"]]


class FakeClient:
    def __init__(self, docs: List[Dict[str, Any]]) -> None:
        self.collection = FakeCollection(docs)

    def __getitem__(self, _database: str) -> Dict[str, FakeCollection]:
        return {"MetaObjects": self.collection}

    def close(self) -> None:
        pass


def _ler_backup(output: Path) -> Dict[str, Any]:
    (arquivo,) = output.glob("backup_*.tar.gz")
    with tarfile.open(arquivo, "r:gz") as tar:
        return {
            membro.name: json.loads(tar.extractfile(membro).read())
            for membro in tar.getmembers()
            if membro.isfile()
        }


@pytest.mark.asyncio
async def test_backup_grava_metadado_com_data_sem_perder_o_tipo(tmp_path: Path, monkeypatch) -> None:
    docs = [
        {"_id": "Product", "name": "Product", "type": "document", "_updatedAt": UPDATED_AT},
        {
            "_id": "Product:list:Default",
            "name": "Default",
            "type": "list",
            "document": "Product",
            "_updatedAt": UPDATED_AT,
        },
    ]
    monkeypatch.setattr(backup_module, "MongoClient", lambda *a, **k: FakeClient(docs))

    await backup_module._backup_command(
        host="localhost",
        port=27017,
        database="auxiliadora",
        output=str(tmp_path),
        username=None,
        password=None,
        replicaset=None,
        version="teste",
        mongo_url="mongodb://fake",
    )

    arquivos = _ler_backup(tmp_path)
    documento = arquivos["metadata/Product/document.json"]
    lista = arquivos["metadata/Product/list/Default.json"]
    # Extended JSON do Mongo: mongoimport devolve o campo como Date, não como texto.
    assert documento["_updatedAt"] == {"$date": "2026-12-02T18:43:59.508Z"}
    assert lista["_updatedAt"] == {"$date": "2026-12-02T18:43:59.508Z"}
    assert documento["_id"] == "Product"


@pytest.mark.asyncio
async def test_backup_sem_data_continua_json_comum(tmp_path: Path, monkeypatch) -> None:
    docs = [{"_id": "Contact", "name": "Contact", "type": "document", "label": {"pt_BR": "Contato"}}]
    monkeypatch.setattr(backup_module, "MongoClient", lambda *a, **k: FakeClient(docs))

    await backup_module._backup_command(
        host="localhost",
        port=27017,
        database="auxiliadora",
        output=str(tmp_path),
        username=None,
        password=None,
        replicaset=None,
        version="teste",
        mongo_url="mongodb://fake",
    )

    assert _ler_backup(tmp_path)["metadata/Contact/document.json"] == docs[0]
