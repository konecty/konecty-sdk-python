"""authCookieHttpOnly (konecty/Konecty#6627): the server says it owns the session cookie.

Same responses as ``src/__test__/api/authCookieHttpOnly.test.ts`` in the TypeScript SDK. This SDK
never writes a cookie, so the parity is the field reaching the caller, and staying absent without
the option.
"""

import pytest

from KonectySdkPython.lib.client import KonectyClient

AUTH_ID = "not-a-real-auth-id"
USER = {"_id": "fake-user-id", "name": "Jane Doe"}


@pytest.mark.asyncio
@pytest.mark.parametrize("extra", [{"authCookieHttpOnly": True}, {}])
async def test_exchange_google_code_and_info_keep_the_field(stub_server, extra) -> None:
    stub_server.route(
        "POST",
        "/api/auth/google/session",
        {"success": True, "logged": True, "authId": AUTH_ID, "user": USER, **extra},
    )
    stub_server.route(
        "GET", "/rest/auth/info", {"logged": True, "user": USER, **extra}
    )
    client = KonectyClient(stub_server.base_url)

    session = await client.exchange_google_code("fake-code")
    info = await client.info()

    assert session.get("authCookieHttpOnly") is extra.get("authCookieHttpOnly")
    assert info.get("authCookieHttpOnly") is extra.get("authCookieHttpOnly")
    assert stub_server.requests[-1]["authorization"] == AUTH_ID


@pytest.mark.asyncio
async def test_get_login_options_exposes_the_cookie_settings(stub_server) -> None:
    stub_server.route(
        "GET",
        "/api/auth/login-options",
        {
            "passwordEnabled": True,
            "authCookieSuffix": "_dev",
            "authCookieHttpOnly": True,
        },
    )

    options = await KonectyClient(stub_server.base_url).get_login_options()

    assert options["authCookieSuffix"] == "_dev"
    assert options["authCookieHttpOnly"] is True
