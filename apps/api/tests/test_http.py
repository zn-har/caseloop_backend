import os
import queue
import secrets
import socket
import subprocess
from collections.abc import Iterator
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from caseloop_api.main import app

WEB_ORIGIN = "http://localhost:3000"
API_ORIGIN = "http://localhost:4000"
PASSWORD = "case-test-password-2026"
OWNER_URL = "postgresql://caseloop:caseloop@127.0.0.1:5432/caseloop"
REPOSITORY = Path(__file__).resolve().parents[3]


@pytest.fixture
def identity_service(monkeypatch) -> Iterator[queue.Queue]:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    monkeypatch.setenv("CASELOOP_IDENTITY_ORIGIN", f"http://127.0.0.1:{port}")
    env = {
        **os.environ,
        "NODE_ENV": "test",
        "CASELOOP_LOCAL_AUTH": "1",
        "CASELOOP_IDENTITY_PORT": str(port),
        "CASELOOP_PUBLIC_API_ORIGIN": API_ORIGIN,
        "CASELOOP_WEB_ORIGIN": WEB_ORIGIN,
        "BETTER_AUTH_SECRET": secrets.token_hex(32),
    }
    monkeypatch.setenv("BETTER_AUTH_SECRET", env["BETTER_AUTH_SECRET"])
    process = subprocess.Popen(
        ["node", "--import", "tsx", "apps/identity/src/index.ts"],
        cwd=REPOSITORY,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
    )
    lines = queue.Queue()

    def read_output():
        for line in process.stdout:
            lines.put(line.strip())
        lines.put("")

    reader = Thread(target=read_output, daemon=True)
    reader.start()
    try:
        wait_for_output(lines, "caseloop-identity listening")
        yield lines
    finally:
        process.terminate()
        process.wait(timeout=10)
        reader.join(timeout=5)
        process.stdout.close()


def wait_for_output(lines: queue.Queue, prefix: str) -> str:
    for _ in range(30):
        try:
            line = lines.get(timeout=10)
        except queue.Empty:
            pytest.fail(f"Identity did not report {prefix}")
        if not line:
            pytest.fail(f"Identity stopped before reporting {prefix}")
        if line.startswith(prefix):
            return line
    pytest.fail(f"Identity did not report {prefix}")


def mail_link(lines: queue.Queue, purpose: str) -> str:
    prefix = f"[local auth] {purpose}: "
    return wait_for_output(lines, prefix).removeprefix(prefix)


def sign_in(client: TestClient, email: str, password: str = PASSWORD):
    response = client.post("/v1/auth/sign-in/email", json={"email": email, "password": password})
    assert response.status_code == 200
    cookies = httpx.Cookies(client.cookies)
    assert any(name.endswith("session_token") for name in cookies)
    client.cookies.clear()
    return cookies


def seed_cases(connection, emails: list[str], references: list[str]):
    with connection.cursor() as cursor:
        for email, reference in zip(emails, references, strict=True):
            cursor.execute("SELECT id, role, email_verified FROM users WHERE email = %s", (email,))
            client_id, role, verified = cursor.fetchone()
            assert role == "client" and verified
            cursor.execute(
                "INSERT INTO cases (ref_id, title, category, city, assistance_type, description, client_id) "
                "VALUES (%s, 'Test case', 'Test', 'Mumbai', 'Test', 'Synthetic case', %s) RETURNING id",
                (reference, client_id),
            )
            case_id = cursor.fetchone()[0]
            cursor.execute(
                "INSERT INTO case_members (case_id, user_id, member_role) VALUES (%s, %s, 'client')",
                (case_id, client_id),
            )


