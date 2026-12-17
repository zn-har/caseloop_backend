"""Sign-up, sign-in, two-factor, and password reset.

Rules that hold everywhere in this file:
  * Responses never reveal whether an email has an account (except the lockout notice).
  * Counters that slow down guessing are committed before the error is raised.
  * Every sign-in issues a brand-new session token, so a planted cookie is useless.
"""
import base64
import hashlib
import secrets
import time
from datetime import timedelta
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from psycopg.errors import UniqueViolation

from ....auth import email_code, sessions, supabase
from ....auth.settings import secure_cookies, web_origin
from ....auth.tokens import consume_token, issue_token, restore_token
from ....db.database import with_service
from ....integrations.mail import send_mail_quietly
from ....schemas.auth import (
    AuthStage,
    CodeEntry,
    EmailOnly,
    PasswordReset,
    SignIn,
    SignUp,
    TokenOnly,
    normalised_email,
)

router = APIRouter(prefix="/auth", tags=["auth"])

MAX_PASSWORD_FAILURES = 5
PASSWORD_LOCKOUT = timedelta(minutes=15)
# Bump when the terms or privacy notice change; consent is recorded per version (DPDP Act).
TERMS_VERSION = PRIVACY_VERSION = "2026-12"

CHECK_EMAIL = {"status": "check_email"}
# Roughly what a Supabase password check takes, so an unknown email answers no faster than a wrong password.
UNKNOWN_EMAIL_DELAY = 0.4


def database(request: Request):
    return with_service(request.app.state.database)


# ── Email messages ───────────────────────────────────────────────────────────

def verification_email(email: str, token: str) -> tuple[str, str, str]:
    return (email, "Confirm your Caseloop email",
            "Confirm your email address to finish setting up Caseloop:\n\n"
            f"{web_origin()}/verify-email?token={token}\n\n"
            "This link works once and expires in 24 hours. If you did not sign up, ignore this email.")


def already_registered_email(email: str) -> tuple[str, str, str]:
    return (email, "You already have a Caseloop account",
            "Someone tried to create a Caseloop account with this email address. You already have one.\n\n"
            f"Sign in: {web_origin()}/sign-in\nForgot your password? {web_origin()}/forgot-password\n\n"
            "If this was not you, you can ignore this email. Your account is unchanged.")


def reset_email(email: str, token: str) -> tuple[str, str, str]:
    return (email, "Reset your Caseloop password",
            f"Choose a new password:\n\n{web_origin()}/reset-password?token={token}\n\n"
            "This link works once and expires in 30 minutes. Resetting signs you out everywhere.\n"
            "If you did not ask for this, ignore this email; your password stays the same.")


def sign_in_code_email(email: str, code: str) -> tuple[str, str, str]:
    return (email, "Your Caseloop sign-in code",
            f"Your sign-in code is {code}\n\n"
            "It works once and expires in 10 minutes. Caseloop will never ask you for it by phone or message.\n"
            f"If you are not signing in, someone knows your password. Change it: {web_origin()}/forgot-password")


def send_sign_in_code(connection, background: BackgroundTasks, user_id) -> None:
    """Always to the address on file, never to one an SSO provider claims today."""
    code = email_code.issue_code(connection, user_id)
    if code:
        email = connection.execute("SELECT email FROM users WHERE id = %s", (user_id,)).fetchone()["email"]
        background.add_task(send_mail_quietly, *sign_in_code_email(email, code))


# ── Accounts ─────────────────────────────────────────────────────────────────

def create_user(connection, request: Request, *, email: str, name: str, role: str, verified: bool):
    user_id = uuid4()
    connection.execute("INSERT INTO users(id, email, name, role, email_verified) VALUES (%s, %s, %s, %s, %s)",
                       (user_id, email, name, role, verified))
    connection.execute("INSERT INTO consent_records(user_id, tos_version, privacy_version, ip_address) "
                       "VALUES (%s, %s, %s, %s)",
                       (user_id, TERMS_VERSION, PRIVACY_VERSION, request.client.host if request.client else None))
    return user_id


def audit(connection, user_id, action: str) -> None:
    connection.execute("INSERT INTO audit_logs(entity_id, entity_type, action, actor_user_id) "
                       "VALUES (%s, 'user', %s, %s)", (str(user_id), action, user_id))


