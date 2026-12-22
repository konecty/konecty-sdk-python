# 2026-12-22: próximo da roleta (`get_next_on_queue`)

- **`KonectyClient.get_next_on_queue(queue_id, *, active=None, queue_status=None, exclude=None)`**: método novo sobre
  `GET /rest/data/Queue/queue/next/{queue_id}`, par do `getNextOnQueue` do SDK TypeScript.
- Os filtros pulam quem não passa sem tirar a vez de ninguém. Quando ninguém passa, levanta `KonectyAPIError` com
  `error.args[0][0]["code"] == "QUEUE_NO_ELIGIBLE_USER"`.
- Os filtros exigem um Konecty que os conheça; um servidor anterior os ignora e devolve o próximo da fila.
- A URL é a mesma do SDK TypeScript, byte a byte (salvo apóstrofo, que não existe em `_id`): `tests/test_queue.py` e `src/__test__/api/queue.test.ts` usam o mesmo vetor.
