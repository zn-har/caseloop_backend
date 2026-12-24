import os
import re
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from fastapi import HTTPException

from caseloop_api.auth import supabase
from caseloop_api.auth.sessions import token_hash
from caseloop_api.main import app
from caseloop_api.routes.v1.endpoints import auth as auth_routes

DOMAIN = "@auth.test"
PASSWORD = "correct horse battery staple"


@pytest.fixture
def site(monkeypatch):
    """A browser on the Caseloop site, with outgoing email captured instead of sent."""
    monkeypatch.setenv("CASELOOP_COOKIE_SECURE", "false")
    monkeypatch.setenv("CASELOOP_WEB_ORIGIN", "http://web.test")
    inbox = []
    credentials = {}

    def create_user(email, password):
        assert email not in credentials
        account_id = str(uuid4())
        credentials[email] = (account_id, password)
        return account_id

    def authenticate(email, password):
        account_id, current_password = credentials.get(email, (None, None))
        return account_id if current_password == password else None

    def update_password(account_id, password):
        email = next(email for email, (subject, _) in credentials.items() if subject == account_id)
        credentials[email] = (account_id, password)

    def delete_user(account_id):
        for email, (subject, _) in list(credentials.items()):
            if subject == account_id:
                del credentials[email]

    monkeypatch.setattr(supabase, "create_user", create_user)
    monkeypatch.setattr(supabase, "delete_user", delete_user)
    monkeypatch.setattr(supabase, "authenticate", authenticate)
    monkeypatch.setattr(supabase, "update_password", update_password)
    monkeypatch.setattr(auth_routes, "send_mail_quietly", lambda to, subject, text: inbox.append((to, subject, text)))
    owner_url = os.getenv("DATABASE_URL", "postgres://caseloop:caseloop@127.0.0.1:5432/caseloop")
    with psycopg.connect(owner_url, autocommit=True) as owner, TestClient(app) as browser:
        try:
            browser.credentials = credentials
            yield browser, inbox, owner
        finally:
            ids = [r[0] for r in owner.execute("SELECT id FROM users WHERE email LIKE %s", ("%" + DOMAIN,))]
            owner.execute("DELETE FROM verifications WHERE identifier = ANY(%s)",
                          ([str(i) for i in ids],))
            owner.execute("DELETE FROM audit_logs WHERE actor_user_id = ANY(%s)", (ids,))
            owner.execute("DELETE FROM users WHERE id = ANY(%s)", (ids,))


def link_token(inbox, subject_part):
    to, subject, text = next(m for m in reversed(inbox) if subject_part in m[1])
    return re.search(r"token=([\w-]+)", text).group(1)


def sign_up(browser, email, role="client", password=PASSWORD):
    return browser.post("/v1/auth/sign-up", json={"name": "Asha Rao", "email": email, "password": password,
                                                   "role": role, "acceptTerms": True})


def verified_account(browser, inbox, email, role="client"):
    assert sign_up(browser, email, role).status_code == 202
    assert browser.post("/v1/auth/email/verify", json={"token": link_token(inbox, "Confirm")}).status_code == 200


def sign_in(browser, email, password=PASSWORD):
    return browser.post("/v1/auth/sign-in", json={"email": email, "password": password})


def test_a_client_confirms_their_email_before_they_can_sign_in(site):
    browser, inbox, _ = site
    email = "asha" + DOMAIN
    assert sign_up(browser, email).status_code == 202
    blocked = sign_in(browser, email)
    assert blocked.status_code == 403 and blocked.json()["error"] == "email_unverified"

    token = link_token(inbox, "Confirm")
    assert browser.post("/v1/auth/email/verify", json={"token": token}).status_code == 200
    assert browser.post("/v1/auth/email/verify", json={"token": token}).status_code == 400  # single use

    assert sign_in(browser, email).json() == {"stage": "signed_in"}
    assert browser.get("/v1/account").json()["role"] == "client"
    assert browser.post("/v1/auth/sign-out").status_code == 204
    assert browser.get("/v1/account").status_code == 401


def test_sign_up_does_not_reveal_or_change_an_existing_account(site):
    browser, inbox, _ = site
    email = "taken" + DOMAIN
    verified_account(browser, inbox, email)
    again = sign_up(browser, email, password="a different password entirely")
    assert again.status_code == 202 and again.json() == {"status": "check_email"}
    assert inbox[-1][1] == "You already have a Caseloop account"
    assert sign_in(browser, email, "a different password entirely").status_code == 401
    assert sign_in(browser, email).status_code == 200


def test_unknown_email_and_wrong_password_read_the_same(site):
    browser, inbox, _ = site
    verified_account(browser, inbox, "known" + DOMAIN)
    unknown = sign_in(browser, "nobody" + DOMAIN)
    wrong = sign_in(browser, "known" + DOMAIN, "not the password at all")
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json() == wrong.json()