@router.post("/sign-up", status_code=202)
def sign_up(details: SignUp, request: Request, background: BackgroundTasks) -> dict:
    with database(request) as connection:
        taken = connection.execute("SELECT 1 FROM users WHERE email = %s", (details.email,)).fetchone()
    if taken:
        background.add_task(send_mail_quietly, *already_registered_email(details.email))
        return CHECK_EMAIL
    # Supabase is called with no database connection held, so a slow reply cannot starve the pool.
    account_id = supabase.create_user(details.email, details.password)
    try:
        with database(request) as connection:
            user_id = create_user(connection, request, email=details.email, name=details.name,
                                  role=details.role, verified=False)
            connection.execute("INSERT INTO accounts(user_id, provider, provider_account_id) "
                               "VALUES (%s, 'supabase', %s)", (user_id, account_id))
            token = issue_token(connection, "email_verification", str(user_id))
            audit(connection, user_id, "signed_up")
    except UniqueViolation:  # the same email registered a moment after the check above
        supabase.delete_user(account_id)
        background.add_task(send_mail_quietly, *already_registered_email(details.email))
        return CHECK_EMAIL
    except Exception:
        supabase.delete_user(account_id)  # otherwise this email could never sign up again
        raise
    background.add_task(send_mail_quietly, *verification_email(details.email, token))
    # The same answer either way, so the form cannot be used to test who has an account.
    return CHECK_EMAIL


@router.post("/email/verify")
def verify_email(entry: TokenOnly, request: Request) -> dict:
    with database(request) as connection:
        used = consume_token(connection, "email_verification", entry.token)
        if used:
            connection.execute("UPDATE users SET email_verified = true, updated_at = now() WHERE id = %s",
                               (used[0],))
    if not used:
        raise HTTPException(400, "This link has expired or was already used. Sign in to get a new one.")
    return {"status": "verified"}


@router.post("/email/resend", status_code=202)
def resend_verification(entry: EmailOnly, request: Request, background: BackgroundTasks) -> dict:
    with database(request) as connection:
        user = connection.execute("SELECT id FROM users WHERE email = %s AND NOT email_verified AND is_active",
                                  (entry.email,)).fetchone()
        if user:
            token = issue_token(connection, "email_verification", str(user["id"]))
            background.add_task(send_mail_quietly, *verification_email(entry.email, token))
    return CHECK_EMAIL


# ── Sign-in ──────────────────────────────────────────────────────────────────

def stage_after_first_factor(role: str, two_factor_enabled: bool) -> str:
    return "two_factor" if sessions.needs_second_factor(role, two_factor_enabled) else "signed_in"


def signed_in_response(stage: str, token: str, status: int = 200) -> JSONResponse:
    response = JSONResponse({"stage": stage}, status_code=status)
    sessions.set_session_cookie(response, token)
    return response


@router.post("/sign-in", response_model=AuthStage)
def sign_in(credentials: SignIn, request: Request, background: BackgroundTasks):
    with database(request) as connection:
        user = connection.execute(
            "SELECT u.id, u.role, u.is_active, u.email_verified, u.two_factor_enabled, u.failed_login_count, "
            "u.locked_until IS NOT NULL AND u.locked_until > now() AS locked, "
            "managed.provider_account_id AS supabase_id "
            "FROM users u JOIN accounts managed ON managed.user_id = u.id AND managed.provider = 'supabase' "
            "WHERE u.email = %s", (credentials.email,),
        ).fetchone()
    if user and user["locked"]:
        raise HTTPException(429, "Too many attempts. Try again in 15 minutes, or reset your password.")

    if user is None:
        # No account: do not spend Supabase's shared per-IP rate limit on addresses we have never seen.
        time.sleep(UNKNOWN_EMAIL_DELAY)
        correct = False
    else:
        correct = supabase.authenticate(credentials.email, credentials.password) == user["supabase_id"]
    if not correct:
        if user:
            with database(request) as connection:
                failures = user["failed_login_count"] + 1
                locked = failures >= MAX_PASSWORD_FAILURES
                connection.execute(
                    "UPDATE users SET failed_login_count = %s, locked_until = CASE WHEN %s THEN now() + %s END "
                    "WHERE id = %s", (0 if locked else failures, locked, PASSWORD_LOCKOUT, user["id"]))
                if locked:
                    audit(connection, user["id"], "sign_in_locked")
        raise HTTPException(401, "Email or password is incorrect.")

    if not user["is_active"]:
        raise HTTPException(403, "This account is disabled. Contact Caseloop support.")
    with database(request) as connection:
        connection.execute("UPDATE users SET failed_login_count = 0, locked_until = NULL WHERE id = %s", (user["id"],))
        if not user["email_verified"]:
            token = issue_token(connection, "email_verification", str(user["id"]))
            background.add_task(send_mail_quietly, *verification_email(credentials.email, token))
        else:
            stage = stage_after_first_factor(user["role"], user["two_factor_enabled"])
            token = sessions.start_session(connection, request, user["id"], role=user["role"],
                                           second_factor_done=stage == "signed_in")
            if stage == "signed_in":
                connection.execute("UPDATE users SET last_login_at = now() WHERE id = %s", (user["id"],))
            else:
                send_sign_in_code(connection, background, user["id"])
            audit(connection, user["id"], "signed_in" if stage == "signed_in" else "password_accepted")
    if not user["email_verified"]:
        return JSONResponse({"error": "email_unverified",
                             "detail": "Confirm your email first. We have sent you a new link."}, status_code=403)
    return signed_in_response(stage, token)


