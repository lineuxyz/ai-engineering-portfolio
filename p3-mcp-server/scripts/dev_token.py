"""DEV ONLY: mint bearer tokens from a local key pair to try the server on your machine.

This stands in for the managed OAuth provider that issues real tokens in production.
Never point a production server's JWKS at the key pair this script creates.

Usage:
    python scripts/dev_token.py --scope orders:read --scope cases:read --scope kb:read
    python -m http.server 9000 --directory .dev-keys &   # serves jwks.json locally
    export VH_MCP_JWKS_URL="http://localhost:9000/jwks.json"
    export VH_MCP_ISSUER="https://dev-issuer.invalid"
    export VH_MCP_AUDIENCE="http://localhost:8003/mcp"
"""

import argparse
import base64
import json
import sys
import time
from pathlib import Path
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

DEV_KEY_DIR = Path(".dev-keys")
DEV_KID = "dev-key-1"
DEV_ISSUER = "https://dev-issuer.invalid"
DEV_AUDIENCE = "http://localhost:8003/mcp"
DEFAULT_TTL_SECONDS = 3600
RSA_KEY_BITS = 2048
RSA_PUBLIC_EXPONENT = 65537
ALL_SCOPES = ("orders:read", "cases:read", "kb:read", "refunds:write")
WARNING = "DEV ONLY key pair: never use in production.\n"


def generate_key_pair() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=RSA_PUBLIC_EXPONENT, key_size=RSA_KEY_BITS)


def _b64url(value: int) -> str:
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def jwks_document(private_key: rsa.RSAPrivateKey, kid: str = DEV_KID) -> dict[str, Any]:
    numbers = private_key.public_key().public_numbers()
    key = {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "kid": kid,
        "n": _b64url(numbers.n),
        "e": _b64url(numbers.e),
    }
    return {"keys": [key]}


def mint_token(
    private_key: rsa.RSAPrivateKey,
    *,
    subject: str,
    scopes: list[str],
    issuer: str = DEV_ISSUER,
    audience: str = DEV_AUDIENCE,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    now: float | None = None,
    kid: str = DEV_KID,
) -> str:
    issued_at = int(now if now is not None else time.time())
    claims = {
        "iss": issuer,
        "aud": audience,
        "sub": subject,
        "scope": " ".join(scopes),
        "iat": issued_at,
        "exp": issued_at + ttl_seconds,
    }
    return jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": kid})


def load_or_create_key(directory: Path = DEV_KEY_DIR) -> rsa.RSAPrivateKey:
    private_path = directory / "private.pem"
    if private_path.exists():
        loaded = serialization.load_pem_private_key(private_path.read_bytes(), password=None)
        if not isinstance(loaded, rsa.RSAPrivateKey):
            raise SystemExit(f"{private_path} is not an RSA key.")
        return loaded
    directory.mkdir(parents=True, exist_ok=True)
    key = generate_key_pair()
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    private_path.write_bytes(pem)
    private_path.chmod(0o600)
    (directory / "jwks.json").write_text(json.dumps(jwks_document(key), indent=2), encoding="utf-8")
    sys.stderr.write(f"Created dev key pair in {directory}/ (jwks.json is the public part).\n")
    return key


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scope", action="append", default=[], choices=ALL_SCOPES)
    parser.add_argument("--sub", default="dev-user")
    parser.add_argument("--ttl", type=int, default=DEFAULT_TTL_SECONDS, help="seconds")
    parser.add_argument("--issuer", default=DEV_ISSUER)
    parser.add_argument("--audience", default=DEV_AUDIENCE)
    args = parser.parse_args(argv)
    key = load_or_create_key()
    sys.stderr.write(WARNING)
    scopes = args.scope or list(ALL_SCOPES[:3])  # read-only by default
    token = mint_token(
        key,
        subject=args.sub,
        scopes=scopes,
        issuer=args.issuer,
        audience=args.audience,
        ttl_seconds=args.ttl,
    )
    sys.stdout.write(token + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