def test_clients_only_see_their_cases_and_password_reset_revokes_sessions(identity_service):
    test_id = uuid4().hex
    emails = [f"{name}-{test_id}@example.test" for name in ("first", "second")]
    references = [f"TEST-{test_id}-{name}" for name in ("A", "B")]
    with (
        TestClient(app, base_url=API_ORIGIN, headers={"Origin": WEB_ORIGIN}) as client,
        psycopg.connect(
            os.environ.get("DATABASE_URL", OWNER_URL), autocommit=True, connect_timeout=5,
        ) as owner,
    ):
        try:
            assert client.get("/healthz").json()["ok"]
            anonymous = client.get("/v1/cases")
            assert anonymous.status_code == 401
            assert anonymous.headers["cache-control"] == "no-store"
            assert client.get("/v1/auth/get-session").status_code == 404

            invalid_signup = client.post("/v1/auth/sign-up/email", json={
                "name": "Unauthorized admin", "email": emails[0], "password": PASSWORD, "role": "admin",
                "consent": True, "policyVersion": "2026-11-30",
            })
            assert invalid_signup.status_code == 400
            assert client.post("/v1/auth/sign-up/email", json={
                "name": "No consent", "email": emails[0], "password": PASSWORD,
            }).status_code == 400

            for i, email in enumerate(emails):
                response = client.post("/v1/auth/sign-up/email", json={
                    "name": f"Client {i + 1}", "email": email, "password": PASSWORD,
                    "consent": True, "policyVersion": "2026-11-30",
                    "callbackURL": f"{WEB_ORIGIN}/?verified=1",
                })
                assert response.status_code == 200
                verification = mail_link(identity_service, "verify email")
                unverified = client.post("/v1/auth/sign-in/email", json={
                    "email": email, "password": PASSWORD,
                })
                assert unverified.status_code == 403
                assert not unverified.headers.get_list("set-cookie")
                response = client.get(verification, follow_redirects=False)
                assert response.status_code in (302, 303), response.text
                assert response.headers["location"] == f"{WEB_ORIGIN}/?verified=1"

            seed_cases(owner, emails, references)
            assert owner.execute(
                "SELECT count(*) FROM consent_records JOIN users ON users.id = consent_records.user_id "
                "WHERE users.email = ANY(%s) AND tos_version = '2026-11-30' AND privacy_version = tos_version",
                (emails,),
            ).fetchone()[0] == 2
            active_sessions = [sign_in(client, email) for email in emails]
            assert client.get("/v1/cases").status_code == 401
            for i, cookies in enumerate(active_sessions):
                client.cookies.update(cookies)
                response = client.get("/v1/cases")
                assert response.json() == {
                    "user": {"name": f"Client {i + 1}"},
                    "cases": [{"refId": references[i], "title": "Test case", "status": "draft"}],
                }
                client.cookies.clear()

            client.cookies.update(active_sessions[0])
            matter = {"title": "Lease review", "category": "Property Law", "city": "Mumbai",
                      "assistanceType": "Contract Review", "urgency": "medium",
                      "description": "Please review the renewal terms in my apartment lease."}
            submission = {"Idempotency-Key": str(uuid4())}
            posted = client.post("/v1/cases", json=matter, headers=submission)
            assert posted.status_code == 201, posted.text
            reference = posted.json()["refId"]
            references.append(reference)
            repeat = client.post("/v1/cases", json=matter, headers=submission)
            assert repeat.status_code == 200 and repeat.json() == posted.json()
            conflict = client.post("/v1/cases", json={**matter, "city": "Delhi"}, headers=submission)
            assert conflict.status_code == 409
            overview = client.get(f"/v1/cases/{reference}").json()
            assert overview["description"] == matter["description"]
            assert [entry["title"] for entry in overview["timeline"]] == ["Matter posted"]
            client.cookies.clear()
            client.cookies.update(active_sessions[1])
            assert client.get(f"/v1/cases/{reference}").status_code == 404
            owner.execute("UPDATE users SET is_active = false WHERE email = %s", (emails[1],))
            assert client.get("/v1/cases").status_code == 403
            assert client.post("/v1/auth/sign-in/email", json={
                "email": emails[1], "password": PASSWORD,
            }).status_code == 403
            assert client.post("/v1/auth/sign-out", json={}).status_code == 200
            client.cookies.clear()
            client.cookies.update(active_sessions[1])
            assert client.get("/v1/cases").status_code == 401
            client.cookies.clear()

            response = client.post("/v1/auth/request-password-reset", json={
                "email": emails[0], "redirectTo": WEB_ORIGIN,
            })
            assert response.status_code == 200
            reset = client.get(mail_link(identity_service, "reset password"), follow_redirects=False)
            token = parse_qs(urlsplit(reset.headers["location"]).query)["token"][0]
            new_password = PASSWORD + "-new"
            assert client.post("/v1/auth/reset-password", json={
                "token": token, "newPassword": new_password,
            }).status_code == 200
            client.cookies.update(active_sessions[0])
            assert client.get("/v1/cases").status_code == 401
            client.cookies.clear()
            client.cookies.update(sign_in(client, emails[0], new_password))
            assert client.get("/v1/cases").status_code == 200
        finally:
            owner.execute("DELETE FROM cases WHERE ref_id = ANY(%s)", (references,))
            owner.execute("DELETE FROM users WHERE email = ANY(%s)", (emails,))


