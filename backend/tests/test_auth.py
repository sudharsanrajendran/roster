"""Sign-in (Microsoft Entra ID) checks, with tokens signed locally by a throw-away key (no network)."""
import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from app import auth

TENANT = "00000000-0000-0000-0000-00000000aaaa"
API = "api://11111111-1111-1111-1111-111111111111"
ORIGIN = "https://roster-demo.example.com"

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeJwks:
    def get_signing_key_from_jwt(self, token):
        return SimpleNamespace(key=KEY.public_key())


def token(key=KEY, **over):
    now = int(time.time())
    claims = {"iss": f"https://login.microsoftonline.com/{TENANT}/v2.0", "aud": API, "tid": TENANT,
              "iat": now, "nbf": now, "exp": now + 3600, "scp": "access_as_user",
              "oid": "test-oid", "name": "Test User"}
    claims.update(over)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256")


def make_client(**cfg_over):
    cfg = auth.AuthConfig(tenant_id=TENANT, audiences=(API,), required_scope="access_as_user",
                          allowed_roles=(), required=True, authority_host="https://login.microsoftonline.com")
    for k, v in cfg_over.items():
        setattr(cfg, k, v)
    app = FastAPI()

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/me")
    def me(request: __import__("fastapi").Request):
        return request.state.user

    auth.install(app, cfg, auth.TokenVerifier(cfg, jwk_client=FakeJwks()))
    app.add_middleware(CORSMiddleware, allow_origins=[ORIGIN], allow_methods=["*"], allow_headers=["*"],
                       allow_credentials=True)
    return TestClient(app)


def bearer(t):
    return {"Authorization": f"Bearer {t}"}


def test_health_is_public():
    assert make_client().get("/api/health").status_code == 200


def test_no_token_is_refused_and_browser_can_read_the_reply():
    r = make_client().get("/api/me", headers={"Origin": ORIGIN})
    assert r.status_code == 401
    assert r.json()["error"] == "not_signed_in"
    assert r.headers["www-authenticate"] == "Bearer"
    assert r.headers["access-control-allow-origin"] == ORIGIN


def test_valid_token_is_accepted():
    r = make_client().get("/api/me", headers=bearer(token()))
    assert r.status_code == 200
    assert r.json() == {"oid": "test-oid", "name": "Test User"}


def test_v1_issuer_and_client_id_audience_are_accepted():
    c = make_client(audiences=(API, "11111111-1111-1111-1111-111111111111"))
    t = token(iss=f"https://sts.windows.net/{TENANT}/", aud="11111111-1111-1111-1111-111111111111")
    assert c.get("/api/me", headers=bearer(t)).status_code == 200


@pytest.mark.parametrize("bad", [
    {"aud": "api://someone-else"},
    {"iss": "https://login.microsoftonline.com/another-tenant/v2.0"},
    {"tid": "another-tenant"},
    {"exp": None},
])
def test_wrong_tokens_are_refused(bad):
    r = make_client().get("/api/me", headers=bearer(token(**bad)))
    assert r.status_code == 401 and r.json()["error"] == "invalid_token"


def test_token_signed_by_another_key_is_refused():
    r = make_client().get("/api/me", headers=bearer(token(key=OTHER_KEY)))
    assert r.status_code == 401 and r.json()["error"] == "invalid_token"


def test_garbage_and_wrong_scheme_are_refused():
    c = make_client()
    assert c.get("/api/me", headers=bearer("not-a-token")).status_code == 401
    assert c.get("/api/me", headers={"Authorization": f"Basic {token()}"}).status_code == 401


def test_expired_token():
    t = token(iat=int(time.time()) - 7200, nbf=int(time.time()) - 7200, exp=int(time.time()) - 3600)
    r = make_client().get("/api/me", headers=bearer(t))
    assert r.status_code == 401 and r.json()["error"] == "token_expired"


def test_missing_scope_is_forbidden():
    r = make_client().get("/api/me", headers=bearer(token(scp="User.Read")))
    assert r.status_code == 403 and r.json()["error"] == "missing_scope"


def test_app_role_restriction():
    c = make_client(allowed_roles=("Roster.Editor",))
    assert c.get("/api/me", headers=bearer(token())).status_code == 403
    assert c.get("/api/me", headers=bearer(token(roles=["Roster.Editor"]))).status_code == 200


def test_cors_preflight_needs_no_token():
    r = make_client().options("/api/me", headers={"Origin": ORIGIN, "Access-Control-Request-Method": "GET",
                                                  "Access-Control-Request-Headers": "authorization"})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == ORIGIN


def test_required_but_not_configured_refuses_to_start():
    app = FastAPI()
    with pytest.raises(RuntimeError):
        auth.install(app, auth.AuthConfig(tenant_id="", audiences=(), required=True))


def test_not_configured_leaves_the_api_open():
    app = FastAPI()

    @app.get("/api/ping")
    def ping():
        return {"ok": True}

    cfg = auth.install(app, auth.AuthConfig(tenant_id="", audiences=(), required=False))
    assert not cfg.enabled
    assert TestClient(app).get("/api/ping").status_code == 200