def test_repeated_wrong_passwords_lock_the_account(site):
    browser, inbox, _ = site
    email = "guessed" + DOMAIN
    verified_account(browser, inbox, email)
    for _ in range(auth_routes.MAX_PASSWORD_FAILURES):
        assert sign_in(browser, email, "wrong password guess").status_code == 401
    assert sign_in(browser, email).status_code == 429  # even the right password waits


def emailed_code(inbox):
    text = next(m for m in reversed(inbox) if "sign-in code" in m[1])[2]
    return re.search(r"code is (\d{6})", text).group(1)


def wrong_code(inbox):
    return f"{(int(emailed_code(inbox)) + 1) % 1_000_000:06d}"


def enter_code(browser, code):
    return browser.post("/v1/auth/two-factor/verify", json={"code": code})


def allow_another_email(owner, email):
    """Age the current code past the one-a-minute limit."""
    owner.execute("UPDATE verifications SET created_at = now() - interval '2 minutes' WHERE kind = 'sign_in_code' "
                  "AND identifier = (SELECT id::text FROM users WHERE email = %s)", (email,))


def test_advocates_enter_an_emailed_code_before_reaching_cases(site):
    browser, inbox, _ = site
    email = "advocate" + DOMAIN
    verified_account(browser, inbox, email, role="lawyer")
    assert sign_in(browser, email).json() == {"stage": "two_factor"}
    assert browser.get("/v1/account").status_code == 401
    assert browser.get("/v1/auth/session").json() == {"stage": "two_factor"}

    code = emailed_code(inbox)
    assert enter_code(browser, wrong_code(inbox)).status_code == 400
    assert enter_code(browser, code).json() == {"stage": "signed_in"}
    assert browser.get("/v1/account").json()["role"] == "lawyer"

    browser.post("/v1/auth/sign-out")
    sign_in(browser, email)
    assert emailed_code(inbox) != code
    assert enter_code(browser, code).status_code == 400  # a used code never works again


def test_a_new_code_replaces_the_old_one_and_is_sent_at_most_once_a_minute(site):
    browser, inbox, owner = site
    email = "resend" + DOMAIN
    verified_account(browser, inbox, email, role="lawyer")
    sign_in(browser, email)
    first, sent = emailed_code(inbox), len(inbox)
    assert browser.post("/v1/auth/two-factor/resend").status_code == 202
    assert len(inbox) == sent

    allow_another_email(owner, email)
    browser.post("/v1/auth/two-factor/resend")
    assert len(inbox) == sent + 1
    if emailed_code(inbox) != first:
        assert enter_code(browser, first).status_code == 400
    assert enter_code(browser, emailed_code(inbox)).status_code == 200


def test_an_expired_code_is_refused(site):
    browser, inbox, owner = site
    email = "slow" + DOMAIN
    verified_account(browser, inbox, email, role="lawyer")
    sign_in(browser, email)
    owner.execute("UPDATE verifications SET expires_at = now() - interval '1 second' WHERE kind = 'sign_in_code' "
                  "AND identifier = (SELECT id::text FROM users WHERE email = %s)", (email,))
    assert enter_code(browser, emailed_code(inbox)).status_code == 400


def test_wrong_codes_lock_the_account_even_across_new_sign_ins(site):
    browser, inbox, owner = site
    email = "locked-advocate" + DOMAIN
    verified_account(browser, inbox, email, role="lawyer")
    sign_in(browser, email)
    for _ in range(3):
        assert enter_code(browser, wrong_code(inbox)).status_code == 400
    allow_another_email(owner, email)
    sign_in(browser, email)
    assert enter_code(browser, wrong_code(inbox)).status_code == 400
    assert enter_code(browser, wrong_code(inbox)).status_code == 429
    assert enter_code(browser, emailed_code(inbox)).status_code == 401
    assert sign_in(browser, email).status_code == 429


def test_a_password_reset_works_once_and_signs_out_everywhere(site):
    browser, inbox, _ = site
    email = "forgetful" + DOMAIN
    verified_account(browser, inbox, email)
    sign_in(browser, email)
    # A second browser; no `with`, so it shares the running app instead of restarting it.
    other_device = TestClient(app)
    assert other_device.post("/v1/auth/password/forgot", json={"email": email}).status_code == 202
    assert other_device.post("/v1/auth/password/forgot", json={"email": "nobody" + DOMAIN}).json() \
        == {"status": "check_email"}
    token = link_token(inbox, "Reset")
    new_password = "a brand new long passphrase"
    assert other_device.post("/v1/auth/password/reset", json={"token": token, "password": new_password}).status_code == 200
    assert other_device.post("/v1/auth/password/reset", json={"token": token, "password": new_password}).status_code == 400
    assert browser.get("/v1/account").status_code == 401
    assert sign_in(browser, email).status_code == 401
    assert sign_in(browser, email, new_password).status_code == 200


def test_writes_from_other_sites_are_refused(site):
    browser, _, _ = site
    body = {"email": "x" + DOMAIN, "password": PASSWORD}
    assert browser.post("/v1/auth/sign-in", json=body, headers={"origin": "https://evil.example"}).status_code == 403
    assert browser.post("/v1/auth/sign-in", json=body, headers={"origin": "http://web.test"}).status_code == 401


