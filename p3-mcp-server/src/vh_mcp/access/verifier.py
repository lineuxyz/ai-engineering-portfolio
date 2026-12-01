"""Bearer JWT verification behind an interface, so tests use a locally generated key pair."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import jwt
from jwt import PyJWKClient
from vh_core.contracts import Scope

logger = logging.getLogger(__name__)

REQUIRED_CLAIMS = ("exp", "iss", "aud", "sub")
JWKS_CACHE_SECONDS = 300
JWKS_TIMEOUT_SECONDS = 5
SERVICE_UNAVAILABLE = 503
UNAUTHORIZED = 401


@dataclass(frozen=True)
class Principal:
    """Who is calling and what they may do. Never carries the raw token."""

    subject: str
    scopes: frozenset[str]
    client_id: str | None = None

    def has_scope(self, scope: Scope | str) -> bool:
        return str(scope) in self.scopes


ANONYMOUS_ACTOR = "anonymous"


class AuthError(Exception):
    """Authentication failed. ``reason`` is a short machine code that goes to the audit log;
    ``public_message`` is the only text the caller sees."""

    def __init__(self, reason: str, public_message: str, status: int = UNAUTHORIZED):
        super().__init__(reason)
        self.reason = reason
        self.public_message = public_message
        self.status = status


class TokenVerifier(Protocol):
    def verify(self, token: str) -> Principal:
        """Return the principal or raise ``AuthError``. Blocking: callers run it in a thread."""
        ...


class KeyResolver(Protocol):
    def signing_key(self, token: str) -> Any:
        """Return the public key that should verify ``token`` or raise ``AuthError``."""
        ...


@dataclass(frozen=True)
class StaticKeyResolver:
    """One fixed public key. For tests and the local dev key pair."""

    public_key: Any

    def signing_key(self, token: str) -> Any:
        return self.public_key


class JwksKeyResolver:
    """Fetches (and caches) the provider's JWKS; picks the key by the token's ``kid``."""

    def __init__(self, jwks_url: str):
        self._client = PyJWKClient(
            jwks_url, cache_keys=True, lifespan=JWKS_CACHE_SECONDS, timeout=JWKS_TIMEOUT_SECONDS
        )

    def signing_key(self, token: str) -> Any:
        try:
            return self._client.get_signing_key_from_jwt(token).key
        except jwt.PyJWKClientConnectionError as exc:
            logger.error("JWKS endpoint unreachable: %s", exc)
            raise AuthError(
                "jwks_unavailable",
                "Não foi possível validar o token agora. Tente novamente em instantes.",
                status=SERVICE_UNAVAILABLE,
            ) from exc
        except jwt.PyJWTError as exc:
            raise AuthError("unknown_key", "Token inválido.") from exc


def _scopes_from_claims(claims: dict[str, Any]) -> frozenset[str]:
    """RFC 9068 uses a space-delimited ``scope`` string; some providers send a ``scp`` list."""
    scope = claims.get("scope")
    if isinstance(scope, str):
        return frozenset(scope.split())
    scp = claims.get("scp")
    if isinstance(scp, list):
        return frozenset(str(item) for item in scp)
    return frozenset()


# Order matters: subclasses first.
_ERROR_REASONS: tuple[tuple[type[jwt.PyJWTError], str, str], ...] = (
    (jwt.ExpiredSignatureError, "expired", "Token expirado. Obtenha um novo token."),
    (jwt.InvalidAudienceError, "wrong_audience", "Token emitido para outro serviço."),
    (jwt.InvalidIssuerError, "wrong_issuer", "Token emitido por um provedor não confiável."),
    (jwt.InvalidSignatureError, "bad_signature", "Assinatura do token inválida."),
    (jwt.MissingRequiredClaimError, "missing_claim", "Token sem as informações obrigatórias."),
    (jwt.InvalidAlgorithmError, "bad_algorithm", "Algoritmo de assinatura não aceito."),
    (jwt.DecodeError, "malformed", "Token malformado."),
)


def _classify(exc: jwt.PyJWTError) -> AuthError:
    for error_type, reason, message in _ERROR_REASONS:
        if isinstance(exc, error_type):
            return AuthError(reason, message)
    return AuthError("invalid", "Token inválido.")


class JwtVerifier:
    """Checks signature, expiry, issuer and audience, and requires ``sub``."""

    def __init__(
        self,
        key_resolver: KeyResolver,
        *,
        issuer: str,
        audience: str,
        algorithms: Sequence[str],
    ):
        self._keys = key_resolver
        self._issuer = issuer
        self._audience = audience
        self._algorithms = list(algorithms)

    def verify(self, token: str) -> Principal:
        try:
            key = self._keys.signing_key(token)
            claims = jwt.decode(
                token,
                key,
                algorithms=self._algorithms,
                audience=self._audience,
                issuer=self._issuer,
                options={"require": list(REQUIRED_CLAIMS)},
            )
        except AuthError:
            raise
        except jwt.PyJWTError as exc:
            raise _classify(exc) from exc
        subject = str(claims["sub"])
        client_id = claims.get("client_id") or claims.get("azp")
        return Principal(
            subject=subject,
            scopes=_scopes_from_claims(claims),
            client_id=str(client_id) if client_id else None,
        )
