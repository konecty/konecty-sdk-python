"""Pergunta ao Konecty se outra pessoa pode ler e alterar um registro.

Par de `src/sdk/domains/checkAccess.ts` no SDK TypeScript. Backend:
`src/server/routes/api/access/check.ts` (konecty/Konecty).
"""

from typing import Any, Dict, List, Optional

from .base import BaseService

CHECK_ACCESS_PATH = "/api/access/check"


class CheckAccessService(BaseService):
    """Serviço de conferência do acesso de outra pessoa."""

    async def check_access(
        self,
        user_id: str,
        document: str,
        record_id: str,
        *,
        fields: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        POST /api/access/check. Corpo: {userId, document, recordId, fields?}.

        `fields` sai do corpo quando é `None`. `data` é {canRead, canUpdate}.
        """
        payload: Dict[str, Any] = {
            "userId": user_id,
            "document": document,
            "recordId": record_id,
        }
        if fields is not None:
            payload["fields"] = fields
        return await self._post(CHECK_ACCESS_PATH, json=payload)
