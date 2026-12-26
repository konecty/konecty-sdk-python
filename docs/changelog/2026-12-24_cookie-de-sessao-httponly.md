# 2026-12-24 — `authCookieHttpOnly` nas respostas de sessão

Konecty com `Namespace.authCookieHttpOnly` (konecty/Konecty#6627) grava o cookie de sessão com `HttpOnly` e avisa:
`exchange_google_code` e `info` trazem `authCookieHttpOnly: true`, e `get_login_options` traz `authCookieSuffix` e
`authCookieHttpOnly`. O SDK não grava cookie, então nada muda no comportamento dele.

O app web que repassa a sessão ao navegador deve gravar o `_authTokenId` dele também com `HttpOnly` quando vir o campo.

Testes em `tests/test_auth_cookie_http_only.py`, com as mesmas respostas do SDK TypeScript.
