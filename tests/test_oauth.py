"""SSO login through Immich's OAuth endpoints (immich-drop stays a client of Immich, not of the IdP)."""
import os
import tempfile
from urllib.parse import parse_qs, urlparse

os.environ.setdefault("STATE_DB", os.path.join(tempfile.mkdtemp(), "state.db"))
os.environ.setdefault("SESSION_SECRET", "test")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app.app as drop  # noqa: E402


@pytest.fixture(autouse=True)
def oauth_settings(monkeypatch):
    for key, value in {
        "immich_base_url": "http://immich.test/api",
        "public_base_url": "https://drop.example",
        "immich_oauth_enabled": True,
    }.items():
        monkeypatch.setattr(drop.SETTINGS, key, value)


class Resp:
    def __init__(self, status, data):
        self.status_code, self._data, self.content = status, data, b"x"

    def json(self):
        return self._data


def fake_immich(calls, callback_status=201):
    def post(url, json=None, **_):
        calls.append((url, json))
        if url.endswith("/oauth/authorize"):
            return Resp(201, {"url": "https://idp.example/authorize?state=" + json["state"]})
        if url.endswith("/oauth/callback"):
            return Resp(callback_status, {"accessToken": "tok", "userEmail": "max@example", "userId": "u1", "name": "Max", "isAdmin": True})
        raise AssertionError(url)
    return post


def start(client, calls, monkeypatch, **kw):
    monkeypatch.setattr(drop.requests, "post", fake_immich(calls, **kw))
    r = client.get("/oauth/start", follow_redirects=False)
    assert r.status_code == 302
    return parse_qs(urlparse(r.headers["location"]).query)["state"][0]


def test_round_trip_logs_in(monkeypatch):
    calls, client = [], TestClient(drop.app)
    state = start(client, calls, monkeypatch)
    url, body = calls[0]
    assert body["redirectUri"] == "https://drop.example/oauth/callback"
    assert body["codeChallenge"] and body["state"] == state
    r = client.get(f"/oauth/callback?code=c&state={state}", follow_redirects=False)
    assert r.headers["location"] == "/menu"
    url, body = calls[1]
    assert body["url"] == f"https://drop.example/oauth/callback?code=c&state={state}"
    assert body["state"] == state and body["codeVerifier"]
    assert client.get("/menu", follow_redirects=False).status_code == 200


def test_wrong_state_is_refused(monkeypatch):
    calls, client = [], TestClient(drop.app)
    start(client, calls, monkeypatch)
    r = client.get("/oauth/callback?code=c&state=forged", follow_redirects=False)
    assert r.headers["location"] == "/login?error=sso_state"
    assert len(calls) == 1  # no code exchange
    assert client.get("/menu", follow_redirects=False).status_code in (302, 307)


def test_disabled_by_default_is_404(monkeypatch):
    monkeypatch.setattr(drop.SETTINGS, "immich_oauth_enabled", False)
    assert TestClient(drop.app).get("/oauth/start", follow_redirects=False).status_code == 404


def test_non_ascii_state_is_refused(monkeypatch):
    calls, client = [], TestClient(drop.app)
    start(client, calls, monkeypatch)
    r = client.get("/oauth/callback?code=c&state=%C3%A9", follow_redirects=False)
    assert r.headers["location"] == "/login?error=sso_state"


def test_callback_without_flow_is_refused():
    r = TestClient(drop.app).get("/oauth/callback?code=c&state=x", follow_redirects=False)
    assert r.headers["location"] == "/login?error=sso_state"


def test_immich_rejection(monkeypatch):
    calls, client = [], TestClient(drop.app)
    state = start(client, calls, monkeypatch, callback_status=401)
    r = client.get(f"/oauth/callback?code=c&state={state}", follow_redirects=False)
    assert r.headers["location"] == "/login?error=sso_rejected"


def test_password_login_toggle(monkeypatch):
    monkeypatch.setattr(drop.SETTINGS, "password_login_enabled", False)
    r = TestClient(drop.app).post("/api/login", json={"email": "a", "password": "b"})
    assert r.status_code == 403
    assert TestClient(drop.app).get("/api/config").json()["password_login_enabled"] is False
