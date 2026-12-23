"""Tests for GET /rest/data/Queue/queue/next/{queue_id} on KonectyClient."""

import pytest

from KonectySdkPython.lib.client import KonectyClient
from KonectySdkPython.lib.exceptions import KonectyAPIError
from KonectySdkPython.lib.services.queue import QUEUE_NO_ELIGIBLE_USER

NEXT = "/rest/data/Queue/queue/next/"

#: Vetor compartilhado com o SDK TypeScript: as mesmas entradas e as mesmas URLs estão em
#: `src/__test__/api/queue.test.ts` (`NEXT_ON_QUEUE_URL_CASES`). Mudou aqui, muda lá.
NEXT_ON_QUEUE_URL_CASES = [
    ("fila1", {}, "fila1"),
    ("fila1", {"active": None, "queue_status": None, "exclude": None}, "fila1"),
    ("fila1", {"queue_status": [], "exclude": []}, "fila1"),
    ("fila1", {"active": True}, "fila1?active=true"),
    ("fila1", {"active": False}, "fila1?active=false"),
    ("fila1", {"queue_status": ["Available", "Busy"]}, "fila1?queueStatus=Available,Busy"),
    ("fila1", {"exclude": ["u1", "u2"]}, "fila1?exclude=u1,u2"),
    (
        "fila1",
        {"exclude": ["u1"], "queue_status": ["Available"], "active": True},
        "fila1?active=true&queueStatus=Available&exclude=u1",
    ),
    (
        "fila da zona/sul",
        {"exclude": ["a b", "c+d", "e&f", "g/h", "i:j@k$l", "ç", "m=n"]},
        "fila%20da%20zona%2Fsul?exclude=a%20b,c%2Bd,e%26f,g/h,i:j@k$l,%C3%A7,m%3Dn",
    ),
]


def _client(stub_server) -> KonectyClient:
    return KonectyClient(base_url=stub_server.base_url, token="fake-token")


@pytest.mark.asyncio
async def test_next_on_queue_url_matches_the_typescript_sdk(stub_server) -> None:
    """
    Equivalent TS test: src/__test__/api/queue.test.ts —
    'Should put on the wire the same URL as the Python SDK'.

    Assevera o `raw_path`: é o que vai para a rede, depois da normalização do `yarl`.
    """
    client = _client(stub_server)

    for queue_id, options, _url in NEXT_ON_QUEUE_URL_CASES:
        stub_server.route("GET", f"{NEXT}{queue_id}", {"success": True, "user": {}})
        await client.get_next_on_queue(queue_id, **options)

    seen = [request["raw_path"].replace(NEXT, "") for request in stub_server.requests]
    assert seen == [url for _queue_id, _options, url in NEXT_ON_QUEUE_URL_CASES]


@pytest.mark.asyncio
async def test_next_on_queue_returns_the_queue_user(stub_server) -> None:
    """Equivalent TS test: src/__test__/api/queue.test.ts — 'Should return the QueueUser in `user`…'."""
    stub_server.route("GET", f"{NEXT}fila1", {"success": True, "user": {"_id": "qu1", "user": {"_id": "u1"}}})

    result = await _client(stub_server).get_next_on_queue("fila1", active=True)

    assert result["user"]["_id"] == "qu1"
    assert result["user"]["user"]["_id"] == "u1"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [200, 404])
async def test_next_on_queue_keeps_the_error_code(stub_server, status: int) -> None:
    """Equivalent TS test: src/__test__/api/queue.test.ts — 'Should keep errors[].code when nobody matches'."""
    errors = [{"code": QUEUE_NO_ELIGIBLE_USER, "message": "roleta POA Venda: nenhum corretor passa nos filtros"}]
    stub_server.route("GET", f"{NEXT}fila1", {"success": False, "errors": errors}, status=status)

    with pytest.raises(KonectyAPIError) as error:
        await _client(stub_server).get_next_on_queue("fila1", queue_status=["Available"])

    assert error.value.args[0] == errors
