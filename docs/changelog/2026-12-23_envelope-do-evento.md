# 2026-12-23: envelope do evento (`parse_konecty_event`)

- **`parse_konecty_event(raw)`**: lê a mensagem das regras `events[]` (fila e webhook) e devolve `KonectyEvent`, com
  `KonectyEventActor` e `KonectyEventImpersonator`. Par do `parseKonectyEvent` do SDK TypeScript.
- Mensagem anterior ao envelope traz os campos novos em `None`. O envelope sai do Konecty desde a tag 4.3.24.
- As mesmas entradas e saídas estão em `tests/test_events.py` e `src/__test__/events/parseKonectyEvent.test.ts`.
