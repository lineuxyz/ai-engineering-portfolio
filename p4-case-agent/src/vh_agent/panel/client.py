"""HTTP client the panel uses to talk to the agent API (the panel never touches the database)."""

from typing import Any

import httpx

from vh_agent.models import Approval, RunRecord

REQUEST_TIMEOUT_SECONDS = 20.0


class PanelApiError(Exception):
    """The API refused or failed; the message is safe to show to the operator."""


class AgentApiClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        operator_id: str,
        transport: httpx.BaseTransport | None = None,
    ):
        self._http = httpx.Client(
            base_url=base_url,
            headers={"X-Operator-Token": token, "X-Operator-Id": operator_id},
            timeout=REQUEST_TIMEOUT_SECONDS,
            transport=transport,
        )

    def pending_approvals(self) -> list[Approval]:
        return [Approval.model_validate(item) for item in self._request("GET", "/approvals")]

    def recent_runs(self, limit: int = 200) -> list[RunRecord]:
        data = self._request("GET", "/runs", params={"limit": limit})
        return [RunRecord.model_validate(item) for item in data]

    def approve(self, approval_id: int) -> dict[str, Any]:
        return self._request("POST", f"/approvals/{approval_id}/approve")

    def reject(self, approval_id: int) -> dict[str, Any]:
        return self._request("POST", f"/approvals/{approval_id}/reject")

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise PanelApiError("Não foi possível falar com a API do agente.") from exc
        try:
            body = response.json()
        except ValueError as exc:
            raise PanelApiError(f"Resposta inválida da API (HTTP {response.status_code}).") from exc
        if not body.get("ok"):
            error = body.get("error") or {}
            raise PanelApiError(error.get("message", f"Erro HTTP {response.status_code}."))
        return body["data"]