ARCHIVED_AUTHENTICATOR_ROUTES = (
    "/v1/auth/two-factor/enable",
    "/v1/auth/two-factor/verify-totp",
    "/v1/auth/two-factor/verify-backup-code",
)


def test_lawyer_reads_only_assigned_cases_after_password_sign_in(identity_service):
    # Authenticator enforcement is archived (archive/authenticator): password sign-in is enough.
    test_id = uuid4().hex
    email = f"lawyer-{test_id}@example.test"
    reference = f"TEST-{test_id}"
    with (
        TestClient(app, base_url=API_ORIGIN, headers={"Origin": WEB_ORIGIN}) as client,
        psycopg.connect(os.environ.get("DATABASE_URL", OWNER_URL), autocommit=True, connect_timeout=5) as owner,
    ):
        try:
            response = client.post("/v1/auth/sign-up/email", json={
                "name": "Test Lawyer", "email": email, "password": PASSWORD,
                "consent": True, "policyVersion": "2026-11-30",
                "role": "lawyer", "callbackURL": f"{WEB_ORIGIN}/?verified=1",
            })
            assert response.status_code == 200, response.text
            response = client.get(mail_link(identity_service, "verify email"), follow_redirects=False)
            assert response.headers["location"] == f"{WEB_ORIGIN}/?verified=1"

            client.cookies.update(sign_in(client, email))
            assert client.get("/v1/account").json() == {
                "name": "Test Lawyer", "role": "lawyer", "access": "ready",
            }
            for route in ARCHIVED_AUTHENTICATOR_ROUTES:
                assert client.post(route, json={}).status_code == 404

            lawyer_id = owner.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()[0]
            case_id = owner.execute(
                "INSERT INTO cases (ref_id, title, category, city, assistance_type, description, client_id) "
                "VALUES (%s, 'Assigned case', 'Test', 'Mumbai', 'Test', 'Synthetic case', %s) RETURNING id",
                (reference, lawyer_id),
            ).fetchone()[0]
            assert client.get("/v1/cases").json()["cases"] == []
            owner.execute("INSERT INTO case_members (case_id, user_id, member_role) VALUES (%s, %s, 'advocate')",
                          (case_id, lawyer_id))
            assert client.get("/v1/cases").json()["cases"][0]["refId"] == reference
        finally:
            owner.execute("DELETE FROM cases WHERE ref_id = %s", (reference,))
            owner.execute("DELETE FROM users WHERE email = %s", (email,))


def test_provisioned_admin_signs_in_but_cannot_open_the_member_case_route(identity_service):
    email = f"admin-{uuid4().hex}@example.test"
    with (
        TestClient(app, base_url=API_ORIGIN, headers={"Origin": WEB_ORIGIN}) as client,
        psycopg.connect(os.environ.get("DATABASE_URL", OWNER_URL), autocommit=True, connect_timeout=5) as owner,
    ):
        try:
            command = subprocess.run(
                ["node", "--import", "tsx", "apps/identity/src/provision-admin.ts", email, "Test Admin"],
                cwd=REPOSITORY, capture_output=True, text=True, timeout=20,
                env={
                    **os.environ, "CASELOOP_LOCAL_AUTH": "1", "NODE_ENV": "test",
                    "CASELOOP_WEB_ORIGIN": WEB_ORIGIN, "CASELOOP_PUBLIC_API_ORIGIN": API_ORIGIN,
                },
            )
            assert command.returncode == 0, command.stderr
            output = command.stdout.splitlines()
            prefix = "[local auth] verify email: "
            link = next(line.removeprefix(prefix) for line in output if line.startswith(prefix))
            prefix = "[local auth] initial admin password: "
            password = next(line.removeprefix(prefix) for line in output if line.startswith(prefix))
            assert client.get(link, follow_redirects=False).headers["location"] == f"{WEB_ORIGIN}/?verified=1"
            client.cookies.update(sign_in(client, email, password))
            assert client.get("/v1/account").json() == {
                "name": "Test Admin", "role": "admin", "access": "ready",
            }
            assert client.get("/v1/cases").status_code == 403
        finally:
            owner.execute("DELETE FROM users WHERE email = %s", (email,))
