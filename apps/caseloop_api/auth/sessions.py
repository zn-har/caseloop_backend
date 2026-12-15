"""Server-side sessions: the browser holds a random token, the database holds only its hash.

A stolen database backup therefore contains no usable session, and signing
out or resetting a password ends a session immediately.
"""
import hashlib
import secrets
from datetime import timedelta

from fastapi import Request, Response

from .settings import secure_cookies

# Advocates and admins can open other people's case files, so their sessions are short.
CLIENT_SESSION = timedelta(days=14)
STAFF_SESSION = timedelta(hours=12)
# Between a correct password and a correct emailed code.
SECOND_STEP_WINDOW = timedelta(minutes=10)

STAFF_ROLES = ("lawyer", "admin")


def cookie_name() -> str:
    # The __Host- prefix makes browsers refuse the cookie unless it is Secure,
    # host-only and path=/, so a sibling subdomain cannot plant or read it.
    return "__Host-caseloop_session" if secure_cookies() else "caseloop_session"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def needs_second_factor(role: str, two_factor_enabled: bool) -> bool:
    return role in STAFF_ROLES or two_factor_enabled


def start_session(connection, request: Request, user_id, *, role: str, second_factor_done: bool) -> str:
    """Create a session row and return the raw token for the cookie."""
    if not second_factor_done:
        lifetime = SECOND_STEP_WINDOW
    else:
        lifetime = STAFF_SESSION if role in STAFF_ROLES else CLIENT_SESSION
    token = new_token()
    connection.execute(
        "INSERT INTO sessions(user_id, token, mfa_verified, expires_at, ip_address, user_agent) "
        "VALUES (%s, %s, %s, now() + %s, %s, %s)",
        (user_id, token_hash(token), second_factor_done, lifetime,
         request.client.host if request.client else None, (request.headers.get("user-agent") or "")[:300]),
    )
    return token


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(cookie_name(), token, httponly=True, secure=secure_cookies(), samesite="lax", path="/")


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(cookie_name(), httponly=True, secure=secure_cookies(), samesite="lax", path="/")


def find_session(connection, request: Request):
    """The live session behind this request's cookie, with the facts auth decisions need."""
    token = request.cookies.get(cookie_name())
    if not token:
        return None
    return connection.execute(
        "SELECT s.id, s.user_id, s.mfa_verified, u.role, u.two_factor_enabled "
        "FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token = %s AND s.expires_at > now() AND u.is_active",
        (token_hash(token),),
    ).fetchone()


def end_session(connection, request: Request) -> None:
    token = request.cookies.get(cookie_name())
    if token:
        connection.execute("DELETE FROM sessions WHERE token = %s", (token_hash(token),))


def end_all_sessions(connection, user_id) -> None:
    connection.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,))
