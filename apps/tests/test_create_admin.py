import psycopg
import pytest

from caseloop_api.main import app
from caseloop_api.scripts import create_admin as command
from test_auth import DOMAIN, PASSWORD, emailed_code, enter_code, link_token, sign_in, site, verified_account  # noqa: F401

EMAIL = "founder" + DOMAIN


@pytest.fixture
def shell(site, monkeypatch):  # noqa: F811
    """The site, plus an operator's shell whose outgoing email lands in the same inbox."""
    browser, inbox, owner = site
    monkeypatch.setenv("CASELOOP_SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setattr(command, "send_mail", lambda to, subject, text: inbox.append((to, subject, text)))
    yield browser, inbox, owner
    # These rows have no actor, so the site fixture does not find them.
    owner.execute("DELETE FROM audit_logs WHERE action = 'admin_created' AND entity_id IN "
                  "(SELECT id::text FROM users WHERE email LIKE %s)", ("%" + DOMAIN,))


def stored_role(owner, email):
    row = owner.execute("SELECT role FROM users WHERE email = %s", (email,)).fetchone()
    return row and row[0]


def test_a_new_admin_chooses_a_password_and_reaches_the_admin_pages(shell):
    browser, inbox, owner = shell
    assert command.main([" Founder@Auth.Test ", "Asha Rao", "--yes"]) == 0
    assert owner.execute("SELECT actor_user_id FROM audit_logs WHERE action = 'admin_created' AND entity_id = "
                         "(SELECT id::text FROM users WHERE email = %s)", (EMAIL,)).fetchall() == [(None,)]

    link = {"token": link_token(inbox, "administrator"), "password": PASSWORD}
    assert browser.post("/v1/auth/password/reset", json=link).status_code == 200
    assert browser.post("/v1/auth/password/reset", json=link).status_code == 400  # single use

    assert sign_in(browser, EMAIL).json() == {"stage": "two_factor"}
    assert browser.get("/v1/admin/verifications").status_code == 401
    assert enter_code(browser, emailed_code(inbox)).json() == {"stage": "signed_in"}
    assert browser.get("/v1/account").json()["role"] == "admin"
    assert browser.get("/v1/admin/verifications").status_code == 200


def test_an_existing_account_is_never_promoted(shell, capsys):
    browser, inbox, owner = shell
    verified_account(browser, inbox, EMAIL)
    credentials = dict(browser.credentials)
    assert command.main([EMAIL, "Asha Rao", "--yes"]) == 1
    assert "already belongs" in capsys.readouterr().err
    assert stored_role(owner, EMAIL) == "client"
    assert browser.credentials == credentials


def test_the_supabase_account_is_removed_if_saving_ours_fails(shell, monkeypatch):
    browser, _, owner = shell

    def broken(*_):
        raise RuntimeError("database trouble")

    monkeypatch.setattr(command, "issue_token", broken)
    with pytest.raises(RuntimeError):
        command.create_admin(app.state.database, EMAIL, "Asha Rao")
    assert EMAIL not in browser.credentials and stored_role(owner, EMAIL) is None


def test_an_email_registered_at_the_same_moment_is_refused(shell, monkeypatch):
    browser, _, _ = shell

    def taken(*_):
        raise psycopg.errors.UniqueViolation

    monkeypatch.setattr(command, "save_admin", taken)
    with pytest.raises(command.AdminNotCreated):
        command.create_admin(app.state.database, EMAIL, "Asha Rao")
    assert EMAIL not in browser.credentials


def test_an_undelivered_invitation_can_be_replaced_by_a_reset_link(shell, monkeypatch, capsys):
    browser, inbox, _ = shell

    def undeliverable(*_):
        raise OSError("mail server unreachable")

    monkeypatch.setattr(command, "send_mail", undeliverable)
    assert command.main([EMAIL, "Asha Rao", "--yes"]) == 1
    assert "/forgot-password" in capsys.readouterr().err
    browser.post("/v1/auth/password/forgot", json={"email": EMAIL})
    link = {"token": link_token(inbox, "Reset"), "password": PASSWORD}
    assert browser.post("/v1/auth/password/reset", json=link).status_code == 200


def test_nothing_is_created_without_confirmation(shell, monkeypatch):
    browser, _, owner = shell
    monkeypatch.setattr("builtins.input", lambda _: "")
    assert command.main([EMAIL, "Asha Rao"]) == 1
    assert EMAIL not in browser.credentials and stored_role(owner, EMAIL) is None