@router.get("/session", response_model=AuthStage)
def current_stage(request: Request) -> AuthStage:
    if sessions.cookie_name() not in request.cookies:
        return AuthStage(stage="signed_out")
    with database(request) as connection:
        session = sessions.find_session(connection, request)
    if session is None:
        return AuthStage(stage="signed_out")
    return AuthStage(stage="signed_in" if session["mfa_verified"] else "two_factor")


@router.post("/sign-out", status_code=204)
def sign_out(request: Request) -> Response:
    with database(request) as connection:
        sessions.end_session(connection, request)
    response = Response(status_code=204)
    sessions.clear_session_cookie(response)
    return response


# ── Two-factor ───────────────────────────────────────────────────────────────

def any_session(connection, request: Request):
    session = sessions.find_session(connection, request)
    if session is None:
        raise HTTPException(401, "Sign in to continue.")
    return session


def rotate_into_full_session(connection, request: Request, session) -> str:
    connection.execute("DELETE FROM sessions WHERE id = %s", (session["id"],))
    connection.execute("UPDATE users SET last_login_at = now() WHERE id = %s", (session["user_id"],))
    return sessions.start_session(connection, request, session["user_id"], role=session["role"],
                                  second_factor_done=True)


@router.post("/two-factor/resend", status_code=202)
def resend_sign_in_code(request: Request, background: BackgroundTasks) -> dict:
    with database(request) as connection:
        session = any_session(connection, request)
        if not session["mfa_verified"]:
            send_sign_in_code(connection, background, session["user_id"])
    return CHECK_EMAIL


@router.post("/two-factor/verify", response_model=AuthStage)
def verify_sign_in_code(entry: CodeEntry, request: Request):
    with database(request) as connection:
        session = any_session(connection, request)
        if session["mfa_verified"]:
            return AuthStage(stage="signed_in")
        result = email_code.check_code(connection, session["user_id"], entry.code.replace(" ", ""))
        if result == "ok":
            token = rotate_into_full_session(connection, request, session)
            audit(connection, session["user_id"], "signed_in")
        elif result == "locked":
            audit(connection, session["user_id"], "sign_in_locked")
    if result == "locked":
        raise HTTPException(429, "Too many wrong codes. Try again in 15 minutes.")
    if result == "expired":
        raise HTTPException(400, "That code has expired. Send a new one.")
    if result != "ok":
        raise HTTPException(400, "That code did not match.")
    return signed_in_response("signed_in", token)


# ── Password reset ───────────────────────────────────────────────────────────

@router.post("/password/forgot", status_code=202)
def forgot_password(entry: EmailOnly, request: Request, background: BackgroundTasks) -> dict:
    with database(request) as connection:
        user = connection.execute(
            "SELECT u.id FROM users u JOIN accounts a ON a.user_id = u.id "
            "WHERE u.email = %s AND u.is_active AND a.provider = 'supabase'", (entry.email,),
        ).fetchone()
        if user:
            token = issue_token(connection, "password_reset", str(user["id"]))
            background.add_task(send_mail_quietly, *reset_email(entry.email, token))
    return CHECK_EMAIL


@router.post("/password/reset")
def reset_password(entry: PasswordReset, request: Request) -> dict:
    with database(request) as connection:
        used = consume_token(connection, "password_reset", entry.token)
        managed = connection.execute("SELECT provider_account_id FROM accounts WHERE user_id = %s "
                                     "AND provider = 'supabase'", (used[0],)).fetchone() if used else None
    if not used:
        raise HTTPException(400, "This link has expired or was already used. Ask for a new one.")
    if not managed:
        raise HTTPException(400, "This account has no Supabase login.")
    user_id = used[0]
    try:
        supabase.update_password(managed["provider_account_id"], entry.password)
    except Exception:
        # Supabase is down, not the link's fault: let the person try the same link again.
        with database(request) as connection:
            restore_token(connection, "password_reset", entry.token)
        raise
    with database(request) as connection:
        # The link proved control of the inbox; a reset also ends every other session.
        connection.execute("UPDATE users SET email_verified = true, failed_login_count = 0, locked_until = NULL, "
                           "updated_at = now() WHERE id = %s", (user_id,))
        sessions.end_all_sessions(connection, user_id)
        audit(connection, user_id, "password_reset")
    return {"status": "password_changed"}


