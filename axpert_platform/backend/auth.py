from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass


PBKDF2_ROUNDS = 600_000


@dataclass(slots=True)
class Principal:
    username: str
    role: str
    authenticated: bool


def hash_secret(value: str) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac("sha256", value.encode("utf8"), salt, PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${PBKDF2_ROUNDS}${base64.b64encode(salt).decode()}${base64.b64encode(derived).decode()}"


def verify_secret(value: str, encoded: str | None) -> bool:
    if not encoded:
        return False
    algorithm, rounds, salt_b64, digest_b64 = encoded.split("$", 3)
    if algorithm != "pbkdf2_sha256":
        return False
    salt = base64.b64decode(salt_b64.encode())
    expected = base64.b64decode(digest_b64.encode())
    actual = hashlib.pbkdf2_hmac("sha256", value.encode("utf8"), salt, int(rounds))
    return hmac.compare_digest(actual, expected)
