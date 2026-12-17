"""Authenticator-app codes (TOTP, RFC 6238) and one-time backup codes.

Required for advocates and admins, optional for clients. SMS codes are not
offered: SIM-swap makes them the weakest second factor.
"""
import hashlib
import json
import secrets
import time
from datetime import timedelta

import pyotp
import segno

from .settings import totp_cipher

ISSUER = "Caseloop"
BACKUP_CODE_COUNT = 10
MAX_FAILURES = 5
LOCKOUT = timedelta(minutes=15)
STEP_SECONDS = 30


def start_enrolment(connection, user_id, email: str) -> dict:
    """A fresh secret, not yet active until the user proves their app shows the right code."""
    secret = pyotp.random_base32()
    connection.execute("DELETE FROM two_factors WHERE user_id = %s AND NOT verified", (user_id,))
    connection.execute(
        "INSERT INTO two_factors(user_id, secret, backup_codes, verified) VALUES (%s, %s, '[]', false)",
        (user_id, totp_cipher().encrypt(secret.encode()).decode()),
    )
    uri = pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name=ISSUER)
    # A data: URI the page shows in an <img>, so no server-made markup is injected into the DOM.
    return {"secret": secret, "otpauthUri": uri, "qrImage": segno.make(uri, error="m").svg_data_uri(scale=5)}


def hash_backup_code(code: str) -> str:
    # Backup codes are 50 random bits; a fast hash is enough, unlike passwords.
    return hashlib.sha256(code.replace("-", "").lower().encode()).hexdigest()


def new_backup_codes() -> list[str]:
    codes = []
    for _ in range(BACKUP_CODE_COUNT):
        raw = secrets.token_hex(5)
        codes.append(raw[:5] + "-" + raw[5:])
    return codes


def matching_step(secret: str, code: str, last_used_step: int | None) -> int | None:
    """The time step this code belongs to, allowing one step of clock drift, if it is new."""
    if not (code.isdigit() and len(code) == 6):
        return None
    totp = pyotp.TOTP(secret)
    now_step = int(time.time()) // STEP_SECONDS
    for step in (now_step - 1, now_step, now_step + 1):
        if last_used_step is not None and step <= last_used_step:
            continue  # Already used: an intercepted code cannot be replayed.
        if secrets.compare_digest(totp.generate_otp(step), code):
            return step
    return None


def confirm_enrolment(connection, user_id, code: str) -> list[str] | None:
    """Activate the pending secret. Returns the backup codes, shown to the user once."""
    pending = connection.execute(
        "SELECT secret FROM two_factors WHERE user_id = %s AND NOT verified FOR UPDATE", (user_id,),
    ).fetchone()
    if not pending:
        return None
    secret = totp_cipher().decrypt(pending["secret"].encode()).decode()
    step = matching_step(secret, code.strip(), None)
    if step is None:
        return None
    codes = new_backup_codes()
    connection.execute(
        "UPDATE two_factors SET verified = true, last_used_step = %s, backup_codes = %s, "
        "failed_verification_count = 0, locked_until = NULL WHERE user_id = %s",
        (step, json.dumps([hash_backup_code(c) for c in codes]), user_id),
    )
    connection.execute("UPDATE users SET two_factor_enabled = true, updated_at = now() WHERE id = %s", (user_id,))
    return codes


def check_code(connection, user_id, code: str) -> str:
    """'ok', 'wrong' or 'locked'. Accepts an authenticator code or an unused backup code."""
    factor = connection.execute(
        "SELECT secret, backup_codes, last_used_step, failed_verification_count, "
        "locked_until IS NOT NULL AND locked_until > now() AS locked "
        "FROM two_factors WHERE user_id = %s AND verified FOR UPDATE",
        (user_id,),
    ).fetchone()
    if not factor:
        return "wrong"
    if factor["locked"]:
        return "locked"
    code = code.strip()
    secret = totp_cipher().decrypt(factor["secret"].encode()).decode()
    step = matching_step(secret, code, factor["last_used_step"])
    if step is not None:
        connection.execute("UPDATE two_factors SET last_used_step = %s, failed_verification_count = 0 "
                           "WHERE user_id = %s", (step, user_id))
        return "ok"
    backup_codes = json.loads(factor["backup_codes"] or "[]")
    hashed = hash_backup_code(code)
    if hashed in backup_codes:
        backup_codes.remove(hashed)
        connection.execute("UPDATE two_factors SET backup_codes = %s, failed_verification_count = 0 "
                           "WHERE user_id = %s", (json.dumps(backup_codes), user_id))
        return "ok"
    failures = factor["failed_verification_count"] + 1
    if failures >= MAX_FAILURES:
        connection.execute("UPDATE two_factors SET failed_verification_count = 0, locked_until = now() + %s "
                           "WHERE user_id = %s", (LOCKOUT, user_id))
    else:
        connection.execute("UPDATE two_factors SET failed_verification_count = %s WHERE user_id = %s",
                           (failures, user_id))
    return "wrong"
