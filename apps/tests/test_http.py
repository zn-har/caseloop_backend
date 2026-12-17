from fastapi.testclient import TestClient

from caseloop_api.main import app


def test_legacy_demo_settings_cannot_bypass_sign_in(monkeypatch):
    monkeypatch.setenv("DEV", "TRUE")
    with TestClient(app, cookies={"caseloop_demo_role": "client"}) as client:
        assert client.get("/healthz").json()["ok"]
        assert client.post("/v1/demo/workspace/client").status_code == 404
        assert client.delete("/v1/demo/workspace").status_code == 404
        assert client.get("/v1/account").status_code == 401
        assert client.get("/v1/cases").status_code == 401
        assert client.get("/v1/auth/session").json() == {"stage": "signed_out"}
