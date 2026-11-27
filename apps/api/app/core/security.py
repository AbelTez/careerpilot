import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient

from app.core.config import settings

bearer_scheme = HTTPBearer(auto_error=False)

_ASYMMETRIC_ALGS = {"RS256", "ES256", "EdDSA"}


@dataclass(frozen=True, slots=True)
class AuthUser:
    """Verified Supabase JWT identity (never reads untrusted user_metadata for authz)."""

    id: uuid.UUID
    email: str
    full_name: str | None = None
    role: str = "authenticated"


@lru_cache(maxsize=4)
def _get_jwk_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(jwks_url, cache_keys=True, lifespan=3600)


def decode_supabase_jwt(token: str) -> dict[str, Any]:
    """Verify and decode a Supabase access token (HS256 secret or JWKS asymmetric)."""
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_token", "message": "Malformed authorization token"},
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    alg = header.get("alg", "")
    decode_kwargs: dict[str, Any] = {
        "audience": "authenticated",
        "options": {"require": ["sub", "exp"]},
    }
    if settings.supabase_url:
        decode_kwargs["issuer"] = f"{settings.supabase_url.rstrip('/')}/auth/v1"

    try:
        if alg == "HS256":
            if not settings.supabase_jwt_secret:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail={
                        "code": "auth_misconfigured",
                        "message": "SUPABASE_JWT_SECRET is not configured",
                    },
                )
            return jwt.decode(
                token,
                settings.supabase_jwt_secret,
                algorithms=["HS256"],
                **decode_kwargs,
            )

        if alg in _ASYMMETRIC_ALGS:
            if not settings.supabase_url:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail={
                        "code": "auth_misconfigured",
                        "message": "SUPABASE_URL is required for JWKS verification",
                    },
                )
            jwks_url = f"{settings.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
            signing_key = _get_jwk_client(jwks_url).get_signing_key_from_jwt(token)
            return jwt.decode(
                token,
                signing_key.key,
                algorithms=[alg],
                **decode_kwargs,
            )

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "unsupported_alg", "message": f"Unsupported JWT algorithm: {alg}"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    except HTTPException:
        raise
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "token_expired", "message": "Session token has expired"},
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_token", "message": "Could not validate credentials"},
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> AuthUser:
    """FastAPI dependency returning the verified Supabase user from Bearer JWT."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "missing_token", "message": "Authorization Bearer token is required"},
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_supabase_jwt(credentials.credentials)
    sub = payload.get("sub")
    email = payload.get("email")
    if not sub or not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_claims", "message": "Token missing required subject or email"},
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_id = uuid.UUID(str(sub))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_claims", "message": "Token subject is not a valid UUID"},
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user_meta = payload.get("user_metadata")
    full_name: str | None = None
    if isinstance(user_meta, dict) and isinstance(user_meta.get("full_name"), str):
        full_name = user_meta["full_name"]

    return AuthUser(
        id=user_id,
        email=str(email),
        full_name=full_name,
        role=str(payload.get("role", "authenticated")),
    )
