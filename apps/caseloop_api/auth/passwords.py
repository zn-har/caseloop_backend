"""Password hashing with Argon2id, the OWASP-recommended default."""
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

# argon2-cffi's defaults follow RFC 9106's low-memory profile (64 MiB, 3 passes).
hasher = PasswordHasher()

# Checked when the email is unknown, so a wrong email takes as long as a wrong
# password and response times do not reveal who has an account.
DUMMY_HASH = hasher.hash("caseloop-timing-equaliser")

MIN_LENGTH = 12
MAX_LENGTH = 128


def hash_password(password: str) -> str:
    return hasher.hash(password)


def password_matches(stored_hash: str | None, password: str) -> bool:
    try:
        return hasher.verify(stored_hash or DUMMY_HASH, password) and stored_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    return hasher.check_needs_rehash(stored_hash)
