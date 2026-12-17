"""Single-use tokens: email verification, password reset and SSO state.

Stored hashed in `verifications`, so a database reader cannot use a pending link.
"""
import secrets
from datetime import timedelta

from psycopg.types.json import Jsonb

from .sessions import token_hash

LIFETIMES = {
    "email_verification": timedelta(hours=24),
    "password_reset": timedelta(minutes=30),
    "sso_state": timedelta(minutes=10),
}


def issue_token(connection, kind: str, identifier: str, payload: dict | None = None) -> str:
    # Only the newest link of a kind works: asking again cancels the earlier email.
    connection.execute("DELETE FROM verifications WHERE kind = %s AND identifier = %s", (kind, identifier))
    token = secrets.token_urlsafe(32)
    connection.execute(
        "INSERT INTO verifications(identifier, token, kind, payload, expires_at) VALUES (%s, %s, %s, %s, now() + %s)",
        (identifier, token_hash(token), kind, Jsonb(payload) if payload is not None else None, LIFETIMES[kind]),
    )
    return token


def restore_token(connection, kind: str, token: str) -> None:
    """Make a consumed token usable again, for when the step it unlocks failed through no fault of the person."""
    connection.execute("UPDATE verifications SET consumed_at = NULL, updated_at = now() "
                       "WHERE token = %s AND kind = %s", (token_hash(token), kind))


def consume_token(connection, kind: str, token: str):
    """Use a token once. Returns (identifier, payload) or None if unknown, used or expired."""
    row = connection.execute(
        "UPDATE verifications SET consumed_at = now(), updated_at = now() "
        "WHERE token = %s AND kind = %s AND consumed_at IS NULL AND expires_at > now() "
        "RETURNING identifier, payload",
        (token_hash(token), kind),
    ).fetchone()
    return (row["identifier"], row["payload"]) if row else None
