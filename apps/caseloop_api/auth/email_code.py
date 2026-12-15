"""The second sign-in step for the first release: a 6-digit code sent by email.

Authenticator apps (two_factor.py) come in a later version.

An account has at most one live code. Wrong guesses are counted per account and
carried over to each new code, so signing in again does not buy more guesses.
"""
import secrets
from datetime import timedelta

from psycopg.types.json import Jsonb

from .sessions import token_hash

KIND = "sign_in_code"
LIFETIME = timedelta(minutes=10)
# Stops a burst of sign-ins or "send again" clicks from flooding someone's inbox.
RESEND_WAIT = timedelta(seconds=60)
MAX_FAILURES = 5
LOCKOUT = timedelta(minutes=15)


def code_hash(user_id, code: str) -> str:
    # The account id keeps two people with the same 6 digits from colliding in the unique index.
    return token_hash(f"{user_id}:{code}")


def locked_row(connection, user_id):
    # Locking the account first makes parallel guesses and resends take turns.
    connection.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (user_id,))
    return connection.execute(
        "SELECT token, payload, expires_at > now() AS live, created_at > now() - %s AS just_sent "
        "FROM verifications WHERE kind = %s AND identifier = %s",
        (RESEND_WAIT, KIND, str(user_id)),
    ).fetchone()


def issue_code(connection, user_id) -> str | None:
    """A new code to email, or None if the one sent moments ago still stands."""
    previous = locked_row(connection, user_id)
    if previous and previous["live"] and previous["just_sent"]:
        return None
    failures = previous["payload"]["failures"] if previous else 0
    code = f"{secrets.randbelow(1_000_000):06d}"
    discard_code(connection, user_id)
    connection.execute(
        "INSERT INTO verifications(identifier, token, kind, payload, expires_at) VALUES (%s, %s, %s, %s, now() + %s)",
        (str(user_id), code_hash(user_id, code), KIND, Jsonb({"failures": failures}), LIFETIME),
    )
    return code


def discard_code(connection, user_id) -> None:
    connection.execute("DELETE FROM verifications WHERE kind = %s AND identifier = %s", (KIND, str(user_id)))


def check_code(connection, user_id, code: str) -> str:
    """'ok', 'wrong', 'expired' or 'locked'. A correct code works once."""
    row = locked_row(connection, user_id)
    if not row or not row["live"]:
        return "expired"
    if secrets.compare_digest(row["token"], code_hash(user_id, code)):
        discard_code(connection, user_id)
        return "ok"
    failures = row["payload"]["failures"] + 1
    if failures < MAX_FAILURES:
        connection.execute("UPDATE verifications SET payload = %s, updated_at = now() WHERE kind = %s AND identifier = %s",
                           (Jsonb({"failures": failures}), KIND, str(user_id)))
        return "wrong"
    # Lock the whole account and drop half-finished sign-ins, so the password step waits too.
    discard_code(connection, user_id)
    connection.execute("UPDATE users SET locked_until = now() + %s WHERE id = %s", (LOCKOUT, user_id))
    connection.execute("DELETE FROM sessions WHERE user_id = %s AND NOT mfa_verified", (user_id,))
    return "locked"