def test_session_cookie_holds_a_token_the_database_only_stores_hashed(site):
    browser, inbox, owner = site
    email = "hashed" + DOMAIN
    verified_account(browser, inbox, email)
    sign_in(browser, email)
    raw = browser.cookies["caseloop_session"]
    stored = owner.execute("SELECT s.token FROM sessions s JOIN users u ON u.id = s.user_id WHERE u.email = %s",
                           (email,)).fetchone()[0]
    assert raw != stored and len(stored) == 64


# ── SSO, with the provider's network calls replaced ──────────────────────────


def test_social_sign_in_requires_configuration(site, monkeypatch):
    browser, _, _ = site
    monkeypatch.setenv("CASELOOP_SUPABASE_SOCIAL_PUBLISHABLE_KEY", "")  # hides a developer's own .env
    assert browser.get("/v1/auth/providers").json() == []
    assert browser.get("/v1/auth/sso/google/start").status_code == 404


def test_advocates_cannot_start_social_sign_in(site, monkeypatch):
    browser, _, _ = site
    monkeypatch.setattr(supabase, "client_providers", lambda: [{"key": "google", "label": "Google"}])
    assert browser.get("/v1/auth/sso/google/start?role=lawyer").status_code == 404


def test_social_signup_creates_a_client_and_cannot_take_an_advocate_email(site, monkeypatch):
    browser, inbox, owner = site
    advocate_email = "advocate-collision" + DOMAIN
    verified_account(browser, inbox, advocate_email, role="lawyer")
    monkeypatch.setattr(supabase, "client_providers", lambda: [{"key": "google", "label": "Google"}])
    monkeypatch.setattr(supabase, "social_authorization_url", lambda *_: "https://example.test/authorize")
    identity = {"id": str(uuid4()), "email": advocate_email, "email_confirmed_at": "confirmed",
                "identities": [{"provider": "google"}]}
    monkeypatch.setattr(supabase, "exchange_social_code", lambda *_: identity)
    pending_states = []
    try:
        def complete_social_signup():
            start = browser.get("/v1/auth/sso/google/start?terms=accepted", follow_redirects=False)
            assert start.status_code == 303
            pending_states.append(token_hash(browser.cookies["caseloop_client_oauth"]))
            return browser.get("/v1/auth/sso/callback?code=test", follow_redirects=False)

        assert complete_social_signup().headers["location"].endswith("/sign-in?error=email_in_use")
        assert browser.get("/v1/auth/session").json() == {"stage": "signed_out"}
        identity["email"] = "new-social-client" + DOMAIN
        assert complete_social_signup().headers["location"] == "http://web.test/"
        assert browser.get("/v1/account").json()["role"] == "client"
    finally:
        owner.execute("DELETE FROM verifications WHERE token = ANY(%s)", (pending_states,))


def stored_users(owner, email):
    return owner.execute("SELECT count(*) FROM users WHERE email = %s", (email,)).fetchone()[0]


def test_sign_up_leaves_nothing_behind_when_supabase_is_down(site, monkeypatch):
    browser, _, owner = site
    email = "down" + DOMAIN

    def unavailable(*_):
        raise HTTPException(503, "The sign-in service is temporarily unavailable.")

    monkeypatch.setattr(supabase, "create_user", unavailable)
    assert sign_up(browser, email).status_code == 503
    assert stored_users(owner, email) == 0


def test_sign_up_removes_the_supabase_account_if_saving_ours_fails(site, monkeypatch):
    browser, _, owner = site
    email = "unsaved" + DOMAIN

    def broken(*_, **__):
        raise RuntimeError("database trouble")

    monkeypatch.setattr(auth_routes, "create_user", broken)
    with pytest.raises(RuntimeError):
        sign_up(browser, email)
    assert email not in browser.credentials and stored_users(owner, email) == 0
    monkeypatch.undo()


def test_a_reset_link_survives_a_supabase_outage(site, monkeypatch):
    browser, inbox, _ = site
    email = "outage" + DOMAIN
    verified_account(browser, inbox, email)
    browser.post("/v1/auth/password/forgot", json={"email": email})
    token, new_password = link_token(inbox, "Reset"), "a brand new long passphrase"
    working = supabase.update_password

    def unavailable(*_):
        raise HTTPException(503, "Could not change your password. Please try again later.")

    monkeypatch.setattr(supabase, "update_password", unavailable)
    assert browser.post("/v1/auth/password/reset", json={"token": token, "password": new_password}).status_code == 503
    monkeypatch.setattr(supabase, "update_password", working)
    assert browser.post("/v1/auth/password/reset", json={"token": token, "password": new_password}).status_code == 200


def test_unknown_emails_never_reach_supabase(site, monkeypatch):
    browser, _, _ = site
    asked = []
    monkeypatch.setattr(supabase, "authenticate", lambda *args: asked.append(args))
    monkeypatch.setattr(auth_routes, "UNKNOWN_EMAIL_DELAY", 0)
    assert sign_in(browser, "nobody" + DOMAIN).status_code == 401
    assert asked == []
