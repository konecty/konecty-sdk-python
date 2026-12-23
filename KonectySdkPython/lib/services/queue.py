"""Roleta (Queue): próximo corretor de GET /rest/data/Queue/queue/next/{queueId}."""

from typing import Any, Dict, List, Literal, Optional
from urllib.parse import quote

from .base import BaseService

QueueStatus = Literal["Available", "Busy", "Paused"]

#: Código em ``errors[].code`` quando a roleta tem corretores e nenhum passa nos filtros.
QUEUE_NO_ELIGIBLE_USER = "QUEUE_NO_ELIGIBLE_USER"


def _next_path(
    queue_id: str,
    active: Optional[bool],
    queue_status: Optional[List[QueueStatus]],
    exclude: Optional[List[str]],
) -> str:
    """Monta path e query na ordem fixa do SDK TypeScript; filtro ausente ou lista vazia não vai na URL."""
    params = []
    if active is not None:
        params.append(f"active={'true' if active else 'false'}")
    if queue_status:
        params.append(f"queueStatus={quote(','.join(queue_status), safe='')}")
    if exclude:
        params.append(f"exclude={quote(','.join(exclude), safe='')}")
    query = f"?{'&'.join(params)}" if params else ""
    return f"/rest/data/Queue/queue/next/{quote(queue_id, safe='')}{query}"


class QueueService(BaseService):
    """Service for the broker queue (roleta)."""

    async def get_next_on_queue(
        self,
        queue_id: str,
        *,
        active: Optional[bool] = None,
        queue_status: Optional[List[QueueStatus]] = None,
        exclude: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """GET /rest/data/Queue/queue/next/{queue_id}. See ``KonectyClient.get_next_on_queue``."""
        return await self._get(_next_path(queue_id, active, queue_status, exclude))
