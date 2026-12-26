"""Conferência de conflito no update.

Paridade com o SDK TypeScript: ``src/__test__/api/updateConflict.test.ts`` usa a MESMA
entrada e espera a MESMA saída.
"""

from datetime import datetime

import pytest

from KonectySdkPython.lib.client import KonectyClient
from KonectySdkPython.lib.exceptions import (
    CONFLICT,
    KonectyAPIError,
    KonectyConflictError,
)
from KonectySdkPython.lib.types import KonectyUpdateId

UPDATED_AT = "2026-12-24T12:00:00.123Z"
RECORD_IDS = ["p1", "p2"]
IDS = KonectyUpdateId.from_list(
    [{"_id": _id, "_updatedAt": UPDATED_AT} for _id in RECORD_IDS]
)
CONFLICT_BODY = {
    "success": False,
    "errors": [
        {
            "message": f"[Produto] Record {record_id} was changed after the given _updatedAt",
            "code": "CONFLICT",
            "recordId": record_id,
        }
        for record_id in RECORD_IDS
    ],
}


def _client(stub_server) -> KonectyClient:
    return KonectyClient(base_url=stub_server.base_url, token="fake-key")


def _instant(sent_id: dict) -> datetime:
    return datetime.fromisoformat(sent_id["_updatedAt"]["$date"].replace("Z", "+00:00"))


@pytest.mark.asyncio
async def test_sends_check_updated_at_only_when_asked(stub_server):
    stub_server.route("PUT", "/rest/data/Product", {"success": True, "data": [{}]})
    client = _client(stub_server)
    updated_at = IDS[0].updatedAt

    await client.update("Product", IDS, {"credits": 9})
    await client.update("Product", IDS, {"credits": 9}, check_updated_at=True)
    await client.update_one("Product", "p1", updated_at, {"credits": 9})
    await client.update_one(
        "Product", "p1", updated_at, {"credits": 9}, check_updated_at=True
    )

    bodies = [request["json"] for request in stub_server.requests]
    assert [body.get("checkUpdatedAt") for body in bodies] == [None, True, None, True]
    assert all(set(body) - {"checkUpdatedAt"} == {"ids", "data"} for body in bodies)
    for body in bodies:
        assert body["data"] == {"credits": 9}
        # A conferência é por milissegundo: a data lida tem de voltar inteira, com fuso.
        assert _instant(body["ids"][0]) == datetime.fromisoformat(
            UPDATED_AT.replace("Z", "+00:00")
        )


@pytest.mark.asyncio
async def test_conflict_raises_with_the_record_ids(stub_server):
    stub_server.route("PUT", "/rest/data/Product", CONFLICT_BODY)
    client = _client(stub_server)

    with pytest.raises(KonectyConflictError) as many:
        await client.update("Product", IDS, {"credits": 9}, check_updated_at=True)
    with pytest.raises(KonectyConflictError):
        await client.update_one(
            "Product", "p1", IDS[0].updatedAt, {"credits": 9}, check_updated_at=True
        )

    assert many.value.code == CONFLICT == "CONFLICT"
    assert many.value.record_ids == RECORD_IDS
    assert many.value.args[0] == CONFLICT_BODY["errors"]
    assert isinstance(many.value, KonectyAPIError)


@pytest.mark.asyncio
async def test_other_refusals_stay_a_plain_api_error(stub_server):
    errors = [{"message": "no", "code": "FORBIDDEN"}]
    stub_server.route(
        "PUT", "/rest/data/Product", {"success": False, "errors": errors}
    )

    with pytest.raises(KonectyAPIError) as error:
        await _client(stub_server).update(
            "Product", IDS, {"credits": 9}, check_updated_at=True
        )

    assert not isinstance(error.value, KonectyConflictError)
    assert error.value.args[0] == errors