@router.get("/providers")
def sign_in_providers() -> list[dict[str, str]]:
    return supabase.client_providers()


SOCIAL_COOKIE = "caseloop_client_oauth"
SOCIAL_PATH = "/v1/auth/sso"


@router.get("/sso/{provider}/start")
def start_client_oauth(provider: Literal["google", "apple"], request: Request,
                       role: Literal["client", "lawyer"] = "client", terms: str = ""):
    if role != "client" or provider not in {item["key"] for item in supabase.client_providers()}:
        raise HTTPException(404, "This sign-in option is not available.")
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    with database(request) as connection:
        state = issue_token(connection, "sso_state", secrets.token_hex(16),
                            {"verifier": verifier, "provider": provider, "accepted": terms == "accepted"})
    target = supabase.social_authorization_url(provider, web_origin() + SOCIAL_PATH + "/callback", challenge)
    response = RedirectResponse(target, status_code=303)
    response.set_cookie(SOCIAL_COOKIE, state, max_age=600, httponly=True, secure=secure_cookies(),
                        samesite="lax", path=SOCIAL_PATH)
    return response


def client_oauth_redirect(path: str) -> RedirectResponse:
    response = RedirectResponse(web_origin() + path, status_code=303)
    response.delete_cookie(SOCIAL_COOKIE, httponly=True, secure=secure_cookies(), samesite="lax", path=SOCIAL_PATH)
    return response


@router.get("/sso/callback")
def finish_client_oauth(request: Request, background: BackgroundTasks, code: str = ""):
    state = request.cookies.get(SOCIAL_COOKIE)
    if not state or not code:
        return client_oauth_redirect("/sign-in?error=sso")
    with database(request) as connection:
        consumed = consume_token(connection, "sso_state", state)
    if not consumed:
        return client_oauth_redirect("/sign-in?error=sso")
    flow = consumed[1]
    try:
        identity = supabase.exchange_social_code(code, flow["verifier"])
        subject = supabase.subject(identity)
        email = normalised_email(identity.get("email") or "")
    except (HTTPException, ValueError):
        return client_oauth_redirect("/sign-in?error=sso")
    if not identity.get("email_confirmed_at") or not any(
        item.get("provider") == flow["provider"] for item in identity.get("identities") or []
    ):
        return client_oauth_redirect("/sign-in?error=sso")

    try:
        with database(request) as connection:
            user = connection.execute(
                "SELECT u.id, u.role, u.is_active, u.email_verified, u.two_factor_enabled "
                "FROM users u JOIN accounts a ON a.user_id = u.id "
                "WHERE a.provider = 'supabase_social' AND a.provider_account_id = %s",
                (subject,),
            ).fetchone()
            if user:
                if user["role"] != "client" or not user["is_active"] or not user["email_verified"]:
                    return client_oauth_redirect("/sign-in?error=sso")
                user_id = user["id"]
                stage = stage_after_first_factor("client", user["two_factor_enabled"])
            else:
                if connection.execute("SELECT 1 FROM users WHERE email = %s", (email,)).fetchone():
                    return client_oauth_redirect("/sign-in?error=email_in_use")
                if not flow["accepted"]:
                    return client_oauth_redirect("/sign-up?error=terms")
                metadata = identity.get("user_metadata") or {}
                name = str(metadata.get("full_name") or email.split("@")[0])[:120]
                user_id = create_user(connection, request, email=email, name=name, role="client", verified=True)
                connection.execute("INSERT INTO accounts(user_id, provider, provider_account_id) "
                                   "VALUES (%s, 'supabase_social', %s)", (user_id, subject))
                audit(connection, user_id, "signed_up_social")
                stage = "signed_in"
            token = sessions.start_session(connection, request, user_id, role="client",
                                           second_factor_done=stage == "signed_in")
            if stage == "signed_in":
                connection.execute("UPDATE users SET last_login_at = now() WHERE id = %s", (user_id,))
            else:
                send_sign_in_code(connection, background, user_id)
            audit(connection, user_id, "signed_in" if stage == "signed_in" else "social_provider_accepted")
    except UniqueViolation:
        return client_oauth_redirect("/sign-in?error=email_in_use")
    response = client_oauth_redirect("/" if stage == "signed_in" else "/two-factor")
    sessions.set_session_cookie(response, token)
    return response
