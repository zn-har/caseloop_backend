from fastapi.testclient import TestClient

from caseloop_api import main
from caseloop_api.auth.auth import DEMO_ACTORS, DEMO_COOKIE, get_identity_session
from caseloop_api.main import app


def test_demo_is_disabled_by_default(monkeypatch, tmp_path):
    monkeypatch.delenv("DEV", raising=False)
    monkeypatch.setattr(main, "BACKEND_ENV_FILE", tmp_path / ".env")
    with TestClient(app, cookies={DEMO_COOKIE: "client"}) as client:
        assert client.get("/healthz").json()["ok"]
        assert client.post("/v1/demo/workspace/client").status_code == 404
        assert client.get("/v1/cases").status_code == 401
        assert client.get("/v1/auth/get-session").status_code == 404


def test_only_supported_demo_roles_can_be_selected(monkeypatch, tmp_path):
    monkeypatch.delenv("DEV", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("DEV=TRUE\n", encoding="utf-8")
    monkeypatch.setattr(main, "BACKEND_ENV_FILE", env_file)
    with TestClient(app) as client:
        assert client.post("/v1/demo/workspace/admin").status_code == 422
        assert client.post("/v1/demo/workspace/lawyer").status_code == 204
        assert client.cookies[DEMO_COOKIE] == "lawyer"
        assert client.delete("/v1/demo/workspace").status_code == 204
        assert DEMO_COOKIE not in client.cookies


def test_selected_actor_is_a_fixed_fixture(monkeypatch):
    from types import SimpleNamespace

    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(demo_enabled=True)),
        cookies={DEMO_COOKIE: "client"},
    )
    assert get_identity_session(request).user.id == DEMO_ACTORS["client"]
    request.cookies[DEMO_COOKIE] = str(DEMO_ACTORS["lawyer"])
    assert get_identity_session(request) is None
