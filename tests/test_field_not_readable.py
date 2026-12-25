"""
Filtro ou ordenação por campo sem leitura: o código do servidor chega a quem chama.

Os corpos são os do servidor. Os mesmos, com as mesmas operações, estão em
``src/__test__/api/fieldNotReadable.test.ts`` no SDK TypeScript.
"""

import json

import aiohttp
import pytest
from aiohttp import web

from KonectySdkPython.lib.client import KonectyClient
from KonectySdkPython.lib.exceptions import (
    FIELD_NOT_READABLE,
    KonectyAPIError,
    KonectyFieldNotReadableError,
    KonectySortLimitError,
)
from KonectySdkPython.lib.feature_types import KpiConfig
from KonectySdkPython.lib.filters import KonectyFilter, KonectyFindParams

MESSAGE = "[Product] You don't have permission to filter or sort by: price"
ERRORS = [{"message": MESSAGE, "code": "FIELD_NOT_READABLE"}]
SORT_ERRORS = [{"message": "too many", "code": "SORT_ABOVE_MAX_PAGE_SIZE"}]
OTHER_ERRORS = [{"message": "no", "code": "FORBIDDEN"}]

FILTER = KonectyFilter().add_condition("price", "greater_than", 1)
PARAMS = KonectyFindParams(filter=FILTER)
PIVOT = {"rows": [{"field": "status"}], "values": [{"field": "price", "aggregator": "sum"}]}
GRAPH = {"type": "bar", "xAxis": {"field": "status"}, "yAxis": {"field": "price"}}
QUERY = {"document": "Product", "filter": FILTER.to_json()}
SQL = "SELECT code FROM Product WHERE price > 1"

FIND = "/rest/data/Product/find"
LOOKUP = "/rest/data/Product/lookup/contact"

#: Rotas cuja resposta de sucesso não é JSON: o SDK levantava pelo status, sem ler o corpo.
RAW_CASES = [
    pytest.param("GET", "/rest/stream/Product/findStream", 400, False, lambda c: c.find_stream("Product", PARAMS), id="find_stream"),
    pytest.param("GET", "/rest/data/Product/graph", 400, False, lambda c: c.get_graph("Product", GRAPH, filter_params=FILTER), id="get_graph"),
    pytest.param("GET", "/rest/data/Product/list/Default/csv", 500, False, lambda c: c.export_list("Product", "Default", "csv", filter_params=FILTER), id="export_list"),
    pytest.param("POST", "/rest/query/json", 400, True, lambda c: c.execute_query_json(QUERY), id="execute_query_json"),
    pytest.param("POST", "/rest/query/sql", 400, True, lambda c: c.execute_query_sql(SQL), id="execute_query_sql"),
]

JSON_CASES = [
    pytest.param("GET", "/rest/stream/Product/count", 400, False, lambda c: c.count_stream("Product", FILTER), id="count_stream"),
    pytest.param("GET", "/rest/data/Product/kpi", 400, False, lambda c: c.get_kpi("Product", KpiConfig(operation="count"), filter_params=FILTER), id="get_kpi"),
    pytest.param("GET", "/rest/data/Product/pivot", 400, False, lambda c: c.get_pivot("Product", PIVOT, filter_params=FILTER), id="get_pivot"),
    pytest.param("GET", FIND, 400, False, lambda c: c.find("Product", PARAMS), id="find"),
]

#: Lookup e pivô respondem a recusa em HTTP 200.
OK_STATUS_CASES = [
    pytest.param("GET", LOOKUP, 200, False, lambda c: c.lookup("Product", "contact", PARAMS), id="lookup_200"),
    pytest.param("GET", "/rest/data/Product/pivot", 200, False, lambda c: c.get_pivot("Product", PIVOT), id="get_pivot_200"),
]


def _client(stub_server) -> KonectyClient:
    return KonectyClient(base_url=stub_server.base_url, token="fake-token")


def _answer(stub_server, method, path, status, meta, errors) -> None:
    """A consulta cruzada responde NDJSON, com a recusa em ``_meta``."""
    failure = {"success": False, "errors": errors}
    if not meta:
        stub_server.route(method, path, failure, status=status)
        return
    line = json.dumps({"_meta": failure}) + "\n"
    stub_server.route(
        method, path, web.Response(text=line, status=status, content_type="application/x-ndjson")
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,status,meta,run", RAW_CASES + JSON_CASES + OK_STATUS_CASES)
async def test_refusal_raises_its_own_error(stub_server, method, path, status, meta, run) -> None:
    _answer(stub_server, method, path, status, meta, ERRORS)

    with pytest.raises(KonectyFieldNotReadableError) as caught:
        await run(_client(stub_server))

    assert caught.value.code == FIELD_NOT_READABLE
    assert str(caught.value) == MESSAGE
    assert isinstance(caught.value, KonectyAPIError)


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,status,meta,run", RAW_CASES + JSON_CASES)
async def test_sort_refusal_raises_its_own_error_too(stub_server, method, path, status, meta, run) -> None:
    """O mesmo caminho serve aos códigos que já tinham classe, e estas rotas os descartavam."""
    _answer(stub_server, method, path, status, meta, SORT_ERRORS)

    with pytest.raises(KonectySortLimitError):
        await run(_client(stub_server))


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,status,meta,run", RAW_CASES)
async def test_other_failures_keep_the_status_error(stub_server, method, path, status, meta, run) -> None:
    _answer(stub_server, method, path, status, meta, OTHER_ERRORS)

    with pytest.raises(aiohttp.ClientResponseError) as caught:
        await run(_client(stub_server))

    assert caught.value.status == status


@pytest.mark.asyncio
@pytest.mark.parametrize("errors", [ERRORS, OTHER_ERRORS])
async def test_error_carries_the_status(stub_server, errors) -> None:
    """KPI e gráfico passam a recusar com 400 o que era 500: quem repete o pedido olha o status."""
    stub_server.route("GET", "/rest/data/Product/kpi", {"success": False, "errors": errors}, status=400)

    with pytest.raises(KonectyAPIError) as caught:
        await _client(stub_server).get_kpi("Product", KpiConfig(operation="count"))

    assert caught.value.status == 400


@pytest.mark.asyncio
@pytest.mark.parametrize("body", ["<html>Bad Gateway</html>", "[]", '{"_meta": null}', ""])
async def test_unreadable_body_keeps_the_status_error(stub_server, body) -> None:
    stub_server.route("POST", "/rest/query/json", web.Response(text=body, status=502))

    with pytest.raises(aiohttp.ClientResponseError) as caught:
        await _client(stub_server).execute_query_json(QUERY)

    assert caught.value.status == 502


@pytest.mark.asyncio
async def test_create_with_a_key_the_module_does_not_have(stub_server) -> None:
    errors = [{"message": "[Contact] Field agency._id does not exist", "code": "VALIDATION_ERROR"}]
    stub_server.route("POST", "/rest/data/Contact", {"success": False, "errors": errors})

    with pytest.raises(KonectyAPIError) as caught:
        await _client(stub_server).create("Contact", {"agency._id": "a1"})

    assert caught.value.args[0] == errors
