"""Auth configuration from the environment, with a fallback to the backend .env file."""
import os
from functools import lru_cache
from pathlib import Path

from cryptography.fernet import Fernet

BACKEND_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


@lru_cache
def env_file_values() -> dict[str, str]:
    values = {}
    try:
        for line in BACKEND_ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
            key, separator, value = line.partition("=")
            if separator and not key.strip().startswith("#"):
                values[key.strip()] = value.split("#", 1)[0].strip().strip("\"'")
    except FileNotFoundError:
        pass
    return values


def setting(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None:
        value = env_file_values().get(name, default)
    return value or default


def web_origin() -> str:
    """Where the Next.js app lives. Email links and SSO redirects point here."""
    return setting("CASELOOP_WEB_ORIGIN", "http://localhost:3000").rstrip("/")


def secure_cookies() -> bool:
    # Browsers accept Secure cookies on http://localhost, so this stays on locally too.
    # Only the test client, which talks plain http to "testserver", turns it off.
    return setting("CASELOOP_COOKIE_SECURE", "true").lower() != "false"


def is_production() -> bool:
    return setting("NODE_ENV") == "production" or setting("CASELOOP_ENV") == "production"


def totp_cipher() -> Fernet:
    """Authenticator secrets are encrypted at rest, so a database dump alone cannot mint codes."""
    key = setting("CASELOOP_TOTP_KEY")
    if not key:
        raise RuntimeError("Set CASELOOP_TOTP_KEY (a Fernet key) to enable two-factor sign-in.")
    return Fernet(key.encode())
