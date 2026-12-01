"""Client for P2's knowledge base (``POST {VH_KB_URL}/ask``) behind an injectable interface."""

import logging
from collections.abc import Callable
from typing import Protocol

import httpx
from vh_core.contracts import AskRequest, AskResponse

logger = logging.getLogger(__name__)

ASK_PATH = "/ask"
SERVER_ERROR_MIN = 500
CLIENT_ERROR_MIN = 400


class KbError(Exception):
    """The knowledge base could not answer. ``message`` is safe to show to the model."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class KbClient(Protocol):
    async def ask(self, request: AskRequest) -> AskResponse: ...


class HttpKbClient:
    def __init__(
        self, base_url: str, timeout_seconds: float, client: httpx.AsyncClient | None = None
    ):
        self._url = base_url.rstrip("/") + ASK_PATH
        self._timeout = timeout_seconds
        self._client = client

    async def ask(self, request: AskRequest) -> AskResponse:
        try:
            response = await self._post(request)
        except httpx.TimeoutException as exc:
            logger.warning("kb timeout url=%s", self._url)
            raise KbError(
                "A base de conhecimento demorou demais para responder. "
                "Tente novamente em instantes ou reformule a pergunta de forma mais curta."
            ) from exc
        except httpx.HTTPError as exc:
            logger.error("kb unreachable url=%s error=%s", self._url, type(exc).__name__)
            raise KbError(
                "A base de conhecimento está indisponível no momento. "
                "Não invente a política: informe que não foi possível consultá-la e tente depois."
            ) from exc
        return self._parse(response)

    async def _post(self, request: AskRequest) -> httpx.Response:
        payload = request.model_dump(mode="json", exclude_none=True)
        if self._client is not None:
            return await self._client.post(self._url, json=payload, timeout=self._timeout)
        async with httpx.AsyncClient() as client:
            return await client.post(self._url, json=payload, timeout=self._timeout)

    @staticmethod
    def _parse(response: httpx.Response) -> AskResponse:
        if response.status_code >= SERVER_ERROR_MIN:
            logger.error("kb upstream error status=%s", response.status_code)
            raise KbError(
                "A base de conhecimento retornou um erro interno. "
                "Não invente a política; tente novamente mais tarde."
            )
        if response.status_code >= CLIENT_ERROR_MIN:
            logger.warning("kb rejected request status=%s", response.status_code)
            raise KbError(
                "A base de conhecimento recusou a pergunta. "
                "Reescreva a pergunta com 3 a 2000 caracteres, em português, sobre uma política."
            )
        try:
            return AskResponse.model_validate(response.json())
        except ValueError as exc:  # JSON decoding and pydantic validation both derive from it
            logger.error("kb returned an unexpected body")
            raise KbError(
                "A base de conhecimento respondeu em um formato inesperado. "
                "Não use essa resposta; tente novamente mais tarde."
            ) from exc


class FakeKbClient:
    """Scripted KB for tests and offline evals."""

    def __init__(
        self,
        response: AskResponse | None = None,
        error: KbError | None = None,
        handler: Callable[[AskRequest], AskResponse] | None = None,
    ):
        self._response = response
        self._error = error
        self._handler = handler
        self.requests: list[AskRequest] = []

    async def ask(self, request: AskRequest) -> AskResponse:
        self.requests.append(request)
        if self._error is not None:
            raise self._error
        if self._handler is not None:
            return self._handler(request)
        if self._response is None:
            raise AssertionError("FakeKbClient has no scripted response")
        return self._response
