"""Microsoft Entra ID (Azure AD) sign-in for the API.

When ``NOC_AUTH_TENANT_ID`` and ``NOC_AUTH_AUDIENCE`` are set, every ``/api/*`` request except
``/api/health`` must carry a valid Entra ID access token (``Authorization: Bearer <token>``) issued for
this API. Without that configuration the API is open, which is meant for local use only; set
``NOC_AUTH_REQUIRED=true`` on a hosted backend so it refuses to start unconfigured.

Checked on every request: signature (keys published by Microsoft for the tenant), issuer (the configured
tenant), audience (this API), expiry / not-before, the delegated scope (default ``access_as_user``) and,
optionally, an app role. Tokens are never logged.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from typing import Any

import jwt
from fastapi import Request
from fastapi.responses import JSONResponse

log = logging.getLogger("noc-roster.auth")

PUBLIC_PATHS = frozenset({"/api/health"})


def _split(value: str | None) -> tuple[str, ...]:
    return tuple(v.strip() for v in (value or "").split(",") if v.strip())


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class AuthConfig:
    tenant_id: str = field(default_factory=lambda: os.environ.get("NOC_AUTH_TENANT_ID", "").strip())
    # the API's Application ID URI (api://<client-id>) and/or its client id - tokens carry either
    audiences: tuple[str, ...] = field(default_factory=lambda: _split(os.environ.get("NOC_AUTH_AUDIENCE")))
    required_scope: str = field(default_factory=lambda: os.environ.get("NOC_AUTH_SCOPE", "access_as_user").strip())
    # optional: only users holding one of these app roles may use the API
    allowed_roles: tuple[str, ...] = field(default_factory=lambda: _split(os.environ.get("NOC_AUTH_ALLOWED_ROLES")))
    required: bool = field(default_factory=lambda: _truthy(os.environ.get("NOC_AUTH_REQUIRED")))
    authority_host: str = field(default_factory=lambda: os.environ.get(
        "NOC_AUTH_AUTHORITY_HOST", "https://login.microsoftonline.com").rstrip("/"))

    @property
    def enabled(self) -> bool:
        return bool(self.tenant_id and self.audiences)

    @property
    def issuers(self) -> tuple[str, ...]:
        # v2.0 tokens (recommended, accessTokenAcceptedVersion = 2) and v1.0 tokens
        return (f"{self.authority_host}/{self.tenant_id}/v2.0", f"https://sts.windows.net/{self.tenant_id}/")

    @property
    def jwks_url(self) -> str:
        return f"{self.authority_host}/{self.tenant_id}/discovery/v2.0/keys"

    def check(self) -> None:
        """Called at start-up: a backend that must be protected never starts unprotected."""
        if self.required and not self.enabled:
            raise RuntimeError("NOC_AUTH_REQUIRED is set but NOC_AUTH_TENANT_ID / NOC_AUTH_AUDIENCE are missing - "
                               "refusing to start without sign-in.")
        if not self.enabled:
            log.warning("Sign-in is NOT configured: the API is open. Use this only on a local machine.")


class AuthError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


class TokenVerifier:
    def __init__(self, cfg: AuthConfig, jwk_client: Any | None = None):
        self.cfg = cfg
        # signing keys are fetched from Microsoft and cached (re-fetched when an unknown key id appears)
        self.jwks = jwk_client or jwt.PyJWKClient(cfg.jwks_url, cache_keys=True, lifespan=3600, timeout=10)

    def verify(self, token: str) -> dict[str, Any]:
        try:
            key = self.jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token, key, algorithms=["RS256"], audience=list(self.cfg.audiences),
                issuer=list(self.cfg.issuers), leeway=60,
                options={"require": ["exp", "iat", "iss", "aud"]})
        except jwt.ExpiredSignatureError as exc:
            raise AuthError(401, "token_expired", "Your sign-in has expired. Please sign in again.") from exc
        except (jwt.PyJWTError, ValueError) as exc:
            raise AuthError(401, "invalid_token", "The sign-in token is not valid for this application.") from exc
        if claims.get("tid") and claims["tid"] != self.cfg.tenant_id:
            raise AuthError(401, "invalid_token", "The sign-in token is not valid for this application.")
        scopes = set(str(claims.get("scp", "")).split())
        roles = set(claims.get("roles") or [])
        if self.cfg.required_scope and self.cfg.required_scope not in scopes:
            raise AuthError(403, "missing_scope", "The sign-in does not grant access to the roster API.")
        if self.cfg.allowed_roles and not roles & set(self.cfg.allowed_roles):
            raise AuthError(403, "forbidden", "Your account is not allowed to use the Roster Automation.")
        return claims


def install(app: Any, cfg: AuthConfig | None = None, verifier: TokenVerifier | None = None) -> AuthConfig:
    """Add the sign-in check to the FastAPI app (no effect when sign-in is not configured)."""
    cfg = cfg or AuthConfig()
    cfg.check()
    if not cfg.enabled:
        return cfg
    ver = verifier or TokenVerifier(cfg)

    @app.middleware("http")
    async def require_sign_in(request: Request, call_next):
        path = request.url.path
        # CORS pre-flight requests carry no token; non-API paths are static files
        if request.method == "OPTIONS" or not path.startswith("/api/") or path in PUBLIC_PATHS:
            return await call_next(request)
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        try:
            if scheme.lower() != "bearer" or not token.strip():
                raise AuthError(401, "not_signed_in", "Please sign in to use the Roster Automation.")
            claims = ver.verify(token.strip())
        except AuthError as exc:
            return JSONResponse(status_code=exc.status, headers={"WWW-Authenticate": "Bearer"},
                                content={"error": exc.code, "message": exc.message, "details": None})
        request.state.user = {"oid": claims.get("oid"), "name": claims.get("name")}
        return await call_next(request)

    return cfg
