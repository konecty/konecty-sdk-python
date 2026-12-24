"""Testes de `check_access` (POST /api/access/check).

Paridade com o SDK TypeScript: `src/__test__/api/checkAccess.test.ts` afirma a mesma entrada e a mesma
saída. Lá o erro volta como `{success: false, errors}`; aqui levanta KonectyAPIError com os mesmos erros.
"""

import pytest

from KonectySdkPython.lib.client import KonectyClient
from KonectySdkPython.lib.exceptions import KonectyAPIError

TOKEN = "kpat_fake"
PATH = "/api/access/check"


def _client(stub_server) -> KonectyClient:
    return KonectyClient(base_url=stub_server.base_url, token=TOKEN)


@pytest.mark.asyncio
async def test_check_access_posts_question_and_returns_answer(stub_server) -> None:
    """Par: it('Should POST /api/access/check with the question and return canRead and canUpdate')."""
    answer = {"success": True, "data": {"canRead": True, "canUpdate": False}}
    stub_server.route("POST", PATH, answer)

    result = await _client(stub_server).check_access(
        "user-1", "Contact", "contact-1", fields=["notes", "cpf"]
    )

    assert result == answer
    request = stub_server.requests[0]
    assert request["method"] == "POST"
    assert request["raw_path"] == PATH
    assert request["authorization"] == TOKEN
    assert request["json"] == {
        "userId": "user-1",
        "document": "Contact",
        "recordId": "contact-1",
        "fields": ["notes", "cpf"],
    }


@pytest.mark.asyncio
async def test_check_access_omits_fields_when_not_given(stub_server) -> None:
    """Par: it('Should omit fields from the body when not given')."""
    answer = {"success": True, "data": {"canRead": False, "canUpdate": True}}
    stub_server.route("POST", PATH, answer)

    result = await _client(stub_server).check_access("user-1", "Contact", "contact-1")

    assert result == answer
    assert stub_server.requests[0]["json"] == {
        "userId": "user-1",
        "document": "Contact",
        "recordId": "contact-1",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "message", "code"),
    [
        (400, "[Contato] Unknown field: xpto", "VALIDATION_ERROR"),
        (401, "Unauthorized", "UNAUTHORIZED"),
        (
            403,
            "Service account with the 'checkAccess' capability required",
            "FORBIDDEN",
        ),
        (404, "[Contato] Record not found", "NOT_FOUND"),
        (500, "Internal server error", "INTERNAL_ERROR"),
    ],
)
async def test_check_access_forwards_errors(
    stub_server, status: int, message: str, code: str
) -> None:
    """Par: it.each('Should return the %d body as an error, never as a denied access')."""
    errors = [{"message": message, "code": code}]
    stub_server.route("POST", PATH, {"success": False, "errors": errors}, status=status)

    with pytest.raises(KonectyAPIError) as raised:
        await _client(stub_server).check_access("user-1", "Contact", "contact-1")

    assert raised.value.args[0] == errors
